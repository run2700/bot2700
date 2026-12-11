BOT TELEGRAM IMEI — CEK LOKASI BTS + CEK STATUS GPS

PEMBEDA MENU
1. 📍 CEK LOKASI IMEI
   - Nama kendaraan dan nomor polisi dari nama perangkat Traccar.
   - IMEI.
   - CELL ID, LAC/TAC, MCC, MNC, jenis radio, signal, dan waktu data sel.
   - Perkiraan lokasi BTS dari Unwired Labs API: latitude, longitude, alamat,
     akurasi, penanda fallback bila hasil menggunakan fallback, dan Google Maps.
   - Titik GPS perangkat terakhir yang valid dari tabel tc_positions: waktu,
     koordinat, alamat, kecepatan, dan Google Maps.
   CATATAN: lokasi BTS adalah estimasi jaringan; titik GPS adalah data GPS
   perangkat yang dikirim ke Traccar. Keduanya ditampilkan terpisah.

2. 📡 CEK STATUS GPS
   - Status ONLINE/OFFLINE dari event log Traccar jika tersedia.
   - Posisi GPS terakhir dari log, waktu pembaruan, dan link Google Maps.
   - Status posisi aktif/lama mengikuti GPS_ACTIVE_MINUTES.
   - Dapat menerima IMEI manual atau foto barcode. Foto akan mengikuti menu
     yang sedang dipilih (CEK LOKASI atau CEK STATUS GPS).

PERINTAH TELEGRAM
/start
/lokasi                  lalu kirim IMEI
/lokasi 869343041261995   cek lokasi langsung
/gps                     lalu kirim IMEI atau foto barcode
/gps 869343041261995      cek status GPS langsung
/cek 869343041261995      alias lama untuk cek status GPS

UPDATE VPS DARI GITHUB (TANPA EKSTRAK ZIP)
Jalankan satu perintah ini di VPS sebagai user sudo:
curl -fsSL https://raw.githubusercontent.com/run2700/bot2700/main/update_imei_bot.sh | sudo bash

Script mengunduh bot.py terbaru dari branch main, memeriksa sintaks Python,
backup bot.py lama, memperbarui dependensi, mempertahankan seluruh isi .env,
dan restart service imei-bot. Script hanya untuk instalasi lama di
/opt/imei-bot yang sudah memiliki .env dan virtualenv.

KONFIGURASI .env
UNWIRED_API_TOKEN=ISI_API_KEY_UNWIRED_LABS
UNWIRED_API_URL=https://ap1.unwiredlabs.com/v2/process
TRACKER_LOG_PATH=/opt/traccar/logs/tracker-server.log
GPS_ACTIVE_MINUTES=10

UNWIRED_API_TOKEN harus diisi sendiri dengan API key akun Unwired Labs.
Token disimpan di VPS dalam .env dan jangan dimasukkan ke GitHub.
Untuk region Asia Pasifik, endpoint ap1 digunakan. Sesuaikan dengan region
akun/API yang dipakai. Bot mengirim radio type sesuai data Traccar; jangan
mengubah semua jaringan menjadi GSM bila perangkat memakai LTE/UMTS.

Jika mengubah .env secara manual:
chmod 600 /opt/imei-bot/.env
systemctl restart imei-bot

CEK SERVICE
systemctl status imei-bot
journalctl -u imei-bot -n 80 --no-pager

CATATAN
- Hasil CELL ID membutuhkan data network.cellTowers yang tersimpan pada
  tc_positions.network. Jika data tersebut kosong, lokasi BTS tidak bisa
  dihitung dari IMEI saja.
- Titik GPS langsung membutuhkan posisi valid di tc_positions.
- GPS ACTIVE/STALE di menu status GPS berdasarkan log yang terbaca.
- Pastikan TRACKER_LOG_PATH menunjuk ke log Traccar yang benar dan service
  memiliki izin membacanya.
- Gunakan hanya untuk kendaraan/perangkat milik sendiri atau yang Anda
  punya izin untuk melacaknya.
