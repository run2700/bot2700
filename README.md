# BOT TRACKER Telegram untuk pemantauan kendaraan

Menu tombol Telegram:
- CEK POS (IMEI; menampilkan data GPS terakhir dan CELL-ID/LAC/BTS bila tersedia)
- CEK IMEI
- CEK PLAT NOMOR (mencari nama perangkat pada `tc_devices`, lalu memfilter akses akun)
- DAFTAR KENDARAAN
- STATUS GPS
- SCAN FOTO IMEI
- LOGIN AKUN / LOGOUT / AKUN SAYA / BANTUAN

Pengguna biasa harus login menggunakan email dan password akun kendaraan masing-masing. Daftar perangkat yang ditampilkan mengikuti perangkat yang dikembalikan API `/devices` untuk sesi pengguna. Admin utama ditentukan melalui `ALLOWED_USERS` di `.env`.

## Update instalasi lama
Jangan jalankan `install_auto.sh` pada server yang sudah terpasang. Gunakan:
```bash
curl -fsSL https://raw.githubusercontent.com/run2700/bot2700/main/update_imei_bot.sh -o /tmp/update_imei_bot.sh
bash -n /tmp/update_imei_bot.sh && sudo bash /tmp/update_imei_bot.sh
```

## Instalasi baru
```bash
curl -fsSL https://raw.githubusercontent.com/run2700/bot2700/main/install_auto.sh | sudo bash
```

Setelah mengunggah isi folder ini ke branch `main`, jalankan perintah sesuai kondisi server.

Catatan:
- `CEK POS` memakai data Cell-ID/BTS hanya jika tersedia dan API UnwiredLabs dikonfigurasi; titik GPS perangkat berasal dari Traccar.
- Pencarian plat menggunakan nama perangkat (`tc_devices.name`). Pastikan nama perangkat di Traccar memuat nomor plat.
- Kontrol mesin, notifikasi alarm push, geofence, dan riwayat perjalanan belum diaktifkan oleh paket menu ini. Jangan anggap tombol/fitur tersebut sudah berjalan.
- URL API Traccar yang dipakai installer mengikuti `TRACCAR_API_URL` di `.env`; verifikasi jalur reverse proxy sebelum mengandalkan login.


### Login akun kendaraan
Bot mengikuti alur akses yang digunakan `api.php`: membuka `TRACCAR_GATE_PATH` untuk mengambil cookie `pintu_rahasia`, lalu memanggil endpoint API di root domain (`/api/session`, `/api/devices`) dengan cookie tersebut. `TRACCAR_URL` dipakai untuk menentukan domain dan jalur akses awal. Jangan menaruh password akun di file kode atau membagikannya.


## Notifikasi alarm pilihan pengguna

Tekan tombol **NOTIFIKASI ALARM** di menu Telegram. Setiap jenis alarm bisa diaktifkan atau dimatikan sendiri-sendiri:
- Power Cut Off
- Baterai Low
- GPS Offline (perangkat offline)
- Geofence Masuk
- Geofence Keluar

Semua pilihan awalnya mati. Tombol **AKTIFKAN SEMUA** dan **MATIKAN SEMUA** tersedia. Bot memeriksa event baru setiap 15 detik dan hanya mengirim event untuk kendaraan yang terlihat pada akun pengguna yang sedang login. Event lama sebelum bot mulai tidak dikirim ulang.

Catatan: nama dan jenis event yang diterima mengikuti event yang benar-benar tercatat pada database perangkat. GPS Offline berarti event perangkat offline, bukan deteksi kualitas sinyal GPS.
