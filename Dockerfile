# syntax=docker/dockerfile:1
#
# HomeOS extended_dashboard — dashboard d'analyse avancée, lecture seule sur
# data/cache.db. Aucune dépendance système particulière (pas de nmap/VLC/ffmpeg).
# Multi-arch : linux/amd64 (PC Ubuntu 22) et linux/arm64 (RPi 3 avec OS 64-bit)
#
# Build image locale :
#   docker build -t homeos-extended-dashboard .
#
# Lancement :
#   docker run -d --name homeos-extended-dashboard \
#     -p 8070:8070 \
#     -v $(pwd)/config.py:/app/config.py:ro \
#     -v /home/pi/homeos-data:/app/data \
#     homeos-extended-dashboard
#
# IMPORTANT : le volume /app/data doit être LE MÊME répertoire hôte que celui
# monté dans data_broker (et main_dashboard).
#
# Le volume data est monté en LECTURE-ÉCRITURE, et non :ro. Ce n'est pas parce
# que le dashboard modifie les données — il ne fait que lire — mais parce que
# cache.db est en mode WAL : SQLite doit pouvoir écrire les fichiers annexes
# cache.db-wal et cache.db-shm même pour une simple lecture. Avec un montage
# :ro, toute requête échoue sur « attempt to write a readonly database »
# (`immutable=1` lèverait l'erreur mais suppose un fichier figé, ce qui est faux
# tant que data_broker écrit).

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home appuser \
    && mkdir -p data \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8070

# /health : convention du portail homeOS (cf. portal/README.md). Pas de curl
# dans l'image slim : la sonde passe par Python.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8070/health', timeout=4)" || exit 1

CMD ["gunicorn", "app:server", "-b", "0.0.0.0:8070", "-w", "1", "--timeout", "300"]
