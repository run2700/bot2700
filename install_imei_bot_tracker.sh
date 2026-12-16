#!/usr/bin/env bash
# One-shot installer for the Traccar IMEI lookup Telegram bot.
# Run as root: bash install_imei_bot.sh
set -Eeuo pipefail

APP_DIR="/opt/imei-bot"
SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
SERVICE_NAME="imei-bot"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Jalankan sebagai root: sudo bash $0"
  exit 1
fi
if [[ -f "/opt/imei-bot/.env" ]]; then
  echo "Konfigurasi lama ditemukan. Jangan gunakan installer baru karena dapat mengganti token dan database."
  echo "Gunakan update_imei_bot.sh untuk memperbarui bot tanpa menghapus konfigurasi."
  exit 1
fi

echo "== 1/7 Memasang dependensi sistem =="
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y python3 python3-venv python3-pip mariadb-client ca-certificates

echo "== 2/7 Menyiapkan direktori dan virtualenv =="
install -d -m 0750 "$APP_DIR"
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install --upgrade pip
"$APP_DIR/venv/bin/pip" install "python-telegram-bot>=20,<23" "PyMySQL>=1.1" "python-dotenv>=1.0" "Pillow>=10" "zxing-cpp>=2.2" "cryptography>=42"

echo "== 3/7 Meminta konfigurasi =="
read -r -p "Token BOT Telegram BARU dari BotFather: " BOT_TOKEN
if [[ -z "$BOT_TOKEN" ]]; then echo "Token tidak boleh kosong."; exit 1; fi

read -r -p "ID Telegram pengguna yang diizinkan (angka): " ALLOWED_USERS
if [[ ! "$ALLOWED_USERS" =~ ^[0-9]+(,[0-9]+)*$ ]]; then
  echo "ID harus berupa angka; beberapa ID pisahkan dengan koma."
  exit 1
fi

DB_HOST="127.0.0.1"
DB_PORT="3306"
DB_NAME="tracker"
DB_USER="tracker"
DB_PASSWORD="tracker123456"
echo "Konfigurasi database sudah diisi:"
echo "Host=${DB_HOST} Port=${DB_PORT} Database=${DB_NAME} User=${DB_USER}"
echo "Password database akan disimpan dengan izin file 600."

if [[ ! "$DB_PORT" =~ ^[0-9]+$ ]]; then echo "Port harus angka."; exit 1; fi

echo "== 4/7 Menulis konfigurasi rahasia =="
umask 077
cat > "$APP_DIR/.env" <<EOF
BOT_TOKEN=${BOT_TOKEN}
ALLOWED_USERS=${ALLOWED_USERS}
DB_HOST=${DB_HOST}
DB_PORT=${DB_PORT}
DB_NAME=${DB_NAME}
DB_USER=${DB_USER}
DB_PASSWORD=${DB_PASSWORD}
LOOKBACK_HOURS=3
TRACCAR_URL=https://track.metbwk.my.id/qwe123900
TRACCAR_API_URL=https://track.metbwk.my.id/qwe123900/api
EOF
chmod 600 "$APP_DIR/.env"
SESSION_FERNET_KEY=$("$APP_DIR/venv/bin/python" -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')
printf '\nSESSION_FERNET_KEY=%s\n' "$SESSION_FERNET_KEY" >> "$APP_DIR/.env"
unset BOT_TOKEN DB_PASSWORD SESSION_FERNET_KEY

echo "== 5/7 Membuat program bot =="
install -o root -g root -m 0750 "$SCRIPT_DIR/bot.py" "$APP_DIR/bot.py"
chmod 750 "$APP_DIR/bot.py"

echo "== 6/7 Menguji koneksi MariaDB =="
"$APP_DIR/venv/bin/python" - <<'PY'
import os
from dotenv import load_dotenv
import pymysql
load_dotenv("/opt/imei-bot/.env")
c = pymysql.connect(
    host=os.environ["DB_HOST"],
    port=int(os.environ["DB_PORT"]),
    user=os.environ["DB_USER"],
    password=os.environ["DB_PASSWORD"],
    database=os.environ["DB_NAME"],
    connect_timeout=10,
)
with c.cursor() as cur:
    cur.execute("SELECT COUNT(*) FROM tc_devices")
    print("Koneksi MariaDB OK. Jumlah perangkat:", cur.fetchone()[0])
c.close()
PY

echo "== 7/7 Membuat dan mengaktifkan systemd service =="
cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=Telegram Traccar IMEI CELL ID Bot
Wants=network-online.target
After=network-online.target mariadb.service

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
EnvironmentFile=${APP_DIR}/.env
ExecStart=${APP_DIR}/venv/bin/python ${APP_DIR}/bot.py
Restart=on-failure
RestartSec=5
User=root

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now "$SERVICE_NAME"

echo
echo "INSTALASI SELESAI."
echo "Status: systemctl status ${SERVICE_NAME}"
echo "Log:    journalctl -u ${SERVICE_NAME} -f"
echo "Tes Telegram: /start lalu /cek NOMOR_IMEI"
