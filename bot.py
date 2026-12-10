#!/usr/bin/env python3
"""Telegram Traccar IMEI/CELL-ID lookup bot with BTS geolocation lookup."""
import asyncio
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

import pymysql
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

load_dotenv('/opt/imei-bot/.env')
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(name)s: %(message)s',
)
log = logging.getLogger('imei-bot')

TOKEN = os.environ['BOT_TOKEN']
UNWIRED_API_TOKEN = os.getenv('UNWIRED_API_TOKEN', '').strip()
UNWIRED_API_URL = os.getenv('UNWIRED_API_URL', 'https://ap1.unwiredlabs.com/v2/process').strip()
DB_CONFIG = {
    'host': os.getenv('DB_HOST', '127.0.0.1'),
    'port': int(os.getenv('DB_PORT', '3306')),
    'user': os.environ['DB_USER'],
    'password': os.environ['DB_PASSWORD'],
    'database': os.getenv('DB_NAME', 'tracker'),
    'connect_timeout': 10,
    'read_timeout': 15,
    'write_timeout': 15,
    'cursorclass': pymysql.cursors.DictCursor,
}
ALLOWED_USERS = {
    int(x.strip()) for x in os.getenv('ALLOWED_USERS', '').split(',') if x.strip()
}

# Query uses the Traccar network.cellTowers[0] structure used by the original bot.
SQL = """
SELECT
    d.uniqueid AS imei,
    p.fixtime,
    JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].cellId')) AS cell_id,
    JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].locationAreaCode')) AS lac,
    JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].mobileCountryCode')) AS mcc,
    JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].mobileNetworkCode')) AS mnc,
    JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].signalStrength')) AS signal_strength,
    COALESCE(
      JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.radio')),
      JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].radioType')),
      'gsm'
    ) AS radio
FROM tc_devices d
JOIN tc_positions p ON p.deviceid = d.id
WHERE d.uniqueid = %s
  AND p.network IS NOT NULL
  AND JSON_EXTRACT(p.network, '$.cellTowers[0].cellId') IS NOT NULL
  AND JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].cellId')) NOT IN ('0', 'null', '')
  AND JSON_EXTRACT(p.network, '$.cellTowers[0].locationAreaCode') IS NOT NULL
  AND JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].locationAreaCode')) NOT IN ('null', '')
  AND JSON_EXTRACT(p.network, '$.cellTowers[0].mobileCountryCode') IS NOT NULL
  AND JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].mobileCountryCode')) NOT IN ('null', '')
  AND JSON_EXTRACT(p.network, '$.cellTowers[0].mobileNetworkCode') IS NOT NULL
  AND JSON_UNQUOTE(JSON_EXTRACT(p.network, '$.cellTowers[0].mobileNetworkCode')) NOT IN ('null', '')
ORDER BY p.fixtime DESC
LIMIT 1
"""


def lookup(imei: str):
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(SQL, (imei,))
            return cur.fetchall()
    finally:
        conn.close()


def _as_int(value, field):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f'{field} tidak valid')


def locate_cell(row):
    """Call BTS geolocation API. Returns its JSON response or a safe error."""
    if not UNWIRED_API_TOKEN:
        return {'status': 'not_configured'}

    # Samakan dengan track.php: radio GSM, MCC/MNC dan satu cell (LAC/CID).
    cell = {
        'lac': _as_int(row.get('lac'), 'LAC'),
        'cid': _as_int(row.get('cell_id'), 'CELL ID'),
    }
    signal = row.get('signal_strength')
    if signal is not None and str(signal).strip() != '' and str(signal).strip().lower() != 'null':
        try:
            cell['signal'] = int(float(signal))
        except (TypeError, ValueError):
            pass

    payload = {
        'token': UNWIRED_API_TOKEN,
        'radio': 'gsm',
        'mcc': _as_int(row.get('mcc'), 'MCC'),
        'mnc': _as_int(row.get('mnc'), 'MNC'),
        'cells': [cell],
        'address': 1,
    }
    body = json.dumps(payload).encode('utf-8')
    request = urllib.request.Request(
        UNWIRED_API_URL,
        data=body,
        headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode('utf-8', errors='replace')[:500]
        except Exception:
            detail = ''
        log.warning('BTS lookup HTTP error %s: %s', exc.code, detail)
        return {'status': 'http_error', 'code': exc.code, 'message': detail}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        log.warning('BTS lookup connection/response error: %s', exc)
        return {'status': 'connection_error'}

    if not isinstance(data, dict):
        return {'status': 'invalid_response'}
    return data


def format_location(row):
    try:
        result = locate_cell(row)
    except ValueError as exc:
        return f'📍 HASIL LOKASI BTS\nTidak dapat mencari lokasi: {exc}'
    except Exception:
        log.exception('BTS lookup failed')
        return '📍 HASIL LOKASI BTS\nPencarian lokasi gagal. Periksa konfigurasi dan log service.'

    if result.get('status') == 'not_configured':
        return '📍 HASIL LOKASI BTS\nToken API belum diatur pada file .env.'
    if result.get('status') != 'ok':
        detail = result.get('message')
        if isinstance(detail, str) and detail.strip():
            try:
                parsed = json.loads(detail)
                detail = parsed.get('message') or parsed.get('error') or detail
            except (ValueError, AttributeError):
                pass
            detail = re.sub(r'[^\w\s.,:;()/-]', '', str(detail)).strip()[:250]
            if detail:
                return f'📍 HASIL LOKASI BTS\nAPI tidak menemukan lokasi: {detail}'
        return '📍 HASIL LOKASI BTS\nLokasi BTS tidak ditemukan atau layanan sedang tidak tersedia.'

    lat = result.get('lat')
    lon = result.get('lon')
    if lat is None or lon is None:
        return '📍 HASIL LOKASI BTS\nKoordinat tidak tersedia.'

    try:
        lat_f, lon_f = float(lat), float(lon)
        accuracy = result.get('accuracy')
        accuracy_text = f'{int(float(accuracy))} meter' if accuracy is not None else 'Tidak tersedia'
        address = str(result.get('address') or 'Alamat tidak tersedia')
        maps = f'https://www.google.com/maps?q={lat_f},{lon_f}'
        return (
            '📍 HASIL LOKASI BTS\n'
            f'Latitude: {lat_f:.6f}\n'
            f'Longitude: {lon_f:.6f}\n'
            f'Akurasi: {accuracy_text}\n'
            f'Alamat: {address}\n'
            f'🗺️ Google Maps: {maps}'
        )
    except (TypeError, ValueError):
        log.exception('Invalid coordinates in BTS API response')
        return '📍 HASIL LOKASI BTS\nRespons koordinat tidak valid.'


def authorized(update: Update) -> bool:
    return bool(update.effective_user and update.effective_user.id in ALLOWED_USERS)


async def deny(update: Update):
    if update.effective_message:
        await update.effective_message.reply_text(
            'Akses ditolak. Bot ini dibatasi untuk pengguna yang diizinkan.'
        )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    await update.effective_message.reply_text(
        'IMEI / CELL ID Traccar Bot\n\n'
        'Perintah:\n'
        '/cek 865167042839820\n'
        '/help\n\n'
        f'Bot mengambil 1 data terbaru yang memiliki MCC, MNC, LAC, dan CELL ID.'
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    await update.effective_message.reply_text(
        'Gunakan: /cek NOMOR_IMEI\n'
        'Contoh: /cek 865167042839820\n\n'
        'Bot hanya mengambil 1 data Traccar paling baru yang memiliki MCC, MNC, LAC, dan CELL ID, lalu mengirim data tersebut satu kali ke layanan pencarian lokasi BTS.'
    )


async def cek(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    if not context.args:
        await update.effective_message.reply_text('Format: /cek NOMOR_IMEI')
        return
    imei = context.args[0].strip()
    if not re.fullmatch(r'\d{14,16}', imei):
        await update.effective_message.reply_text('IMEI harus 14–16 digit angka.')
        return

    msg = await update.effective_message.reply_text(f'Mencari data IMEI {imei}...')
    try:
        rows = await asyncio.to_thread(lookup, imei)
        if not rows:
            await msg.edit_text(
                f'Tidak ada data BTS lengkap untuk IMEI {imei}. '
                'Diperlukan MCC, MNC, LAC, dan CELL ID.'
            )
            return

        # lookup() mengembalikan maksimal satu baris terbaru yang memiliki
        # seluruh identitas BTS. Karena itu API lokasi hanya dipanggil sekali.
        row = rows[0]

        def val(key):
            value = row.get(key)
            return 'Tidak tersedia' if value is None else str(value)

        location_text = await asyncio.to_thread(format_location, row)
        result = (
            f'DATA BTS TERBARU\n'
            f'IMEI: {val("imei")}\n'
            f'Waktu: {val("fixtime")}\n'
            f'CELL ID: {val("cell_id")}\n'
            f'LAC: {val("lac")}\n'
            f'MCC: {val("mcc")}\n'
            f'MNC: {val("mnc")}\n'
            f'Signal: {val("signal_strength")} dBm\n\n'
            f'{location_text}'
        )
        await msg.edit_text(result[:4000], disable_web_page_preview=True)
    except Exception:
        log.exception('Lookup gagal')
        await msg.edit_text(
            'Gagal mengambil data. Periksa koneksi database dan log service.'
        )


def main():
    if not ALLOWED_USERS:
        raise RuntimeError('ALLOWED_USERS kosong; isi ID Telegram yang diizinkan.')
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler('start', start))
    app.add_handler(CommandHandler('help', help_cmd))
    app.add_handler(CommandHandler('cek', cek))
    log.info('Bot mulai polling.')
    app.run_polling()


if __name__ == '__main__':
    main()
