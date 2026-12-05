"""
HomeOS extended_dashboard — modules/ext_layout.py
Layout Dash : topbar, navigation 5 onglets, pages statiques.
Charte graphique homeOS commune (modules/theme.py → homeos_theme.py, assets/00-homeos-*.css).
"""

from datetime import datetime, timedelta

from dash import dcc, html

import config as CFG
from modules import ext_data
from modules.theme import (CP, FONT_HUD, FONT_MONO, PLOTLY_THEME, WORLDMAP_HEIGHT, card_style,
                           label_style, section_title_style, value_style)
from version import APP_VERSION

ROOMS = ext_data.list_rooms()
ROOMS_INDOOR = ext_data.list_rooms("indoor")
ROOMS_OUTDOOR = ext_data.list_rooms("outdoor")
PLANTS = ext_data.list_plants()
APPLIANCES = ext_data.list_appliances()


# ── Topbar ─────────────────────────────────────────────────────────────────────

def _link_button(text: str, link_id: str) -> html.A:
    """Bouton topbar vers un autre dashboard HomeOS (href résolu côté client)."""
    return html.A(text, id=link_id, href="#", className="link-btn")


def _topbar() -> html.Div:
    return html.Div([
        html.Div([
            html.Div([
                html.Span("HOMEOS"),
                html.Span(" EXTENDED", style={"color": CP["yellow"]}),
            ], style={
                "fontSize": "26px", "fontWeight": "700",
                "letterSpacing": "3px", "color": CP["cyan"], "lineHeight": "1",
            }),
            html.Div(CFG.HOME_NAME.upper(), style={
                "fontSize": "12px", "letterSpacing": "3px",
                "color": CP["text_dim"], "fontFamily": FONT_MONO, "marginTop": "3px",
            }),
        ], style={"padding": "12px 20px", "minWidth": "220px"}),
        html.Div(style={"flex": "1"}),
        # Liens vers les dashboards voisins, à gauche de l'horloge
        html.Div([
            _link_button("◂ DATA BROKER", "btn-open-broker"),
            _link_button("MAIN DASHBOARD ▸", "btn-open-main"),
        ], style={"display": "flex", "alignItems": "center", "gap": "10px",
                  "padding": "10px 16px", "borderLeft": "1px solid rgba(0,229,255,0.1)",
                  "borderRight": "1px solid rgba(0,229,255,0.1)"}),
        html.Div([
            html.Div(id="topbar-clock", style={
                "fontSize": "28px", "fontWeight": "700", "fontFamily": FONT_MONO,
                "color": CP["yellow"], "letterSpacing": "3px", "lineHeight": "1",
            }),
            html.Div(id="topbar-date", style={
                "fontSize": "12px", "letterSpacing": "2px",
                "color": CP["text_dim"], "fontFamily": FONT_MONO, "marginTop": "3px",
            }),
        ], style={"padding": "10px 20px", "textAlign": "right"}),
    ], style={
        "display": "flex", "alignItems": "stretch",
        "borderBottom": "1px solid rgba(0,229,255,0.15)",
        "background": "rgba(6,8,16,0.97)", "flexShrink": "0",
    })


# ── Navigation ────────────────────────────────────────────────────────────────

NAV_ITEMS = [
    ("accueil",  "🏠", "Accueil"),
    ("capteurs", "🌡", "Capteurs"),
    ("plantes",  "🌱", "Plantes"),
    ("enedis",   "⚡", "Énergie"),
    ("reseau",   "⬡",  "Réseau"),
]
PAGE_IDS = [n[0] for n in NAV_ITEMS]


def _nav() -> html.Div:
    buttons = []
    for i, (tab_id, icon, label) in enumerate(NAV_ITEMS):
        buttons.append(html.Button(
            [html.Span(icon, style={"fontSize": "24px"}), html.Span(label, className="nav-label")],
            id=f"nav-{tab_id}", n_clicks=0,
            className="nav-btn" + (" nav-btn--active" if i == 0 else ""),
        ))
    return html.Div(buttons, style={
        "display": "flex", "alignItems": "stretch",
        "borderBottom": "2px solid rgba(0,229,255,0.12)",
        "background": "rgba(10,13,21,0.9)", "flexShrink": "0",
    })


def _sec_title(text: str) -> html.Div:
    return html.Div(text, style=section_title_style())


# ── Contrôles réutilisables ─────────────────────────────────────────────────

def _sensor_dropdown(dd_id: str, items: list[tuple[str, str]]) -> dcc.Dropdown:
    """
    Sélecteur multiple de l'onglet Capteurs, tout sélectionné au départ.
    clearable=True : la croix du dropdown vide la sélection d'un clic, et la
    dernière valeur peut être retirée — avec clearable=False, Dash interdisait de
    descendre sous un élément sélectionné. Les callbacks traitent la liste vide.
    """
    return dcc.Dropdown(
        id=dd_id,
        options=[{"label": label, "value": value} for value, label in items],
        value=[value for value, _ in items],
        multi=True, clearable=True,
        style={"minWidth": "220px", "fontFamily": FONT_MONO, "color": "#000"},
    )


def _room_dropdown(dd_id: str, rooms: list) -> dcc.Dropdown:
    return _sensor_dropdown(dd_id, [(rid, name) for rid, name, _ in rooms])


def _appliance_dropdown(dd_id: str) -> dcc.Dropdown:
    return _sensor_dropdown(dd_id, [(aid, label) for aid, label, _ in APPLIANCES])


def _plant_dropdown(dd_id: str) -> dcc.Dropdown:
    return dcc.Dropdown(
        id=dd_id,
        options=[{"label": name, "value": pid} for pid, name in PLANTS],
        value=[pid for pid, _ in PLANTS],
        multi=True, clearable=False,
        style={"minWidth": "220px", "fontFamily": FONT_MONO, "color": "#000"},
    )


def _controls_row(*children) -> html.Div:
    return html.Div(list(children), style={
        "display": "flex", "flexWrap": "wrap", "gap": "16px",
        "alignItems": "center", "marginBottom": "14px",
    })


def _control_label(text: str) -> html.Div:
    return html.Div(text, style={**label_style(), "marginBottom": "2px"})


def _control_group(label: str, control) -> html.Div:
    # flexShrink 0 : dans _controls_row, les dropdowns (contenu long) écrasaient
    # sinon les champs de date voisins jusqu'à en tronquer la valeur. La ligne
    # étant en flexWrap, les groupes passent à la ligne au lieu d'être comprimés.
    return html.Div([_control_label(label), control], style={"flexShrink": "0"})


def _empty_fig(height: int = 260) -> dict:
    return {"data": [], "layout": {**PLOTLY_THEME, "height": height}}


def _graph_card(title: str, graph_id: str, height: int = 260,
                title_id: str | None = None) -> html.Div:
    """title_id : à renseigner quand le titre doit être réécrit par un callback
    (onglet Énergie — l'unité affichée bascule entre kWh et €)."""
    head = html.Div(title, style=section_title_style(), **({"id": title_id} if title_id else {}))
    return html.Div([
        head,
        dcc.Graph(id=graph_id, figure=_empty_fig(height), config={"displayModeBar": False}),
    ], style=card_style(accent=CP["cyan"]))


# ── Page Accueil ─────────────────────────────────────────────────────────────

def _kpi_card(title: str, value_id: str, sub_id: str, accent: str) -> html.Div:
    return html.Div([
        html.Div(title, style=label_style()),
        html.Div("—", id=value_id, style=value_style(size="30px", color=accent)),
        html.Div("—", id=sub_id, style={"fontSize": "12px", "color": CP["text_dim"],
                                         "fontFamily": FONT_MONO, "marginTop": "4px"}),
    ], style=card_style(accent=accent))


def _page_accueil() -> html.Div:
    return html.Div([
        _sec_title("Vue d'ensemble"),
        html.Div([
            _kpi_card("TEMP. INTÉRIEURE MOY. (24H)", "kpi-temp-value", "kpi-temp-sub", CP["cyan"]),
            _kpi_card("HYGROMÉTRIE MOY. (24H)",      "kpi-hygro-value", "kpi-hygro-sub", CP["yellow"]),
            _kpi_card("PLANTES SOUS SEUIL",           "kpi-plants-value", "kpi-plants-sub", CP["green"]),
            _kpi_card("APPAREILS LAN",                "kpi-devices-value", "kpi-devices-sub", CP["cyan"]),
        ], style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(220px, 1fr))",
                  "gap": "16px", "marginBottom": "8px"}),

        html.Div([
            html.Div([
                _sec_title("Records"),
                html.Div(id="home-records", style={"display": "flex", "flexDirection": "column", "gap": "6px"}),
            ], style=card_style(accent=CP["yellow"])),
            html.Div([
                _sec_title("Fraîcheur des données (data_broker)"),
                html.Div(id="home-freshness", style={"display": "flex", "flexDirection": "column", "gap": "6px"}),
            ], style=card_style(accent=CP["green"])),
        ], style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(320px, 1fr))",
                  "gap": "16px"}),
    ], id="page-accueil", style={"padding": "16px", "display": "flex", "flexDirection": "column",
                                  "gap": "12px", "overflowY": "auto"})


# ── Page Capteurs (température / humidité) ──────────────────────────────────

def _appliance_only(component: html.Div) -> html.Div:
    """
    Masque un bloc électroménager quand config.py ne déclare aucun appareil. Le
    composant reste dans le layout : les callbacks de l'onglet le ciblent.
    """
    if not APPLIANCES:
        component.style = {**(component.style or {}), "display": "none"}
    return component


def _page_capteurs() -> html.Div:
    now = datetime.now()
    return html.Div([
        _sec_title("Données récentes"),
        _controls_row(
            _control_group("Pièces (intérieur)", _room_dropdown("cap-recent-rooms", ROOMS_INDOOR)),
            _control_group("Zones (extérieur)", _room_dropdown("cap-recent-ext-rooms", ROOMS_OUTDOOR)),
            _appliance_only(_control_group("Électroménager", _appliance_dropdown("cap-recent-appliances"))),
            _control_group("Depuis", dcc.Input(id="cap-recent-start", type="datetime-local",
                            value=(now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M"))),
            _control_group("Jusqu'à", dcc.Input(id="cap-recent-end", type="datetime-local",
                            value=now.strftime("%Y-%m-%dT%H:%M"))),
        ),
        html.Div([
            _graph_card("Température (°C)", "cap-recent-temp-graph"),
            _graph_card("Humidité (%)",      "cap-recent-humidity-graph"),
            # Graphe à part : à -18 °C, le congélateur écraserait l'échelle des pièces.
            _appliance_only(_graph_card("Électroménager — température (°C)",
                                        "cap-recent-appliances-graph")),
        ], style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(360px, 1fr))",
                  "gap": "16px", "marginBottom": "20px"}),

        _sec_title("Historique (chandeliers journaliers)"),
        _controls_row(
            _control_group("Pièces (intérieur)", _room_dropdown("cap-hist-rooms", ROOMS_INDOOR)),
            _control_group("Zones (extérieur)", _room_dropdown("cap-hist-ext-rooms", ROOMS_OUTDOOR)),
            _appliance_only(_control_group("Électroménager", _appliance_dropdown("cap-hist-appliances"))),
            _control_group("Depuis", dcc.DatePickerSingle(
                id="cap-hist-start", date=(now - timedelta(days=30)).date(),
                display_format="DD/MM/YYYY")),
            _control_group("Jusqu'à", dcc.DatePickerSingle(
                id="cap-hist-end", date=now.date(), display_format="DD/MM/YYYY")),
        ),
        html.Div([
            _graph_card("Température (°C) — intérieur vs extérieur", "cap-hist-temp-graph", height=320),
            _graph_card("Humidité (%) — intérieur vs extérieur",     "cap-hist-humidity-graph", height=320),
            _appliance_only(_graph_card("Électroménager — température (°C)",
                                        "cap-hist-appliances-graph", height=320)),
        ], style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(360px, 1fr))",
                  "gap": "16px", "marginBottom": "20px"}),

        _sec_title("Dernières mesures"),
        html.Div([
            html.Div([
                _sec_title("Intérieur"),
                html.Div(id="cap-latest-list",
                         style={"display": "flex", "flexDirection": "column", "gap": "4px"}),
            ], style=card_style(accent=CP["cyan"])),
            html.Div([
                _sec_title("Extérieur"),
                html.Div(id="cap-latest-ext-list",
                         style={"display": "flex", "flexDirection": "column", "gap": "4px"}),
            ], style=card_style(accent=CP["orange"])),
            _appliance_only(html.Div([
                _sec_title("Électroménager"),
                html.Div(id="cap-latest-appliances-list",
                         style={"display": "flex", "flexDirection": "column", "gap": "4px"}),
            ], style=card_style(accent=CP["cyan"]))),
        ], style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(360px, 1fr))",
                  "gap": "16px"}),
    ], id="page-capteurs", style={"padding": "16px", "display": "none", "flexDirection": "column",
                                    "gap": "12px", "overflowY": "auto"})


# ── Page Plantes ─────────────────────────────────────────────────────────────

def _page_plantes() -> html.Div:
    return html.Div([
        _sec_title("Humidité sol — 30 derniers jours"),
        _controls_row(_control_group("Plantes", _plant_dropdown("pl-plants"))),
        _graph_card("Humidité sol (%)", "pl-graph", height=320),

        _sec_title("Dernières mesures par plante"),
        html.Div(id="pl-latest-list", style={"display": "flex", "flexDirection": "column", "gap": "4px"}),
    ], id="page-plantes", style={"padding": "16px", "display": "none", "flexDirection": "column",
                                   "gap": "12px", "overflowY": "auto"})


# ── Page Énergie (Enedis) ─────────────────────────────────────────────────────

def _energy_settings() -> html.Div:
    """
    Panneau "Paramètres graphiques" de l'onglet Énergie : deux réglages qui
    s'appliquent aux TROIS graphes (jour / mois / année) simultanément.
      • bouton bascule kWh ⇄ € (prix du kWh : CFG.ELECTRICITY_PRICE_KWH)
      • case à cocher superposant la température moyenne extérieure
    """
    price = getattr(CFG, "ELECTRICITY_PRICE_KWH", 0.0)
    return html.Div([
        _sec_title("Paramètres graphiques"),
        html.Div([
            html.Div([
                html.Button("kWh", id="en-unit-toggle", n_clicks=0, className="ctrl-btn"),
                html.Div(f"prix du kWh : {price:.4f} €".replace(".", ","),
                         style={"fontSize": "11px", "color": CP["text_dim"],
                                "fontFamily": FONT_MONO, "marginTop": "4px"}),
            ]),
            dcc.Checklist(
                id="en-weather-overlay",
                options=[{"label": " Superposer la température moyenne extérieure",
                          "value": "on"}],
                value=[], className="dash-checklist",
                style={"fontFamily": FONT_MONO, "fontSize": "13px", "color": CP["text"]},
            ),
        ], style={"display": "flex", "flexWrap": "wrap", "gap": "28px", "alignItems": "center"}),
        # Unité courante, partagée par les callbacks des trois graphes.
        dcc.Store(id="en-unit-store", data="kWh"),
    ], style=card_style(accent=CP["yellow"]))


def _page_enedis() -> html.Div:
    now = datetime.now()
    return html.Div([
        _energy_settings(),

        _sec_title("Consommation par jour"),
        _controls_row(
            _control_group("Depuis", dcc.DatePickerSingle(
                id="en-day-start", date=(now - timedelta(days=30)).date(), display_format="DD/MM/YYYY")),
            _control_group("Jusqu'à", dcc.DatePickerSingle(
                id="en-day-end", date=now.date(), display_format="DD/MM/YYYY")),
        ),
        _graph_card("kWh / jour", "en-day-graph", title_id="en-day-title"),

        _sec_title("Consommation par mois"),
        _controls_row(
            _control_group("Depuis", dcc.Dropdown(id="en-month-start", clearable=False, style={"minWidth": "160px", "color": "#000"})),
            _control_group("Jusqu'à", dcc.Dropdown(id="en-month-end", clearable=False, style={"minWidth": "160px", "color": "#000"})),
        ),
        _graph_card("kWh / mois", "en-month-graph", title_id="en-month-title"),

        _sec_title("Consommation par année"),
        _controls_row(
            _control_group("Depuis", dcc.Dropdown(id="en-year-start", clearable=False, style={"minWidth": "120px", "color": "#000"})),
            _control_group("Jusqu'à", dcc.Dropdown(id="en-year-end", clearable=False, style={"minWidth": "120px", "color": "#000"})),
        ),
        _graph_card("kWh / année", "en-year-graph", title_id="en-year-title"),
    ], id="page-enedis", style={"padding": "16px", "display": "none", "flexDirection": "column",
                                  "gap": "12px", "overflowY": "auto"})


# ── Page Réseau ───────────────────────────────────────────────────────────────

def _worldmap_card() -> html.Div:
    """
    Choroplèthe du volume DNS par pays. WORLDMAP_HEIGHT est appliqué DEUX fois —
    ici sur le style CSS du dcc.Graph, et sur layout.height de la figure côté
    callback : sans les deux, la carte saute au premier rendu.
    """
    return html.Div([
        _sec_title("Carte mondiale du trafic DNS"),
        html.Div("Pays de destination des requêtes DNS sur 24 h — le survol donne "
                 "le nombre total de requêtes par pays.", style={
            "fontSize": "12px", "color": CP["text_dim"],
            "fontFamily": FONT_MONO, "marginBottom": "8px",
        }),
        dcc.Graph(id="net-worldmap", config={"displayModeBar": False},
                  figure={"data": [], "layout": {**PLOTLY_THEME, "height": WORLDMAP_HEIGHT}},
                  style={"height": f"{WORLDMAP_HEIGHT}px"}),
    ], style=card_style(accent=CP["yellow"]))


def _page_reseau() -> html.Div:
    now = datetime.now()
    return html.Div([
        _sec_title("Historique réseau"),
        _controls_row(
            _control_group("Depuis", dcc.DatePickerSingle(
                id="net-start", date=(now - timedelta(days=7)).date(), display_format="DD/MM/YYYY")),
            _control_group("Jusqu'à", dcc.DatePickerSingle(
                id="net-end", date=now.date(), display_format="DD/MM/YYYY")),
            # L'API NextDNS décline status et destinations par appareil : ce
            # sélecteur bascule les métriques DNS entre le profil entier et un
            # appareil. Peuplé par un callback depuis network.dns.devices.
            _control_group("Portée DNS", dcc.Dropdown(
                id="net-dns-scope", clearable=False,
                options=[{"label": "Global (tous appareils)", "value": ext_data.DNS_SCOPE_GLOBAL}],
                value=ext_data.DNS_SCOPE_GLOBAL,
                style={"minWidth": "260px", "fontFamily": FONT_MONO, "color": "#000"})),
        ),
        html.Div(id="net-dns-scope-note", style={
            "fontSize": "12px", "color": CP["text_dim"], "fontFamily": FONT_MONO,
            "marginBottom": "10px",
        }),

        # Graphes empilés verticalement (un par ligne), dans l'ordre demandé :
        # total DNS → bloquées → taux → appareils LAN → carte mondiale.
        html.Div([
            _graph_card("Total des requêtes DNS",  "net-dns-total-graph"),
            _graph_card("Requêtes DNS bloquées",   "net-dns-blocked-graph"),
            _graph_card("Taux de blocage DNS (%)", "net-dns-rate-graph"),
            _graph_card("Appareils LAN détectés",  "net-devices-graph"),
            _worldmap_card(),
        ], style={"display": "flex", "flexDirection": "column", "gap": "16px",
                  "marginBottom": "20px"}),

        html.Div([
            html.Div([
                _sec_title("Appareils actuellement détectés"),
                html.Div(id="net-device-list", style={"display": "flex", "flexDirection": "column", "gap": "4px"}),
            ], style=card_style(accent=CP["cyan"])),
            html.Div([
                _sec_title("NAS Synology"),
                html.Div(id="net-nas-info", style={"display": "flex", "flexDirection": "column", "gap": "4px"}),
            ], style=card_style(accent=CP["yellow"])),
        ], style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(320px, 1fr))",
                  "gap": "16px"}),
    ], id="page-reseau", style={"padding": "16px", "display": "none", "flexDirection": "column",
                                  "gap": "12px", "overflowY": "auto"})


# ── Layout complet ────────────────────────────────────────────────────────────

def build_layout() -> html.Div:
    return html.Div([
        dcc.Interval(id="interval-clock", interval=1_000, n_intervals=0),
        dcc.Interval(id="interval-main",  interval=30_000, n_intervals=0),
        dcc.Store(id="active-page-store", data="accueil"),
        # Cibles des boutons topbar — l'URL finale est construite côté client
        # (cf. app.py) à partir du hostname courant.
        # getattr : un config.py antérieur à ces clés reste utilisable.
        dcc.Store(id="links-cfg", data={
            "broker": {"port": getattr(CFG, "DATA_BROKER_PORT", 8060),
                       "url":  getattr(CFG, "DATA_BROKER_URL", "")},
            "main":   {"port": getattr(CFG, "MAIN_DASHBOARD_PORT", 8050),
                       "url":  getattr(CFG, "MAIN_DASHBOARD_URL", "")},
        }),

        html.Div(className="bg-grid"),
        html.Div(className="scanlines"),

        html.Div([
            _topbar(),
            _nav(),
            html.Div([
                _page_accueil(),
                _page_capteurs(),
                _page_plantes(),
                _page_enedis(),
                _page_reseau(),
            ], style={"flex": "1", "overflow": "hidden", "display": "flex", "flexDirection": "column"}),
        ], style={"display": "flex", "flexDirection": "column", "height": "100vh", "position": "relative", "zIndex": "1"}),
    ], style={"background": CP["bg0"], "minHeight": "100vh", "fontFamily": FONT_HUD})
