#!/data/data/com.termux/files/usr/bin/sh
set -eu

. "$HOME/.config/sonaris-listen/env.sh"
cd "$SONARIS_LISTEN_PROJECT/listen-server"
"$HOME/sonaris-listen-venv/bin/python" -m app.backup create
sv down sonaris-listen-backup
sv down sonaris-listen
"$HOME/sonaris-listen-venv/bin/pip" install -r "$SONARIS_LISTEN_PROJECT/listen-server/requirements.txt"
"$HOME/sonaris-listen-venv/bin/python" -m app.cli migrate
sv up sonaris-listen
sv up sonaris-listen-backup
printf "Actualización aplicada. La base de datos persistente no se ha movido.\n"
