UPDATE BOT IMEI + PENCARIAN LOKASI BTS

Isi paket:
- bot.py: program Telegram yang mencari satu data BTS terbaru dari Traccar.
- update_imei_bot.sh: updater untuk server yang sudah menjalankan service imei-bot.

Cara pakai:
1. Ekstrak ZIP di server.
2. Masuk ke folder hasil ekstrak.
3. Jalankan: sudo bash update_imei_bot.sh
4. Masukkan token API lokasi BTS yang baru saat diminta, atau kosongkan untuk memakai token tersimpan.
5. Tes Telegram: /cek NOMOR_IMEI

Alur perintah /cek:
- Bot mencari data Traccar berdasarkan IMEI.
- Bot memilih hanya 1 record paling baru yang memiliki MCC, MNC, LAC, dan CELL ID.
- Hanya record tersebut yang dikirim satu kali ke Unwired Labs.
- Bot tidak mengirim atau memeriksa seluruh riwayat lokasi.

Catatan:
- Field BTS dibaca dari network.cellTowers[0].
- Data tanpa salah satu dari MCC, MNC, LAC, atau CELL ID tidak dipilih.
- Hasil merupakan estimasi lokasi BTS, bukan koordinat GPS perangkat.


PENYESUAIAN DENGAN track.php:
- Endpoint default: https://ap1.unwiredlabs.com/v2/process
- Radio: gsm
- Payload berisi token, MCC, MNC, satu cell dengan LAC dan CID, address=1.
- Signal strength ikut dikirim bila tersedia dan berupa angka.
- Endpoint dapat ditimpa melalui UNWIRED_API_URL di .env.

PENTING:
- Bot memakai MCC/MNC/LAC/CELL ID aktual dari database Traccar; angka contoh pada form PHP tidak boleh dipakai sebagai data perangkat.
- Pastikan struktur p.network memang memiliki network.cellTowers[0] dan data BTS lengkap.
- API hanya dapat memperkirakan posisi BTS berdasarkan data yang valid; bukan GPS langsung perangkat.
- Gunakan hanya pada perangkat yang Anda miliki atau dengan izin pemiliknya.
