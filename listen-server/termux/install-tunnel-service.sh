#!/data/data/com.termux/files/usr/bin/sh
set -eu

CONFIG_DIR="$HOME/.config/sonaris-listen"
SERVICE_DIR="$PREFIX/var/service/sonaris-listen-tunnel"
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)

if ! command -v cloudflared >/dev/null 2>&1; then
  printf "Instala cloudflared primero con: pkg install cloudflared\n" >&2
  exit 1
fi
if [ ! -s "$CONFIG_DIR/tunnel-token" ]; then
  printf "Guarda el token del túnel en %s/tunnel-token antes de continuar.\n" "$CONFIG_DIR" >&2
  exit 1
fi
chmod 700 "$CONFIG_DIR"
chmod 600 "$CONFIG_DIR/tunnel-token"
if [ ! -f "$CONFIG_DIR/env.sh" ]; then
  printf "No se encontró la configuración: %s/env.sh\n" "$CONFIG_DIR" >&2
  exit 1
fi

. "$CONFIG_DIR/env.sh"
if [ "${SONARIS_LISTEN_HOST:-}" != "127.0.0.1" ]; then
  printf "Para usar el túnel, configura SONARIS_LISTEN_HOST='127.0.0.1' en %s/env.sh y reinicia la API.\n" "$CONFIG_DIR" >&2
  exit 1
fi

mkdir -p "$SERVICE_DIR"
cp "$PROJECT_DIR/listen-server/termux/tunnel-run" "$SERVICE_DIR/run"
chmod 700 "$SERVICE_DIR/run"
printf "Servicio del túnel instalado. Inícialo con: sv up sonaris-listen-tunnel\n"
