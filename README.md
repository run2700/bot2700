# BOT2700 – Telegram IMEI / Traccar / CELL-ID

## Unggah ke GitHub
Unggah semua file di folder ini ke root branch `main` repository `run2700/bot2700` (replace file lama setelah membuat backup/commit).

## Instalasi otomatis baru
Di VPS Ubuntu/Debian:

```bash
curl -fsSL https://raw.githubusercontent.com/run2700/bot2700/main/install_auto.sh | sudo bash
```

Installer meminta token Telegram, UnwiredLabs API key (opsional), Telegram ID admin, dan kredensial MariaDB. Rahasia disimpan di `/opt/imei-bot/.env` dengan permission 600. Installer menolak menimpa instalasi lama.

## Update instalasi lama

```bash
curl -fsSL https://raw.githubusercontent.com/run2700/bot2700/main/update_imei_bot.sh | sudo bash
```

Update membuat backup `bot.py`, mempertahankan `.env` dan `users.sqlite3`, lalu restart service.

## Fitur yang ada pada build ini
- Fitur bot lama: pencarian IMEI, Traccar/CELL-ID, OCR/barcode foto, dan manajemen akses Telegram `/pending`, `/approve`, `/adduser`, `/users`, `/removeuser`.
- Login Traccar per user `/login email`, `/logout`; password diminta terpisah di chat pribadi, sesi cookie dienkripsi.
- `/kendaraan` menampilkan kendaraan yang diizinkan akun Traccar pengguna.
- Admin utama (`ALLOWED_USERS`) memakai akses database bot.

## Belum tersedia / belum boleh dianggap aktif
Alarm push otomatis, geofence push, baterai lemah, pencarian plat yang lengkap, laporan armada penuh, dan cut-off mesin belum diimplementasikan dalam build ini. Cut-off memerlukan dukungan protokol perangkat, pemeriksaan hak akses, konfirmasi dua langkah dan audit log. Jangan mengiklankan fitur tersebut aktif sebelum dikembangkan dan diuji.

## Catatan penting
- URL API default `https://track.metbwk.my.id/qwe123900/api` adalah asumsi konfigurasi dan harus diuji dari VPS; halaman login web tidak otomatis membuktikan endpoint API berada di jalur tersebut.
- Admin melihat seluruh data yang tersedia pada database Traccar yang dikonfigurasi. Pastikan akun DB memiliki hak baca yang diperlukan.
- Jangan mengirim token, API key, atau password ke chat atau memasukkannya ke file publik GitHub.
