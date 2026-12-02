# Dokumentasi Proyek — Invoice OCR & Analisis Pola Rute
**Mitra:** CV. Suka Jalan Indonesia

---

## 1. Latar Belakang & Tujuan

CV. Suka Jalan Indonesia mengelola banyak dokumen invoice sewa kendaraan dalam bentuk gambar/foto nota dengan format keterangan teks bebas (mencampur jenis armada, rute, tanggal, durasi, dan jenis layanan dalam satu kalimat). Pengolahan manual memakan waktu dan menyulitkan pemantauan performa rute maupun armada.

**Tujuan proyek ini:**
1. Mengotomatiskan ekstraksi data invoice dari gambar menjadi data terstruktur menggunakan **Computer Vision (CLAHE)** dan **Deep Learning OCR (PaddleOCR)**.
2. Mengevaluasi dampak *preprocessing* **CLAHE vs Tanpa CLAHE** terhadap *Ground Truth*.
3. Menormalisasi teks keterangan bebas menjadi atribut terstruktur (**Armada, Koridor Rute, Kategori Rute, Jenis Layanan, Durasi, Unit**) menggunakan pendekatan *hybrid* (kamus aturan + antrean review manual).
4. Menyajikan **Dashboard Web interaktif** untuk analisis pola rute, performa armada, upload invoice baru, koreksi review, dan pengelolaan kamus.

---

## 2. Arsitektur & Cara Kerja Sistem

```mermaid
flowchart LR
    A["Gambar Invoice (.jpg/.png)"] --> B["Preprocessing OpenCV (Grayscale + CLAHE)"]
    B --> C["PaddleOCR (Deep Learning)"]
    C --> D["Parser Aturan & Validasi Hitungan"]
    D --> E["Normalisasi Hybrid (Kamus + custom_dictionary.json)"]
    E --> F["Koreksi Manual (review_overrides.csv)"]
    F --> G["Rekap CSV/Excel & Dashboard Web (FastAPI)"]
```

### Tahapan Pipeline:
1. **Preprocessing Citra (`CLAHE`):** Gambar diubah ke *grayscale* lalu ditingkatkan kontras lokalnya dengan *Contrast Limited Adaptive Histogram Equalization* (`clipLimit=2.0`, `tileGridSize=(8,8)`) agar teks tipis atau buram lebih terbaca.
2. **Ekstraksi Teks (`PaddleOCR`):** Mendeteksi posisi teks (*text detection*) dan mengenali karakter (*text recognition*), lalu mengelompokkan teks per baris (*row clustering*).
3. **Parsing & Validasi:** Memisahkan header (*Invoice ID, Customer, Tanggal*) dan baris item (*Keterangan, Jumlah, Harga/Unit, Total, Grand Total*) serta memeriksa konsistensi hitungan.
4. **Normalisasi Pola Rute (*Hybrid*):**
   - Memisahkan item perjalanan (*transport*) dan non-perjalanan (*Cancellation Fee, Refreshment, Operasional*).
   - Mengekstrak **Armada**, **Durasi**, **Jenis Layanan**, **Singkatan Lokasi** (`SMD` → `SAMARINDA`, `BPP` → `BALIKPAPAN`, `APT` → `BANDARA`, dll.), **Koridor Rute**, dan **Kategori Rute**.
   - Baris yang ambigu (rute/armada belum dikenal atau tanggal kosong) otomatis masuk ke **Antrean Review** untuk diverifikasi admin lewat website.
   - Koreksi manual disimpan di `runs/clahe/review_overrides.csv` dan kamus tambahan dari web disimpan di `runs/custom_dictionary.json`, sehingga aman saat pipeline dijalankan ulang.
5. **Deployment Web:** Dashboard lokal berbasis **FastAPI** tanpa ketergantungan internet (aset Tailwind CSS & Chart.js dimuat lokal).

---

## 3. Tech Stack

| Lapisan | Teknologi | Fungsi |
| :--- | :--- | :--- |
| **Bahasa** | Python 3.11, HTML, Vanilla JS | Pipeline data, backend API, antarmuka web |
| **Computer Vision & OCR** | OpenCV (`opencv-python`), PaddlePaddle 3.2.2, PaddleOCR 3.7.0 | Preprocessing CLAHE & ekstraksi teks Deep Learning |
| **Pengolahan Data** | Pandas, NumPy, OpenPyXL, Regex (`re`) | Parsing, normalisasi, agregasi, ekspor CSV & Excel |
| **Backend Web** | FastAPI, Uvicorn, Pydantic | REST API, upload invoice, edit review, kelola kamus |
| **Frontend & Visualisasi** | Tailwind CSS 3.4.17 (lokal), Chart.js 4.4.3 (lokal) | UI responsif & grafik interaktif (offline-ready) |
| **Penyimpanan** | File-based (CSV, JSON, Excel di `runs/`) | Ringan, portable, tanpa setup database eksternal |

---

## 4. Evaluasi Model OCR (CLAHE vs Tanpa CLAHE)

Evaluasi dilakukan secara *exact-match* pada **31 dokumen invoice (96 baris item)** terhadap `ground_truth.xlsx`:

| Field Evaluasi | Mode CLAHE | Tanpa CLAHE | Selisih (Delta) |
| :--- | :---: | :---: | :---: |
| **Row All Match (Seluruh Field Benar)** | **95,83%** | 93,75% | **+2,08%** |
| Invoice ID | 100,00% | 100,00% | 0,00% |
| Customer | 100,00% | 100,00% | 0,00% |
| Tanggal Invoice | **97,92%** | 96,88% | **+1,04%** |
| Keterangan | **97,92%** | 96,88% | **+1,04%** |
| Jumlah (Jml) | 98,96% | 98,96% | 0,00% |
| Harga / Unit | 100,00% | 100,00% | 0,00% |
| Total Item | 100,00% | 100,00% | 0,00% |
| Grand Total | 100,00% | 100,00% | 0,00% |

**Kesimpulan Evaluasi:** Penambahan preprocessing **CLAHE** meningkatkan akurasi menyeluruh (*Row All Match*) sebesar **+2,08%** (dari 93,75% menjadi 95,83%), khususnya memperbaiki pembacaan **Tanggal Invoice** dan **Keterangan**.

---

## 5. Insight Utama Analisis Pola Rute & Armada

Dari **96 baris item** yang diekstrak (periode Juni–Oktober 2026), terdapat **93 item perjalanan** (134 unit disewa, total omset perjalanan **Rp 232.650.000**), **3 item non-perjalanan**, dan hanya **4 baris** yang masuk antrean review.

### A. Pola Koridor & Kategori Rute
- **Koridor Paling Dominan:** `SAMARINDA <-> BALIKPAPAN` menempati posisi #1 dengan **35 item (37,6% dari seluruh perjalanan)**, 52 unit, dan omset **Rp 57.750.000**.
- **Rute Dalam Kota Terbesar:** `SAMARINDA AREA` berada di posisi #2 dengan **16 item**, 22 unit, dan omset **Rp 47.000.000** (rata-rata Rp 2,94 juta/item).
- **Rute Bernilai Tinggi (*High-Value Route*):** `SAMARINDA - SANGATTA - SAMARINDA` hanya muncul **2 item** (9 unit), tetapi menghasilkan omset **Rp 31.000.000** (rata-rata Rp 15,5 juta/item). Rute luar kota lain yang menonjol: `BALIKPAPAN <-> SAMBOJA` (5 item, Rp 15,3 juta), `BONTANG - BERAU` (3 item, Rp 14,3 juta), dan `TANJUNG BATU - SAMARINDA` (3 item, Rp 12,5 juta).
- **Distribusi Kategori:** `ANTAR KOTA (SMD-BPP)` (35 item) > `LUAR KOTA` (24 item) > `DALAM KOTA / AREA` (19 item) > `BANDARA (APT)` (10 item) > `LEPAS KUNCI` (5 item).

### B. Performa Armada
- **Keluarga Innova (Paling Laris):** `INNOVA` (25 item, Rp 40,45 juta), `INNOVA REBORN` (7 item, Rp 37,40 juta — rata-rata tarif tinggi Rp 5,34 juta/item), dan `INNOVA ZENIX` (5 item, Rp 8,95 juta). Total kontribusi keluarga Innova: **Rp 86,80 juta**.
- **Keluarga Hiace (Penyumbang Omset Besar di Rute Grup/Luar Kota):** `HIACE`, `HIACE COMMUTER`, `HIACE 14 SEAT`, dan `HIACE PREMIO` (masing-masing 5 item; total 20 item, **Rp 83,20 juta**).
- **Avanza (Volume Tinggi, Tarif Ekonomis):** 19 item (20 unit), omset **Rp 22,45 juta** (rata-rata Rp 1,18 juta/item), dominan di koridor `SMD-BPP` dan `DALAM KOTA`.

### C. Jenis Layanan & Temuan Operasional
- **`DEDICATED`** (20 item) menghasilkan omset sangat besar (**Rp 85,30 juta**, rata-rata Rp 4,27 juta/item), jauh lebih tinggi per transaksi dibanding **`DROP / JEMPUT`** (27 item, Rp 27,50 juta, rata-rata Rp 1,02 juta/item).
- **Temuan Penting untuk Mitra:** Sebanyak **33 item (Rp 91,10 juta)** berstatus `TIDAK TERTULIS` karena nota tidak mencantumkan jenis layanan secara eksplisit. Standarisasi penulisan nota (seperti yang disusun di Tab *6. Panduan & Format*) akan meningkatkan kualitas data operasional ke depannya.

### D. Distribusi Bulanan
- Data tersebar di 5 bulan: Juni 2026 (1 baris), Juli 2026 (22 baris), Agustus 2026 (16 baris), September 2026 (29 baris), Oktober 2026 (26 baris), serta 2 baris tanpa tanggal.

---

## 6. Justifikasi Keputusan Teknis (FAQ Presentasi / Sidang)

### 1. Kenapa tidak diterapkan Forecasting atau Machine Learning lanjutan pada analisis rute?
- **Proyek sudah menerapkan Deep Learning:** Tahap inti ekstraksi data menggunakan **PaddleOCR** (model Deep Learning untuk deteksi & pengenalan teks) disertai eksperimen komparatif *CLAHE vs Tanpa CLAHE*.
- **Ukuran & rentang data belum memenuhi syarat *forecasting*:** Dataset saat ini terdiri dari **31 invoice (96 baris)** yang hanya mencakup ~4 bulan penuh (Juli–Oktober 2026, Juni hanya 1 baris). Model *time-series forecasting* (ARIMA, Prophet, LSTM, dll.) minimal membutuhkan data historis **12–24+ bulan** agar mampu menangkap tren dan pola musiman (*seasonality*). Jika dipaksakan pada 4 bulan data, hasil prediksi akan *overfitting* dan tidak valid secara statistik.
- **Pendekatan deskriptif + normalisasi *hybrid* paling tepat untuk skala data saat ini:** Transparan, dapat diaudit, akurat untuk pengambilan keputusan operasional, dan langsung bisa digunakan mitra.

### 2. Kenapa tidak dilakukan normalisasi Customer?
- **Sesuai ruang lingkup proyek:** Fokus utama adalah **analisis pola rute dan armada**, bukan segmentasi pelanggan (*CRM / Customer Analytics*).
- **Perbedaan struktur kolom:** Kolom `keterangan` berupa teks bebas panjang yang mencampur armada, rute, tanggal, durasi, dan layanan sehingga *wajib* dipecah dan dinormalisasi. Sementara `customer` sudah terpisah di kolom sendiri dengan akurasi ekstraksi **100%**.
- **Sifat data customer yang dinamis:** Nama pelanggan (PT, CV, instansi, perorangan) terus bertambah setiap ada klien baru, sehingga kamus aturan statis akan cepat usang. Normalisasi customer baru relevan jika proyek diperluas ke modul CRM menggunakan *master data customer* atau *fuzzy matching*.

### 3. Kenapa memakai pendekatan *Hybrid* (Kamus Aturan + Antrean Review Manual)?
- Penulisan nota di lapangan tidak selalu seragam (ada singkatan baru, typo OCR, atau format rute khusus).
- Pendekatan *hybrid* mengotomatiskan mayoritas kasus secara konsisten (**92 dari 96 baris otomatis valid**), sambil mengisolasi kasus ambigu ke **Antrean Review** agar tidak merusak akurasi dashboard.
- Melalui fitur **Kelola Kamus** di web (`runs/custom_dictionary.json`), admin bisa menambah armada, singkatan lokasi, dan kota luar kota baru tanpa mengubah kode program.

---

## 7. Keterbatasan & Rencana Pengembangan Lanjutan

### Keterbatasan Saat Ini
1. Aturan parser dikembangkan dan dievaluasi pada 31 sampel invoice yang sama; belum dilakukan pengujian ekstensif pada nota dengan tata letak berbeda di luar sampel.
2. Evaluasi menggunakan *exact-match* (perbedaan spasi/tanda baca kecil dihitung tidak cocok).
3. Penyimpanan masih berbasis file CSV/JSON (cocok untuk skala kecil–menengah, belum untuk transaksi konkuren banyak pengguna).

### Saran Pengembangan Lanjutan
1. **Fitur Pembuatan Invoice Digital (+ Cetak PDF):** Agar invoice baru langsung dibuat dengan format terstandar dan masuk ke dashboard tanpa melalui OCR.
2. **Time-Series Forecasting & Clustering:** Diterapkan setelah data historis terkumpul minimal 12–24 bulan untuk memprediksi permintaan armada dan omset bulanan.
3. **NLP / Named Entity Recognition (NER):** Menggantikan kamus regex saat variasi teks keterangan sudah mencapai ratusan–ribuan invoice.
4. **Normalisasi Customer & Modul CRM:** Menambahkan analisis *repeat order* dan *Top Customer* berbasis *master data* pelanggan.
5. **Migrasi Penyimpanan ke SQLite / PostgreSQL:** Untuk mendukung volume data besar dan akses multi-user.
