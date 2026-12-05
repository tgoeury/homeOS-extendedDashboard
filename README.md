# HomeOS — extended_dashboard

Dashboard web d'**analyse historique** pour une installation domotique auto-hébergée :
températures et hygrométrie pièce par pièce, humidité du sol des plantes, consommation
électrique, trafic DNS et appareils du réseau local. Interface Dash/Plotly, thème sombre,
pensée pour tourner en continu sur un Raspberry Pi et s'afficher sur un écran mural.

C'est le module « exploration des données » de HomeOS : là où le dashboard principal
montre l'instant présent, celui-ci sert à regarder en arrière — records, tendances,
comparaisons intérieur/extérieur, corrélation consommation ↔ météo.

> **Statut** : projet personnel, publié tel quel. Il fonctionne sur mon installation ;
> l'adapter à la vôtre demande de décrire vos pièces et vos capteurs dans `config.py`.

---

## Sommaire

- [Architecture](#architecture)
- [Les cinq onglets](#les-cinq-onglets)
- [Installation](#installation)
- [Configuration](#configuration)
- [Utilisation](#utilisation)
- [Backfill des données météo](#backfill-des-données-météo)
- [Docker](#docker)
- [Intégration continue](#intégration-continue)
- [Structure du code](#structure-du-code)
- [Performances sur Raspberry Pi](#performances-sur-raspberry-pi)
- [Tests](#tests)
- [Vie privée et publication](#vie-privée-et-publication)
- [Limites connues](#limites-connues)

---

## Architecture

HomeOS sépare la **collecte** de l'**affichage**. Trois services indépendants se
partagent une seule base SQLite :

```
   Capteurs Zigbee (MQTT) ─┐
   API Enedis             ─┤
   API OpenMeteo          ─┼──►  data_broker  ──►  data/cache.db
   API NextDNS            ─┤     (le seul à              │
   nmap / NAS Synology    ─┘      sortir du LAN)         │
                                        ┌───────────────┴───────────────┐
                                        ▼                               ▼
                                 main_dashboard              extended_dashboard
                                 (temps réel)                (analyse historique)
                                                                ← ce dépôt
```

Conséquence à retenir : **`extended_dashboard` n'a aucune connexion externe et n'écrit
aucune donnée métier**. Il lit `data/cache.db`. Sans `data_broker` en marche, tous les
graphes restent vides — ce n'est pas un bug.

Seule exception, assumée : le script ponctuel
[`tools/fetch_weather_history.py`](tools/fetch_weather_history.py), lancé à la main,
qui va chercher l'archive météo (voir [plus bas](#backfill-des-données-météo)).

### La base de données

Deux tables dans `cache.db` :

| table     | rôle                                                                   |
|-----------|------------------------------------------------------------------------|
| `cache`   | dernière valeur connue par clé (`sensor.salon.temperature`, `network.dns.countries`, …) |
| `history` | séries temporelles `(name, ts, source, value, unit)`, écriture *on change* + heartbeat 30 min |

Séries lues par ce dashboard : `sensor_<pièce>_temperature|humidity`,
`plant_<id>_soil_moisture`, `weather_temperature|humidity|…`,
`weather_temperature_daily_mean`, `enedis_daily`, `network_devices_count`,
`network_dns_total|blocked|rate` et leurs déclinaisons `_dev_<id>` par appareil.

---

## Les cinq onglets

### 🏠 Accueil
Quatre indicateurs sur 24 h (température et hygrométrie intérieures moyennes, plantes
sous le seuil d'arrosage, appareils LAN) avec comparaison à la veille ; records absolus
de température par pièce ; état de fraîcheur de chaque source de données, pour repérer
d'un coup d'œil un collecteur en panne.

### 🌡 Capteurs
- **Données récentes** — courbes température/humidité sur une plage horaire choisie,
  filtrables par pièce et par zone extérieure, avec la météo OpenMeteo en référence.
- **Historique** — chandeliers journaliers (ouverture/clôture/min/max). Les
  chandeliers extérieurs sont tracés **en arrière-plan et atténués**, les intérieurs
  par-dessus : on lit d'un regard l'écart dedans/dehors. Le survol donne
  **Min / Moyenne / Max** du jour.
- Dernier relevé de chaque capteur, intérieur et extérieur séparés.

### 🌱 Plantes
Humidité du sol sur 30 jours par plante et dernier relevé, colorié selon le seuil
`ALERT_PLANT_WATER_MIN`.

### ⚡ Énergie
Consommation Enedis par jour, mois et année. Barres colorées par rapport au 75ᵉ centile
de la période affichée (rouge au-dessus, bleu en dessous, vert pour la période en cours).

Un panneau **Paramètres graphiques** en tête d'onglet agit sur les trois graphes :

- **Bouton kWh ⇄ €** — convertit les barres au tarif `ELECTRICITY_PRICE_KWH`.
- **Superposer la température moyenne extérieure** — trace la température moyenne
  (jour / mois / année selon le graphe) sur un second axe à droite. C'est ce qui rend
  lisible le lien chauffage ↔ météo. Les trous météo restent des trous : la courbe
  n'est pas raccordée artificiellement.

### ⬡ Réseau
Cinq graphiques empilés : total des requêtes DNS, requêtes bloquées, taux de blocage,
appareils LAN détectés, puis une **carte mondiale** du volume DNS par pays de
destination (survol = nombre de requêtes). Suivent la liste des appareils vus par nmap
et l'état du NAS.

Un sélecteur **Portée DNS** bascule les métriques DNS entre le profil NextDNS entier et
un appareil précis — l'API NextDNS expose les mêmes compteurs filtrés par `device`.
« Appareils LAN détectés » vient de nmap et reste global quelle que soit la portée.

> La carte montre les pays **de destination** du trafic, pas sa provenance : l'API
> NextDNS ne fournit que la destination, et ne croise pas `status=blocked` avec les pays.

---

## Installation

Prérequis : Python 3.10+ (testé sur 3.10 et 3.12), et une base `cache.db` alimentée par
`data_broker`.

```bash
git clone <url-du-dépôt> extended_dashboard
cd extended_dashboard

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp config.example.py config.py
$EDITOR config.py          # décrire vos pièces et vos capteurs

python app.py              # http://<hôte>:8070
```

Trois dépendances seulement : `dash`, `plotly`, `gunicorn`.

`data/` doit pointer sur le répertoire contenant `cache.db` — le même que celui utilisé
par `data_broker`. Un lien symbolique convient (`ln -s /chemin/partagé/data data`).

---

## Configuration

Tout est dans `config.py`, copié depuis `config.example.py`. **`config.py` n'est jamais
versionné** (voir [Vie privée](#vie-privée-et-publication)).

| Clé | Rôle |
|-----|------|
| `HOME_NAME` | nom affiché dans la barre du haut |
| `DASH_HOST`, `DASH_DEBUG` | interface d'écoute, mode debug Dash |
| `DATA_BROKER_PORT`, `MAIN_DASHBOARD_PORT`, `EXTENDED_DASHBOARD_PORT` | ports des trois services |
| `*_URL` | à renseigner seulement si un service tourne sur un autre hôte |
| `ALERT_*` | seuils des indicateurs de l'accueil |
| `ELECTRICITY_PRICE_KWH` | prix du kWh TTC, pour la bascule kWh ⇄ € |
| `ROOMS` | pièces et capteurs — voir ci-dessous |
| `ZIGBEE_DEVICES` | `friendly_name` Zigbee2MQTT → pièce / plante / fenêtre |

Ce fichier est **partagé par les trois services** : chacun y lit son propre port.
`extended_dashboard` écoute sur `EXTENDED_DASHBOARD_PORT`.

### Pièces intérieures et extérieures

Une pièce dont l'identifiant commence par `ext-` ou `ext_` est un emplacement
**extérieur** : exclue des moyennes intérieures de l'accueil, et tracée comme
« extérieur » dans l'onglet Capteurs. C'est la seule convention à connaître.

```python
ROOMS = [
    ("salon", "Salon", "cyan", [
        ("salon-temp",  "Température", "--°C", "cyan", "SNZB-02P · Zigbee2MQTT"),
        ("salon-hygro", "Hygrométrie", "-- %", "cyan", "SNZB-02P · Zigbee2MQTT"),
    ]),
    ("ext-terrasse", "Terrasse", "cyan_dim", [
        ("ext-terrasse-temp", "Température", "--°C", "cyan_dim", "SNZB-02P · Zigbee2MQTT"),
    ]),
]
```

`ROOMS` et `ZIGBEE_DEVICES` doivent correspondre à ceux de `data_broker/config.py` :
c'est lui qui nomme les séries écrites en base.

---

## Utilisation

```bash
python app.py                              # serveur de développement Dash
gunicorn app:server -b 0.0.0.0:8070 -w 1   # production (un seul worker, cf. plus bas)
HOMEOS_LOG_LEVEL=DEBUG python app.py       # logs verbeux
```

**Un seul worker gunicorn.** Chaque worker ouvre sa propre connexion SQLite et son
propre cache mémoire ; au-delà d'un worker, le gain est nul pour un dashboard familial
et l'empreinte mémoire double.

Les pages restent toutes dans le DOM (`display: none`) et un `dcc.Interval` rafraîchit
toutes les 30 s. Chaque callback commence donc par vérifier l'onglet actif et lève
`PreventUpdate` s'il est masqué : rien n'est calculé pour une page invisible.

---

## Backfill des données météo

La série météo temps réel ne commence qu'à la mise en service de `data_broker`, alors
que l'historique Enedis peut remonter à plusieurs années. Sans rien faire, la courbe de
température superposée dans l'onglet Énergie ne couvrirait qu'une fraction des barres.

Deux scripts autonomes règlent la question.

### 1. Télécharger les jours manquants

```bash
python3 tools/fetch_weather_history.py --dry-run   # ce qui serait téléchargé
python3 tools/fetch_weather_history.py             # comble les trous
```

Interroge l'API **archive** OpenMeteo (réanalyse ERA5, sans clé) et écrit les moyennes
journalières à deux endroits :

1. la table `history` de `cache.db`, série `weather_temperature_daily_mean` ;
2. un fichier texte brut, `data/weather_daily_mean.txt`.

Par défaut il ne demande **que les jours absents** de la base — ni ceux déjà couverts par
la série temps réel, ni ceux déjà importés. La plage par défaut va du premier jour de
consommation Enedis au dernier jour publié par l'archive (≈ J-6). Les coordonnées sont
lues dans `data_broker/config.py`, ou passées en `--lat/--lon`.

### 2. Réinjecter sans rappeler l'API

```bash
python3 tools/import_weather_daily.py data/weather_daily_mean.txt data/cache.db
```

Script **stand-alone, un seul fichier, stdlib uniquement**, deux arguments : le fichier
texte et la base. C'est la voie à emprunter pour remettre les données météo à jour sur
une autre machine, une base recréée ou après une purge — sans consommer de requêtes API.
Le fichier texte est la source de vérité hors ligne :

```
# HomeOS — températures moyennes journalières extérieures
# format : YYYY-MM-DD<TAB>valeur
2023-06-17	21.2
2023-06-18	22.1
```

Rejouer l'import est sans effet de bord : la clé primaire `(name, ts)` est stable.
`--dry-run` valide le fichier sans écrire.

Cette série est exclue de la purge automatique des 90 jours (comme `enedis_daily`) :
la retélécharger coûterait des appels API.

---

## Docker

Une image multi-arch (`linux/amd64`, `linux/arm64`) est publiée automatiquement sur
GitHub Container Registry à chaque push — voir [Intégration continue](#intégration-continue) :

```bash
docker run -d --name homeos-extended-dashboard \
  -p 8070:8070 \
  -v $(pwd)/config.py:/app/config.py:ro \
  -v /chemin/partagé/homeos-data:/app/data \
  ghcr.io/<utilisateur>/<dépôt>:latest
```

Ou construite localement :

```bash
docker build -t homeos-extended-dashboard .
```

Aucune dépendance système. `config.py` et le contenu de `data/` sont exclus de l'image
par [`.dockerignore`](.dockerignore) : ils se montent au lancement.

**Droits sur le volume `data`.** Le conteneur tourne en `appuser` (uid 1000) : le
répertoire hôte doit lui être accessible en écriture. Si l'hôte utilise un autre uid,
soit on aligne le propriétaire (`chown 1000:1000 /chemin/partagé/homeos-data`), soit on
lance avec `--user "$(id -u):$(id -g)"`. Sans quoi le dashboard démarre mais reste vide,
avec un `DataCache: schéma non créé` dans les logs.

⚠️ **Le volume `data` se monte en lecture-écriture, pas en `:ro`.** Non parce que le
dashboard modifierait les données — il ne fait que lire — mais parce que `cache.db` est
en mode WAL : SQLite doit pouvoir écrire `cache.db-wal` et `cache.db-shm` même pour une
simple lecture. Avec `:ro`, toute requête échoue sur *attempt to write a readonly
database*. (L'option `immutable=1` contournerait l'erreur mais suppose un fichier figé,
ce qui est faux tant que `data_broker` écrit.)

---

## Intégration continue

[`.github/workflows/docker.yml`](.github/workflows/docker.yml) construit et publie
l'image. **Aucun secret à configurer** : `GITHUB_TOKEN` suffit pour `ghcr.io`.

| Événement | Effet |
|-----------|-------|
| push sur `main`/`master` | publie `:latest` et `:<sha court>` |
| tag `v1.2.3` | publie `:1.2.3`, `:1.2`, `:1` et `:latest` |
| pull request | construit les deux architectures et teste, **sans publier** |
| `workflow_dispatch` | comme un push |

Deux jobs, le second dépendant du premier :

1. **`pytest`** — la suite complète, plus une seconde passe sous `Asia/Kolkata` et
   `Australia/Lord_Howe` (le runner est en UTC, ces fuseaux couvrent les décalages non
   entiers). `config.py` est recréé depuis le modèle, puisqu'il n'est pas versionné.
2. **`build & push`** — QEMU + Buildx, puis dans l'ordre :
   - build `amd64` chargé localement, pour pouvoir **lancer** l'image ;
   - **test de démarrage** : gunicorn doit répondre 200, la page doit contenir le
     titre `HomeOS Extended v…` (preuve que `config.py` a été lu et le layout
     construit), et le démarrage doit être **exempt de WARNING/ERROR** — sans quoi une
     base inaccessible passerait inaperçue et le dashboard serait vide ;
   - **contrôle de fuite** : `config.py` absent de l'image et `/app/data` vide ;
   - build multi-arch final et publication.

Le cache Buildx (`type=gha`) est partagé entre les deux builds : la variante `amd64`
n'est pas reconstruite pour la publication.

Le premier push crée un paquet **privé**. Le rendre public se fait une fois, dans
*Settings → Packages* du dépôt.

Pour un Raspberry Pi en OS 32 bits (Raspberry Pi OS armhf), ajouter `linux/arm/v7` à la
variable `PLATFORMS` en tête de workflow — au prix d'un build QEMU supplémentaire.

---

## Structure du code

```
app.py                        entrée Dash + WSGI (app:server)
config.example.py             modèle de configuration à copier
modules/
  ext_layout.py               arborescence des composants : topbar, nav, 5 pages
  ext_callbacks.py            tous les @callback + constructeurs de figures Plotly
  ext_data.py                 couche d'accès aux données + agrégations pures
  data_cache.py               accès SQLite (partagé avec les autres services HomeOS)
  theme.py                    thème : réexporte la charte + constantes propres
  homeos_theme.py             charte graphique homeOS (copie gérée par sync.py)
  geo_iso.py                  table ISO-2 → ISO-3 pour la choroplèthe
assets/00-homeos-*.css        charte graphique homeOS (jetons + socle), polices dans fonts/
assets/cyberpunk.css          composants propres (chargé après la charte)
homeos-theme.lock.json        version et empreintes de la copie de la charte
.github/workflows/docker.yml  CI : tests, build multi-arch, publication sur ghcr.io
tools/
  fetch_weather_history.py    backfill météo (le seul script à sortir du LAN)
  import_weather_daily.py     import texte → base, stand-alone
tests/                        pytest
```

Deux principes utiles à connaître avant de modifier :

**`ext_data.py` sépare le pur du sale.** Les fonctions d'agrégation
(`aggregate_daily_ohlc`, `rollup_monthly`, `mean_yearly`…) ne font aucune I/O et se
testent avec des données synthétiques ; les fonctions de lecture sont de fines
enveloppes autour de `data_cache`. Les tests portent surtout sur les premières.

**Les figures Plotly sont des `dict` bruts**, pas des `go.Figure`. Dash sérialise en
JSON de toute façon ; passer par la validation de schéma Plotly serait un surcoût pur à
chaque rafraîchissement, et il y en a un toutes les 30 s.

---

## Performances sur Raspberry Pi

La cible est un RPi 3 (4 cœurs 1,2 GHz, 1 Go de RAM, base sur microSD), donc chaque
lecture compte. Mesures sur PC de développement, base de 51 Mo, ~700 000 lignes
d'historique — un RPi 3 est plusieurs fois plus lent, les rapports restent valables :

| callback              | avant   | après  |
|-----------------------|---------|--------|
| Accueil               | 286 ms  | 99 ms  |
| Capteurs — historique | 754 ms  | 213 ms |
| Capteurs — derniers relevés | 493 ms | 2 ms |
| Réseau                | 1,6 ms  | 2,8 ms *(3 graphes de plus)* |

Ce qui a compté, par ordre d'importance :

1. **Ne jamais lire une série entière pour un seul point.** `read_history(name)[-1]`
   rapatriait 107 000 lignes pour afficher un dernier relevé.
   `read_history_latest()` fait `ORDER BY ts DESC LIMIT 1` : 300 ms → 0,01 ms.
2. **Filtrer et convertir dans SQLite, pas en Python.** `read_series()` renvoie
   directement des `(ts, float)` avec les deux bornes de temps dans la clause `WHERE`.
   Un garde-fou `GLOB` écarte les valeurs non numériques avant le `CAST`, sans quoi
   SQLite convertirait `"True"` en `0.0`.
3. **Agréger les extrema en SQL.** Les records de l'accueil passent par
   `series_extremes()` (`MIN`/`MAX` + extension *bare column* pour récupérer le `ts`)
   au lieu de transférer toute la série de chaque pièce.
4. **Un appel `datetime` par jour, pas par point.** `aggregate_daily_ohlc()` balaie les
   points triés et ne convertit un timestamp qu'au franchissement d'un jour : 400 000
   appels `fromtimestamp` en moins pour un mois de chandeliers. Les bornes de jour sont
   calculées avec `datetime`, donc justes les jours de changement d'heure.
5. **Index couvrant `(name, ts, value)`.** Les lectures de graphes sont toutes de la
   forme « valeurs d'une série sur une fenêtre de temps » ; avec le seul index
   `(name, ts)`, SQLite allait chercher `value` ligne par ligne dans la table, autant
   d'accès aléatoires — ce qui domine le coût sur microSD. Coût : ~25 % de taille de
   base en plus. Pour revenir en arrière :
   `DROP INDEX idx_history_name_ts_value;`

Deux pistes **mesurées et écartées**, pour éviter de refaire le chemin : calculer les
chandeliers en SQL (`GROUP BY` sur le jour) est *plus lent* que le transfert brut suivi
d'une agrégation Python (235 ms contre 170 ms), et la variante à fonctions de fenêtre
pour obtenir ouverture/clôture est catastrophique (1 030 ms). Le coût réel est le
balayage des lignes, pas le transfert.

Le levier restant n'est pas dans ce dépôt : certains capteurs écrivent beaucoup trop
(79 000 points en 30 jours pour une hygrométrie, contre 2 000 pour une autre pièce). Un
seuil de variation minimale côté `data_broker` réduirait le volume d'un ordre de
grandeur.

---

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

97 tests, sans réseau ni base réelle : les agrégations tournent sur des données
synthétiques, les lectures sur une `DataCache` temporaire (`tmp_path`).

Les tests de regroupement journalier sont indépendants du fuseau de la machine —
vérifiés sous `UTC`, `America/New_York`, `Asia/Kolkata`, `Australia/Lord_Howe` et
`Pacific/Chatham` (décalages à la demi-heure et au quart d'heure inclus) :

```bash
TZ=UTC pytest tests/test_ext_data.py
```

---

## Vie privée et publication

Ce dépôt décrit un logement réel. Ce qui **ne doit jamais être commité** est listé dans
[`.gitignore`](.gitignore) :

- **`config.py`** — nom du logement, liste des pièces, `friendly_name` des appareils
  Zigbee. Partir de `config.example.py`, qui ne contient que des exemples génériques.
- **`data/`** — `cache.db` (tout l'historique : températures, consommation électrique,
  appareils du LAN) et `weather_daily_mean.txt`, dont le contenu trahit la localisation.
  Le motif est présent sous les deux formes (`data` et `data/`) car dans un déploiement
  où `data` est un lien symbolique vers un répertoire partagé, git committerait le lien
  — donc un chemin absolu contenant le nom d'utilisateur.

Aucune coordonnée géographique n'est codée en dur dans le code versionné :
`fetch_weather_history.py` lit la position dans `data_broker/config.py` ou l'attend en
argument, et s'arrête avec un message clair si elle manque.

Si vous publiez l'écosystème complet, **vérifiez aussi `data_broker/config.py`** : il
contient la clé d'API NextDNS, les identifiants Enedis et les coordonnées GPS du
logement, en clair.

---

## Limites connues

- **Historique DNS par appareil** — la collecte par appareil est récente : un graphe vide
  pour un appareil signifie « pas encore d'historique », pas « aucun trafic ». Le message
  sous le sélecteur de portée le rappelle.
- **Total des requêtes DNS avant collecte** — pour la période antérieure à la
  journalisation de `network_dns_total`, le total est *reconstruit*
  (`bloquées ÷ taux`), avec le taux lu en escalier. Les points où le taux est nul sont
  écartés, le total y étant indéterminé — la courbe peut donc démarrer plus tard que les
  autres.
- **Moyennes annuelles de température** — moyenne non pondérée des jours disponibles :
  une année partiellement couverte (la première, la courante) n'est pas comparable aux
  autres.
- **Duplication entre services** — `data_cache.py` est recopié dans les
  trois services HomeOS, et la table ISO-2 → ISO-3 existe aussi dans `main_dashboard`.
  Ces fichiers gagneraient à devenir un paquet partagé ; en l'état, toute modification
  doit être répercutée à la main. (Le style, lui, vient de la charte homeOS commune,
  `SmartHome/[prod] homeos_theme`, propagée par son `sync.py`.)
- **Carte mondiale** — pays de *destination* du trafic DNS, et non de provenance
  (limite de l'API NextDNS), et volume total, pas seulement les requêtes bloquées.
