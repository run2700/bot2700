#!/usr/bin/env bash
# Install this package over an existing /opt/imei-bot installation without replacing .env or SQLite data.
set -Eeuo pipefail
APP_DIR=/opt/imei-bot
SERVICE=imei-bot
SRC_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
if [[ "$EUID" -ne 0 ]]; then echo "Jalankan: sudo bash $0"; exit 1; fi
if [[ ! -f "$APP_DIR/.env" || ! -x "$APP_DIR/venv/bin/python" ]]; then
  echo "Instalasi lama tidak ditemukan di $APP_DIR. Jangan jalankan updater ini untuk instalasi baru."; exit 1
fi
BACKUP="$APP_DIR/bot.py.backup.$(date +%Y%m%d-%H%M%S)"
cp -a "$APP_DIR/bot.py" "$BACKUP"
"$APP_DIR/venv/bin/pip" install --upgrade "python-telegram-bot>=20,<23" "PyMySQL>=1.1" "python-dotenv>=1.0" "Pillow>=10" "zxing-cpp>=2.2" "cryptography>=42"
"$APP_DIR/venv/bin/python" - <<'PY'
from pathlib import Path
import subprocess
p=Path('/opt/imei-bot/.env')
lines=p.read_text().splitlines()
defaults={
 'TRACCAR_URL':'https://track.metbwk.my.id/qwe123900',
 'TRACCAR_API_URL':'https://track.metbwk.my.id/qwe123900/api',
}
for k,v in defaults.items():
    if not any(x.startswith(k+'=') for x in lines): lines.append(f'{k}={v}')
if not any(x.startswith('SESSION_FERNET_KEY=') for x in lines):
    key=subprocess.check_output(['/opt/imei-bot/venv/bin/python','-c','from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'],text=True).strip()
    lines.append('SESSION_FERNET_KEY='+key)
t=p.with_suffix('.env.tmp'); t.write_text('\n'.join(lines)+'\n'); t.chmod(0o600); t.replace(p)
PY
install -o root -g root -m 0750 "$SRC_DIR/bot.py" "$APP_DIR/bot.py"
"$APP_DIR/venv/bin/python" -m py_compile "$APP_DIR/bot.py"
chmod 600 "$APP_DIR/.env"
systemctl restart "$SERVICE"
sleep 3
if systemctl is-active --quiet "$SERVICE"; then
  echo "Pembaruan aktif. Backup lama: $BACKUP"
  echo "Cek log: journalctl -u $SERVICE -n 60 --no-pager"
else
  echo "Service gagal aktif; memulihkan bot.py lama."
  cp -a "$BACKUP" "$APP_DIR/bot.py"; systemctl restart "$SERVICE" || true
  journalctl -u "$SERVICE" -n 80 --no-pager || true
  exit 1
fi
