"""
HomeOS extended_dashboard — app.py
Dashboard d'analyse avancée : aucune connexion externe, lecture exclusive de
data/cache.db (alimentée par le processus indépendant data_broker).
Lancement : python app.py
Accès     : http://<host>:<EXTENDED_DASHBOARD_PORT>  (8070 par défaut)
"""

import logging
import os

from dash import Dash

import config as CFG
from version import APP_VERSION

_LOG_LEVEL = getattr(logging, os.environ.get("HOMEOS_LOG_LEVEL", "INFO").upper(), logging.INFO)
logging.basicConfig(
    level=_LOG_LEVEL,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)

app = Dash(
    __name__,
    title=f"HomeOS Extended v{APP_VERSION} — {CFG.HOME_NAME}",
    update_title=None,
    suppress_callback_exceptions=True,
)

from modules.ext_layout import build_layout
app.layout = build_layout()

import modules.ext_callbacks  # noqa: F401 — enregistre les @callback

# Boutons topbar "◂ DATA BROKER" / "MAIN DASHBOARD ▸" : l'URL est construite
# côté client à partir du hostname utilisé pour accéder à extended_dashboard —
# nécessaire car le LAN y accède par plusieurs IP. Une *_URL renseignée dans
# config.py prime sur le port.
from dash import Input, Output  # noqa: E402

app.clientside_callback(
    """
    function(cfg) {
        function href(target) {
            if (!target) { return '#'; }
            if (target.url) { return target.url; }
            return window.location.protocol + '//' + window.location.hostname + ':' + target.port + '/';
        }
        if (!cfg) { return ['#', '#']; }
        return [href(cfg.broker), href(cfg.main)];
    }
    """,
    Output("btn-open-broker", "href"),
    Output("btn-open-main", "href"),
    Input("links-cfg", "data"),
)

server = app.server  # WSGI entry point pour gunicorn (app:server)


# ── Registre homeOS : /health + annonce au portail ───────────────────────────
# Convention : cf. portal/README.md. Les replis MQTT viennent du config.py
# partagé ; HOMEOS_MQTT_HOST (compose) prime s'il est défini.

@server.route("/health")
def health():
    return {"status": "ok", "version": APP_VERSION}


from homeos_announce import announce  # noqa: E402

announce(
    "extended_dashboard", "Extended Dashboard",
    port=CFG.EXTENDED_DASHBOARD_PORT,
    description="Historiques et analyses",
    category="dashboard", icon="chart", order=20, version=APP_VERSION,
    mqtt_host=getattr(CFG, "MQTT_BROKER_HOST", None),
    mqtt_port=getattr(CFG, "MQTT_BROKER_PORT", None),
    mqtt_username=getattr(CFG, "MQTT_USERNAME", "") or None,
    mqtt_password=getattr(CFG, "MQTT_PASSWORD", "") or None,
)

if __name__ == "__main__":
    # Le config.py est partagé par les trois services HomeOS : chacun lit SON port.
    logging.info("HomeOS extended_dashboard démarrage — http://%s:%s",
                 CFG.DASH_HOST, CFG.EXTENDED_DASHBOARD_PORT)
    app.run(
        host=CFG.DASH_HOST,
        port=CFG.EXTENDED_DASHBOARD_PORT,
        debug=CFG.DASH_DEBUG,
    )
