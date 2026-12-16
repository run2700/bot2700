#!/usr/bin/env bash
set -Eeuo pipefail
DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
if [[ -f "$DIR/bot.py" ]]; then
  echo 'Untuk instalasi dari folder hasil clone, gunakan install_auto.sh yang mengambil versi resmi dari GitHub.'
fi
exec bash "$DIR/install_auto.sh"
