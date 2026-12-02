# Invoice OCR & Analisis Pola Rute — CV. Suka Jalan Indonesia

Pipeline: gambar invoice → CLAHE → PaddleOCR → parsing aturan → validasi hitungan →
normalisasi armada/rute/layanan → dashboard web.

## 1. Persiapan (satu environment untuk semuanya)

Gunakan **satu** interpreter Python 3.11 yang memiliki PaddleOCR. Semua skrip dan website
berjalan di interpreter yang sama.

```powershell
python -m pip install -r requirements.txt
```

Catatan: pasang **hanya satu** paket OpenCV (`opencv-python`). Jika `opencv-python` dan
`opencv-contrib-python` terpasang bersamaan, `import cv2` bisa rusak.

## 2. Menjalankan pipeline (offline, sekali jalan)

```powershell
python scripts\batch_ocr_save.py --clahe       # OCR semua gambar di images/ (mode CLAHE)
python scripts\batch_ocr_save.py --no-clahe    # pembanding tanpa CLAHE
python scripts\evaluate_excel.py clahe         # evaluasi terhadap ground_truth.xlsx
python scripts\evaluate_excel.py no_clahe
python scripts\analyze_routes.py clahe         # normalisasi rute + rekap (CSV & Excel)
```

OCR memakan ±40 detik per gambar. Hasil ada di `runs/<mode>/`.

## 3. Menjalankan website

Klik dua kali `run_web.bat` (atau `python -m uvicorn web.app:app --port 8000`), lalu buka
http://127.0.0.1:8000. Website tidak membutuhkan internet (Tailwind & Chart.js dimuat lokal).

- **Tambah invoice baru:** tab *Data Understanding* → unggah gambar → diproses OCR otomatis.
- **Pencarian cepat:** kotak *Search* tersedia di tab *Data Understanding* (Daftar Dokumen) dan tab *Normalisasi Pola Rute*.
- **Evaluasi mismatch:** tab *Evaluasi Model OCR* menyediakan tombol switch untuk melihat kasus mismatch pada **Mode CLAHE** maupun **Tanpa CLAHE**.
- **Koreksi antrean review:** tab *Normalisasi Pola Rute* → tombol *Edit*.
- **Kelola kamus normalisasi:** klik tombol *Kelola Kamus* (di tab *Normalisasi Pola Rute* atau *Panduan & Format*) untuk menambah/menghapus armada baru, singkatan lokasi, dan kota tujuan kategori `LUAR KOTA` langsung dari web.
- **Panduan penggunaan & standar format:** tab *6. Panduan & Format* berisi tata cara upload, edit review, serta standar penulisan koridor rute, kategori, armada, dan layanan.

### Koreksi manual & kamus tambahan aman dari proses ulang
- Koreksi dari website disimpan di `runs/clahe/review_overrides.csv` dan diterapkan ulang
  setiap kali `analyze_routes.py` dijalankan. Koreksi hanya dipakai bila teks keterangan OCR
  baris tersebut tidak berubah; jika berubah, skrip menampilkan peringatan "override basi".
- Kamus tambahan dari menu *Kelola Kamus* disimpan di `runs/custom_dictionary.json` dan
  otomatis dibaca setiap kali `analyze_routes.py` dijalankan.
- **Jangan hapus kedua file ini** bila ingin mempertahankan koreksi dan kamus tambahan.

## 4. Pemecahan masalah

| Gejala | Cek |
| --- | --- |
| Pesan "tidak dapat memuat OpenCV" di tab OCR | Buka http://127.0.0.1:8000/api/health — menampilkan Python server dan penyebab error. Restart server setelah memasang paket. |
| Port 8000 sudah dipakai | Hentikan server lama (`Ctrl + C`) sebelum menjalankan yang baru. |
| Upload gagal "PaddleOCR tidak ditemukan" | Jalankan server dengan Python yang memiliki `paddleocr`, atau set `OCR_PYTHON` ke interpreter tersebut. |

## 5. Keterbatasan yang perlu dicantumkan di laporan
- Aturan parser dikembangkan dari 31 invoice yang sama dengan yang dievaluasi.
- Evaluasi memakai exact-match; belum ada uji pada invoice di luar 31 sampel.
