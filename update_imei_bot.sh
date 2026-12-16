#!/usr/bin/env bash
# Update bot directly from GitHub; keep existing .env and database settings.
set -Eeuo pipefail
APP_DIR="/opt/imei-bot"
SERVICE_NAME="imei-bot"
REPO_RAW="https://raw.githubusercontent.com/run2700/bot2700/main"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Jalankan: curl -fsSL https://raw.githubusercontent.com/run2700/bot2700/main/update_imei_bot.sh | sudo bash"
  exit 1
fi
if [[ ! -f "$APP_DIR/.env" || ! -x "$APP_DIR/venv/bin/python" ]]; then
  echo "Instalasi lama tidak ditemukan di $APP_DIR. Jalankan installer untuk instalasi baru."
  exit 1
fi

command -v curl >/dev/null 2>&1 || { apt-get update && apt-get install -y curl; }
install -d -m 0750 "$APP_DIR"
TMP="$APP_DIR/bot.py.download"
BACKUP="$APP_DIR/bot.py.backup.$(date +%Y%m%d-%H%M%S)"

 echo "[1/5] Mengunduh bot terbaru dari GitHub..."
curl --fail --location --silent --show-error "$REPO_RAW/bot.py" -o "$TMP"
"$APP_DIR/venv/bin/python" -m py_compile "$TMP"

 echo "[2/5] Backup dan pasang file..."
[[ ! -f "$APP_DIR/bot.py" ]] || cp -a "$APP_DIR/bot.py" "$BACKUP"
install -o root -g root -m 0750 "$TMP" "$APP_DIR/bot.py"
rm -f "$TMP"

 echo "[3/5] Memperbarui dependensi Python..."
# OCR fallback for IMEI printed under small/blurred barcodes.
if ! command -v tesseract >/dev/null 2>&1; then
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq tesseract-ocr
fi
"$APP_DIR/venv/bin/pip" install --upgrade \
  "python-telegram-bot>=20,<23" "PyMySQL>=1.1" "python-dotenv>=1.0" \
  "Pillow>=10" "zxing-cpp>=2.2" "cryptography>=42"

 echo "[4/5] Memastikan konfigurasi tambahan tersedia (isi .env lama dipertahankan)..."
"$APP_DIR/venv/bin/python" - <<'PY'
from pathlib import Path
p = Path('/opt/imei-bot/.env')
lines = p.read_text().splitlines()
defaults = {
    'TRACKER_LOG_PATH': '/opt/traccar/logs/tracker-server.log',
    'GPS_ACTIVE_MINUTES': '10',
    'UNWIRED_API_URL': 'https://ap1.unwiredlabs.com/v2/process',
    'TRACCAR_URL': 'https://track.metbwk.my.id/qwe123900',
    'TRACCAR_API_URL': 'https://track.metbwk.my.id/qwe123900/api',
}
for key, value in defaults.items():
    if not any(line.startswith(key + '=') for line in lines):
        lines.append(f'{key}={value}')
if not any(line.startswith('SESSION_FERNET_KEY=') for line in lines):
    import subprocess
    key = subprocess.check_output(['/opt/imei-bot/venv/bin/python', '-c', 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'], text=True).strip()
    lines.append(f'SESSION_FERNET_KEY={key}')
tmp = p.with_suffix('.env.tmp')
tmp.write_text('\n'.join(lines) + '\n')
tmp.chmod(0o600)
tmp.replace(p)
PY
chmod 600 "$APP_DIR/.env"

 echo "[5/5] Restart dan verifikasi service..."
systemctl restart "$SERVICE_NAME"
sleep 3
if systemctl is-active --quiet "$SERVICE_NAME"; then
  echo "UPDATE BERHASIL. Bot imei-bot aktif."
  echo "Backup: ${BACKUP:-tidak ada file sebelumnya}"
  echo "Log: journalctl -u imei-bot -n 50 --no-pager"
else
  echo "Service gagal aktif. Memulihkan file sebelumnya..."
  if [[ -f "$BACKUP" ]]; then
    install -o root -g root -m 0750 "$BACKUP" "$APP_DIR/bot.py"
    systemctl restart "$SERVICE_NAME" || true
  fi
  journalctl -u "$SERVICE_NAME" -n 80 --no-pager || true
  exit 1
fi
