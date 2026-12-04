#!/data/data/com.termux/files/usr/bin/sh
set -eu

CONFIG_DIR="$HOME/.config/sonaris-listen"
SERVICE_DIR="$PREFIX/var/service/sonaris-listen-tunnel"
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)

if [ ! -f "$CONFIG_DIR/env.sh" ]; then
  printf "Instala primero Sonaris Listen con install.sh.\n" >&2
  exit 1
fi
if ! command -v cloudflared >/dev/null 2>&1; then
  pkg install -y cloudflared
fi
if [ ! -s "$CONFIG_DIR/tunnel-token" ]; then
  printf "Pega el token del túnel de Cloudflare (no se mostrará): "
  stty -echo
  IFS= read -r TUNNEL_TOKEN || TUNNEL_TOKEN=
  stty echo
  printf '\n'
  [ -n "$TUNNEL_TOKEN" ] || { printf "No se recibió ningún token.\n" >&2; exit 1; }
  (umask 077; printf '%s\n' "$TUNNEL_TOKEN" > "$CONFIG_DIR/tunnel-token")
  unset TUNNEL_TOKEN
fi
chmod 600 "$CONFIG_DIR/tunnel-token"

. "$CONFIG_DIR/env.sh"
PUBLIC_URL=${SONARIS_LISTEN_PUBLIC_URL:-}
if [ -z "$PUBLIC_URL" ]; then
  printf "URL pública del túnel (por ejemplo https://listen.tudominio.net): "
  IFS= read -r PUBLIC_URL || PUBLIC_URL=
fi
case "$PUBLIC_URL" in
  https://*) ;;
  *) printf "La URL pública debe empezar por https://\n" >&2; exit 1 ;;
esac
case "$PUBLIC_URL" in
  *[!A-Za-z0-9:/._-]*) printf "La URL pública contiene caracteres no válidos.\n" >&2; exit 1 ;;
esac

# Con túnel, la API solo escucha en este teléfono.
sed -i '/^export SONARIS_LISTEN_HOST=/d; /^export SONARIS_LISTEN_PUBLIC_URL=/d' "$CONFIG_DIR/env.sh"
printf "export SONARIS_LISTEN_HOST='127.0.0.1'\n" >> "$CONFIG_DIR/env.sh"
printf "export SONARIS_LISTEN_PUBLIC_URL='%s'\n" "$PUBLIC_URL" >> "$CONFIG_DIR/env.sh"

mkdir -p "$SERVICE_DIR/log"
cp "$PROJECT_DIR/listen-server/termux/tunnel-run" "$SERVICE_DIR/run"
chmod 700 "$SERVICE_DIR/run"
ln -sf "$PREFIX/share/termux-services/svlogger" "$SERVICE_DIR/log/run"
printf "Túnel instalado. Aplica los cambios con: sonaris-listen restart\n"
