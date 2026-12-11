UPDATE BOT TELEGRAM IMEI + CEK GPS + FOTO BARCODE

FITUR
1. /cek NOMOR_IMEI untuk pengecekan manual.
2. Kirim foto barcode perangkat sebagai pesan foto; bot mencoba membaca barcode dan mengambil IMEI.
3. Membaca maksimal 5 baris log terbaru yang memuat IMEI dari TRACKER_LOG_PATH.
4. Menampilkan waktu, koordinat GPS terakhir, link Google Maps, dan event deviceOnline/deviceOffline jika tercatat.
5. Pencarian data BTS dari database Traccar tetap dipertahankan seperti versi sebelumnya.

CARA UPDATE SERVER LAMA
1. Ekstrak ZIP.
2. Masuk ke folder bot2700-updated.
3. Jalankan: sudo bash update_imei_bot.sh
4. Script membuat backup bot.py, memasang dependensi barcode, mempertahankan konfigurasi .env, lalu restart imei-bot.
5. Tes Telegram: /cek 862667086601476 atau kirim foto barcode.

KONFIGURASI .env
TRACKER_LOG_PATH=/opt/traccar/logs/tracker-server.log
GPS_ACTIVE_MINUTES=10

TRACKER_LOG_PATH harus menunjuk ke file tracker-server.log yang benar.
GPS_ACTIVE_MINUTES adalah batas umur posisi terakhir agar disebut GPS AKTIF. Default 10 menit.
Jika lokasi log berbeda, edit nilai TRACKER_LOG_PATH di /opt/imei-bot/.env lalu restart:
systemctl restart imei-bot

CATATAN STATUS
- GPS AKTIF berarti ada baris posisi GPS terbaru dalam rentang GPS_ACTIVE_MINUTES.
- Koneksi Traccar ONLINE/OFFLINE dibaca dari event deviceOnline/deviceOffline jika muncul dalam 5 baris terbaru.
- Tidak ada baris log bukan bukti pasti perangkat rusak; bisa berarti belum mengirim data, file log berbeda, atau akses file ditolak.
- Lima baris adalah lima baris log terakhir yang cocok dengan IMEI, bukan lima baris keseluruhan file.
- Data BTS adalah estimasi lokasi BTS dan berbeda dari koordinat GPS perangkat.

BARCODE
- Gunakan foto dekat, fokus, cukup cahaya, dan seluruh barcode terlihat.
- Foto contoh yang disertakan tampak agak buram; pembacaan barcode dari foto itu tidak dapat dijamin. Jika gagal, kirim IMEI manual dengan /cek NOMOR_IMEI.
- Bot hanya merespons pengguna Telegram yang ada di ALLOWED_USERS.

Keamanan: gunakan hanya pada perangkat yang Anda miliki atau memiliki izin untuk memeriksanya.
