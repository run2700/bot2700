#!/usr/bin/env bash
# One-shot installer for the Traccar IMEI lookup Telegram bot.
# Run as root: bash install_imei_bot.sh
set -Eeuo pipefail

APP_DIR="/opt/imei-bot"
SERVICE_NAME="imei-bot"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Jalankan sebagai root: sudo bash $0"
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
"$APP_DIR/venv/bin/pip" install "python-telegram-bot>=20,<23" "PyMySQL>=1.1" "python-dotenv>=1.0"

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
EOF
chmod 600 "$APP_DIR/.env"
unset BOT_TOKEN DB_PASSWORD

echo "== 5/7 Membuat program bot =="
cat > "$APP_DIR/bot.py" <<'PY'
import logging
import os
import re
import asyncio
from datetime import datetime

import pymysql
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

load_dotenv("/opt/imei-bot/.env")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("imei-bot")

TOKEN = os.environ["BOT_TOKEN"]
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.environ["DB_USER"],
    "password": os.environ["DB_PASSWORD"],
    "database": os.getenv("DB_NAME", "tracker"),
    "connect_timeout": 10,
    "read_timeout": 15,
    "write_timeout": 15,
    "cursorclass": pymysql.cursors.DictCursor,
}
ALLOWED_USERS = {
    int(x.strip()) for x in os.getenv("ALLOWED_USERS", "").split(",") if x.strip()
}
LOOKBACK_HOURS = max(1, min(int(os.getenv("LOOKBACK_HOURS", "3")), 168))

SQL = """
SELECT
    d.uniqueid AS imei,
    p.fixtime,
    JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].cellId')) AS cell_id,
    JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].locationAreaCode')) AS lac,
    JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].mobileCountryCode')) AS mcc,
    JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].mobileNetworkCode')) AS mnc,
    JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].signalStrength')) AS signal_strength
FROM tc_devices d
JOIN tc_positions p ON p.deviceid = d.id
WHERE d.uniqueid = %s
  AND p.fixtime >= NOW() - INTERVAL %s HOUR
  AND p.fixtime <= NOW()
  AND p.network IS NOT NULL
  AND JSON_EXTRACT(p.network, '$.cellTowers[0].cellId') IS NOT NULL
  AND JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].cellId')) NOT IN ('0', 'null', '')
ORDER BY p.fixtime DESC
LIMIT 10
"""

def lookup(imei: str):
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(SQL, (imei, LOOKBACK_HOURS))
            return cur.fetchall()
    finally:
        conn.close()

def authorized(update: Update) -> bool:
    return bool(update.effective_user and update.effective_user.id in ALLOWED_USERS)

async def deny(update: Update):
    if update.effective_message:
        await update.effective_message.reply_text("Akses ditolak. Bot ini dibatasi untuk pengguna yang diizinkan.")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    await update.effective_message.reply_text(
        "IMEI / CELL ID Traccar Bot\n\n"
        "Perintah:\n"
        "/cek 865167042839820\n"
        "/help\n\n"
        f"Pencarian mencakup {LOOKBACK_HOURS} jam terakhir."
    )

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    await update.effective_message.reply_text(
        "Gunakan: /cek NOMOR_IMEI\n"
        "Contoh: /cek 865167042839820\n\n"
        "Bot menampilkan hingga 10 catatan terbaru dengan CELL ID valid."
    )

async def cek(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    if not context.args:
        await update.effective_message.reply_text("Format: /cek NOMOR_IMEI")
        return
    imei = context.args[0].strip()
    if not re.fullmatch(r"\d{14,16}", imei):
        await update.effective_message.reply_text("IMEI harus 14–16 digit angka.")
        return
    msg = await update.effective_message.reply_text(f"Mencari IMEI {imei}...")
    try:
        rows = await asyncio.to_thread(lookup, imei)
        if not rows:
            await msg.edit_text(
                f"Tidak ada CELL ID valid untuk IMEI {imei} "
                f"dalam {LOOKBACK_HOURS} jam terakhir."
            )
            return
        chunks = []
        for i, row in enumerate(rows, 1):
            def val(k):
                v = row.get(k)
                return "Tidak tersedia" if v is None else str(v)
            chunks.append(
                f"CATATAN {i}\n"
                f"IMEI: {val('imei')}\n"
                f"Waktu: {val('fixtime')}\n"
                f"CELL ID: {val('cell_id')}\n"
                f"LAC: {val('lac')}\n"
                f"MCC: {val('mcc')}\n"
                f"MNC: {val('mnc')}\n"
                f"Signal: {val('signal_strength')} dBm"
            )
        result = "\n\n──────────────\n\n".join(chunks)
        # Telegram message limit is 4096 characters.
        await msg.edit_text(result[:4000])
    except Exception:
        log.exception("Lookup gagal")
        await msg.edit_text("Gagal mengambil data. Periksa koneksi database dan log service.")

def main():
    if not ALLOWED_USERS:
        raise RuntimeError("ALLOWED_USERS kosong; isi ID Telegram yang diizinkan.")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("cek", cek))
    log.info("Bot mulai polling.")
    app.run_polling()

if __name__ == "__main__":
    main()
PY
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
