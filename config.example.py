"""
HomeOS extended_dashboard — config.example.py
══════════════════════════════════════════════════════════════
Fichier modèle — copier en config.py et remplir les valeurs.
    cp config.example.py config.py
config.py est ignoré par git (.gitignore racine, motif "config.py").

extended_dashboard ne détient AUCUNE connexion externe : il lit exclusivement
data/cache.db, alimentée par le processus indépendant data_broker. Ce fichier
ne contient donc que des réglages d'affichage — pas de secrets.
══════════════════════════════════════════════════════════════
"""

# ── Identité du logement ──────────────────────────────────────
HOME_NAME = "Mon Appartement"

# ── Serveur Dash ──────────────────────────────────────────────
DASH_HOST  = "0.0.0.0"
DASH_DEBUG = False

# ── Ports des services HomeOS ─────────────────────────────────
# Ce fichier est partagé par les trois services de l'écosystème : chacun lit SON
# port ici. extended_dashboard écoute donc sur EXTENDED_DASHBOARD_PORT.
# Les boutons topbar "◂ DATA BROKER" et "MAIN DASHBOARD ▸" construisent leur URL
# côté client à partir du hostname utilisé pour accéder à extended_dashboard.
# Renseigner *_URL pour forcer une adresse complète (service sur un autre hôte).
DATA_BROKER_PORT        = 8060
DATA_BROKER_URL         = ""   # ex. "http://192.168.1.10:8060/" — laisser vide sinon
MAIN_DASHBOARD_PORT     = 8050
MAIN_DASHBOARD_URL      = ""   # ex. "http://192.168.1.10:8050/" — laisser vide sinon
EXTENDED_DASHBOARD_PORT = 8070   # port d'écoute de CE service
EXTENDED_DASHBOARD_URL  = ""   # ex. "http://192.168.1.10:8070/" — laisser vide sinon

# ── Seuils d'alerte (pour les indicateurs de l'onglet Accueil) ────────────────
ALERT_TEMP_MIN        = 16.0
ALERT_TEMP_MAX        = 27.0
ALERT_PLANT_WATER_MIN = 20

# ── Tarif de l'électricité ────────────────────────────────────────────────────
# Prix du kWh TTC en euros — sert au bouton kWh ⇄ € du panneau "Paramètres
# graphiques" de l'onglet Énergie.
ELECTRICITY_PRICE_KWH = 0.1927

# ── Pièces et capteurs (doit correspondre à data_broker/config.py) ───────────
# Une entrée dont l'id commence par "ext-" (ou "ext_") est un emplacement
# EXTÉRIEUR : elle est exclue des moyennes intérieures de l'accueil et tracée
# comme "extérieur" dans l'onglet Capteurs. Même convention que home_model.
ROOMS = [
    ("salon",   "Salon",   "cyan",   [
        ("salon-temp",  "Température", "21.4°C", "cyan",   "DHT22 · RPi Zero W #1"),
        ("salon-hygro", "Hygrométrie", "58 %",   "yellow", "DHT22 · RPi Zero W #1"),
    ]),
    ("bureau",  "Bureau",  "green",  [
        ("bureau-temp",  "Température", "--°C",  "green",  "DHT22 · RPi Zero W #2"),
        ("bureau-lux",   "Luminosité",  "-- lx", "cyan",   "BH1750 · RPi Zero W #2"),
    ]),
]

# device Zigbee2MQTT → pièce / plante / fenêtre (doit correspondre à data_broker/config.py)
ZIGBEE_DEVICES = {
    # "friendly_name": {"room": "salon", "type": "snzb02p"},
    # "plante-salon":  {"plant": "plante-salon"},
    # "fenetre-salon": {"window": "salon"},
}
