#!/usr/bin/env python3
"""
HomeOS — tools/fetch_weather_history.py
Télécharge les températures moyennes JOURNALIÈRES manquantes auprès de l'API
archive OpenMeteo (réanalyse ERA5, sans clé API) et les persiste :
  1. dans la table `history` de data/cache.db, série weather_temperature_daily_mean
  2. dans un fichier texte brut (data/weather_daily_mean.txt) — source hors ligne
     réimportable par tools/import_weather_daily.py, sans re-solliciter l'API.

Pourquoi ce script existe : la série météo temps réel (weather_temperature, 10 min)
ne démarre qu'à la mise en service du data_broker, alors que la série enedis_daily
remonte plusieurs années. Sans backfill, la courbe de température superposée aux
graphes de l'onglet Énergie ne couvre qu'une fraction de l'historique de conso.

C'est un OUTIL PONCTUEL, exécuté à la main : extended_dashboard lui-même n'a
aucune connexion externe (il ne lit que cache.db). Bonne pratique API : par
défaut on ne télécharge QUE les jours absents de la base, et le fichier texte
permet de repeupler une base sans refetch.

Usage :
    python3 tools/fetch_weather_history.py                       # comble les trous
    python3 tools/fetch_weather_history.py --start 2023-06-17 --end 2026-07-25
    python3 tools/fetch_weather_history.py --force               # refetch la plage entière
    python3 tools/fetch_weather_history.py --dry-run             # n'écrit rien

Coordonnées et fuseau : lus dans data_broker/config.py (GEO_LATITUDE,
GEO_LONGITUDE, GEO_TIMEZONE), ou passés en --lat/--lon/--tz. Aucune coordonnée
n'est codée en dur ici — ce fichier est versionné, la position du logement est
une donnée personnelle et reste dans config.py (non versionné).
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
SERIES_NAME = "weather_temperature_daily_mean"
LIVE_SERIES = "weather_temperature"        # série 10 min alimentée par data_broker
ENEDIS_SERIES = "enedis_daily"
SOURCE      = "openmeteo-archive"
UNIT        = "°C"

DEFAULT_DB  = PROJECT_ROOT / "data" / "cache.db"
DEFAULT_TXT = PROJECT_ROOT / "data" / "weather_daily_mean.txt"

# Pas de coordonnées par défaut : ce fichier est versionné. Seul le fuseau, qui
# n'identifie rien, a un repli.
DEFAULT_TZ = "Europe/Paris"

# L'archive ERA5 est publiée avec ~5 jours de retard : au-delà, l'API répond des
# valeurs nulles. Les jours récents sont de toute façon couverts par la série
# temps réel weather_temperature.
ARCHIVE_LAG_DAYS = 6

# Une requête par tranche : ~3 ans de données journalières passent en une fois,
# mais on découpe pour rester poli avec l'API et pour que l'échec d'une tranche
# ne perde pas tout le reste.
CHUNK_DAYS = 366


# ── Localisation ───────────────────────────────────────────────────────────────

def resolve_location() -> tuple[float | None, float | None, str]:
    """
    Lit GEO_LATITUDE/GEO_LONGITUDE/GEO_TIMEZONE dans data_broker/config.py.
    (None, None, DEFAULT_TZ) si le fichier est absent ou illisible : l'appelant
    exige alors --lat/--lon.
    """
    cfg = PROJECT_ROOT.parent / "data_broker" / "config.py"
    if not cfg.is_file():
        return None, None, DEFAULT_TZ
    ns: dict = {}
    try:
        # exec plutôt qu'import : data_broker/config.py n'est pas sur le sys.path
        # et importe potentiellement des modules absents de cet environnement.
        # Seules les lignes GEO_* sont extraites puis évaluées.
        code = "\n".join(
            l for l in cfg.read_text(encoding="utf-8").splitlines()
            if l.startswith(("GEO_LATITUDE", "GEO_LONGITUDE", "GEO_TIMEZONE"))
        )
        exec(code, ns)  # noqa: S102 — config locale, lignes GEO_* uniquement
    except Exception as e:
        print(f"[warn] lecture de {cfg} impossible ({e})", file=sys.stderr)
        return None, None, DEFAULT_TZ
    lat, lon = ns.get("GEO_LATITUDE"), ns.get("GEO_LONGITUDE")
    return (
        float(lat) if lat is not None else None,
        float(lon) if lon is not None else None,
        str(ns.get("GEO_TIMEZONE", DEFAULT_TZ)),
    )


# ── Base : ce qui est déjà couvert, ce qui manque ──────────────────────────────

def _days_of_series(cx: sqlite3.Connection, name: str) -> set[date]:
    """Jours locaux pour lesquels la série `name` contient au moins un point."""
    rows = cx.execute("SELECT ts FROM history WHERE name = ?", (name,)).fetchall()
    return {datetime.fromtimestamp(ts).date() for (ts,) in rows}


def _series_bounds(cx: sqlite3.Connection, name: str) -> tuple[date, date] | None:
    row = cx.execute("SELECT MIN(ts), MAX(ts) FROM history WHERE name = ?", (name,)).fetchone()
    if not row or row[0] is None:
        return None
    return datetime.fromtimestamp(row[0]).date(), datetime.fromtimestamp(row[1]).date()


def missing_days(db_path: Path, start: date, end: date, force: bool) -> list[date]:
    """
    Jours de [start, end] à télécharger : ceux qui n'ont ni moyenne journalière
    déjà importée, ni couverture par la série temps réel weather_temperature.
    force=True → toute la plage, sans tenir compte de l'existant.
    """
    wanted = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    if force:
        return wanted
    if not db_path.is_file():
        return wanted
    cx = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        covered = _days_of_series(cx, SERIES_NAME) | _days_of_series(cx, LIVE_SERIES)
    finally:
        cx.close()
    return [d for d in wanted if d not in covered]


def default_range(db_path: Path) -> tuple[date, date]:
    """
    Plage par défaut : du premier jour de conso Enedis (la donnée à mettre en
    regard de la météo) au dernier jour publié par l'archive ERA5.
    """
    end = date.today() - timedelta(days=ARCHIVE_LAG_DAYS)
    start = end - timedelta(days=365)
    if db_path.is_file():
        cx = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            bounds = _series_bounds(cx, ENEDIS_SERIES)
        finally:
            cx.close()
        if bounds:
            start = bounds[0]
    return start, end


# ── Téléchargement ────────────────────────────────────────────────────────────

def _chunks(days: list[date]) -> list[tuple[date, date]]:
    """Découpe une liste de jours triée en tranches contiguës de CHUNK_DAYS max."""
    out: list[tuple[date, date]] = []
    if not days:
        return out
    lo = days[0]
    for i, d in enumerate(days):
        nxt = days[i + 1] if i + 1 < len(days) else None
        if nxt is None or (nxt - d).days > 1 or (d - lo).days + 1 >= CHUNK_DAYS:
            out.append((lo, d))
            if nxt is not None:
                lo = nxt
    return out


def fetch_range(lat: float, lon: float, tz: str, start: date, end: date,
                timeout: float = 60.0) -> dict[date, float]:
    """
    Un appel à l'API archive OpenMeteo → {jour: température_moyenne}.
    Les jours renvoyés à null (hors couverture de la réanalyse) sont ignorés.
    """
    params = {
        "latitude": lat, "longitude": lon, "timezone": tz,
        "start_date": start.isoformat(), "end_date": end.isoformat(),
        "daily": "temperature_2m_mean",
    }
    url = f"{ARCHIVE_URL}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 — URL constante
        payload = json.loads(resp.read().decode("utf-8"))
    daily = payload.get("daily") or {}
    times = daily.get("time") or []
    means = daily.get("temperature_2m_mean") or []
    return {
        date.fromisoformat(t): round(float(v), 1)
        for t, v in zip(times, means) if v is not None
    }


# ── Persistance ───────────────────────────────────────────────────────────────

def noon_ts(d: date) -> float:
    """Midi local — la valeur est une moyenne du jour, pas une mesure instantanée."""
    return datetime(d.year, d.month, d.day, 12, 0).timestamp()


def write_db(db_path: Path, values: dict[date, float]) -> int:
    cx = sqlite3.connect(str(db_path))
    try:
        cx.execute("PRAGMA journal_mode=WAL")
        with cx:
            cx.executemany(
                "INSERT OR REPLACE INTO history (name, ts, source, value, unit) "
                "VALUES (?, ?, ?, ?, ?)",
                [(SERIES_NAME, noon_ts(d), SOURCE, f"{v:g}", UNIT)
                 for d, v in sorted(values.items())],
            )
        return len(values)
    finally:
        cx.close()


def write_txt(txt_path: Path, db_path: Path) -> int:
    """
    Réécrit le fichier texte brut à partir de TOUTE la série présente en base :
    le fichier reste ainsi le miroir complet de weather_temperature_daily_mean,
    et non le seul delta du dernier fetch.
    """
    cx = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = cx.execute(
            "SELECT ts, value FROM history WHERE name = ? ORDER BY ts ASC", (SERIES_NAME,)
        ).fetchall()
    finally:
        cx.close()

    lines = [
        "# HomeOS — températures moyennes journalières extérieures",
        f"# série  : {SERIES_NAME}",
        f"# source : {SOURCE} (API archive OpenMeteo, réanalyse ERA5)",
        f"# unité  : {UNIT}",
        "# format : YYYY-MM-DD<TAB>valeur",
        f"# généré : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} "
        f"par tools/fetch_weather_history.py",
        "# réimport : python3 tools/import_weather_daily.py <ce_fichier> <cache.db>",
    ]
    for ts, value in rows:
        lines.append(f"{datetime.fromtimestamp(ts).date().isoformat()}\t{value}")
    txt_path.parent.mkdir(parents=True, exist_ok=True)
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(rows)


# ── CLI ───────────────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    lat, lon, tz = resolve_location()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db",  type=Path, default=DEFAULT_DB,  help=f"base SQLite (défaut : {DEFAULT_DB})")
    ap.add_argument("--txt", type=Path, default=DEFAULT_TXT, help=f"fichier texte brut (défaut : {DEFAULT_TXT})")
    ap.add_argument("--start", type=date.fromisoformat, help="premier jour (défaut : début de enedis_daily)")
    ap.add_argument("--end",   type=date.fromisoformat, help="dernier jour (défaut : aujourd'hui - 6 j)")
    ap.add_argument("--lat", type=float, default=lat,
                    help="latitude (défaut : GEO_LATITUDE de data_broker/config.py)")
    ap.add_argument("--lon", type=float, default=lon,
                    help="longitude (défaut : GEO_LONGITUDE de data_broker/config.py)")
    ap.add_argument("--tz",  default=tz)
    ap.add_argument("--force", action="store_true", help="retélécharger même les jours déjà couverts")
    ap.add_argument("--dry-run", action="store_true", help="afficher le plan sans appeler l'API ni écrire")
    args = ap.parse_args(argv)

    if args.lat is None or args.lon is None:
        print("Coordonnées introuvables : renseigner GEO_LATITUDE/GEO_LONGITUDE dans "
              "data_broker/config.py, ou passer --lat et --lon.", file=sys.stderr)
        return 2

    d_start, d_end = default_range(args.db)
    start = args.start or d_start
    end   = args.end   or d_end
    if start > end:
        print(f"Plage vide : {start} > {end}", file=sys.stderr)
        return 1

    todo = missing_days(args.db, start, end, args.force)
    print(f"Localisation : {args.lat}, {args.lon} ({args.tz})")
    print(f"Plage        : {start} → {end}  ({(end - start).days + 1} jours)")
    print(f"À télécharger: {len(todo)} jour(s) manquant(s)")

    if not todo:
        print("Rien à faire — la base couvre déjà la plage demandée.")
        if not args.dry_run:
            n = write_txt(args.txt, args.db)
            print(f"Fichier texte rafraîchi : {args.txt} ({n} lignes)")
        return 0

    ranges = _chunks(todo)
    print(f"Requêtes API : {len(ranges)}")
    for lo, hi in ranges:
        print(f"  · {lo} → {hi}")
    if args.dry_run:
        print("--dry-run : aucun appel API, aucune écriture.")
        return 0

    values: dict[date, float] = {}
    wanted = set(todo)
    for lo, hi in ranges:
        try:
            got = fetch_range(args.lat, args.lon, args.tz, lo, hi)
        except Exception as e:
            print(f"[erreur] {lo} → {hi} : {e}", file=sys.stderr)
            continue
        # L'API renvoie la tranche complète ; on ne garde que les jours voulus.
        values.update({d: v for d, v in got.items() if d in wanted})
        print(f"  · {lo} → {hi} : {len(got)} valeur(s)")

    if not values:
        print("Aucune valeur récupérée — rien n'a été écrit.", file=sys.stderr)
        return 1

    n_db = write_db(args.db, values)
    print(f"{n_db} valeur(s) écrite(s) en base ({args.db}, série {SERIES_NAME})")
    n_txt = write_txt(args.txt, args.db)
    print(f"{n_txt} ligne(s) écrite(s) dans {args.txt}")

    manquants = sorted(wanted - set(values))
    if manquants:
        print(f"[info] {len(manquants)} jour(s) sans valeur d'archive "
              f"({manquants[0]} → {manquants[-1]}) — hors couverture ERA5.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
