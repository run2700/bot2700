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
