#!/usr/bin/env python3
"""
HomeOS — tools/import_weather_daily.py
Importe les températures moyennes journalières depuis un fichier texte brut vers
la table `history` d'une base cache.db.

Script STAND-ALONE : aucune dépendance hors stdlib, aucun import HomeOS. Il sert
à remettre les données météo à jour sur une base (autre machine, base recréée,
purge accidentelle) SANS refaire d'appel à l'API OpenMeteo — le fichier texte
produit par tools/fetch_weather_history.py est la source de vérité hors ligne.

Usage :
    python3 import_weather_daily.py <fichier.txt> <cache.db>
    python3 import_weather_daily.py --dry-run <fichier.txt> <cache.db>

Format du fichier texte (celui écrit par fetch_weather_history.py) :
    # lignes de commentaire ignorées
    YYYY-MM-DD<TAB>valeur        (le séparateur peut aussi être ; , ou espaces)

Écriture : INSERT OR REPLACE dans history(name, ts, source, value, unit) avec
  name   = weather_temperature_daily_mean
  ts     = midi LOCAL du jour (même convention que la série enedis_daily)
  source = openmeteo-archive
  unit   = °C
Rejouer l'import est sans effet de bord : la clé primaire (name, ts) est stable.
"""

import argparse
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

SERIES_NAME = "weather_temperature_daily_mean"
SOURCE      = "openmeteo-archive"
UNIT        = "°C"

_SEPARATORS = ("\t", ";", ",")


def parse_line(line: str) -> tuple[date, float] | None:
    """
    "2024-03-07<TAB>12.4" → (date(2024, 3, 7), 12.4).
    Retourne None pour une ligne vide ou de commentaire ; lève ValueError si la
    ligne est renseignée mais illisible (on préfère échouer bruyamment qu'importer
    des trous silencieux).
    """
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    for sep in _SEPARATORS:
        if sep in line:
            parts = line.split(sep)
            break
    else:
        parts = line.split()
    if len(parts) < 2:
        raise ValueError(f"séparateur date/valeur introuvable : {line!r}")
    return date.fromisoformat(parts[0].strip()), float(parts[1].strip().replace(",", "."))


def read_file(path: Path) -> list[tuple[date, float]]:
    """Parse le fichier ligne à ligne. Le numéro de ligne est reporté en cas d'erreur."""
    rows: list[tuple[date, float]] = []
    with open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            try:
                parsed = parse_line(line)
            except ValueError as e:
                raise SystemExit(f"{path}:{lineno} — {e}") from e
            if parsed is not None:
                rows.append(parsed)
    return rows


def noon_ts(d: date) -> float:
    """Midi local du jour — la valeur est une moyenne journalière, pas un instant."""
    return datetime(d.year, d.month, d.day, 12, 0).timestamp()


def import_rows(db_path: Path, rows: list[tuple[date, float]]) -> int:
    """Insère les lignes dans history. Retourne le nombre de lignes écrites."""
    cx = sqlite3.connect(str(db_path))
    try:
        cx.execute("PRAGMA journal_mode=WAL")
        # La table existe déjà sur une base HomeOS ; on la crée pour pouvoir aussi
        # amorcer une base vierge avec le même schéma que modules/data_cache.py.
        cx.execute("""
            CREATE TABLE IF NOT EXISTS history (
                name   TEXT NOT NULL,
                ts     REAL NOT NULL,
                source TEXT DEFAULT '',
                value  TEXT NOT NULL,
                unit   TEXT DEFAULT '',
                PRIMARY KEY (name, ts)
            )
        """)
        cx.execute("CREATE INDEX IF NOT EXISTS idx_history_name_ts ON history(name, ts)")
        with cx:
            cx.executemany(
                "INSERT OR REPLACE INTO history (name, ts, source, value, unit) "
                "VALUES (?, ?, ?, ?, ?)",
                [(SERIES_NAME, noon_ts(d), SOURCE, f"{v:g}", UNIT) for d, v in rows],
            )
        return len(rows)
    finally:
        cx.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Importe des températures moyennes journalières (texte brut) "
                    "dans la table history d'une base cache.db HomeOS.",
    )
    ap.add_argument("txt_path", type=Path, help="fichier texte brut des moyennes journalières")
    ap.add_argument("db_path",  type=Path, help="base SQLite cible (data/cache.db)")
    ap.add_argument("--dry-run", action="store_true",
                    help="parse et résume le fichier sans écrire en base")
    args = ap.parse_args(argv)

    if not args.txt_path.is_file():
        print(f"Fichier introuvable : {args.txt_path}", file=sys.stderr)
        return 1
    if not args.dry_run and not args.db_path.parent.is_dir():
        print(f"Répertoire de la base introuvable : {args.db_path.parent}", file=sys.stderr)
        return 1

    rows = read_file(args.txt_path)
    if not rows:
        print(f"Aucune donnée dans {args.txt_path}", file=sys.stderr)
        return 1

    days = sorted(d for d, _ in rows)
    print(f"{len(rows)} valeur(s) lue(s) — {days[0]} → {days[-1]}")

    if args.dry_run:
        print("--dry-run : rien n'a été écrit.")
        return 0

    written = import_rows(args.db_path, rows)
    print(f"{written} ligne(s) écrite(s) dans {args.db_path} (série {SERIES_NAME})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
