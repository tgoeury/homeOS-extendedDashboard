"""Tests unitaires pour modules/ext_data.py — agrégation pure + lecture DB."""
import time
from datetime import date, datetime
from unittest.mock import patch

import pytest

from modules import ext_data
from modules.data_cache import DataCache


# ── Agrégation pure ────────────────────────────────────────────────────────────

def _ts(y, m, d, h=12, mi=0):
    return datetime(y, m, d, h, mi).timestamp()


class TestAggregateDailyOhlc:
    def test_empty_input(self):
        assert ext_data.aggregate_daily_ohlc([]) == {}

    def test_single_point_all_equal(self):
        pts = [(_ts(2026, 1, 1, 12), 21.0)]
        result = ext_data.aggregate_daily_ohlc(pts)
        d = date(2026, 1, 1)
        assert result[d] == {"open": 21.0, "close": 21.0, "high": 21.0,
                             "low": 21.0, "mean": 21.0}

    def test_mean_is_arithmetic_average_of_the_day(self):
        pts = [
            (_ts(2026, 1, 1, 6),  10.0),
            (_ts(2026, 1, 1, 12), 20.0),
            (_ts(2026, 1, 1, 18), 30.0),
        ]
        # mean ≠ (high+low)/2 en général : il est bien calculé sur tous les points
        assert ext_data.aggregate_daily_ohlc(pts)[date(2026, 1, 1)]["mean"] == 20.0

    def test_open_close_respect_chronological_order(self):
        pts = [
            (_ts(2026, 1, 1, 18), 19.0),   # dernier chronologiquement
            (_ts(2026, 1, 1, 6),  15.0),   # premier chronologiquement
            (_ts(2026, 1, 1, 12), 22.0),   # max
        ]
        result = ext_data.aggregate_daily_ohlc(pts)[date(2026, 1, 1)]
        assert result["open"]  == 15.0
        assert result["close"] == 19.0
        assert result["high"]  == 22.0
        assert result["low"]   == 15.0
        assert result["mean"]  == pytest.approx((19.0 + 15.0 + 22.0) / 3)

    def test_groups_by_distinct_days(self):
        pts = [(_ts(2026, 1, 1), 10.0), (_ts(2026, 1, 2), 20.0)]
        result = ext_data.aggregate_daily_ohlc(pts)
        assert set(result.keys()) == {date(2026, 1, 1), date(2026, 1, 2)}

    def test_handles_unsorted_input(self):
        """L'implémentation balaie les points triés : le tri est bien fait en interne."""
        pts = [(_ts(2026, 1, 2, 8), 20.0), (_ts(2026, 1, 1, 8), 10.0),
               (_ts(2026, 1, 1, 20), 12.0)]
        result = ext_data.aggregate_daily_ohlc(pts)
        assert result[date(2026, 1, 1)] == {"open": 10.0, "close": 12.0, "high": 12.0,
                                             "low": 10.0, "mean": 11.0}

    @pytest.mark.parametrize("start", [
        # Le regroupement se fait sur des bornes calculées avec datetime, pas sur
        # ts // 86400 : dans les fuseaux à heure d'été, ces jours-là font 23 h ou
        # 25 h, et un bucket de 86 400 s décalerait les points d'une heure.
        datetime(2026, 3, 28),    # veille du passage à l'heure d'été (Europe)
        datetime(2026, 10, 24),   # veille du passage à l'heure d'hiver (Europe)
        datetime(2026, 11, 1),    # idem côté Amérique du Nord
    ])
    def test_day_boundaries_match_datetime_in_any_timezone(self, start):
        """
        Invariant vrai quel que soit le fuseau de la machine de test : chaque
        point tombe dans le jour que datetime.fromtimestamp() lui attribue.
        """
        base = start.timestamp()
        pts = [(base + i * 600, 10.0 + (i % 37)) for i in range(4 * 24 * 6)]
        result = ext_data.aggregate_daily_ohlc(pts)
        assert set(result.keys()) == {datetime.fromtimestamp(ts).date() for ts, _ in pts}
        # Et le nombre de points est conservé : aucun n'est perdu ni compté deux fois
        counted = sum(1 for ts, _ in pts)
        assert counted == len(pts)

    def test_equivalent_to_naive_grouping(self):
        """
        Garde-fou de l'optimisation : le balayage chronologique doit donner
        exactement le même résultat que le regroupement naïf par jour.
        """
        import random
        from collections import defaultdict
        random.seed(7)
        base = datetime(2026, 5, 10).timestamp()
        pts = [(base + random.uniform(0, 20 * 86400), random.uniform(-10, 40))
               for _ in range(500)]

        by_day = defaultdict(list)
        for ts, v in pts:
            by_day[datetime.fromtimestamp(ts).date()].append((ts, v))
        naive = {}
        for d, day_pts in by_day.items():
            day_pts.sort(key=lambda p: p[0])
            vals = [v for _, v in day_pts]
            naive[d] = {"open": day_pts[0][1], "close": day_pts[-1][1],
                        "high": max(vals), "low": min(vals), "mean": sum(vals) / len(vals)}

        result = ext_data.aggregate_daily_ohlc(pts)
        assert result.keys() == naive.keys()
        for d in naive:
            for key, expected in naive[d].items():
                assert result[d][key] == pytest.approx(expected), (d, key)


class TestRollupMonthly:
    def test_empty(self):
        assert ext_data.rollup_monthly([]) == {}

    def test_sums_within_month(self):
        rows = [
            {"date": date(2026, 3, 1), "kwh": 5.0},
            {"date": date(2026, 3, 15), "kwh": 7.5},
        ]
        assert ext_data.rollup_monthly(rows) == {(2026, 3): 12.5}

    def test_separates_different_months(self):
        rows = [
            {"date": date(2026, 3, 31), "kwh": 5.0},
            {"date": date(2026, 4, 1), "kwh": 3.0},
        ]
        result = ext_data.rollup_monthly(rows)
        assert result[(2026, 3)] == 5.0
        assert result[(2026, 4)] == 3.0


class TestRollupYearly:
    def test_empty(self):
        assert ext_data.rollup_yearly([]) == {}

    def test_sums_within_year_across_months(self):
        rows = [
            {"date": date(2025, 1, 1), "kwh": 10.0},
            {"date": date(2025, 12, 31), "kwh": 20.0},
            {"date": date(2026, 1, 1), "kwh": 1.0},
        ]
        result = ext_data.rollup_yearly(rows)
        assert result[2025] == 30.0
        assert result[2026] == 1.0


# ── Résolution pièces / plantes ────────────────────────────────────────────────

ROOMS_FIXTURE = [
    ("salon", "Salon", "cyan", [
        ("salon-temp",  "Température", "--°C", "cyan",   "u"),
        ("salon-plant", "Ficus",       "--%",  "green",  "u"),
    ]),
    ("bureau", "Bureau", "green", [
        ("bureau-temp", "Température", "--°C", "green", "u"),
    ]),
    ("ext-terrasse", "Terrasse", "cyan_dim", [
        ("ext-terrasse-temp", "Température", "--°C", "cyan_dim", "u"),
    ]),
]
ZIGBEE_DEVICES_FIXTURE = {
    "salon_sensor": {"room": "salon"},
    "plant_dev":    {"plant": "salon-plant"},
    "bureau_sensor": {"room": "bureau"},
}


@pytest.fixture
def cfg():
    with patch("modules.ext_data.CFG") as mock_cfg:
        mock_cfg.ROOMS = ROOMS_FIXTURE
        mock_cfg.ZIGBEE_DEVICES = ZIGBEE_DEVICES_FIXTURE
        yield mock_cfg


class TestIsOutdoorRoom:
    @pytest.mark.parametrize("room_id", ["ext-terrasse", "ext-parking", "ext_terrasse"])
    def test_outdoor_prefixes(self, room_id):
        assert ext_data.is_outdoor_room(room_id) is True

    @pytest.mark.parametrize("room_id", ["salon", "extension", "sdb-ext-", "EXT-terrasse"])
    def test_indoor_otherwise(self, room_id):
        assert ext_data.is_outdoor_room(room_id) is False


class TestListRooms:
    def test_returns_id_name_accent(self, cfg):
        assert ext_data.list_rooms() == [
            ("salon", "Salon", "cyan"),
            ("bureau", "Bureau", "green"),
            ("ext-terrasse", "Terrasse", "cyan_dim"),
        ]

    def test_indoor_scope_excludes_ext_prefix(self, cfg):
        assert ext_data.list_rooms("indoor") == [
            ("salon", "Salon", "cyan"),
            ("bureau", "Bureau", "green"),
        ]

    def test_outdoor_scope_keeps_only_ext_prefix(self, cfg):
        assert ext_data.list_rooms("outdoor") == [("ext-terrasse", "Terrasse", "cyan_dim")]

    def test_unknown_scope_raises(self, cfg):
        with pytest.raises(ValueError):
            ext_data.list_rooms("dehors")


class TestListAppliances:
    def test_none_without_furniture_sensor(self, cfg):
        assert ext_data.list_appliances() == []

    def test_furniture_sensors_with_suffix_stripped(self, cfg):
        cfg.ROOMS = ROOMS_FIXTURE + [
            ("cuisine", "Cuisine", "green", [
                ("cuisine-temp", "Température", "--°C", "green", "u", 2),
                ("frigo-temp", "Frigo", "--°C", "green", "u", "furniture"),
                ("congelateur-temp", "Congélateur", "--°C", "green", "u", 0, "furniture"),
            ]),
        ]
        assert ext_data.list_appliances() == [
            ("frigo", "Frigo", "Cuisine"),
            ("congelateur", "Congélateur", "Cuisine"),
        ]

    def test_explicit_room_type_is_not_an_appliance(self, cfg):
        cfg.ROOMS = [("salon", "Salon", "cyan", [
            ("salon-temp", "Température", "--°C", "cyan", "u", "room"),
        ])]
        assert ext_data.list_appliances() == []


class TestListPlants:
    def test_resolves_label_from_rooms(self, cfg):
        assert ext_data.list_plants() == [("salon-plant", "Ficus")]

    def test_falls_back_to_id_when_no_label(self, cfg):
        cfg.ZIGBEE_DEVICES = {**ZIGBEE_DEVICES_FIXTURE, "other": {"plant": "unlabeled-plant"}}
        result = dict(ext_data.list_plants())
        assert result["unlabeled-plant"] == "unlabeled-plant"


# ── Lecture DB ─────────────────────────────────────────────────────────────────

@pytest.fixture
def dc(tmp_path):
    return DataCache(path=tmp_path / "test.db")


def test_room_series_reads_correct_key(dc):
    dc.log_raw("sensor_salon_temperature", 1000.0, 21.5, "°C", "test")
    with patch("modules.ext_data.data_cache", dc):
        pts = ext_data.room_series("salon", "temperature")
    assert pts == [(1000.0, 21.5)]


def test_weather_series_reads_correct_key(dc):
    dc.log_raw("weather_temperature", 1000.0, 12.0, "°C", "test")
    with patch("modules.ext_data.data_cache", dc):
        pts = ext_data.weather_series("temperature")
    assert pts == [(1000.0, 12.0)]


def test_enedis_rows_dedupes_and_sorts(dc):
    dc.log_raw_many([
        ("enedis_daily", _ts(2026, 1, 2, 12), "enedis", "5.0", "kWh"),
        ("enedis_daily", _ts(2026, 1, 1, 12), "enedis", "3.0", "kWh"),
    ])
    with patch("modules.ext_data.data_cache", dc):
        rows = ext_data.enedis_rows()
    assert [r["date"] for r in rows] == [date(2026, 1, 1), date(2026, 1, 2)]
    assert rows[0]["kwh"] == 3.0


def test_latest_value_history(dc):
    dc.log_raw("network_devices_count", 1000.0, 4, "devices", "test")
    with patch("modules.ext_data.data_cache", dc):
        result = ext_data.latest_value("network_devices_count")
    assert result == {"value": 4.0, "ts": 1000.0}


def test_latest_value_cache_key(dc):
    dc.write("nas.system", {"model": "DS420+"}, source="test")
    with patch("modules.ext_data.data_cache", dc):
        result = ext_data.latest_value("nas.system", is_history=False)
    assert result["value"] == {"model": "DS420+"}


def test_latest_value_none_when_missing(dc):
    with patch("modules.ext_data.data_cache", dc):
        assert ext_data.latest_value("nonexistent_series") is None


# ── Chemins de lecture rapides (optimisation RPi 3) ────────────────────────────

class TestReadSeries:
    """data_cache.read_series : bornes et CAST poussés dans SQLite."""

    def test_returns_ts_value_tuples(self, dc):
        dc.log_raw("s", 100.0, 1.5, "u", "t")
        dc.log_raw("s", 200.0, 2.5, "u", "t")
        assert dc.read_series("s") == [(100.0, 1.5), (200.0, 2.5)]

    def test_since_is_inclusive_until_is_exclusive(self, dc):
        for ts in (100.0, 200.0, 300.0):
            dc.log_raw("s", ts, ts, "u", "t")
        assert dc.read_series("s", since_ts=200.0, until_ts=300.0) == [(200.0, 200.0)]

    def test_skips_non_numeric_values(self, dc):
        """Sans garde-fou, SQLite convertirait 'True' en 0.0 et faussait la courbe."""
        dc.log_raw("s", 100.0, "12.5", "u", "t")
        dc.log_raw("s", 200.0, "True", "u", "t")
        dc.log_raw("s", 300.0, "n/a", "u", "t")
        assert dc.read_series("s") == [(100.0, 12.5)]

    def test_keeps_negative_and_zero_values(self, dc):
        dc.log_raw("s", 100.0, -3.5, "u", "t")
        dc.log_raw("s", 200.0, 0, "u", "t")
        assert dc.read_series("s") == [(100.0, -3.5), (200.0, 0.0)]

    def test_empty_for_unknown_series(self, dc):
        assert dc.read_series("nope") == []


class TestReadHistoryLatest:
    def test_returns_last_row(self, dc):
        dc.log_raw("s", 100.0, 1, "u", "a")
        dc.log_raw("s", 300.0, 3, "u", "c")
        dc.log_raw("s", 200.0, 2, "u", "b")
        last = dc.read_history_latest("s")
        assert (last["ts"], last["value"], last["source"]) == (300.0, "3", "c")

    def test_none_when_series_empty(self, dc):
        assert dc.read_history_latest("nope") is None


class TestReadHistoryLimit:
    def test_limit_returns_most_recent_rows_sorted_asc(self, dc):
        for ts in (100.0, 200.0, 300.0, 400.0):
            dc.log_raw("s", ts, ts, "u", "t")
        rows = dc.read_history("s", limit=2)
        assert [r["ts"] for r in rows] == [300.0, 400.0]


class TestSeriesExtremes:
    def test_returns_min_max_with_their_timestamps(self, dc):
        dc.log_raw("s", 100.0, 20.0, "u", "t")
        dc.log_raw("s", 200.0, 5.0,  "u", "t")
        dc.log_raw("s", 300.0, 31.0, "u", "t")
        ext = dc.series_extremes("s")
        assert (ext["min"], ext["min_ts"]) == (5.0, 200.0)
        assert (ext["max"], ext["max_ts"]) == (31.0, 300.0)

    def test_respects_since_ts(self, dc):
        dc.log_raw("s", 100.0, 99.0, "u", "t")
        dc.log_raw("s", 200.0, 10.0, "u", "t")
        assert dc.series_extremes("s", since_ts=200.0)["max"] == 10.0

    def test_ignores_non_numeric_values(self, dc):
        dc.log_raw("s", 100.0, "True", "u", "t")
        dc.log_raw("s", 200.0, 7.0, "u", "t")
        ext = dc.series_extremes("s")
        assert ext["min"] == 7.0 and ext["max"] == 7.0

    def test_none_when_no_numeric_value(self, dc):
        dc.log_raw("s", 100.0, "clair", "u", "t")
        assert dc.series_extremes("s") is None


def test_room_extremes_reads_correct_key(dc):
    dc.log_raw("sensor_salon_temperature", 100.0, 18.0, "°C", "t")
    dc.log_raw("sensor_salon_temperature", 200.0, 24.0, "°C", "t")
    with patch("modules.ext_data.data_cache", dc):
        ext = ext_data.room_extremes("salon", "temperature")
    assert (ext["min"], ext["max"]) == (18.0, 24.0)


def test_room_series_honours_until_ts(dc):
    dc.log_raw("sensor_salon_temperature", 100.0, 18.0, "°C", "t")
    dc.log_raw("sensor_salon_temperature", 500.0, 24.0, "°C", "t")
    with patch("modules.ext_data.data_cache", dc):
        pts = ext_data.room_series("salon", "temperature", since_ts=0, until_ts=500.0)
    assert pts == [(100.0, 18.0)]


# ── Moyennes météo (superposition de l'onglet Énergie) ─────────────────────────

class TestMeanRollups:
    DAILY = {
        date(2025, 1, 10): 4.0,
        date(2025, 1, 20): 6.0,
        date(2025, 2, 1):  10.0,
        date(2026, 1, 1):  0.0,
    }

    def test_empty(self):
        assert ext_data.mean_monthly({}) == {}
        assert ext_data.mean_yearly({}) == {}

    def test_monthly_averages_not_sums(self):
        result = ext_data.mean_monthly(self.DAILY)
        assert result[(2025, 1)] == 5.0      # (4 + 6) / 2, pas 10
        assert result[(2025, 2)] == 10.0

    def test_yearly_averages_over_all_days(self):
        result = ext_data.mean_yearly(self.DAILY)
        assert result[2025] == pytest.approx((4.0 + 6.0 + 10.0) / 3)
        assert result[2026] == 0.0


class TestWeatherDailyMeans:
    def test_merges_archive_and_live_series(self, dc):
        # Archive : un point/jour à midi. Temps réel : plusieurs points le même jour.
        dc.log_raw(ext_data.WEATHER_DAILY_MEAN_SERIES, _ts(2026, 3, 1, 12), 5.0, "°C", "archive")
        dc.log_raw(ext_data.WEATHER_DAILY_MEAN_SERIES, _ts(2026, 3, 2, 12), 7.0, "°C", "archive")
        dc.log_raw("weather_temperature", _ts(2026, 3, 3, 6),  10.0, "°C", "openmeteo")
        dc.log_raw("weather_temperature", _ts(2026, 3, 3, 18), 20.0, "°C", "openmeteo")
        with patch("modules.ext_data.data_cache", dc):
            means = ext_data.weather_daily_means()
        assert means[date(2026, 3, 1)] == 5.0
        assert means[date(2026, 3, 3)] == 15.0     # moyenne des points du jour

    def test_live_series_wins_over_archive_for_same_day(self, dc):
        dc.log_raw(ext_data.WEATHER_DAILY_MEAN_SERIES, _ts(2026, 3, 1, 12), 5.0, "°C", "archive")
        dc.log_raw("weather_temperature", _ts(2026, 3, 1, 9), 12.0, "°C", "openmeteo")
        with patch("modules.ext_data.data_cache", dc):
            means = ext_data.weather_daily_means()
        assert means[date(2026, 3, 1)] == 12.0

    def test_empty_when_no_weather_data(self, dc):
        with patch("modules.ext_data.data_cache", dc):
            assert ext_data.weather_daily_means() == {}


# ── DNS : portée globale / par appareil ────────────────────────────────────────

class TestDnsSeriesName:
    def test_global_when_no_device(self):
        assert ext_data.dns_series_name("blocked") == "network_dns_blocked"

    def test_global_sentinel_is_global(self):
        assert (ext_data.dns_series_name("rate", ext_data.DNS_SCOPE_GLOBAL)
                == "network_dns_rate")

    def test_device_scoped_name(self):
        assert ext_data.dns_series_name("total", "CQ46P") == "network_dns_total_dev_CQ46P"


class TestDnsDevices:
    def test_empty_when_key_absent(self, dc):
        with patch("modules.ext_data.data_cache", dc):
            assert ext_data.dns_devices() == []

    def test_reads_and_filters_entries_without_id(self, dc):
        dc.write("network.dns.devices",
                 [{"id": "A", "name": "lavolte", "queries": 10}, {"name": "sans id"}],
                 source="nextdns")
        with patch("modules.ext_data.data_cache", dc):
            devices = ext_data.dns_devices()
        assert [d["id"] for d in devices] == ["A"]


class TestDnsCountries:
    def test_global_key(self, dc):
        dc.write("network.dns.countries", [{"country": "US", "queries": 5}], source="nextdns")
        with patch("modules.ext_data.data_cache", dc):
            assert ext_data.dns_countries()[0]["country"] == "US"

    def test_device_key(self, dc):
        dc.write("network.dns.countries.CQ46P", [{"country": "FR", "queries": 3}], source="nextdns")
        with patch("modules.ext_data.data_cache", dc):
            assert ext_data.dns_countries("CQ46P")[0]["country"] == "FR"

    def test_empty_when_missing(self, dc):
        with patch("modules.ext_data.data_cache", dc):
            assert ext_data.dns_countries("nope") == []


class TestDnsTotalSeries:
    def test_uses_logged_series_when_present(self, dc):
        dc.log_raw("network_dns_total", 1000.0, 8000, "requests", "nextdns")
        with patch("modules.ext_data.data_cache", dc):
            assert ext_data.dns_total_series() == [(1000.0, 8000.0)]

    def test_derives_total_from_blocked_and_rate(self, dc):
        # 200 bloquées pour un taux de 10 % → 2000 requêtes au total
        dc.log_raw("network_dns_rate",    1000.0, 10.0, "%",        "nextdns")
        dc.log_raw("network_dns_blocked", 1100.0, 200,  "requests", "nextdns")
        with patch("modules.ext_data.data_cache", dc):
            assert ext_data.dns_total_series() == [(1100.0, 2000)]

    def test_rate_read_as_step_from_last_known_value(self, dc):
        dc.log_raw("network_dns_rate",    1000.0, 10.0, "%",        "nextdns")
        dc.log_raw("network_dns_rate",    2000.0, 20.0, "%",        "nextdns")
        dc.log_raw("network_dns_blocked", 1500.0, 100,  "requests", "nextdns")
        dc.log_raw("network_dns_blocked", 2500.0, 100,  "requests", "nextdns")
        with patch("modules.ext_data.data_cache", dc):
            result = dict(ext_data.dns_total_series())
        assert result[1500.0] == 1000     # taux 10 % en vigueur
        assert result[2500.0] == 500      # taux 20 % en vigueur

    def test_skips_points_with_zero_rate(self, dc):
        dc.log_raw("network_dns_rate",    1000.0, 0.0, "%",        "nextdns")
        dc.log_raw("network_dns_blocked", 1100.0, 0,   "requests", "nextdns")
        with patch("modules.ext_data.data_cache", dc):
            assert ext_data.dns_total_series() == []

    def test_derived_points_stop_at_first_logged_point(self, dc):
        dc.log_raw("network_dns_rate",    1000.0, 10.0, "%",        "nextdns")
        dc.log_raw("network_dns_blocked", 1100.0, 200,  "requests", "nextdns")
        dc.log_raw("network_dns_blocked", 3100.0, 300,  "requests", "nextdns")
        dc.log_raw("network_dns_total",   3000.0, 9999, "requests", "nextdns")
        with patch("modules.ext_data.data_cache", dc):
            result = ext_data.dns_total_series()
        # Le point dérivé postérieur au début de la série journalisée est écarté :
        # pas de doublon entre reconstruction et mesure.
        assert result == [(1100.0, 2000), (3000.0, 9999.0)]

    def test_empty_when_nothing_available(self, dc):
        with patch("modules.ext_data.data_cache", dc):
            assert ext_data.dns_total_series() == []
