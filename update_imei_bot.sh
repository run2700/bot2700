#!/usr/bin/env bash
set -Eeuo pipefail
APP_DIR="/opt/imei-bot"
SERVICE_NAME="imei-bot"
SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"

if [[ "$EUID" -ne 0 ]]; then
  echo "Jalankan sebagai root: sudo bash $0"
  exit 1
fi
if [[ ! -f "$APP_DIR/.env" ]]; then
  echo "File $APP_DIR/.env tidak ditemukan. Pastikan bot lama sudah terpasang."
  exit 1
fi
if [[ ! -x "$APP_DIR/venv/bin/python" ]]; then
  echo "Virtualenv bot tidak ditemukan: $APP_DIR/venv"
  exit 1
fi

install -d -m 0750 "$APP_DIR"
if [[ -f "$APP_DIR/bot.py" ]]; then
  cp -a "$APP_DIR/bot.py" "$APP_DIR/bot.py.backup.$(date +%Y%m%d-%H%M%S)"
fi
install -o root -g root -m 0750 "$SCRIPT_DIR/bot.py" "$APP_DIR/bot.py"

# Barcode decoding dependencies for Telegram photo input.
"$APP_DIR/venv/bin/pip" install "Pillow>=10" "zxing-cpp>=2.2"

read -r -s -p "Token API lokasi BTS baru (kosongkan untuk tetap memakai token yang tersimpan): " API_TOKEN
echo
if [[ -n "$API_TOKEN" ]]; then
  API_TOKEN="$API_TOKEN" "$APP_DIR/venv/bin/python" - <<'PY'
import os
from pathlib import Path
p = Path('/opt/imei-bot/.env')
lines = p.read_text().splitlines() if p.exists() else []
key = 'UNWIRED_API_TOKEN'
value = os.environ['API_TOKEN']
new = []
found = False
for line in lines:
    if line.startswith(key + '='):
        new.append(key + '=' + value)
        found = True
    else:
        new.append(line)
if not found:
    new.append(key + '=' + value)
tmp = p.with_suffix('.env.tmp')
tmp.write_text('\n'.join(new) + '\n')
tmp.chmod(0o600)
tmp.replace(p)
PY
  unset API_TOKEN
fi


"$APP_DIR/venv/bin/python" - <<'PY'
from pathlib import Path
p = Path('/opt/imei-bot/.env')
lines = p.read_text().splitlines() if p.exists() else []
defaults = {
    'TRACKER_LOG_PATH': '/opt/traccar/logs/tracker-server.log',
    'GPS_ACTIVE_MINUTES': '10',
}
for key, value in defaults.items():
    if not any(line.startswith(key + '=') for line in lines):
        lines.append(f'{key}={value}')
tmp = p.with_suffix('.env.tmp')
tmp.write_text('\n'.join(lines) + '\n')
tmp.chmod(0o600)
tmp.replace(p)
PY

chmod 600 "$APP_DIR/.env"
systemctl restart "$SERVICE_NAME"
sleep 2
if systemctl is-active --quiet "$SERVICE_NAME"; then
  echo "Update selesai. Service $SERVICE_NAME aktif."
  echo "Cek log: journalctl -u $SERVICE_NAME -n 50 --no-pager"
else
  echo "Service belum aktif. Periksa: journalctl -u $SERVICE_NAME -n 100 --no-pager"
  exit 1
fi
