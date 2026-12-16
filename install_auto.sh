#!/usr/bin/env bash
# Fresh install. Existing /opt/imei-bot is never overwritten; use update_imei_bot.sh.
set -Eeuo pipefail
APP_DIR=/opt/imei-bot
SERVICE=imei-bot
REPO_RAW=https://raw.githubusercontent.com/run2700/bot2700/main
[[ $EUID -eq 0 ]] || { echo 'Jalankan dengan sudo/root.'; exit 1; }
if [[ -e "$APP_DIR/.env" ]]; then
  echo "Instalasi lama ditemukan di $APP_DIR. Tidak ada file yang diubah. Gunakan update_imei_bot.sh."; exit 1
fi
command -v curl >/dev/null || { apt-get update; apt-get install -y curl; }
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y python3 python3-venv python3-pip mariadb-client ca-certificates tesseract-ocr
install -d -m 0750 "$APP_DIR"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
curl -fLsS "$REPO_RAW/bot.py" -o "$TMP/bot.py"
curl -fLsS "$REPO_RAW/requirements.txt" -o "$TMP/requirements.txt"
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install --upgrade pip
"$APP_DIR/venv/bin/pip" install -r "$TMP/requirements.txt"
"$APP_DIR/venv/bin/python" -m py_compile "$TMP/bot.py"
echo
echo '=== KONFIGURASI BOT ==='
read -r -s -p 'Token Telegram BotFather: ' BOT_TOKEN; echo
read -r -s -p 'UnwiredLabs API Key (boleh kosong): ' UNWIRED_API_TOKEN; echo
read -r -p 'ID Telegram admin utama (angka): ' ALLOWED_USERS
[[ "$ALLOWED_USERS" =~ ^[0-9]+(,[0-9]+)*$ ]] || { echo 'ID admin harus angka, pisahkan koma.'; exit 1; }
echo
echo '=== KONFIGURASI DATABASE MARIADB/TRACCAR ==='
read -r -p 'DB host [127.0.0.1]: ' DB_HOST; DB_HOST=${DB_HOST:-127.0.0.1}
read -r -p 'DB port [3306]: ' DB_PORT; DB_PORT=${DB_PORT:-3306}
read -r -p 'DB name [tracker]: ' DB_NAME; DB_NAME=${DB_NAME:-tracker}
read -r -p 'DB user: ' DB_USER
read -r -s -p 'DB password: ' DB_PASSWORD; echo
[[ -n "$BOT_TOKEN" && -n "$DB_USER" ]] || { echo 'Token bot dan DB user wajib diisi.'; exit 1; }
[[ "$DB_PORT" =~ ^[0-9]+$ ]] || { echo 'Port harus angka.'; exit 1; }
SESSION_KEY=$("$APP_DIR/venv/bin/python" -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')
umask 077
cat > "$APP_DIR/.env" <<ENV
BOT_TOKEN=$BOT_TOKEN
UNWIRED_API_TOKEN=$UNWIRED_API_TOKEN
UNWIRED_API_URL=https://ap1.unwiredlabs.com/v2/process
ALLOWED_USERS=$ALLOWED_USERS
DB_HOST=$DB_HOST
DB_PORT=$DB_PORT
DB_NAME=$DB_NAME
DB_USER=$DB_USER
DB_PASSWORD=$DB_PASSWORD
LOOKBACK_HOURS=3
TRACKER_LOG_PATH=/opt/traccar/logs/tracker-server.log
GPS_ACTIVE_MINUTES=10
TRACCAR_URL=https://track.metbwk.my.id/qwe123900
TRACCAR_API_URL=https://track.metbwk.my.id/qwe123900/api
SESSION_FERNET_KEY=$SESSION_KEY
ENV
chmod 600 "$APP_DIR/.env"
install -o root -g root -m 0750 "$TMP/bot.py" "$APP_DIR/bot.py"
# Verify DB credentials and required Traccar table before registering service.
set -a; source "$APP_DIR/.env"; set +a
DB_PASSWORD="$DB_PASSWORD" mariadb --connect-timeout=8 -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p"$DB_PASSWORD" "$DB_NAME" -Nse 'SELECT COUNT(*) FROM tc_devices' >/dev/null
cat > "/etc/systemd/system/${SERVICE}.service" <<UNIT
[Unit]
Description=Telegram Traccar IMEI CELL-ID Bot
Wants=network-online.target
After=network-online.target mariadb.service
[Service]
Type=simple
WorkingDirectory=$APP_DIR
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/venv/bin/python $APP_DIR/bot.py
Restart=on-failure
RestartSec=5
User=root
NoNewPrivileges=true
ProtectHome=true
PrivateTmp=true
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now "$SERVICE"
sleep 3
if systemctl is-active --quiet "$SERVICE"; then
  echo 'INSTALASI SELESAI. Cek: systemctl status imei-bot --no-pager'
  echo 'Log: journalctl -u imei-bot -f'
else
  echo 'Bot gagal aktif. Periksa log: journalctl -u imei-bot -n 100 --no-pager'; exit 1
fi
unset BOT_TOKEN UNWIRED_API_TOKEN DB_PASSWORD SESSION_KEY
