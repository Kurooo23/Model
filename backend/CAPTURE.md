# Capture CCTV Otomatis (Foto + Video)

Backend mengambil **1 foto** dan **rekaman video 30 detik** dari CCTV secara otomatis.
Kodenya ada di [capture.js](capture.js) dan dijalankan dari [server.js](server.js).

## Kapan capture terjadi?

| Kondisi | Keterangan |
|---|---|
| Backend dinyalakan (`npm run dev` / `npm start`) | Capture sekali **saat start**, untuk berjaga-jaga kalau jadwal terlewat |
| Pukul **08.00, 13.00, 17.00 WITA** | Capture otomatis selama backend menyala |
| `npm run capture` | Capture sekali saat itu juga, **tanpa** menyalakan server |

> Capture saat start **dilewati** kalau capture terakhir masih kurang dari 10 menit yang lalu.
> Tujuannya supaya restart nodemon (setiap kali file disimpan) tidak membuat rekaman bertumpuk.

## Cara pakai

```bash
cd backend

npm run dev       # jalankan server + jadwal capture
npm run capture   # ambil foto + video sekarang juga (untuk tes / kalau jadwal terlewat)
```

## Lokasi hasil

```
backend/captures/
└── 2026-12-20/
    ├── auto_20122026_080000_foto.jpg
    ├── auto_080000_video.mp4
    ├── 20122026_123218_foto.jpg
    └── 123218_video.mp4
```

- Nama file foto manual = `DDMMYYYY_HHMMSS_foto.jpg`, misalnya `20122026_123218_foto.jpg`.
- Nama file capture otomatis (`scheduled` / `startup`) diawali `auto_`: `auto_DDMMYYYY_HHMMSS_foto.jpg` dan `auto_HHMMSS_video.mp4`.
- Nama file video manual = `HHMMSS_video.mp4`.
- Folder `captures/` sudah masuk `.gitignore`, jadi tidak ikut ter-commit.

## Pengaturan (`backend/.env`)

Data kamera memakai variabel yang sama dengan live stream (`CAM_USER`, `CAM_PASS`, `CAM_IP`, `CAM_PORT`, `CAM_CHANNEL` atau `CAM_RTSP_URL`).
Pengaturan khusus capture bersifat **opsional**. Nilai default-nya sebagai berikut:

```env
CAPTURE_TIMES=08:00,13:00,17:00   # jadwal (WITA), pisahkan dengan koma
CAPTURE_DURATION=30               # durasi video (detik)
CAPTURE_ON_START=true             # false = tidak capture saat backend dinyalakan
CAPTURE_ON_START_GAP_MIN=10       # jeda minimal (menit) dari capture terakhir
```

**Tips tes cepat:** isi `CAPTURE_TIMES` dengan jam 1–2 menit ke depan (misalnya `CAPTURE_TIMES=14:25`), lalu restart backend.
Jangan lupa kembalikan ke jadwal semula setelahnya.

## Cara kerja singkat

- Satu proses **ffmpeg** = satu koneksi ke kamera, menghasilkan foto dan video sekaligus.
- Video disalin langsung dari kamera (`-c:v copy`) supaya ringan.
  Kalau gagal, percobaan berikutnya meng-encode ulang ke H.264. Maksimal 3 kali percobaan.
- Jam selalu dihitung dalam **WITA (UTC+8)**, apa pun zona waktu laptopnya.
- Jadwal dicek setiap 15 detik, jadi tetap tepat walaupun laptop sempat sleep.
- Password kamera disensor (`****`) di log terminal.

## Hal yang perlu diingat

- **Backend harus menyala** pada jam jadwal. Kalau server mati, capture di jam itu terlewat.
  Pakai `npm run capture` atau nyalakan ulang backend untuk menggantinya.
- **Laptop harus berada di jaringan yang sama dengan CCTV.**
  Error `Connection to tcp://...:554 failed` berarti kamera tidak bisa dihubungi
  (cek WiFi/jaringan, IP kamera, atau kamera mati).
- Video direkam **tanpa audio**.
- **ffmpeg** harus terpasang dan bisa dipanggil dari terminal (`ffmpeg -version`).
