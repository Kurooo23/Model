# Chili Analyzer (Python + ONNX Runtime)

Worker Python untuk menjalankan inferensi model **RT-DETR (.onnx)** pada hasil capture kamera cabai, melakukan pelacakan **spasio-temporal** antar sesi (`08:00`, `13:00`, `17:00 WITA` maupun capture manual), serta menghitung **estimasi laju perubahan kematangan** dan perkiraan waktu panen.

## Setup Virtual Environment & Dependensi

```powershell
cd analyzer
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Menyiapkan Model RT-DETR (.onnx)

1. Latih model RT-DETR Anda di Python lalu ekspor ke format ONNX (`imgsz=640`).
2. Salin file `.onnx` ke `analyzer/models/rtdetr_chili.onnx` (atau ubah `modelPath` di `config.json`).
3. Salin `config.example.json` menjadi `config.json` jika ingin menyesuaikan nama kelas (`Mentah`, `Setengah Matang`, `Matang`), ambang confidence, atau jumlah thread CPU (`0` = otomatis memakai semua core).

## Perintah CLI & Pengujian

```powershell
# Jalankan unit test
.\.venv\Scripts\python.exe -m pytest

# Cek status runtime Python, onnxruntime, model, dan jumlah core CPU
.\.venv\Scripts\python.exe main.py status --config config.json

# Jalankan analisis spasio-temporal hingga tanggal tertentu
.\.venv\Scripts\python.exe main.py analyze `
  --config config.json `
  --captures-dir ..\backend\captures `
  --output-dir ..\backend\results `
  --date 2026-11-16
```
