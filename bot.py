#!/usr/bin/env python3
"""Telegram Traccar IMEI/CELL-ID lookup bot with BTS geolocation lookup."""
import asyncio
import json
import io
import subprocess
import logging
import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urlsplit
from datetime import datetime

import pymysql
from dotenv import load_dotenv
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, CallbackQueryHandler, filters
from PIL import Image, ImageOps, ImageFilter
from cryptography.fernet import Fernet, InvalidToken
import zxingcpp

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
TRACKER_LOG_PATH = os.getenv('TRACKER_LOG_PATH', '/opt/traccar/logs/tracker-server.log')
GPS_ACTIVE_MINUTES = int(os.getenv('GPS_ACTIVE_MINUTES', '10'))
LOG_SCAN_BYTES = int(os.getenv('LOG_SCAN_BYTES', str(2 * 1024 * 1024)))

# Admin utama diambil dari .env. Hanya admin utama yang boleh mengelola user.
ADMIN_USERS = {
    int(x.strip()) for x in os.getenv('ALLOWED_USERS', '').split(',') if x.strip()
}
USER_DB_PATH = os.getenv('USER_DB_PATH', '/opt/imei-bot/users.sqlite3')
TRACCAR_URL = os.getenv('TRACCAR_URL', 'https://track.metbwk.my.id/qwe123900').rstrip('/')
# PHP api.php first visits /qwe123900 to obtain pintu_rahasia, then calls /api/* at the domain root.
_parts = urlsplit(TRACCAR_URL)
TRACCAR_HOST = os.getenv('TRACCAR_HOST', f'{_parts.scheme}://{_parts.netloc}').rstrip('/')
TRACCAR_GATE_PATH = os.getenv('TRACCAR_GATE_PATH', '/qwe123900').strip() or '/qwe123900'
if not TRACCAR_GATE_PATH.startswith('/'):
    TRACCAR_GATE_PATH = '/' + TRACCAR_GATE_PATH
TRACCAR_API_URL = TRACCAR_HOST + '/api'
SESSION_FERNET_KEY = os.getenv('SESSION_FERNET_KEY', '').strip()


def session_cipher():
    if not SESSION_FERNET_KEY:
        raise RuntimeError('SESSION_FERNET_KEY belum diatur di .env')
    return Fernet(SESSION_FERNET_KEY.encode())


def access_gate_cookie():
    """Mirror api.php: visit the public gate first and collect pintu_rahasia."""
    url = TRACCAR_HOST + TRACCAR_GATE_PATH
    req = urllib.request.Request(
        url, headers={'User-Agent': 'Telegram-Tracker-Bot/1.0', 'Accept': 'text/html,application/json'},
        method='GET'
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            cookie_headers = response.headers.get_all('Set-Cookie') or []
    except urllib.error.HTTPError as exc:
        cookie_headers = exc.headers.get_all('Set-Cookie') or []
        if not cookie_headers:
            raise RuntimeError(f'Pintu akses membalas HTTP {exc.code}. Periksa jalur akses {TRACCAR_GATE_PATH}.') from exc
    for item in cookie_headers:
        first = item.split(';', 1)[0].strip()
        if first.startswith('pintu_rahasia='):
            return first
    raise RuntimeError('Cookie pintu_rahasia tidak ditemukan saat membuka jalur akses. Periksa alamat akses dan konfigurasi proxy.')


def traccar_request(path, method='GET', data=None, cookie=None):
    url = TRACCAR_API_URL + path
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    headers = {'Accept': 'application/json', 'User-Agent': 'Telegram-Tracker-Bot/1.0'}
    if body is not None:
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    gate_cookie = access_gate_cookie()
    cookies = [gate_cookie]
    if cookie:
        cookies.extend(x.strip() for x in cookie.split(';') if x.strip())
    headers['Cookie'] = '; '.join(cookies)
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return response.read(), response.headers
    except urllib.error.HTTPError as exc:
        # Keep the HTTP status visible in the service log without logging credentials.
        detail = exc.read(1000).decode('utf-8', errors='replace')
        raise RuntimeError(f'API membalas HTTP {exc.code} pada {path}: {detail[:300]}') from exc


def save_traccar_session(user_id, email, cookie):
    encrypted = session_cipher().encrypt(cookie.encode()).decode()
    with sqlite3.connect(USER_DB_PATH) as conn:
        conn.execute('''INSERT OR REPLACE INTO traccar_sessions(user_id,email,encrypted_cookie,updated_at)
                        VALUES (?,?,?,CURRENT_TIMESTAMP)''', (user_id, email, encrypted))
        conn.commit()


def get_traccar_session(user_id):
    with sqlite3.connect(USER_DB_PATH) as conn:
        row = conn.execute('SELECT email, encrypted_cookie FROM traccar_sessions WHERE user_id=?', (user_id,)).fetchone()
    if not row:
        return None
    try:
        return row[0], session_cipher().decrypt(row[1].encode()).decode()
    except (InvalidToken, ValueError):
        log.exception('Sesi Traccar tidak dapat dibuka untuk user %s', user_id)
        return None


def traccar_login(email, password):
    _, headers = traccar_request('/session', method='POST', data={'email': email, 'password': password})
    cookie_headers = headers.get_all('Set-Cookie') or []
    cookies = []
    for item in cookie_headers:
        first = item.split(';', 1)[0].strip()
        if first:
            cookies.append(first)
    if not cookies:
        raise RuntimeError('Login tidak mengembalikan cookie JSESSIONID. Periksa email/password dan jalur API.')
    cookie = '; '.join(cookies)
    # Validate the session and retrieve the account's permitted devices.
    traccar_request('/devices', cookie=cookie)
    return cookie


def traccar_devices(user_id):
    session = get_traccar_session(user_id)
    if not session:
        raise PermissionError('Belum login akun kendaraan. Gunakan /login email_anda.')
    try:
        raw, _ = traccar_request('/devices', cookie=session[1])
        return json.loads(raw.decode('utf-8'))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            with sqlite3.connect(USER_DB_PATH) as conn:
                conn.execute('DELETE FROM traccar_sessions WHERE user_id=?', (user_id,))
                conn.commit()
            raise PermissionError('Sesi akun kendaraan berakhir. Silakan login akun kembali.')
        raise


def device_allowed(user_id, imei):
    if user_id in ADMIN_USERS:
        return True
    devices = traccar_devices(user_id)
    return any(str(d.get('uniqueId', '')) == str(imei) for d in devices)



def init_user_db():
    os.makedirs(os.path.dirname(USER_DB_PATH) or '.', exist_ok=True)
    with sqlite3.connect(USER_DB_PATH) as conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS allowed_users (
            user_id INTEGER PRIMARY KEY, full_name TEXT, username TEXT,
            added_by INTEGER, added_at TEXT DEFAULT CURRENT_TIMESTAMP
        )''')
        conn.execute('''CREATE TABLE IF NOT EXISTS access_requests (
            user_id INTEGER PRIMARY KEY, full_name TEXT, username TEXT,
            chat_id INTEGER, requested_at TEXT DEFAULT CURRENT_TIMESTAMP
        )''')
        conn.execute('''CREATE TABLE IF NOT EXISTS traccar_sessions (
            user_id INTEGER PRIMARY KEY, email TEXT NOT NULL, encrypted_cookie TEXT NOT NULL,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )''')
        conn.execute('''CREATE TABLE IF NOT EXISTS alarm_preferences (
            user_id INTEGER NOT NULL, alarm_key TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id, alarm_key)
        )''')
        conn.commit()


def is_allowed_user(user_id):
    if user_id in ADMIN_USERS:
        return True
    with sqlite3.connect(USER_DB_PATH) as conn:
        return conn.execute('SELECT 1 FROM allowed_users WHERE user_id=?', (user_id,)).fetchone() is not None


def record_access_request(user, chat_id):
    with sqlite3.connect(USER_DB_PATH) as conn:
        cur = conn.execute(
            '''INSERT OR IGNORE INTO access_requests(user_id, full_name, username, chat_id)
               VALUES (?, ?, ?, ?)''',
            (user.id, user.full_name, user.username or '', chat_id),
        )
        conn.commit()
        return cur.rowcount == 1


def grant_user(user_id, admin_id):
    with sqlite3.connect(USER_DB_PATH) as conn:
        pending = conn.execute(
            'SELECT full_name, username FROM access_requests WHERE user_id=?', (user_id,)
        ).fetchone()
        name, username = pending if pending else ('Ditambahkan admin', '')
        conn.execute(
            '''INSERT OR REPLACE INTO allowed_users(user_id, full_name, username, added_by)
               VALUES (?, ?, ?, ?)''', (user_id, name, username, admin_id)
        )
        conn.execute('DELETE FROM access_requests WHERE user_id=?', (user_id,))
        conn.commit()


def revoke_user(user_id):
    if user_id in ADMIN_USERS:
        return False
    with sqlite3.connect(USER_DB_PATH) as conn:
        cur = conn.execute('DELETE FROM allowed_users WHERE user_id=?', (user_id,))
        conn.commit()
        return cur.rowcount > 0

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


def get_vehicle_and_powercut(imei: str):
    """Return device identity and newest confirmed powerCut alarm for this IMEI."""
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, uniqueid FROM tc_devices WHERE uniqueid = %s LIMIT 1",
                (imei,),
            )
            device = cur.fetchone()
            if not device:
                return None, None

            cur.execute(
                """SELECT eventtime
                   FROM tc_events
                   WHERE deviceid = %s
                     AND type = 'alarm'
                     AND attributes LIKE %s
                   ORDER BY eventtime DESC, id DESC
                   LIMIT 1""",
                (device['id'], '%"alarm":"powerCut"%'),
            )
            event = cur.fetchone()
            return device, event
    finally:
        conn.close()


def get_latest_position(imei: str):
    """Return the newest valid Traccar GPS fix for the requested device."""
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT p.fixtime, p.latitude, p.longitude, p.speed, p.address
                   FROM tc_devices d
                   JOIN tc_positions p ON p.deviceid = d.id
                   WHERE d.uniqueid = %s
                     AND p.valid = 1
                     AND p.latitude IS NOT NULL AND p.longitude IS NOT NULL
                     AND p.latitude <> 0 AND p.longitude <> 0
                   ORDER BY p.fixtime DESC, p.id DESC
                   LIMIT 1""",
                (imei,),
            )
            return cur.fetchone()
    finally:
        conn.close()


def split_vehicle_name(name):
    """Extract a likely Indonesian plate suffix from tc_devices.name."""
    clean = str(name or '').strip()
    match = re.search(r'(?i)(?:^|\s)([A-Z]{1,2})\s*(\d{1,4})\s*([A-Z]{1,3})$', clean)
    if not match:
        return clean or 'Tidak tersedia', 'Tidak terpisah dari nama kendaraan'
    plate = f'{match.group(1).upper()} {match.group(2)} {match.group(3).upper()}'
    vehicle_name = clean[:match.start()].strip(' -') or clean
    return vehicle_name, plate


def vehicle_header(imei, device):
    if not device:
        return f'IMEI: {imei}\nNama kendaraan: Tidak ditemukan di database\nNomor polisi: Tidak tersedia'
    vehicle_name, plate = split_vehicle_name(device.get('name'))
    return (
        f'Nama kendaraan: {vehicle_name}\n'
        f'Nomor polisi: {plate}\n'
        f'IMEI: {device.get("uniqueid") or imei}'
    )


def powercut_text(event):
    if not event or not event.get('eventtime'):
        return '🔌 POWER CUT OFF TERAKHIR: Belum ada event Power Cut Off.'
    event_time = event['eventtime']
    if hasattr(event_time, 'strftime'):
        event_time = event_time.strftime('%d-%m-%Y %H:%M:%S')
    return f'🔌 POWER CUT OFF TERAKHIR: TERDETEKSI\nWaktu: {event_time}'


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
        'radio': str(row.get('radio') or 'gsm').strip().lower(),
        'mcc': _as_int(row.get('mcc'), 'MCC'),
        'mnc': _as_int(row.get('mnc'), 'MNC'),
        'cells': [cell],
        'address': 1,
        'accept-language': 'id',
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
        fallback = result.get('fallback')
        confidence_text = f'\nJenis estimasi: fallback ({fallback})' if fallback else '\nJenis estimasi: hasil cell tower'
        address = str(result.get('address') or 'Alamat tidak tersedia')
        maps = f'https://www.google.com/maps?q={lat_f},{lon_f}'
        return (
            '📍 HASIL LOKASI BTS\n'
            f'Latitude: {lat_f:.6f}\n'
            f'Longitude: {lon_f:.6f}\n'
            f'Akurasi: {accuracy_text}{confidence_text}\n'
            f'Alamat: {address}\n'
            f'🗺️ Google Maps: {maps}'
        )
    except (TypeError, ValueError):
        log.exception('Invalid coordinates in BTS API response')
        return '📍 HASIL LOKASI BTS\nRespons koordinat tidak valid.'



def read_latest_gps_logs(imei: str, limit: int = 5):
    """Read a finite snapshot of the log and return at most five newest matching lines."""
    try:
        # Read a bounded tail of the log to avoid loading a potentially huge file.
        with open(TRACKER_LOG_PATH, 'rb') as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - LOG_SCAN_BYTES))
            chunk = f.read().decode('utf-8', errors='replace')
    except FileNotFoundError:
        return [], 'File log GPS tidak ditemukan.'
    except PermissionError:
        return [], 'Bot tidak memiliki izin membaca file log GPS.'
    except OSError as exc:
        log.warning('Tidak bisa membaca file log GPS: %s', exc)
        return [], 'Log GPS gagal dibaca.'

    # Match the IMEI as a complete digit sequence, not as part of another number.
    matching = [
        line for line in chunk.splitlines()
        if imei in line and re.search(r'(?<!\d)' + re.escape(imei) + r'(?!\d)', line)
    ]
    return matching[-limit:], None


def gps_log_report(imei: str, device=None, power_event=None) -> str:
    identity = vehicle_header(imei, device)
    power_text = powercut_text(power_event)
    lines, error = read_latest_gps_logs(imei, 5)
    if error:
        return f'📡 CEK STATUS GPS\n{identity}\n{power_text}\n\n{error}\nPastikan TRACKER_LOG_PATH benar dan service bot punya izin baca.'
    if not lines:
        return (
            f'📡 CEK STATUS GPS\n{identity}\n{power_text}\n'
            'Belum ada baris log untuk IMEI ini. Perangkat belum mengirim data atau log belum mencatatnya.'
        )

    # Find the newest online/offline event and newest decoded GPS position.
    online_state = None
    latest_position = None
    for line in lines:
        if 'deviceOnline' in line:
            online_state = ('ONLINE', line)
        elif 'deviceOffline' in line:
            online_state = ('OFFLINE', line)

        pos = re.search(
            r'time:\s*([^,]+),\s*lat:\s*(-?\d+(?:\.\d+)?),\s*lon:\s*(-?\d+(?:\.\d+)?)',
            line
        )
        if pos:
            latest_position = (pos.group(1).strip(), float(pos.group(2)), float(pos.group(3)), line)

    status = online_state[0] if online_state else 'BELUM DIKETAHUI'
    extra = ''
    if latest_position:
        try:
            fix_time = datetime.strptime(latest_position[0], '%Y-%m-%d %H:%M:%S')
            age_seconds = max(0, (datetime.now() - fix_time).total_seconds())
            age_minutes = age_seconds / 60
            if age_minutes <= GPS_ACTIVE_MINUTES:
                position_state = f'Posisi diperbarui {int(age_minutes)} menit lalu'
            else:
                position_state = f'Posisi lama: {int(age_minutes)} menit sejak update terakhir'
            lat, lon = latest_position[1], latest_position[2]
            extra = (
                f'\n{position_state}'
                f'\nPosisi terakhir: {latest_position[0]}'
                f'\nLatitude: {lat:.6f}\nLongitude: {lon:.6f}'
                f'\nPeta: https://www.google.com/maps?q={lat:.6f},{lon:.6f}'
            )
        except ValueError:
            extra = '\nWaktu posisi tidak dapat dibaca'

    if online_state:
        extra += f'\nEvent koneksi terakhir: {online_state[0]}'
    else:
        extra += '\nEvent online/offline tidak ditemukan pada 5 baris log terbaru'

    # Limit the raw diagnostic output to the five newest matching lines.
    raw = '\n'.join(lines)
    return (
        f'📡 CEK STATUS GPS\n{identity}\nStatus GPS: {status}{extra}\n{power_text}'
        f'\n\n5 BARIS LOG TERBARU:\n{raw}'
    )[:3900]


def _valid_imei_candidate(value: str):
    """Normalize a candidate and prefer valid 15-digit IMEIs (Luhn)."""
    digits = re.sub(r'\D', '', value or '')
    if not re.fullmatch(r'\d{14,16}', digits):
        return None
    if len(digits) == 15:
        total = 0
        for index, char in enumerate(digits):
            number = int(char) * (2 if index % 2 else 1)
            total += number // 10 + number % 10
        if total % 10:
            return None
    return digits


def extract_imei_from_photo(image_bytes: bytes):
    """Extract an IMEI from a Telegram photo or image document.

    Decode common 1D/2D barcodes first, then OCR the printed IMEI. Telegram
    photo compression often makes the barcode itself too small, so OCR uses
    enlarged lower/central crops and several Tesseract page-segmentation modes.
    """
    try:
        original = Image.open(io.BytesIO(image_bytes)).convert('RGB')
    except Exception as exc:
        log.warning('Format foto tidak dapat dibuka: %s', exc)
        return None

    width, height = original.size
    # Keep likely label regions early: many tracker labels are in the lower
    # half of a portrait photo. Add overlapping tiles for labels elsewhere.
    boxes = [
        (0, 0, width, height),
        (0, int(height * .30), width, height),
        (0, int(height * .45), width, height),
        (int(width * .05), int(height * .35), int(width * .95), height),
        (int(width * .10), int(height * .10), int(width * .90), int(height * .90)),
    ]
    for row in range(3):
        for col in range(3):
            left = max(0, int(width * col / 3) - int(width * .05))
            top = max(0, int(height * row / 3) - int(height * .05))
            right = min(width, int(width * (col + 1) / 3) + int(width * .05))
            bottom = min(height, int(height * (row + 1) / 3) + int(height * .05))
            boxes.append((left, top, right, bottom))

    crops = []
    seen_crops = set()
    for box in boxes:
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        crop = original.crop(box)
        key = (crop.size, hash(crop.tobytes()))
        if key not in seen_crops:
            seen_crops.add(key)
            crops.append(crop)

    # Barcode decoding on original and enlarged grayscale/threshold variants.
    for crop in crops:
        scale = max(1, min(5, 1800 // max(crop.size)))
        if scale > 1:
            crop = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
        gray = ImageOps.autocontrast(crop.convert('L'))
        for variant in (crop, gray, gray.point(lambda px: 255 if px > 145 else 0)):
            try:
                for result in zxingcpp.read_barcodes(variant):
                    value = _valid_imei_candidate(result.text or '')
                    if value:
                        log.info('IMEI terbaca dari barcode (%s)', result.format)
                        return value
            except Exception as exc:
                log.debug('Varian barcode gagal diproses: %s', exc)

    # OCR fallback: focus on the printed IMEI label, not unrelated model/serial
    # numbers. Use several PSM modes because label layout varies by camera.
    try:
        import shutil
        if not shutil.which('tesseract'):
            log.warning('Tesseract tidak terpasang; OCR foto tidak tersedia.')
            return None

        translation = str.maketrans({'O': '0', 'Q': '0', 'D': '0', 'I': '1', 'l': '1', '|': '1', 'S': '5'})
        # OCR likely label crops first, then the remaining tiles.
        for index, crop in enumerate(crops):
            scale = max(2, min(5, 2000 // max(crop.size)))
            enlarged = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
            gray = ImageOps.autocontrast(enlarged.convert('L'))
            ocr_images = [gray, gray.filter(ImageFilter.UnsharpMask(radius=2, percent=180, threshold=3))]
            for ocr_image in ocr_images:
                buf = io.BytesIO()
                ocr_image.save(buf, format='PNG')
                for psm in (6, 11) if index < 7 else (6,):
                    try:
                        proc = subprocess.run(
                            ['tesseract', 'stdin', 'stdout', '--psm', str(psm), '-l', 'eng',
                             '-c', 'tessedit_char_whitelist=0123456789IME imei:'],
                            input=buf.getvalue(), stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=8, check=False,
                        )
                    except subprocess.TimeoutExpired:
                        continue
                    text = proc.stdout.decode('utf-8', errors='ignore')
                    # First preference: a number explicitly following IMEI.
                    match = re.search(r'IMEI\s*[:：#]?\s*([0-9OQDI l|S ]{14,28})', text, re.I)
                    if match:
                        value = _valid_imei_candidate(match.group(1).translate(translation))
                        if value:
                            log.info('IMEI terbaca menggunakan OCR pada label (crop %s, psm %s).', index, psm)
                            return value
                    # Fallback: only accept a valid 14-16 digit IMEI (Luhn
                    # validation for 15 digits rejects most serial/model numbers).
                    for raw in re.findall(r'(?<!\d)[0-9OQDI l|S]{14,28}(?!\d)', text, re.I):
                        value = _valid_imei_candidate(raw.translate(translation))
                        if value:
                            log.info('IMEI terbaca menggunakan OCR (crop %s, psm %s).', index, psm)
                            return value
    except Exception as exc:
        log.warning('Fallback OCR tidak tersedia/gagal: %s', exc)

    log.warning('IMEI tidak ditemukan pada foto (ukuran %sx%s).', width, height)
    return None


def format_gps_position(position):
    """Format the actual last GPS fix from Traccar, distinct from BTS estimate."""
    if not position:
        return '🛰️ GPS perangkat: belum ada titik lokasi yang valid.'
    lat, lon = float(position['latitude']), float(position['longitude'])
    when = position.get('fixtime') or 'Tidak tersedia'
    address = position.get('address') or 'Alamat belum tersedia'
    maps = f'https://www.google.com/maps?q={lat:.6f},{lon:.6f}'
    speed = position.get('speed')
    speed_text = f"\nKecepatan: {float(speed):.1f} knot" if speed is not None else ''
    return (
        '🛰️ GPS PERANGKAT\n'
        f'Waktu: {when}\nLatitude: {lat:.6f}\nLongitude: {lon:.6f}'
        f'{speed_text}\nAlamat: {address}\nPeta GPS: {maps}'
    )


async def run_imei_check(message, imei: str, mode: str = 'gps', user_id=None):
    if user_id is not None and user_id not in ADMIN_USERS:
        try:
            allowed = await asyncio.to_thread(device_allowed, user_id, imei)
        except PermissionError as exc:
            await message.reply_text('🔐 ' + str(exc))
            return
        except Exception:
            log.exception('Pemeriksaan hak akses Traccar gagal')
            await message.reply_text('Gagal memeriksa akses kendaraan. Periksa koneksi dan coba lagi.')
            return
        if not allowed:
            await message.reply_text('⛔ Kendaraan/IMEI tersebut tidak terdaftar pada akun kendaraan Anda.')
            return
    if mode == 'bts':
        status_msg = await message.reply_text(f'Mencari data lokasi BTS untuk IMEI {imei}...')
        try:
            device, power_event = await asyncio.to_thread(get_vehicle_and_powercut, imei)
            gps_position = await asyncio.to_thread(get_latest_position, imei)
            rows = await asyncio.to_thread(lookup, imei)
            if not rows:
                await status_msg.edit_text(
                    f'📍 CEK LOKASI IMEI\n{vehicle_header(imei, device)}\n'
                    f'{powercut_text(power_event)}\n{format_gps_position(gps_position)}\nData CELL ID/LAC belum tersedia.'
                )
                return
            row = rows[0]
            location_text = await asyncio.to_thread(format_location, row)
            result = (
                f'📍 CEK LOKASI IMEI\n{vehicle_header(imei, device)}\nWaktu: {row.get("fixtime")}\n'
                f'CELL ID: {row.get("cell_id")}\nLAC: {row.get("lac")}\n'
                f'MCC: {row.get("mcc")}\nMNC: {row.get("mnc")}\n'
                f'Radio: {row.get("radio")}\nSignal: {row.get("signal_strength")} dBm\n'
                f'{format_gps_position(gps_position)}\n{powercut_text(power_event)}\n\n{location_text}'
            )
            await status_msg.edit_text(result[:3900], disable_web_page_preview=True)
        except Exception:
            log.exception('Pencarian lokasi BTS gagal untuk IMEI %s', imei)
            await status_msg.edit_text('Gagal mencari lokasi BTS. Periksa koneksi database dan konfigurasi API.')
        return

    status_msg = await message.reply_text(f'Memeriksa status GPS untuk IMEI {imei}...')
    try:
        device, power_event = await asyncio.to_thread(get_vehicle_and_powercut, imei)
        # Read a finite log snapshot; the read finishes before the report is sent.
        gps_text = await asyncio.to_thread(gps_log_report, imei, device, power_event)
        await status_msg.edit_text(gps_text, disable_web_page_preview=True)
    except Exception:
        log.exception('Pengecekan GPS gagal')
        await status_msg.edit_text('Gagal memeriksa log GPS. Periksa konfigurasi dan izin baca file log.')


def authorized(update: Update) -> bool:
    return bool(update.effective_user and is_allowed_user(update.effective_user.id))


async def deny(update: Update):
    user = update.effective_user
    message = update.effective_message
    if not user or not message:
        return
    is_new = record_access_request(user, update.effective_chat.id if update.effective_chat else 0)
    await message.reply_text(
        '⛔ Akses belum diberikan. Permintaan akses Anda sudah dicatat dan menunggu persetujuan admin.\n'
        f'ID Telegram Anda: {user.id}\n'
        'Admin dapat menyetujui dengan perintah /approve ' + str(user.id)
    )
    if is_new and update.effective_chat:
        # Permintaan diumumkan di chat tempat user meminta akses agar admin dapat menindaklanjuti.
        await message.reply_text(
            '🔔 PERMINTAAN AKSES BARU\n'
            f'Nama: {user.full_name}\n'
            f'Username: @{user.username if user.username else "-"}\n'
            f'ID Telegram: {user.id}\n'
            f'Setujui: /approve {user.id}'
        )


async def admin_denied(update: Update):
    await update.effective_message.reply_text('Perintah ini khusus admin utama bot.')


def is_admin(update: Update):
    return bool(update.effective_user and update.effective_user.id in ADMIN_USERS)


async def approve_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return await admin_denied(update)
    if not context.args or not context.args[0].isdigit():
        return await update.effective_message.reply_text('Format: /approve ID_TELEGRAM')
    uid = int(context.args[0])
    grant_user(uid, update.effective_user.id)
    await update.effective_message.reply_text(f'✅ User {uid} sekarang sudah diizinkan menggunakan bot.')


async def adduser_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return await admin_denied(update)
    if not context.args or not context.args[0].isdigit():
        return await update.effective_message.reply_text('Format: /adduser ID_TELEGRAM')
    uid = int(context.args[0])
    grant_user(uid, update.effective_user.id)
    await update.effective_message.reply_text(f'✅ User {uid} berhasil ditambahkan.')


async def removeuser_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return await admin_denied(update)
    if not context.args or not context.args[0].isdigit():
        return await update.effective_message.reply_text('Format: /removeuser ID_TELEGRAM')
    uid = int(context.args[0])
    if revoke_user(uid):
        await update.effective_message.reply_text(f'🗑️ Akses user {uid} berhasil dihapus.')
    else:
        await update.effective_message.reply_text('User tidak ditemukan atau merupakan admin utama.')


async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return await admin_denied(update)
    with sqlite3.connect(USER_DB_PATH) as conn:
        rows = conn.execute('SELECT user_id, full_name, username FROM allowed_users ORDER BY added_at').fetchall()
    lines = [f'{uid} — {name}' + (f' (@{uname})' if uname else '') for uid, name, uname in rows]
    await update.effective_message.reply_text(
        '👥 DAFTAR USER TAMBAHAN\n' + ('\n'.join(lines) if lines else 'Belum ada user tambahan.')
        + '\nAdmin utama dari .env: ' + ', '.join(map(str, sorted(ADMIN_USERS)))
    )


async def pending_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return await admin_denied(update)
    with sqlite3.connect(USER_DB_PATH) as conn:
        rows = conn.execute('SELECT user_id, full_name, username FROM access_requests ORDER BY requested_at').fetchall()
    lines = [f'{uid} — {name}' + (f' (@{uname})' if uname else '') + f'\nSetujui: /approve {uid}' for uid, name, uname in rows]
    await update.effective_message.reply_text(
        '📨 PERMINTAAN AKSES MENUNGGU\n' + ('\n\n'.join(lines) if lines else 'Tidak ada permintaan tertunda.')
    )


async def login_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    if is_admin(update):
        return await update.effective_message.reply_text('Akun admin utama sudah memiliki akses pengelola bot.')
    if update.effective_chat and update.effective_chat.type != 'private':
        return await update.effective_message.reply_text('Demi keamanan, jalankan /login hanya di chat pribadi dengan bot.')
    if not context.args or '@' not in context.args[0]:
        return await update.effective_message.reply_text('Format: /login email_akun\nSetelah itu bot akan meminta password melalui pesan pribadi.')
    context.user_data['traccar_login_email'] = context.args[0].strip()
    context.user_data['awaiting_traccar_password'] = True
    await update.effective_message.reply_text('Kirim password akun kendaraan Anda sebagai pesan berikutnya di chat pribadi ini. Pesan password akan dihapus otomatis jika Telegram mengizinkan.')


async def logout_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    with sqlite3.connect(USER_DB_PATH) as conn:
        conn.execute('DELETE FROM traccar_sessions WHERE user_id=?', (update.effective_user.id,))
        conn.commit()
    context.user_data.pop('awaiting_traccar_password', None)
    context.user_data.pop('traccar_login_email', None)
    await update.effective_message.reply_text('Anda sudah keluar dari akun kendaraan.')


async def kendaraan_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    uid = update.effective_user.id
    try:
        if uid in ADMIN_USERS:
            rows = await asyncio.to_thread(lambda: _all_devices_from_db())
        else:
            rows = await asyncio.to_thread(traccar_devices, uid)
    except PermissionError as exc:
        return await update.effective_message.reply_text('🔐 ' + str(exc))
    except Exception:
        log.exception('Gagal mengambil daftar kendaraan')
        return await update.effective_message.reply_text('Gagal mengambil daftar kendaraan. Periksa koneksi akun atau coba lagi.')
    if not rows:
        return await update.effective_message.reply_text('Tidak ada kendaraan yang dapat ditampilkan.')
    lines = []
    for d in rows[:100]:
        name = d.get('name') or 'Tanpa nama'
        imei = d.get('uniqueId') or d.get('uniqueid') or '-'
        status = d.get('status') or 'unknown'
        lines.append(f'• {name} | IMEI: {imei} | {status}')
    await update.effective_message.reply_text('🚘 DAFTAR KENDARAAN\n' + '\n'.join(lines) + (f'\n… dan {len(rows)-100} kendaraan lainnya.' if len(rows)>100 else ''), disable_web_page_preview=True)


def _all_devices_from_db():
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT name, uniqueid FROM tc_devices ORDER BY name')
            return [{'name': r['name'], 'uniqueId': r['uniqueid'], 'status': 'database'} for r in cur.fetchall()]
    finally:
        conn.close()


def find_device_by_plate(plate):
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(
                'SELECT name, uniqueid FROM tc_devices WHERE UPPER(name) LIKE %s ORDER BY name LIMIT 20',
                ('%' + plate.upper() + '%',)
            )
            return cur.fetchall()
    finally:
        conn.close()


ALARM_TYPES = {
    'power': ('🔌 POWER CUT OFF', 'Power Cut Off'),
    'battery': ('🪫 BATERAI LOW', 'Baterai Low'),
    'tamper': ('🚨 ALARM TAMPERING', 'Alarm Tampering'),
    'gps': ('📡 GPS OFFLINE', 'GPS Offline'),
    'geo_enter': ('🟢 GEOFENCE MASUK', 'Geofence Masuk'),
    'geo_exit': ('🔴 GEOFENCE KELUAR', 'Geofence Keluar'),
}


def alarm_preferences(user_id):
    with sqlite3.connect(USER_DB_PATH) as conn:
        rows = conn.execute('SELECT alarm_key, enabled FROM alarm_preferences WHERE user_id=?', (user_id,)).fetchall()
    saved = {key: bool(enabled) for key, enabled in rows}
    return {key: saved.get(key, False) for key in ALARM_TYPES}


def set_alarm_preference(user_id, key, enabled):
    if key not in ALARM_TYPES:
        return
    with sqlite3.connect(USER_DB_PATH) as conn:
        conn.execute('''INSERT INTO alarm_preferences(user_id, alarm_key, enabled) VALUES(?,?,?)
                        ON CONFLICT(user_id, alarm_key) DO UPDATE SET enabled=excluded.enabled''',
                     (user_id, key, int(enabled)))
        conn.commit()


def alarm_keyboard(user_id):
    prefs = alarm_preferences(user_id)
    rows = []
    for key, (label, _) in ALARM_TYPES.items():
        mark = '✅' if prefs[key] else '⬜'
        rows.append([InlineKeyboardButton(f'{mark} {label}', callback_data=f'alarm:{key}')])
    rows.append([InlineKeyboardButton('✅ AKTIFKAN SEMUA', callback_data='alarm:all_on'),
                 InlineKeyboardButton('⛔ MATIKAN SEMUA', callback_data='alarm:all_off')])
    rows.append([InlineKeyboardButton('🔄 PERBARUI', callback_data='alarm:refresh')])
    return InlineKeyboardMarkup(rows)


async def alarm_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    uid = update.effective_user.id
    await update.effective_message.reply_text(
        '🔔 PILIH NOTIFIKASI ALARM\n\n'
        'Tekan jenis alarm yang ingin diterima. ✅ berarti aktif, ⬜ berarti mati. '
        'Jika semua dimatikan, bot tidak mengirim notifikasi alarm.',
        reply_markup=alarm_keyboard(uid))


async def alarm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    if not is_allowed_user(uid):
        await query.edit_message_text('Akses bot belum diizinkan.')
        return
    action = (query.data or '').split(':', 1)[-1]
    if action in ALARM_TYPES:
        current = alarm_preferences(uid)[action]
        set_alarm_preference(uid, action, not current)
    elif action == 'all_on':
        for key in ALARM_TYPES:
            set_alarm_preference(uid, key, True)
    elif action == 'all_off':
        for key in ALARM_TYPES:
            set_alarm_preference(uid, key, False)
    await query.edit_message_text(
        '🔔 PENGATURAN NOTIFIKASI ALARM\n\n'
        '✅ aktif = dikirim ke Telegram\n⬜ mati = tidak dikirim\n\n'
        'Pilih jenis alarm yang diinginkan:', reply_markup=alarm_keyboard(uid))


def classify_alarm_event(event):
    typ = (event.get('type') or '').lower()
    attrs = event.get('attributes') or {}
    if isinstance(attrs, str):
        try:
            attrs = json.loads(attrs)
        except (TypeError, ValueError):
            attrs = {}
    alarm = str(attrs.get('alarm') or attrs.get('type') or '').lower()
    alarm_normalized = ''.join(ch for ch in alarm if ch.isalnum())
    if typ == 'alarm' and alarm_normalized in ('powercut', 'powercutoff'):
        return 'power'
    if typ == 'alarm' and alarm_normalized in ('lowbattery', 'battery', 'battery low'):
        return 'battery'
    if typ == 'alarm' and alarm_normalized in ('tamper', 'tampering', 'tamperalarm', 'tamperingalarm', 'tamperdetected'):
        return 'tamper'
    if typ in ('geofenceenter', 'geofence_enter'):
        return 'geo_enter'
    if typ in ('geofenceexit', 'geofence_exit'):
        return 'geo_exit'
    if typ in ('deviceoffline', 'device_offline'):
        return 'gps'
    return None


def get_alarm_users():
    with sqlite3.connect(USER_DB_PATH) as conn:
        allowed = [row[0] for row in conn.execute('SELECT user_id FROM allowed_users').fetchall()]
    return sorted(set(allowed + list(ADMIN_USERS)))


def latest_event_id():
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT COALESCE(MAX(id),0) AS max_id FROM tc_events')
            return int(cur.fetchone()['max_id'])
    finally:
        conn.close()


def fetch_alarm_events(after_id):
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute('''SELECT e.id, e.type, e.eventtime, e.deviceid, e.geofenceid, e.attributes,
                                  d.name AS device_name, g.name AS geofence_name
                           FROM tc_events e
                           LEFT JOIN tc_devices d ON d.id=e.deviceid
                           LEFT JOIN tc_geofences g ON g.id=e.geofenceid
                           WHERE e.id > %s ORDER BY e.id ASC LIMIT 500''', (after_id,))
            return cur.fetchall()
    finally:
        conn.close()


def format_alarm_message(event, key):
    _, label = ALARM_TYPES[key]
    when = event.get('eventtime')
    if hasattr(when, 'strftime'):
        when = when.strftime('%d-%m-%Y %H:%M:%S')
    vehicle = event.get('device_name') or 'Kendaraan'
    extra = ''
    if key.startswith('geo_') and event.get('geofence_name'):
        extra = f"\nArea: {event['geofence_name']}"
    return f'🔔 NOTIFIKASI {label}\nKendaraan: {vehicle}{extra}\nWaktu: {when or "-"}'


async def alarm_poll_loop(app):
    # Start at the current newest event: never blast old historical alarms after restart.
    try:
        cursor = await asyncio.to_thread(latest_event_id)
    except Exception:
        log.exception('Tidak dapat membaca posisi awal notifikasi alarm')
        return
    while True:
        try:
            events = await asyncio.to_thread(fetch_alarm_events, cursor)
            for event in events:
                cursor = max(cursor, int(event['id']))
                key = classify_alarm_event(event)
                if not key:
                    continue
                for uid in get_alarm_users():
                    if not alarm_preferences(uid).get(key, False):
                        continue
                    try:
                        if uid not in ADMIN_USERS:
                            devices = await asyncio.to_thread(traccar_devices, uid)
                            allowed_ids = {int(d['id']) for d in devices if d.get('id') is not None}
                            if event.get('deviceid') is None or int(event['deviceid']) not in allowed_ids:
                                continue
                        await app.bot.send_message(chat_id=uid, text=format_alarm_message(event, key))
                    except Exception:
                        log.exception('Pengiriman notifikasi alarm gagal untuk user %s', uid)
        except Exception:
            log.exception('Pengecekan notifikasi alarm gagal')
        await asyncio.sleep(15)


MENU = ReplyKeyboardMarkup(
    [
        [KeyboardButton('📍 CEK POS'), KeyboardButton('🔢 CEK IMEI')],
        [KeyboardButton('🚘 CEK PLAT NOMOR'), KeyboardButton('🚗 DAFTAR KENDARAAN')],
        [KeyboardButton('📡 STATUS GPS'), KeyboardButton('📷 SCAN FOTO IMEI')],
        [KeyboardButton('🔐 LOGIN AKUN'), KeyboardButton('🚪 LOGOUT')],
        [KeyboardButton('👤 AKUN SAYA'), KeyboardButton('🔔 NOTIFIKASI ALARM')],
        [KeyboardButton('❓ BANTUAN')],
    ],
    resize_keyboard=True,
    is_persistent=True,
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    await update.effective_message.reply_text(
        'Selamat datang di BOT TRACKER 🚘\\nPilih menu dengan tombol di bawah.\\n\\n'
        'Untuk melihat posisi dan kendaraan, login terlebih dahulu dengan akun kendaraan Anda. '
        'Anda hanya dapat melihat kendaraan yang terdaftar pada akun Anda.',
        reply_markup=MENU,
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    await update.effective_message.reply_text(
        'Login akun kendaraan: /login email_anda (password diminta terpisah). Daftar kendaraan: /kendaraan. Logout: /logout.\n'
        'Pilih CEK LOKASI IMEI atau CEK STATUS GPS.\n'
        'Untuk status GPS, Anda dapat mengetik IMEI 14–16 digit atau mengirim foto barcode.\n'
        'Log dibaca satu kali sampai selesai dan maksimal 5 baris terbaru yang cocok akan ditampilkan.',
        reply_markup=MENU,
    )


async def lokasi_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    if not context.args or not re.fullmatch(r'\d{14,16}', context.args[0].strip()):
        context.user_data['imei_mode'] = 'bts'
        await update.effective_message.reply_text('Kirim IMEI 14–16 digit untuk melihat CELL ID, lokasi BTS, identitas kendaraan, dan titik GPS terakhir.')
        return
    await run_imei_check(update.effective_message, context.args[0].strip(), 'bts', update.effective_user.id)


async def gps_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    if not context.args or not re.fullmatch(r'\d{14,16}', context.args[0].strip()):
        context.user_data['imei_mode'] = 'gps'
        await update.effective_message.reply_text('Kirim IMEI 14–16 digit atau foto barcode untuk memeriksa status GPS.')
        return
    await run_imei_check(update.effective_message, context.args[0].strip(), 'gps', update.effective_user.id)


async def cek(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    if not context.args:
        context.user_data['imei_mode'] = 'gps'
        await update.effective_message.reply_text('Kirim IMEI 14–16 digit atau foto barcode GPS.')
        return
    imei = context.args[0].strip()
    if not re.fullmatch(r'\d{14,16}', imei):
        await update.effective_message.reply_text('IMEI harus 14–16 digit angka.')
        return
    await run_imei_check(update.effective_message, imei, 'gps', update.effective_user.id)


async def text_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    message = update.effective_message
    value = (message.text or '').strip()
    if context.user_data.get('awaiting_traccar_password'):
        email = context.user_data.pop('traccar_login_email', '')
        context.user_data.pop('awaiting_traccar_password', None)
        try:
            await message.delete()
        except Exception:
            log.warning('Pesan password tidak dapat dihapus otomatis dari chat Telegram.')
        try:
            cookie = await asyncio.to_thread(traccar_login, email, value)
            await asyncio.to_thread(save_traccar_session, update.effective_user.id, email, cookie)
            await update.effective_chat.send_message('✅ Login akun kendaraan berhasil. Silakan pilih menu kendaraan.')
        except Exception:
            log.exception('Login akun kendaraan gagal untuk user %s', update.effective_user.id)
            await update.effective_chat.send_message('❌ Login gagal. Periksa email/password, URL API, atau konfigurasi reverse proxy. Coba /login email_anda lagi.')
        return
    if value == '🔐 LOGIN AKUN':
        if is_admin(update):
            await message.reply_text('Admin utama memakai akses admin bot.')
            return
        context.user_data['awaiting_traccar_email'] = True
        await message.reply_text('Kirim email akun kendaraan Anda. Password akan diminta terpisah.')
        return
    if value == '🚪 LOGOUT':
        with sqlite3.connect(USER_DB_PATH) as conn:
            conn.execute('DELETE FROM traccar_sessions WHERE user_id=?', (update.effective_user.id,))
            conn.commit()
        await message.reply_text('Anda sudah keluar dari akun kendaraan.', reply_markup=MENU)
        return
    if value == '🔔 NOTIFIKASI ALARM':
        await alarm_menu(update, context)
        return
    if value == '👤 AKUN SAYA':
        session = get_traccar_session(update.effective_user.id)
        await message.reply_text(
            ('Login akun kendaraan: ' + session[0]) if session else 'Belum login akun kendaraan. Tekan LOGIN AKUN.',
            reply_markup=MENU
        )
        return
    if value == '🚗 DAFTAR KENDARAAN':
        await kendaraan_cmd(update, context)
        return
    if value == '❓ BANTUAN':
        await help_cmd(update, context)
        return
    if value == '📍 CEK POS':
        if not is_admin(update) and not get_traccar_session(update.effective_user.id):
            await message.reply_text('🔐 Silakan login akun kendaraan terlebih dahulu melalui tombol LOGIN AKUN.')
            return
        context.user_data['imei_mode'] = 'bts'
        await message.reply_text('Masukkan IMEI 14–16 digit kendaraan untuk cek posisi.')
        return
    if value == '🔢 CEK IMEI':
        if not is_admin(update) and not get_traccar_session(update.effective_user.id):
            await message.reply_text('🔐 Silakan login akun kendaraan terlebih dahulu melalui tombol LOGIN AKUN.')
            return
        context.user_data['imei_mode'] = 'gps'
        await message.reply_text('Masukkan IMEI 14–16 digit kendaraan.')
        return
    if value == '📡 STATUS GPS':
        if not is_admin(update) and not get_traccar_session(update.effective_user.id):
            await message.reply_text('🔐 Silakan login akun kendaraan terlebih dahulu melalui tombol LOGIN AKUN.')
            return
        context.user_data['imei_mode'] = 'gps'
        await message.reply_text('Masukkan IMEI 14–16 digit atau kirim foto barcode.')
        return
    if value == '🚘 CEK PLAT NOMOR':
        if not is_admin(update) and not get_traccar_session(update.effective_user.id):
            await message.reply_text('🔐 Silakan login akun kendaraan terlebih dahulu melalui tombol LOGIN AKUN.')
            return
        context.user_data['awaiting_plate'] = True
        await message.reply_text('Masukkan nomor plat kendaraan, contoh B1234ABC.')
        return
    if value == '📷 SCAN FOTO IMEI':
        if not is_admin(update) and not get_traccar_session(update.effective_user.id):
            await message.reply_text('🔐 Silakan login akun kendaraan terlebih dahulu melalui tombol LOGIN AKUN.')
            return
        context.user_data['imei_mode'] = 'gps'
        await message.reply_text('Silakan kirim foto barcode atau label IMEI.')
        return
    if context.user_data.pop('awaiting_traccar_email', False):
        if '@' not in value or len(value) > 254:
            context.user_data['awaiting_traccar_email'] = True
            await message.reply_text('Email tidak valid. Kirim email akun kendaraan yang benar.')
            return
        context.user_data['traccar_login_email'] = value
        context.user_data['awaiting_traccar_password'] = True
        await message.reply_text('Sekarang kirim password akun kendaraan Anda. Pesan password akan dihapus otomatis jika Telegram mengizinkan.')
        return
    if context.user_data.pop('awaiting_plate', False):
        try:
            matches = await asyncio.to_thread(find_device_by_plate, value)
            if not matches:
                await message.reply_text('Plat kendaraan tidak ditemukan.', reply_markup=MENU)
                return
            lines = []
            for d in matches:
                imei = str(d.get('uniqueid') or '')
                if not is_admin(update):
                    try:
                        if not await asyncio.to_thread(device_allowed, update.effective_user.id, imei):
                            continue
                    except Exception:
                        log.exception('Gagal memeriksa akses kendaraan berdasarkan plat')
                        continue
                lines.append(f"• {d.get('name') or '-'} | IMEI: {imei}")
            await message.reply_text('HASIL CEK PLAT NOMOR\\n' + ('\\n'.join(lines) if lines else 'Tidak ada kendaraan yang diizinkan untuk akun Anda.'), reply_markup=MENU)
        except Exception:
            log.exception('Pencarian plat gagal')
            await message.reply_text('Pencarian plat gagal. Periksa koneksi database.')
        return
    mode = context.user_data.get('imei_mode')
    if re.fullmatch(r'\d{14,16}', value):
        if not mode:
            await message.reply_text('Pilih menu CEK LOKASI IMEI atau CEK STATUS GPS terlebih dahulu.', reply_markup=MENU)
            return
        await run_imei_check(message, value, mode, update.effective_user.id)
        return
    await message.reply_text('Pilih salah satu menu atau kirim IMEI 14–16 digit.', reply_markup=MENU)


async def photo_imei(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not authorized(update):
        return await deny(update)
    message = update.effective_message
    if not message or (not message.photo and not (message.document and (message.document.mime_type or '').startswith('image/'))):
        return

    notice = await message.reply_text('Membaca barcode/angka IMEI pada foto...')
    try:
        media = message.photo[-1] if message.photo else message.document
        photo = await media.get_file()
        image_bytes = bytes(await photo.download_as_bytearray())
        imei = await asyncio.to_thread(extract_imei_from_photo, image_bytes)
        if not imei and message.caption:
            match = re.search(r'(?<!\d)\d{14,16}(?!\d)', message.caption)
            if match:
                imei = match.group(0)
        if not imei:
            await notice.edit_text(
                'Barcode/IMEI belum terbaca. Coba foto lebih dekat, fokus, terang, '
                'dan pastikan seluruh barcode serta angka di bawahnya terlihat. Atau ketik IMEI manual.'
            )
            return
        await notice.edit_text(f'Barcode terbaca. IMEI: {imei}\nMemulai pengecekan GPS...')
        await run_imei_check(message, imei, context.user_data.get('imei_mode', 'gps'), update.effective_user.id)
    except Exception:
        log.exception('Gagal membaca foto barcode')
        await notice.edit_text('Foto gagal diproses. Coba foto yang lebih jelas atau ketik IMEI manual.')


def main():
    if not ADMIN_USERS:
        raise RuntimeError('ALLOWED_USERS kosong; isi ID Telegram admin utama di .env.')
    init_user_db()
    async def post_init(application):
        application.create_task(alarm_poll_loop(application))
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler('start', start))
    app.add_handler(CallbackQueryHandler(alarm_callback, pattern=r'^alarm:'))
    app.add_handler(CommandHandler('login', login_cmd))
    app.add_handler(CommandHandler('logout', logout_cmd))
    app.add_handler(CommandHandler('kendaraan', kendaraan_cmd))
    app.add_handler(CommandHandler('approve', approve_cmd))
    app.add_handler(CommandHandler('adduser', adduser_cmd))
    app.add_handler(CommandHandler('removeuser', removeuser_cmd))
    app.add_handler(CommandHandler('users', users_cmd))
    app.add_handler(CommandHandler('pending', pending_cmd))
    app.add_handler(CommandHandler('help', help_cmd))
    app.add_handler(CommandHandler('cek', cek))
    app.add_handler(CommandHandler('lokasi', lokasi_cmd))
    app.add_handler(CommandHandler('gps', gps_cmd))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, photo_imei))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_input))
    log.info('Layanan bot mulai berjalan.')
    app.run_polling()


if __name__ == '__main__':
    main()
