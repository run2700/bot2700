BOT2700 - IMEI / TRACCAR / CELL-ID

Pembaruan pembaca foto:
- Menerima foto Telegram biasa dan gambar yang dikirim sebagai dokumen.
- Mencoba membaca barcode melalui zxing-cpp.
- Jika barcode gagal, OCR Tesseract membaca angka IMEI yang tercetak pada label.
- OCR memproses crop bagian bawah/tengah, memperbesar gambar, dan memakai beberapa mode segmentasi.
- IMEI 15 digit divalidasi dengan checksum Luhn untuk mengurangi salah baca.

Dependensi Python:
  python-telegram-bot>=20,<23
  PyMySQL>=1.1
  python-dotenv>=1.0
  Pillow>=10
  zxing-cpp>=2.2

Dependensi sistem untuk OCR:
  tesseract-ocr

Konfigurasi lama di /opt/imei-bot/.env tidak ditimpa oleh updater.
Jalankan update_imei_bot.sh sebagai root untuk memperbarui bot dari GitHub.


FITUR MANAJEMEN USER (VERSI 3)
------------------------------
- ALLOWED_USERS di /opt/imei-bot/.env berisi ID ADMIN UTAMA.
- User baru yang chat /start atau mencoba menu akan tercatat sebagai permintaan.
- Admin melihat permintaan dengan /pending.
- Admin menyetujui dengan /approve ID_TELEGRAM.
- Admin dapat menambahkan langsung dengan /adduser ID_TELEGRAM.
- Lihat user tambahan dengan /users.
- Hapus akses user tambahan dengan /removeuser ID_TELEGRAM.
- Hanya admin utama dalam ALLOWED_USERS yang dapat mengelola daftar user.
- User tambahan dan permintaan akses disimpan di /opt/imei-bot/users.sqlite3,
  sehingga tetap tersimpan setelah bot restart.
- User baru TIDAK langsung diberi akses otomatis; harus disetujui admin.


FITUR TAMBAHAN - LOGIN TRACCAR PER PENGGUNA (BUILD AWAL)
------------------------------------------------------
- User Telegram tetap harus disetujui admin bot (/approve atau /adduser).
- Setelah disetujui, user login memakai /login email_traccar. Bot meminta password
  dalam pesan terpisah di chat pribadi dan mencoba menghapus pesan password.
- Cookie sesi Traccar disimpan terenkripsi di users.sqlite3 memakai SESSION_FERNET_KEY
  pada /opt/imei-bot/.env. Password Traccar tidak disimpan.
- /kendaraan menampilkan perangkat yang dikembalikan oleh akun Traccar user.
- Pengecekan IMEI dari perintah dan foto dibatasi ke perangkat yang terlihat oleh
  akun Traccar user. Admin utama ALLOWED_USERS dapat melihat semua perangkat DB.
- /logout menghapus sesi Traccar user.
- URL default: https://track.metbwk.my.id/qwe123900/api. Jika reverse proxy memakai
  prefix API berbeda, ubah TRACCAR_API_URL pada .env.
- INSTALL_UPDATE_LOCAL.sh memperbarui instalasi lama tanpa menimpa .env atau database.

CATATAN PENTING
---------------
Build ini merupakan tahap dasar integrasi autentikasi dan pembatasan akses.
Notifikasi alarm realtime/berkala, geofence push, peringatan baterai lemah, pencarian
plat, ringkasan armada lengkap, serta perintah cut-off BELUM diaktifkan pada build ini.
Perintah cut-off harus ditambahkan setelah protokol perangkat dan hak akses server
diverifikasi, dengan konfirmasi dua langkah dan audit log. Jangan menganggap fitur
tersebut sudah tersedia hanya dari paket ini.

Sebelum dipakai, uji login satu akun user biasa dan pastikan /kendaraan hanya
menampilkan perangkat yang memang diizinkan di Traccar. Jika API tidak merespons,
periksa TRACCAR_API_URL; halaman web login saja belum membuktikan jalur API benar.
