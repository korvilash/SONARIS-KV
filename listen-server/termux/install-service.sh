#!/data/data/com.termux/files/usr/bin/sh
set -eu

SERVICE_NAME=sonaris-listen
SERVICE_DIR="$PREFIX/var/service/$SERVICE_NAME"
BACKUP_DIR="$PREFIX/var/service/sonaris-listen-backup"
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
CONFIG_DIR="$HOME/.config/sonaris-listen"
PYTHON="$HOME/sonaris-listen-venv/bin/python"

if [ ! -x "$PYTHON" ]; then
  printf "No se encontró %s. Crea el entorno virtual e instala requirements.txt antes de continuar.\n" "$PYTHON" >&2
  exit 1
fi

if ! "$PYTHON" -c 'import alembic, fastapi, sqlalchemy, uvicorn'; then
  printf "Faltan dependencias de Sonaris Listen. Instala listen-server/requirements.txt antes de continuar.\n" >&2
  exit 1
fi

mkdir -p "$SERVICE_DIR" "$BACKUP_DIR" "$CONFIG_DIR" "$HOME/sonaris-listen-data"
if [ ! -f "$CONFIG_DIR/env.sh" ]; then
  printf "export SONARIS_LISTEN_PROJECT='%s'\n" "$PROJECT_DIR" > "$CONFIG_DIR/env.sh"
  printf "export SONARIS_LISTEN_DB='%s'\n" "$HOME/sonaris-listen-data/listen.sqlite3" >> "$CONFIG_DIR/env.sh"
  printf "export SONARIS_LISTEN_HOST='0.0.0.0'\n" >> "$CONFIG_DIR/env.sh"
  printf "export SONARIS_LISTEN_PORT='8765'\n" >> "$CONFIG_DIR/env.sh"
  printf "export SONARIS_LISTEN_CORS_ORIGINS='http://localhost:8000,http://127.0.0.1:38765,null'\n" >> "$CONFIG_DIR/env.sh"
  chmod 600 "$CONFIG_DIR/env.sh"
fi

cp "$PROJECT_DIR/listen-server/termux/service-run" "$SERVICE_DIR/run"
chmod 700 "$SERVICE_DIR/run"
cp "$PROJECT_DIR/listen-server/termux/backup-run" "$BACKUP_DIR/run"
chmod 700 "$BACKUP_DIR/run"
printf "Servicios instalados. Edita %s para limitar CORS y configurar el servidor.\n" "$CONFIG_DIR/env.sh"
printf "Inicia API y backup diario con: sv up %s && sv up sonaris-listen-backup\n" "$SERVICE_NAME"
