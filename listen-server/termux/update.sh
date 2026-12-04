#!/data/data/com.termux/files/usr/bin/sh
set -eu

. "$HOME/.config/sonaris-listen/env.sh"
cd "$SONARIS_LISTEN_PROJECT"
git pull --ff-only
# El instalador hace la copia previa, migra y reinicia; la base no se mueve.
exec sh "$SONARIS_LISTEN_PROJECT/listen-server/termux/install.sh"
