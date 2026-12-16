#!/usr/bin/env bash
# Safe in-place update: retains .env and SQLite user/session database.
set -Eeuo pipefail
APP_DIR=/opt/imei-bot
SERVICE=imei-bot
REPO_RAW=https://raw.githubusercontent.com/run2700/bot2700/main
[[ $EUID -eq 0 ]] || { echo 'Gunakan sudo/root.'; exit 1; }
[[ -f "$APP_DIR/.env" && -x "$APP_DIR/venv/bin/python" ]] || { echo 'Instalasi lama tidak ditemukan; jalankan install_auto.sh.'; exit 1; }
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
curl -fLsS "$REPO_RAW/bot.py" -o "$TMP/bot.py"
curl -fLsS "$REPO_RAW/requirements.txt" -o "$TMP/requirements.txt"
"$APP_DIR/venv/bin/python" -m py_compile "$TMP/bot.py"
"$APP_DIR/venv/bin/pip" install --upgrade -r "$TMP/requirements.txt"
BACKUP="$APP_DIR/bot.py.backup.$(date +%Y%m%d-%H%M%S)"
cp -a "$APP_DIR/bot.py" "$BACKUP"
install -o root -g root -m 0750 "$TMP/bot.py" "$APP_DIR/bot.py"
chmod 600 "$APP_DIR/.env"
# API root is derived from TRACCAR_URL; the bot obtains the gate cookie before every API call.
if ! grep -q '^TRACCAR_URL=' "$APP_DIR/.env"; then echo 'TRACCAR_URL=https://track.metbwk.my.id/qwe123900' >> "$APP_DIR/.env"; fi
if ! grep -q '^TRACCAR_GATE_PATH=' "$APP_DIR/.env"; then echo 'TRACCAR_GATE_PATH=/qwe123900' >> "$APP_DIR/.env"; fi
if ! grep -q '^SESSION_FERNET_KEY=' "$APP_DIR/.env"; then
  KEY=$("$APP_DIR/venv/bin/python" -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')
  echo "SESSION_FERNET_KEY=$KEY" >> "$APP_DIR/.env"
fi
systemctl restart "$SERVICE"; sleep 3
if systemctl is-active --quiet "$SERVICE"; then echo "UPDATE BERHASIL. Backup: $BACKUP"; else cp -a "$BACKUP" "$APP_DIR/bot.py"; systemctl restart "$SERVICE" || true; journalctl -u "$SERVICE" -n 80 --no-pager; exit 1; fi
