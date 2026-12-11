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
