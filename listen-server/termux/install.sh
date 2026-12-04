#!/data/data/com.termux/files/usr/bin/sh
# Instala o actualiza Sonaris Listen en Termux. Se puede ejecutar las veces que haga falta:
# conserva la base de datos y la configuración existentes.
set -eu

if [ -z "${PREFIX:-}" ] || ! command -v pkg >/dev/null 2>&1; then
  printf "Este instalador es para Termux. En Linux usa: python run.py\n" >&2
  exit 1
fi

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
TERMUX_DIR="$PROJECT_DIR/listen-server/termux"
CONFIG_DIR="$HOME/.config/sonaris-listen"
ENV_FILE="$CONFIG_DIR/env.sh"
BOOT_FILE="$HOME/.termux/boot/start-sonaris-listen.sh"
export SVDIR="$PREFIX/var/service"
export LOGDIR="$PREFIX/var/log"

# Solo paquetes oficiales ya compilados: no hace falta pip, Rust ni clang.
if ! command -v python >/dev/null 2>&1 || ! command -v sv >/dev/null 2>&1; then
  pkg install -y python termux-services
fi
python -c 'import sqlite3, sys; sys.exit(sys.version_info < (3, 9))' || {
  printf "Se necesita Python 3.9 o posterior con SQLite. Ejecuta: pkg upgrade\n" >&2
  exit 1
}

mkdir -p "$CONFIG_DIR" "$HOME/sonaris-listen-data" "$SVDIR" "$LOGDIR"
chmod 700 "$CONFIG_DIR"
if [ ! -f "$ENV_FILE" ]; then
  {
    printf "export SONARIS_LISTEN_PROJECT='%s'\n" "$PROJECT_DIR"
    printf "export SONARIS_LISTEN_DB='%s'\n" "$HOME/sonaris-listen-data/listen.sqlite3"
    printf "export SONARIS_LISTEN_HOST='0.0.0.0'\n"
    printf "export SONARIS_LISTEN_PORT='8765'\n"
  } > "$ENV_FILE"
else
  # El repositorio pudo moverse desde la instalación anterior.
  sed -i "s|^export SONARIS_LISTEN_PROJECT=.*|export SONARIS_LISTEN_PROJECT='$PROJECT_DIR'|" "$ENV_FILE"
fi
chmod 600 "$ENV_FILE"
. "$ENV_FILE"

cd "$PROJECT_DIR/listen-server"
# Antes de tocar el esquema de una base existente, copia de seguridad.
if [ -s "$SONARIS_LISTEN_DB" ]; then
  python -m app.backup create
fi
python -m app.cli migrate

install_service() {
  name=$1
  mkdir -p "$SVDIR/$name/log"
  cp "$TERMUX_DIR/$2" "$SVDIR/$name/run"
  chmod 700 "$SVDIR/$name/run"
  ln -sf "$PREFIX/share/termux-services/svlogger" "$SVDIR/$name/log/run"
  rm -f "$SVDIR/$name/down"
}
install_service sonaris-listen service-run
install_service sonaris-listen-backup backup-run

cp "$TERMUX_DIR/sonaris-listen" "$PREFIX/bin/sonaris-listen"
chmod 700 "$PREFIX/bin/sonaris-listen"

# Arranque al encender el teléfono (requiere la app Termux:Boot).
if [ ! -f "$BOOT_FILE" ]; then
  mkdir -p "$(dirname -- "$BOOT_FILE")"
  cp "$TERMUX_DIR/boot" "$BOOT_FILE"
  chmod 700 "$BOOT_FILE"
fi

# Arranca el supervisor en esta misma sesión, sin tener que reiniciar Termux.
service-daemon start >/dev/null 2>&1 || true
attempt=0
until sv status sonaris-listen >/dev/null 2>&1; do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 15 ]; then
    printf "\nInstalado. Cierra Termux por completo, vuelve a abrirlo y ejecuta: sonaris-listen pair\n"
    exit 0
  fi
  sleep 1
done
sonaris-listen restart

attempt=0
until sonaris-listen status 2>/dev/null | grep -q 'en marcha'; do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 20 ]; then
    printf "\nEl servidor no responde. Mira el motivo con: sonaris-listen logs\n" >&2
    exit 1
  fi
  sleep 1
done

printf "\nSonaris Listen está en marcha.\n"
printf "Recomendado: desactiva la optimización de batería para Termux en Android.\n"
if [ ! -d "$HOME/storage/shared" ]; then
  printf "Para guardar las copias fuera de Termux ejecuta una vez: termux-setup-storage\n"
fi
sonaris-listen pair
