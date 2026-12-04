"""
HomeOS extended_dashboard — modules/ext_callbacks.py
Tous les @callback Dash : navigation, horloge, et les 5 onglets d'analyse.
Lecture exclusive de data/cache.db via modules/ext_data.py — aucune connexion
externe, aucune écriture (hormis les besoins internes de data_cache lui-même).
"""

import statistics
import time
from datetime import date, datetime, timedelta

from dash import Input, Output, callback, ctx, html
from dash.exceptions import PreventUpdate

import config as CFG
from modules import ext_data
from modules.data_cache import data_cache
from modules.ext_layout import APPLIANCES, PAGE_IDS, PLANTS, ROOMS, ROOMS_INDOOR, ROOMS_OUTDOOR
from modules.geo_iso import ISO2_TO_ISO3
from modules.theme import CP, FONT_MONO, PLOTLY_THEME, WORLDMAP_HEIGHT

EXT_COLOR = "#ff6b6b"          # couleur fixe "extérieur", cohérente avec main_dashboard
BLUE      = "#00b4d8"          # couleur "sous le p75", identique au dashboard historique
# Les zones extérieures partagent l'accent "cyan_dim" dans config.py, illisible
# en trait de courbe : on leur attribue une famille de teintes chaudes dérivée
# d'EXT_COLOR, ce qui les distingue en bloc des pièces intérieures.
EXT_PALETTE = [EXT_COLOR, "#ffa94d", "#ff8fab", "#c77dff"]
WX_COLOR  = "#c8c8d8"          # météo OpenMeteo : référence API, pas un capteur
# Électroménager : config.py leur donne souvent le même accent que la pièce
# (frigo et congélateur en "green") — on leur attribue une palette propre.
APPLIANCE_PALETTE = [CP["cyan"], "#7b9cff", CP["green"], CP["yellow"]]
# Chandeliers extérieurs : tracés sous les intérieurs et atténués, pour servir de
# repère de fond sans masquer les mesures du logement.
CANDLE_OUTDOOR_OPACITY = 0.35
_MOIS_FR  = ["Jan", "Fév", "Mar", "Avr", "Mai", "Jun", "Jul", "Aoû", "Sep", "Oct", "Nov", "Déc"]


# ── Horloge + navigation ───────────────────────────────────────────────────────

@callback(
    Output("topbar-clock", "children"),
    Output("topbar-date",  "children"),
    Input("interval-clock", "n_intervals"),
)
def update_clock(_n):
    now = datetime.now()
    return now.strftime("%H:%M:%S"), now.strftime("%A %d/%m/%Y").upper()


@callback(
    Output("active-page-store", "data"),
    *[Output(f"page-{p}", "style")     for p in PAGE_IDS],
    *[Output(f"nav-{p}",  "className") for p in PAGE_IDS],
    *[Input(f"nav-{p}",   "n_clicks")  for p in PAGE_IDS],
    prevent_initial_call=True,
)
def switch_page(*_clicks):
    triggered   = ctx.triggered_id
    active_page = triggered.replace("nav-", "") if triggered else "accueil"
    base = {"padding": "16px", "flexDirection": "column", "gap": "12px", "overflowY": "auto"}

    styles, classes = [], []
    for p in PAGE_IDS:
        if p == active_page:
            styles.append({**base, "display": "flex"})
            classes.append("nav-btn nav-btn--active")
        else:
            styles.append({**base, "display": "none"})
            classes.append("nav-btn")
    return (active_page, *styles, *classes)


# ── Helpers communs ────────────────────────────────────────────────────────────

# Légende commune à tous les graphes multi-séries : horizontale, au-dessus de la
# zone de tracé. Constante de module — elle était recopiée dans chaque
# constructeur de figure, et un dict figé évite de la rebâtir à chaque tick.
_LEGEND = {
    "orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1,
    "font": {"size": 10, "color": CP["text_dim"], "family": FONT_MONO},
    "bgcolor": "rgba(0,0,0,0)", "borderwidth": 0,
}


def _mono(size: str, color: str = CP["text_dim"], **extra) -> dict:
    """
    Style inline pour du texte monospace du thème — le motif
    {"fontFamily": FONT_MONO, "fontSize": …, "color": …} était répété une
    quinzaine de fois dans ce module. `extra` accepte les clés CamelCase de Dash
    (minWidth, textAlign, flex…).
    """
    return {"fontFamily": FONT_MONO, "fontSize": size, "color": color, **extra}


def _empty_note(text: str) -> html.Div:
    """Ligne « // pas de données // » des panneaux, uniformisée."""
    return html.Div(text, style=_mono("13px"))


def _yaxis(ticksuffix: str) -> dict:
    """Axe Y du thème, avec l'unité du graphe en suffixe de tick ("" = sans unité)."""
    return {**PLOTLY_THEME["yaxis"], "ticksuffix": ticksuffix}


def _pts_to_trace(label: str, color: str, pts: list[tuple[float, float]]) -> list:
    """
    [(ts, valeur), …] → [(label, color, [datetime], [valeur])] au format attendu
    par _line_figure, ou [] si la série est vide. Cette conversion était réécrite
    dans chaque callback qui trace une série temporelle.
    """
    if not pts:
        return []
    return [(label, color, [datetime.fromtimestamp(t) for t, _ in pts], [v for _, v in pts])]


def _line_figure(traces: list[tuple[str, str, list, list]], height: int = 260, y_suffix: str = "") -> dict:
    """
    traces: [(name, color, x_list, y_list), …] → figure Plotly plain dict (lignes+marqueurs).
    y_suffix est l'unité du graphe : elle suffixe les ticks de l'axe Y et le hover.
    """
    data = [{
        "type": "scatter", "mode": "lines+markers", "name": name,
        "x": x, "y": y,
        "line": {"color": color, "width": 2},
        "marker": {"size": 5, "color": color},
        "hovertemplate": f"<b>{name}</b><br>%{{x}}<br>%{{y:.1f}}{y_suffix}<extra></extra>",
    } for name, color, x, y in traces if x]
    # Une seule série : le titre de la carte la nomme déjà, pas besoin de légende.
    return {"data": data, "layout": {**PLOTLY_THEME, "height": height,
                                      "showlegend": len(data) > 1, "legend": _LEGEND,
                                      "yaxis": _yaxis(y_suffix)}}


def _candlestick_figure(series: list[tuple[str, str, dict, float]], height: int = 320,
                        y_suffix: str = "") -> dict:
    """
    series: [(name, color, {date: {open,high,low,close,mean}}, opacity), …]
            → figure Plotly plain dict.

    L'ordre de `series` est l'ordre de tracé : Plotly dessine les traces dans
    l'ordre du tableau `data`, les suivantes par-dessus les précédentes. Les
    chandeliers extérieurs sont donc passés EN PREMIER (arrière-plan) avec une
    opacité < 1, les intérieurs ensuite (premier plan, opaques).

    Le hover est forcé sur `text` (hoverinfo="text") : le libellé natif du
    chandelier affiche open/high/low/close, alors qu'on veut Min/Moyenne/Max.
    `mean` n'est pas tracé, il ne sert qu'à ce hover.
    """
    data = []
    for name, color, ohlc, opacity in series:
        if not ohlc:
            continue
        days = sorted(ohlc.keys())
        data.append({
            "type": "candlestick", "name": name, "opacity": opacity,
            "x": [d.isoformat() for d in days],
            "open":  [ohlc[d]["open"]  for d in days],
            "high":  [ohlc[d]["high"]  for d in days],
            "low":   [ohlc[d]["low"]   for d in days],
            "close": [ohlc[d]["close"] for d in days],
            "increasing": {"line": {"color": color}, "fillcolor": color},
            "decreasing": {"line": {"color": color}, "fillcolor": "rgba(0,0,0,0)"},
            "text": [
                f"<b>{name}</b> — {d.strftime('%d/%m/%Y')}<br>"
                f"Min {ohlc[d]['low']:.1f}{y_suffix}<br>"
                f"Moyenne {ohlc[d]['mean']:.1f}{y_suffix}<br>"
                f"Max {ohlc[d]['high']:.1f}{y_suffix}"
                for d in days
            ],
            "hoverinfo": "text",
            "hoverlabel": {"split": False, "bgcolor": CP["bg2"], "bordercolor": color,
                            "font": {"family": FONT_MONO, "size": 12, "color": CP["text"]}},
        })
    return {"data": data, "layout": {
        **PLOTLY_THEME, "height": height, "showlegend": True, "legend": _LEGEND,
        "xaxis": {**PLOTLY_THEME["xaxis"], "rangeslider": {"visible": False}},
        "yaxis": _yaxis(y_suffix),
    }}


def _bar_figure(x: list, y: list, colors: list, unit: str, height: int = 260,
                overlay: list | None = None, categorical: bool = False) -> dict:
    """
    unit (kWh, €) n'est repris que dans le hover : en suffixe de tick il alourdit l'axe.
    overlay : températures moyennes alignées sur `x` (None pour un point sans
    donnée météo) — tracées en ligne sur un second axe Y à droite. La marge droite
    passe alors de 10 à 44 px pour laisser la place aux ticks de cet axe.
    categorical : à activer quand les libellés d'abscisse sont des nombres en
    chaîne (les années : "2023", "2024"…). Sans ça Plotly en déduit un axe
    linéaire, graduant des « 2 023,5 » entre deux années et étalant les barres.
    """
    if not y:
        return {"data": [], "layout": {**PLOTLY_THEME, "height": height}}
    data = [{
        "type": "bar", "x": x, "y": y, "marker": {"color": colors},
        "hovertemplate": f"%{{x}}<br>%{{y:.2f}} {unit}<extra></extra>",
    }]
    layout = {
        **PLOTLY_THEME, "height": height, "bargap": 0.2,
        "margin": {"l": 40, "r": 10, "t": 10, "b": 50},
        "xaxis": {**PLOTLY_THEME["xaxis"], "tickangle": -45,
                  **({"type": "category"} if categorical else {})},
    }
    if overlay is not None and any(v is not None for v in overlay):
        data.append({
            "type": "scatter", "mode": "lines+markers", "name": "Température moy.",
            "x": x, "y": overlay, "yaxis": "y2",
            "connectgaps": False,   # trous météo visibles plutôt que raccordés
            "line": {"color": WX_COLOR, "width": 2},
            "marker": {"size": 4, "color": WX_COLOR},
            "hovertemplate": "%{x}<br>%{y:.1f}°C (moy. ext.)<extra></extra>",
        })
        layout["margin"] = {**layout["margin"], "r": 44}
        layout["yaxis2"] = {
            "overlaying": "y", "side": "right", "showgrid": False, "zeroline": False,
            "ticksuffix": "°C",
            "tickfont": {"size": 11, "color": WX_COLOR, "family": FONT_MONO},
        }
    return {"data": data, "layout": layout}


def _p75(values: list[float]) -> float:
    if len(values) >= 4:
        return statistics.quantiles(values, n=4)[2]
    return max(values) if values else 0.0


def _parse_dt_local(s: str | None, fallback: datetime) -> datetime:
    if not s:
        return fallback
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return fallback


def _day_bounds(d: date | str | None, fallback: date) -> date:
    if d is None:
        return fallback
    if isinstance(d, str):
        return date.fromisoformat(d[:10])
    return d


# ── Onglet Capteurs — données récentes ─────────────────────────────────────────

@callback(
    Output("cap-recent-temp-graph", "figure"),
    Output("cap-recent-humidity-graph", "figure"),
    Input("interval-main", "n_intervals"),
    Input("cap-recent-rooms", "value"),
    Input("cap-recent-ext-rooms", "value"),
    Input("cap-recent-start", "value"),
    Input("cap-recent-end", "value"),
    Input("active-page-store", "data"),
)
def update_capteurs_recent(_n, room_ids, ext_room_ids, start_s, end_s, active_page):
    if active_page != "capteurs":
        raise PreventUpdate
    now = datetime.now()
    start = _parse_dt_local(start_s, now - timedelta(hours=24))
    end   = _parse_dt_local(end_s, now)
    start_ts, end_ts = start.timestamp(), end.timestamp()
    name_by_id = {rid: name for rid, name, _ in ROOMS}
    # (room_id, libellé, couleur) : pièces avec leur accent config, zones
    # extérieures avec la palette dédiée.
    selected = [
        (rid, name_by_id.get(rid, rid), CP.get(accent, accent))
        for rid, _, accent in ROOMS_INDOOR if rid in (room_ids or [])
    ] + [
        (rid, f"{name_by_id.get(rid, rid)} (ext.)", EXT_PALETTE[i % len(EXT_PALETTE)])
        for i, (rid, _, _) in enumerate(ROOMS_OUTDOOR) if rid in (ext_room_ids or [])
    ]

    def _traces(field: str) -> list:
        traces = []
        for rid, label, color in selected:
            traces += _pts_to_trace(label, color,
                                     ext_data.room_series(rid, field, since_ts=start_ts, until_ts=end_ts))
        traces += _pts_to_trace("Météo", WX_COLOR,
                                 ext_data.weather_series(field, since_ts=start_ts, until_ts=end_ts))
        return traces

    fig_temp = _line_figure(_traces("temperature"), y_suffix="°C")
    fig_hum  = _line_figure(_traces("humidity"), y_suffix="%")
    return fig_temp, fig_hum


def _selected_appliances(appliance_ids: list[str] | None) -> list[tuple[str, str, str]]:
    """[(appliance_id, libellé, couleur), …] des appareils cochés, dans l'ordre de
    config.py — la couleur suit la position dans APPLIANCES, pas dans la sélection,
    pour qu'un appareil garde sa teinte quand on en décoche un autre."""
    chosen = set(appliance_ids or [])
    return [
        (aid, label, APPLIANCE_PALETTE[i % len(APPLIANCE_PALETTE)])
        for i, (aid, label, _) in enumerate(APPLIANCES) if aid in chosen
    ]


@callback(
    Output("cap-recent-appliances-graph", "figure"),
    Input("interval-main", "n_intervals"),
    Input("cap-recent-appliances", "value"),
    Input("cap-recent-start", "value"),
    Input("cap-recent-end", "value"),
    Input("active-page-store", "data"),
)
def update_capteurs_recent_appliances(_n, appliance_ids, start_s, end_s, active_page):
    # Callback distinct de update_capteurs_recent : (dé)cocher un appareil ne
    # relit pas les séries de toutes les pièces.
    if active_page != "capteurs" or not APPLIANCES:
        raise PreventUpdate
    now = datetime.now()
    start_ts = _parse_dt_local(start_s, now - timedelta(hours=24)).timestamp()
    end_ts   = _parse_dt_local(end_s, now).timestamp()
    traces = []
    for aid, label, color in _selected_appliances(appliance_ids):
        traces += _pts_to_trace(label, color, ext_data.room_series(
            aid, "temperature", since_ts=start_ts, until_ts=end_ts))
    return _line_figure(traces, y_suffix="°C")


# ── Onglet Capteurs — historique (chandeliers) ─────────────────────────────────

@callback(
    Output("cap-hist-temp-graph", "figure"),
    Output("cap-hist-humidity-graph", "figure"),
    Input("interval-main", "n_intervals"),
    Input("cap-hist-rooms", "value"),
    Input("cap-hist-ext-rooms", "value"),
    Input("cap-hist-start", "date"),
    Input("cap-hist-end", "date"),
    Input("active-page-store", "data"),
)
def update_capteurs_hist(_n, room_ids, ext_room_ids, start_d, end_d, active_page):
    if active_page != "capteurs":
        raise PreventUpdate
    today = datetime.now().date()
    start = _day_bounds(start_d, today - timedelta(days=30))
    end   = _day_bounds(end_d, today)
    start_ts = datetime(start.year, start.month, start.day).timestamp()
    end_ts   = (datetime(end.year, end.month, end.day) + timedelta(days=1)).timestamp()
    room_ids     = room_ids or []
    ext_room_ids = ext_room_ids or []

    def _fig(field: str, unit_suffix: str) -> dict:
        def _pts(rids: list[str]) -> list[tuple[float, float]]:
            # La borne haute est passée à SQLite (until_ts) : filtrer en Python
            # imposait de désérialiser toute la série depuis start_ts.
            pts: list[tuple[float, float]] = []
            for rid in rids:
                pts.extend(ext_data.room_series(rid, field, since_ts=start_ts, until_ts=end_ts))
            return pts

        indoor_ohlc  = ext_data.aggregate_daily_ohlc(_pts(room_ids))
        outdoor_ohlc = ext_data.aggregate_daily_ohlc(_pts(ext_room_ids))
        # Extérieur d'abord → tracé en arrière-plan, atténué (cf. _candlestick_figure).
        return _candlestick_figure([
            ("Extérieur", EXT_COLOR, outdoor_ohlc, CANDLE_OUTDOOR_OPACITY),
            ("Intérieur", CP["cyan"], indoor_ohlc, 1.0),
        ], y_suffix=unit_suffix)

    return _fig("temperature", "°C"), _fig("humidity", "%")


@callback(
    Output("cap-hist-appliances-graph", "figure"),
    Input("interval-main", "n_intervals"),
    Input("cap-hist-appliances", "value"),
    Input("cap-hist-start", "date"),
    Input("cap-hist-end", "date"),
    Input("active-page-store", "data"),
)
def update_capteurs_hist_appliances(_n, appliance_ids, start_d, end_d, active_page):
    if active_page != "capteurs" or not APPLIANCES:
        raise PreventUpdate
    today = datetime.now().date()
    start = _day_bounds(start_d, today - timedelta(days=30))
    end   = _day_bounds(end_d, today)
    start_ts = datetime(start.year, start.month, start.day).timestamp()
    end_ts   = (datetime(end.year, end.month, end.day) + timedelta(days=1)).timestamp()
    # Une série de bougies par appareil, sans fusion : agréger frigo (+4 °C) et
    # congélateur (-18 °C) dans les mêmes bougies ne mesurerait rien.
    return _candlestick_figure([
        (label, color, ext_data.aggregate_daily_ohlc(ext_data.room_series(
            aid, "temperature", since_ts=start_ts, until_ts=end_ts)), 1.0)
        for aid, label, color in _selected_appliances(appliance_ids)
    ], y_suffix="°C")


# ── Onglet Capteurs — dernières mesures ────────────────────────────────────────

@callback(
    Output("cap-latest-list", "children"),
    Output("cap-latest-ext-list", "children"),
    Output("cap-latest-appliances-list", "children"),
    Input("interval-main", "n_intervals"),
    Input("active-page-store", "data"),
)
def update_capteurs_latest(_n, active_page):
    if active_page != "capteurs":
        raise PreventUpdate

    room_fields = (("temperature", "Température", "°C"), ("humidity", "Humidité", "%"))
    # Les sondes d'électroménager (SNZB-02LD) ne mesurent que la température.
    appliance_fields = (("temperature", "Température", "°C"),)

    def _rows(rooms: list[tuple[str, str, str]], colors: list[str] | None,
              fields: tuple = room_fields) -> list[html.Div]:
        rows = []
        for i, (rid, name, accent) in enumerate(rooms):
            color = colors[i % len(colors)] if colors else CP.get(accent, accent)
            for field, label, unit in fields:
                entry = ext_data.latest_value(f"sensor_{rid}_{field}")
                if entry:
                    val_str = f"{entry['value']:.1f}{unit}"
                    ts_str  = datetime.fromtimestamp(entry["ts"]).strftime("%d/%m %H:%M")
                else:
                    val_str, ts_str = "—", "jamais"
                rows.append(_latest_row(f"{name} · {label}", val_str, ts_str, color))
        return rows

    return (_rows(ROOMS_INDOOR, None), _rows(ROOMS_OUTDOOR, EXT_PALETTE),
            _rows(APPLIANCES, APPLIANCE_PALETTE, appliance_fields))


def _latest_row(label: str, value: str, ts_str: str, color: str) -> html.Div:
    return html.Div([
        html.Span(label, style=_mono("13px", flex="1")),
        html.Span(value, style=_mono("14px", color, fontWeight="700",
                                      minWidth="80px", textAlign="right")),
        html.Span(ts_str, style=_mono("12px", minWidth="110px", textAlign="right")),
    ], style={"display": "flex", "gap": "12px", "padding": "5px 4px",
              "borderBottom": "1px solid rgba(0,229,255,0.06)"})


# ── Onglet Plantes ──────────────────────────────────────────────────────────────

@callback(
    Output("pl-graph", "figure"),
    Output("pl-latest-list", "children"),
    Input("interval-main", "n_intervals"),
    Input("pl-plants", "value"),
    Input("active-page-store", "data"),
)
def update_plantes(_n, plant_ids, active_page):
    if active_page != "plantes":
        raise PreventUpdate
    plant_ids = plant_ids or []
    since_ts = (datetime.now() - timedelta(days=30)).timestamp()
    label_by_id = dict(PLANTS)

    palette = [CP["green"], CP["cyan"], CP["yellow"], CP["orange"], CP["red"]]
    traces = []
    for i, pid in enumerate(plant_ids):
        traces += _pts_to_trace(label_by_id.get(pid, pid), palette[i % len(palette)],
                                 ext_data.plant_series(pid, since_ts=since_ts))
    fig = _line_figure(traces, height=320, y_suffix="%")

    now = time.time()
    rows = []
    for pid in plant_ids:
        entry = ext_data.latest_value(f"plant_{pid}_soil_moisture")
        if entry:
            val_str = f"{entry['value']:.0f}%"
            ts_str  = datetime.fromtimestamp(entry["ts"]).strftime("%d/%m %H:%M")
            color   = CP["red"] if entry["value"] < CFG.ALERT_PLANT_WATER_MIN else CP["green"]
        else:
            val_str, ts_str, color = "—", "jamais", CP["text_dim"]
        rows.append(_latest_row(label_by_id.get(pid, pid), val_str, ts_str, color))
    return fig, rows


# ── Onglet Énergie (Enedis) ─────────────────────────────────────────────────────

@callback(
    Output("en-month-start", "options"),
    Output("en-month-start", "value"),
    Output("en-month-end", "options"),
    Output("en-month-end", "value"),
    Output("en-year-start", "options"),
    Output("en-year-start", "value"),
    Output("en-year-end", "options"),
    Output("en-year-end", "value"),
    Input("active-page-store", "data"),
)
def populate_enedis_dropdowns(active_page):
    if active_page != "enedis":
        raise PreventUpdate
    rows = ext_data.enedis_rows()
    if not rows:
        raise PreventUpdate

    months = sorted({(r["date"].year, r["date"].month) for r in rows})
    month_opts = [{"label": f"{_MOIS_FR[m-1]} {y}", "value": f"{y}-{m:02d}"} for y, m in months]
    m_start = f"{months[max(0, len(months)-13)][0]}-{months[max(0, len(months)-13)][1]:02d}"
    m_end   = f"{months[-1][0]}-{months[-1][1]:02d}"

    years = sorted({r["date"].year for r in rows})
    year_opts = [{"label": str(y), "value": y} for y in years]

    return (month_opts, m_start, month_opts, m_end,
            year_opts, years[0], year_opts, years[-1])


@callback(
    Output("en-unit-store", "data"),
    Output("en-unit-toggle", "children"),
    Output("en-unit-toggle", "className"),
    Input("en-unit-toggle", "n_clicks"),
    prevent_initial_call=True,
)
def toggle_enedis_unit(n_clicks):
    """
    Bascule kWh ⇄ € du panneau "Paramètres graphiques". Le libellé du bouton
    affiche l'unité ACTIVE ; l'état vit dans en-unit-store, seul Input des
    graphes (le n_clicks du bouton reste local à ce callback).
    """
    to_euro = bool(n_clicks) and n_clicks % 2 == 1
    if to_euro:
        return "€", "€", "ctrl-btn ctrl-btn--active"
    return "kWh", "kWh", "ctrl-btn"


def _kwh_to_unit(values: list[float], unit: str) -> list[float]:
    """kWh → unité affichée. En euros : valeur × CFG.ELECTRICITY_PRICE_KWH."""
    if unit != "€":
        return values
    price = getattr(CFG, "ELECTRICITY_PRICE_KWH", 0.0)
    return [v * price for v in values]


@callback(
    Output("en-day-graph", "figure"),
    Output("en-month-graph", "figure"),
    Output("en-year-graph", "figure"),
    Output("en-day-title", "children"),
    Output("en-month-title", "children"),
    Output("en-year-title", "children"),
    Input("interval-main", "n_intervals"),
    Input("en-day-start", "date"),
    Input("en-day-end", "date"),
    Input("en-month-start", "value"),
    Input("en-month-end", "value"),
    Input("en-year-start", "value"),
    Input("en-year-end", "value"),
    Input("en-unit-store", "data"),
    Input("en-weather-overlay", "value"),
    Input("active-page-store", "data"),
)
def update_enedis_graphs(_n, day_start, day_end, mo_start, mo_end, yr_start, yr_end,
                         unit, overlay_value, active_page):
    if active_page != "enedis":
        raise PreventUpdate
    rows = ext_data.enedis_rows()
    today = datetime.now().date()
    unit = unit or "kWh"

    # Températures moyennes extérieures — chargées une seule fois pour les trois
    # granularités, et seulement si la superposition est demandée.
    show_wx  = "on" in (overlay_value or [])
    wx_daily = ext_data.weather_daily_means() if show_wx else {}
    wx_month = ext_data.mean_monthly(wx_daily) if show_wx else {}
    wx_year  = ext_data.mean_yearly(wx_daily) if show_wx else {}

    def _overlay(keys: list, source: dict) -> list | None:
        """Valeurs météo alignées sur les abscisses ; None hors couverture météo."""
        return [source.get(k) for k in keys] if show_wx else None

    # ── Par jour ──────────────────────────────────────────────────────────────
    d_start = _day_bounds(day_start, today - timedelta(days=30))
    d_end   = _day_bounds(day_end, today)
    day_rows = [r for r in rows if d_start <= r["date"] <= d_end]
    day_vals = [r["kwh"] for r in day_rows]
    p75_day  = _p75(day_vals)
    day_colors = [CP["green"] if r["date"] == today else
                  (CP["red"] if r["kwh"] >= p75_day else BLUE) for r in day_rows]
    day_keys = [r["date"] for r in day_rows]
    fig_day = _bar_figure([d.isoformat() for d in day_keys], _kwh_to_unit(day_vals, unit),
                          day_colors, unit, overlay=_overlay(day_keys, wx_daily))

    # ── Par mois ──────────────────────────────────────────────────────────────
    monthly = ext_data.rollup_monthly(rows)
    if mo_start and mo_end:
        ms = tuple(int(x) for x in mo_start.split("-"))
        me = tuple(int(x) for x in mo_end.split("-"))
        mo_keys = sorted(k for k in monthly if ms <= k <= me)
    else:
        mo_keys = sorted(monthly.keys())
    mo_vals   = [monthly[k] for k in mo_keys]
    p75_mo    = _p75(mo_vals)
    current_mo = (today.year, today.month)
    mo_colors = [CP["green"] if k == current_mo else
                 (CP["red"] if v >= p75_mo else BLUE) for k, v in zip(mo_keys, mo_vals)]
    mo_labels = [f"{_MOIS_FR[m-1]} {str(y)[2:]}" for y, m in mo_keys]
    fig_month = _bar_figure(mo_labels, _kwh_to_unit(mo_vals, unit), mo_colors, unit,
                            overlay=_overlay(mo_keys, wx_month))

    # ── Par année ─────────────────────────────────────────────────────────────
    yearly = ext_data.rollup_yearly(rows)
    if yr_start is not None and yr_end is not None:
        yr_keys = sorted(y for y in yearly if int(yr_start) <= y <= int(yr_end))
    else:
        yr_keys = sorted(yearly.keys())
    yr_vals   = [yearly[y] for y in yr_keys]
    p75_yr    = _p75(yr_vals)
    yr_colors = [CP["green"] if y == today.year else
                 (CP["red"] if v >= p75_yr else BLUE) for y, v in zip(yr_keys, yr_vals)]
    fig_year = _bar_figure([str(y) for y in yr_keys], _kwh_to_unit(yr_vals, unit), yr_colors,
                           unit, overlay=_overlay(yr_keys, wx_year), categorical=True)

    return (fig_day, fig_month, fig_year,
            f"{unit} / jour", f"{unit} / mois", f"{unit} / année")


# ── Onglet Réseau ────────────────────────────────────────────────────────────────

_WORLDMAP_GEO = {
    "showframe": False, "showcoastlines": False,
    "showland": True,  "landcolor": CP["bg3"],
    "showocean": True, "oceancolor": CP["bg0"],
    "showlakes": False, "showcountries": True,
    "countrycolor": "rgba(0,229,255,0.12)",
    "projection": {"type": "natural earth"},
    "bgcolor": "rgba(0,0,0,0)",   # hérite du fond de la carte-conteneur
}
# Layout précalculé au niveau module : il est constant, le reconstruire à chaque
# tick de l'Interval ne servirait à rien.
_WORLDMAP_LAYOUT = {
    **PLOTLY_THEME,
    "height": WORLDMAP_HEIGHT,
    "margin": {"l": 0, "r": 0, "t": 0, "b": 0},
    "geo": _WORLDMAP_GEO,
}


def _fmt_int(n: float) -> str:
    """12345 → '12 345' (espace insécable fine comme séparateur de milliers)."""
    return f"{int(n):,}".replace(",", " ")


def _build_worldmap(countries: list[dict]) -> dict:
    """
    Choroplèthe du volume de requêtes DNS par pays de destination (24 h).
    Dict brut plutôt que go.Figure : Dash sérialise en JSON de toute façon, la
    validation du schéma Choropleth serait un surcoût pur à chaque rafraîchissement.
    """
    locs, vals, texts = [], [], []
    for c in countries:
        iso3 = ISO2_TO_ISO3.get(c.get("country", ""))
        if iso3:
            locs.append(iso3)
            vals.append(c.get("queries", 0))
            texts.append(f"{c['country']} — {_fmt_int(c.get('queries', 0))} requêtes")

    # Cas vide → figure sans data mais AVEC le layout : on veut le fond de carte
    # dessiné même sans données, pas un cadre blanc.
    if not locs:
        return {"data": [], "layout": _WORLDMAP_LAYOUT}

    return {"data": [{
        "type": "choropleth",
        "locations": locs, "z": vals, "text": texts,
        "hovertemplate": "%{text}<extra></extra>",
        "colorscale": [
            [0.0, "rgba(0,229,255,0.08)"],
            [0.3, "rgba(0,229,255,0.35)"],
            [0.7, "rgba(0,229,255,0.70)"],
            [1.0, CP["cyan"]],
        ],
        "showscale": False,   # le hover porte la valeur exacte ; l'échelle est du bruit
        "marker": {"line": {"color": "rgba(0,229,255,0.20)", "width": 0.5}},
        # Sans zmax explicite, un pays dominant (souvent US, ~4× le 2ᵉ) écrase
        # la palette et la carte paraît vide.
        "zmin": 0, "zmax": max(vals),
    }], "layout": _WORLDMAP_LAYOUT}


@callback(
    Output("net-dns-scope", "options"),
    Input("interval-main", "n_intervals"),
    Input("active-page-store", "data"),
)
def populate_dns_scope(_n, active_page):
    """Peuple le sélecteur de portée DNS avec les appareils vus par NextDNS."""
    if active_page != "reseau":
        raise PreventUpdate
    options = [{"label": "Global (tous appareils)", "value": ext_data.DNS_SCOPE_GLOBAL}]
    for dev in ext_data.dns_devices():
        options.append({
            "label": f"{dev['name']} — {_fmt_int(dev.get('queries', 0))} req.",
            "value": dev["id"],
        })
    return options


@callback(
    Output("net-dns-total-graph", "figure"),
    Output("net-dns-blocked-graph", "figure"),
    Output("net-dns-rate-graph", "figure"),
    Output("net-devices-graph", "figure"),
    Output("net-worldmap", "figure"),
    Output("net-dns-scope-note", "children"),
    Output("net-device-list", "children"),
    Output("net-nas-info", "children"),
    Input("interval-main", "n_intervals"),
    Input("net-start", "date"),
    Input("net-end", "date"),
    Input("net-dns-scope", "value"),
    Input("active-page-store", "data"),
)
def update_reseau(_n, start_d, end_d, dns_scope, active_page):
    if active_page != "reseau":
        raise PreventUpdate
    today = datetime.now().date()
    start = _day_bounds(start_d, today - timedelta(days=7))
    end   = _day_bounds(end_d, today)
    start_ts = datetime(start.year, start.month, start.day).timestamp()
    end_ts   = (datetime(end.year, end.month, end.day) + timedelta(days=1)).timestamp()
    scope = dns_scope or ext_data.DNS_SCOPE_GLOBAL
    is_global = scope == ext_data.DNS_SCOPE_GLOBAL

    def _fig(pts: list[tuple[float, float]], label: str, color: str, y_suffix: str) -> dict:
        return _line_figure(_pts_to_trace(label, color, pts), y_suffix=y_suffix)

    def _dns_fig(metric: str, label: str, color: str, y_suffix: str) -> dict:
        return _fig(ext_data.network_series(ext_data.dns_series_name(metric, scope),
                                            since_ts=start_ts, until_ts=end_ts),
                    label, color, y_suffix)

    fig_total   = _fig(ext_data.dns_total_series(scope, since_ts=start_ts, until_ts=end_ts),
                       "Requêtes totales", CP["cyan"], "")
    fig_blocked = _dns_fig("blocked", "Requêtes bloquées", CP["red"], "")
    fig_rate    = _dns_fig("rate", "Taux de blocage", CP["yellow"], "%")
    # Le comptage LAN vient de nmap, pas de NextDNS : il reste global quelle que
    # soit la portée DNS choisie.
    fig_devices = _fig(ext_data.network_series("network_devices_count",
                                                since_ts=start_ts, until_ts=end_ts),
                       "Appareils", CP["cyan"], "")
    fig_worldmap = _build_worldmap(ext_data.dns_countries(scope))

    if is_global:
        scope_note = ("Métriques DNS : tout le profil NextDNS. « Appareils LAN détectés » "
                      "provient de nmap et reste toujours global.")
    else:
        dev_name = next((d["name"] for d in ext_data.dns_devices() if d["id"] == scope), scope)
        scope_note = (f"Métriques DNS filtrées sur l'appareil « {dev_name} ». L'historique par "
                      "appareil ne démarre qu'à la première collecte du data_broker le "
                      "supportant — un graphe vide signifie « pas encore d'historique », "
                      "pas « aucun trafic ». « Appareils LAN détectés » reste global (nmap).")

    devices_entry = ext_data.latest_value("network.devices", is_history=False)
    devices = devices_entry["value"] if devices_entry else []
    if devices:
        device_rows = [
            html.Div([
                html.Span(d["ip"], style=_mono("13px", CP["cyan"], minWidth="120px")),
                html.Span(d["name"], style=_mono("12px")),
            ], style={"display": "flex", "gap": "12px", "padding": "4px 0"})
            for d in devices
        ]
    else:
        device_rows = [_empty_note("// Aucune donnée — vérifier data_broker //")]

    nas_entry = ext_data.latest_value("nas.system", is_history=False)
    nas_vol_entry = ext_data.latest_value("nas.volumes", is_history=False)
    nas_rows = []
    if nas_entry:
        sysinfo = nas_entry["value"]
        for label, value in (
            ("Modèle", sysinfo.get("model", "—")),
            ("Température", f"{sysinfo.get('temperature', '—')}°C"),
            ("Version DSM", sysinfo.get("version", "—")),
        ):
            nas_rows.append(html.Div([
                html.Span(f"{label} :", style=_mono("12px")),
                html.Span(str(value), style=_mono("12px", CP["cyan"])),
            ], style={"display": "flex", "gap": "8px", "padding": "3px 0"}))
        if nas_vol_entry:
            for vol in nas_vol_entry["value"]:
                nas_rows.append(html.Div(
                    f"{vol['path']} — {vol['used_str']} / {vol['total_str']} ({vol['used_pct']}%)",
                    style=_mono("12px", padding="3px 0"),
                ))
    else:
        nas_rows = [_empty_note("// NAS non configuré ou non collecté par data_broker //")]

    return (fig_total, fig_blocked, fig_rate, fig_devices, fig_worldmap,
            scope_note, device_rows, nas_rows)


# ── Onglet Accueil ────────────────────────────────────────────────────────────

_FRESHNESS_CHECKS = [
    ("Capteurs (MQTT/Z2M)", ("sensor_", "plant_", "window_"), 3600),
    ("Énergie (Enedis)",    ("enedis_daily",), 26 * 3600),
]


def _freshness_row(label: str, age: float | None, threshold: float) -> html.Div:
    if age is None:
        state, color = "AUCUNE DONNÉE", CP["red"]
    elif age <= threshold:
        state, color = "À JOUR", CP["green"]
    else:
        state, color = "PÉRIMÉ", CP["orange"]
    return html.Div([
        html.Span(label, style=_mono("13px", flex="1")),
        html.Span(state, style=_mono("12px", color, fontWeight="700")),
    ], style={"display": "flex", "gap": "12px", "padding": "4px 0"})


@callback(
    Output("kpi-temp-value", "children"), Output("kpi-temp-sub", "children"),
    Output("kpi-hygro-value", "children"), Output("kpi-hygro-sub", "children"),
    Output("kpi-plants-value", "children"), Output("kpi-plants-sub", "children"),
    Output("kpi-devices-value", "children"), Output("kpi-devices-sub", "children"),
    Output("home-records", "children"),
    Output("home-freshness", "children"),
    Input("interval-main", "n_intervals"),
    Input("active-page-store", "data"),
)
def update_accueil(_n, active_page):
    if active_page != "accueil":
        raise PreventUpdate
    now = time.time()

    # ── KPI température / hygrométrie (24h vs 24-48h) ─────────────────────────
    # Moyennes intérieures : les zones extérieures (ROOMS_OUTDOOR) sont exclues,
    # sinon la météo tire la moyenne du logement.
    def _avg_since(field: str, since_ts: float, until_ts: float) -> float | None:
        vals = []
        for rid, _, _ in ROOMS_INDOOR:
            vals.extend(v for _, v in ext_data.room_series(
                rid, field, since_ts=since_ts, until_ts=until_ts))
        return statistics.mean(vals) if vals else None

    t_now  = _avg_since("temperature", now - 86400, now)
    t_prev = _avg_since("temperature", now - 2 * 86400, now - 86400)
    h_now  = _avg_since("humidity", now - 86400, now)
    h_prev = _avg_since("humidity", now - 2 * 86400, now - 86400)

    def _delta_str(cur, prev, unit):
        if cur is None:
            return "—", "aucune donnée"
        if prev is None:
            return f"{cur:.1f}{unit}", "pas de comparaison (veille)"
        delta = cur - prev
        arrow = "▲" if delta > 0.05 else "▼" if delta < -0.05 else "="
        return f"{cur:.1f}{unit}", f"{arrow} {delta:+.1f}{unit} vs 24-48h"

    temp_val, temp_sub   = _delta_str(t_now, t_prev, "°C")
    hygro_val, hygro_sub = _delta_str(h_now, h_prev, "%")

    # ── KPI plantes sous seuil ─────────────────────────────────────────────────
    below = 0
    for pid, _ in PLANTS:
        entry = ext_data.latest_value(f"plant_{pid}_soil_moisture")
        if entry and entry["value"] < CFG.ALERT_PLANT_WATER_MIN:
            below += 1
    plants_val = str(below)
    plants_sub = f"sur {len(PLANTS)} plante(s) suivie(s)" if PLANTS else "aucune plante configurée"

    # ── KPI appareils LAN ──────────────────────────────────────────────────────
    dev_entry = ext_data.latest_value("network.devices", is_history=False)
    dev_count = len(dev_entry["value"]) if dev_entry else None
    dev_hist  = [v for _, v in ext_data.network_series("network_devices_count", since_ts=now - 86400)]
    dev_avg   = statistics.mean(dev_hist) if dev_hist else None
    if dev_count is None:
        devices_val, devices_sub = "—", "aucune donnée"
    else:
        devices_val = str(dev_count)
        devices_sub = f"moy. 24h : {dev_avg:.1f}" if dev_avg is not None else "pas d'historique"

    # ── Records ────────────────────────────────────────────────────────────────
    # Extrema calculés par SQLite (room_extremes) : lire toute la série de chaque
    # pièce pour un min/max coûtait ~300 ms par pièce sur une série de 100 000
    # points, soit plusieurs secondes d'accueil sur RPi 3.
    record_rows = []
    for rid, name, accent in ROOMS:
        ext = ext_data.room_extremes(rid, "temperature")
        if not ext:
            continue
        if ext_data.is_outdoor_room(rid):
            name = f"{name} (ext.)"
        record_rows.append(html.Div(
            f"{name} — max {ext['max']:.1f}°C ({datetime.fromtimestamp(ext['max_ts']).strftime('%d/%m/%y')}) · "
            f"min {ext['min']:.1f}°C ({datetime.fromtimestamp(ext['min_ts']).strftime('%d/%m/%y')})",
            style=_mono("12px", padding="3px 0"),
        ))
    enedis_rows = ext_data.enedis_rows()
    if enedis_rows:
        top = max(enedis_rows, key=lambda r: r["kwh"])
        record_rows.append(html.Div(
            f"Énergie — pic {top['kwh']:.1f} kWh le {top['date'].strftime('%d/%m/%Y')}",
            style=_mono("12px", CP["yellow"], padding="3px 0"),
        ))
    if not record_rows:
        record_rows = [_empty_note("// Pas encore assez d'historique //")]

    # ── Fraîcheur des données ──────────────────────────────────────────────────
    freshness_rows = []
    db_stats = data_cache.get_stats()
    for label, prefixes, threshold in _FRESHNESS_CHECKS:
        newest = None
        for s in db_stats["series"]:
            if s["name"].startswith(prefixes):
                newest = s["newest_ts"] if newest is None else max(newest, s["newest_ts"])
        age = (now - newest) if newest is not None else None
        freshness_rows.append(_freshness_row(label, age, threshold))
    weather_entry = ext_data.latest_value("weather.snapshot", is_history=False)
    w_age = (now - weather_entry["ts"]) if weather_entry else None
    freshness_rows.insert(1, _freshness_row("Météo (OpenMeteo)", w_age, 900))
    net_age = (now - dev_entry["ts"]) if dev_entry else None
    freshness_rows.append(_freshness_row("Réseau (nmap/NextDNS)", net_age, 180))

    return (temp_val, temp_sub, hygro_val, hygro_sub, plants_val, plants_sub,
            devices_val, devices_sub, record_rows, freshness_rows)
