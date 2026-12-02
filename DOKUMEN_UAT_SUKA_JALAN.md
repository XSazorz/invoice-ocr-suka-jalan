# User Acceptance Testing (UAT) – SM

## Sistem Ekstraksi Invoice OCR dan Analisis Pola Rute Menggunakan Metode PaddleOCR dan CLAHE pada CV. Suka Jalan Indonesia

---

## Bagian 1: Perancangan UAT (*UAT Planning*)

### 1. Perancangan UAT (*UAT Planning*)
Memastikan Dashboard dan Sistem Analisis untuk **"Sistem Ekstraksi Invoice OCR dan Analisis Pola Rute Menggunakan Metode PaddleOCR dan CLAHE pada CV. Suka Jalan Indonesia"** dapat berfungsi dengan baik dan mudah digunakan sesuai kebutuhan Mitra, yang mencakup dua bagian utama:

a) **Modul 1: Siklus Sains Data** — meliputi pengelolaan dan pengunggahan gambar nota, peningkatan kejelasan/kontras gambar nota beserta pembacaan teks otomatis, perbandingan tingkat ketepatan pembacaan antara mode dengan dan tanpa perbaikan kontras gambar terhadap data acuan yang benar, perapian pola rute menggunakan kamus dan daftar baris yang perlu diperiksa ulang, serta **Exploratory Data Analysis (EDA)** (profil kualitas data, sebaran durasi & jumlah item per nota, statistik deskriptif, dan ekspor laporan Excel).  
b) **Modul 2: Deployment Mitra** — meliputi Dashboard Pola Rute & Armada (kartu ringkasan, grafik interaktif, penyaring data, tabel silang armada dan kategori rute, daftar nota sesuai penyaring, serta unduh data ke format tabel Excel/CSV), fitur Pembuatan Nota Baru & Cetak PDF dengan tampilan nota resmi mitra, serta halaman Panduan & Standar Penulisan.  
c) Menyusun jadwal dan kebutuhan pengujian, serta menetapkan kriteria keberhasilan (*acceptance criteria*) minimal mencapai **85%** pada penilaian Kualitas Perangkat Lunak Model **ISO/IEC 9126**.  
d) Ruang lingkup pengujian melibatkan pihak internal dan perwakilan manajemen **CV. Suka Jalan Indonesia** (Pimpinan/Pemilik dan Admin Operasional).

### 2. Penyusunan Skenario Pengujian (*Test Case Design*)
a) Pihak **CV. Suka Jalan Indonesia** bersama Developer menyusun skenario pengujian sesuai alur kerja sehari-hari, mulai dari mengunggah foto nota baru, memeriksa kejelasan gambar dan hasil bacaan teks otomatis, membandingkan ketepatan pembacaan, memperbaiki baris yang perlu dicek, menambahkan kamus armada/lokasi, meninjau hasil EDA beserta laporan Excel-nya, menyaring laporan pada dashboard, hingga membuat dan mencetak nota baru.  
b) Developer menyiapkan lembar kuesioner Asesmen Kualitas Software Model **ISO/IEC 9126**.

### 3. Penyiapan Lingkungan Pengujian dan Data Uji (*Test Environment Setup*)
Aplikasi dijalankan secara lokal (*offline*, tanpa memerlukan koneksi internet) melalui berkas `run_web.bat` dan dibuka lewat browser pada alamat `http://127.0.0.1:8000`. Data uji terdiri dari **31 dokumen nota historis (96 baris item)** periode **Juni – Oktober 2026** beserta data acuan yang benar sebagai pembanding, ditambah **1–2 gambar nota uji baru** untuk menguji pembacaan otomatis dan pembuatan nota langsung di aplikasi.

### 4. Pelaksanaan Pengujian (*Test Execution*)
a) Penguji mencoba aplikasi secara langsung pada setiap menu. Setiap langkah dicocokkan dengan hasil yang diharapkan. Kolom Status diberi tanda **Pass** apabila berjalan sesuai harapan, atau **Fail** apabila ditemukan kendala atau ketidaksesuaian.  
b) Penguji (pengguna akhir) mengisi kuesioner penilaian Kualitas Software Model **ISO/IEC 9126**.

### 5. Dokumentasi dan Evaluasi (*Documentation & Evaluation*)
a) Seluruh hasil pengujian dicatat pada Tabel Eksekusi Uji. Setiap bagian yang berstatus **Fail** akan diperbaiki oleh Developer dan diuji ulang hingga seluruhnya berstatus **Pass**.  
b) Developer merekapitulasi nilai kuesioner **ISO/IEC 9126** untuk menghitung persentase akhir ketercapaian standar minimal **85%**.

### 6. Persetujuan dan Pengesahan (*Sign-Off*)
Pimpinan/Pemilik **CV. Suka Jalan Indonesia** menandatangani Berita Acara Penerimaan Hasil UAT sebagai pernyataan resmi bahwa sistem telah diuji dan diterima.

---

## Bagian 2: Dokumen UAT & Tabel Eksekusi Uji (*Test Execution Sheet*)

### Kop & Identitas Dokumen

| Institusi | Judul Dokumen | Developer |
| :--- | :--- | :--- |
| **PROGRAM STUDI D3 TEKNIK INFORMATIKA**<br>JURUSAN TEKNOLOGI INFORMASI<br>**POLITEKNIK NEGERI SAMARINDA (POLNES)** | **DOKUMEN UAT (USER ACCEPTANCE TESTING)**<br>**CAPSTONE PROJECT TH. 2026** | **Sayyid Ali Saghir**<br>NIM: 246152023 |

| Keterangan | Detail |
| :--- | :--- |
| **Nama Produk Teknologi Capstone Project** | Sistem Ekstraksi Invoice OCR dan Analisis Pola Rute Menggunakan Metode PaddleOCR dan CLAHE pada CV. Suka Jalan Indonesia |
| **Jenis Capstone Project** | SM (*Scientific Method*) |
| **Mitra** | CV. Suka Jalan Indonesia |
| **Jenis Pengujian** | Beta Testing |
| **Tanggal Pengujian** | ……………………………… |
| **Nama Penguji** | ……………………………… |
| **Peran / Akses** | ……………………………… |

---

### MODUL 1: SIKLUS SAINS DATA

#### Business Understanding

| Aspek | Uraian |
| :--- | :--- |
| **Sasaran Bisnis** | Mempercepat pencatatan data nota sewa kendaraan dan menyediakan gambaran pola rute serta kinerja armada berbasis data agar membantu pengambilan keputusan operasional CV. Suka Jalan Indonesia. |
| **Definisi Masalah** | Nota sewa kendaraan selama ini masih tersimpan sebagai gambar dengan penulisan keterangan bebas (jenis kendaraan, rute, tanggal, lama sewa, dan layanan digabung dalam satu kalimat), sehingga rekap manual memakan waktu, rawan salah ketik, dan menyulitkan pemantauan rute teramai maupun armada terlaris. |
| **Target Solusi** | Menyediakan sistem yang mampu memperjelas gambar nota dan membaca isinya secara otomatis, membuktikan ketepatan hasil bacaan dibanding data acuan yang benar, merapikan data rute menggunakan kamus serta daftar pemeriksaan ulang, mengeksplorasi profil dan statistik data (EDA), dan menampilkannya pada dashboard interaktif lengkap dengan fitur pembuatan nota resmi. |

#### Tabel Pengujian Modul 1

| ID | Tahap | Skenario Pengujian | Langkah-Langkah Pengujian | Hasil yang Diharapkan | Status (Pass/Fail) | Catatan / Kendala |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| **UAT-1.1** | **Data Understanding** | Kelengkapan daftar nota historis serta kemudahan mencari, mengunggah, dan menghapus nota. | 1. Klik menu **"1. Data Understanding"** pada panel kiri. | 1. Halaman terbuka dan menampilkan 4 kartu ringkasan (Total Dokumen Invoice, Total Baris Item, Persentase kecocokan seluruh baris data, dan Total Nilai Item) beserta tabel Daftar Dokumen Invoice. | [ ] Pass<br>[ ] Fail | |
| | | | 2. Ketik nama pelanggan atau nama berkas nota pada kotak pencarian di atas tabel. | 2. Tabel langsung menyaring dan hanya menampilkan nota yang cocok dengan kata kunci yang diketik. | [ ] Pass<br>[ ] Fail | |
| | | | 3. Pada bagian unggah nota baru, pilih gambar nota (`.jpg`/`.png`), lalu klik **"Upload & Proses OCR"**. | 3. Gambar berhasil diunggah dan dibaca otomatis hingga dirapikan pola rutenya; muncul pesan berhasil, nota baru masuk ke tabel, dan angka ringkasan bertambah. | [ ] Pass<br>[ ] Fail | |
| | | | 4. Klik tombol **"Hapus"** pada nota uji yang baru diunggah, lalu setujui konfirmasi penghapusan. | 4. Nota uji beserta seluruh baris itemnya terhapus dari daftar dan angka ringkasan kembali menyesuaikan. | [ ] Pass<br>[ ] Fail | |
| **UAT-1.2** | **Preprocessing & OCR (CLAHE)** | Kejelasan hasil perbaikan kontras gambar nota serta kelengkapan teks dan rincian data yang dibaca otomatis. | 1. Klik menu **"2. Preprocessing & OCR"** (atau klik salah satu baris nota pada menu 1). | 1. Halaman terbuka dan menampilkan pilihan daftar nota untuk diperiksa. | [ ] Pass<br>[ ] Fail | |
| | | | 2. Pilih salah satu nota, lalu bandingkan gambar **Citra Asli** dan **Hasil Perbaikan Kontras (CLAHE)**. | 2. Kedua gambar tampil berdampingan; gambar hasil perbaikan kontras terlihat lebih jelas dan tulisan pada nota lebih mudah terbaca. | [ ] Pass<br>[ ] Fail | |
| | | | 3. Periksa kotak teks hasil bacaan nota dan kotak rincian data di bawah gambar. | 3. Tampil teks hasil bacaan nota dan rincian data yang sudah tersusun otomatis (pelanggan, tanggal, item, jumlah, harga, total, serta grand total), disertai catatan peringatan bila ada selisih hitungan. | [ ] Pass<br>[ ] Fail | |
| | | | 4. Ganti pilihan ke nota yang lain. | 4. Gambar, teks hasil bacaan, dan rincian data otomatis berganti sesuai nota yang dipilih. | [ ] Pass<br>[ ] Fail | |
| **UAT-1.3** | **Evaluasi Model OCR (CLAHE vs Tanpa CLAHE)** | Perbandingan ketepatan pembacaan otomatis dengan dan tanpa perbaikan kontras gambar terhadap data acuan yang benar. | 1. Klik menu **"3. Evaluasi Model OCR"**. | 1. Halaman terbuka menampilkan grafik perbandingan ketepatan bacaan mode dengan perbaikan kontras (CLAHE) vs Tanpa CLAHE serta tabel ringkasan per bagian data. | [ ] Pass<br>[ ] Fail | |
| | | | 2. Periksa tabel ringkasan ketepatan tiap bagian data dan kolom selisihnya. | 2. Persentase kecocokan seluruh baris data tampil jelas (mode perbaikan kontras **95,83%** vs tanpa perbaikan kontras **93,75%**, meningkat **+2,08%**). | [ ] Pass<br>[ ] Fail | |
| | | | 3. Amati daftar **baris yang berbeda antara data acuan dan hasil bacaan otomatis** pada tombol **"Mode CLAHE"**, lalu klik tombol **"Tanpa CLAHE"**. | 3. Jumlah dan daftar baris yang berbeda antara data acuan dan hasil bacaan otomatis berubah mengikuti mode yang dipilih, sehingga perbedaan hasil bacaan mudah dibandingkan. | [ ] Pass<br>[ ] Fail | |
| **UAT-1.4** | **Normalisasi Pola Rute (*Hybrid*)** | Kerapian hasil pengelompokan keterangan bebas menjadi data rute, perbaikan baris yang perlu dicek, dan pengaturan kamus armada/lokasi. | 1. Klik menu **"4. Normalisasi Pola Rute"**. | 1. Halaman terbuka menampilkan keterangan asli nota yang sudah dipisahkan menjadi kolom Armada, Koridor Rute, Kategori, Layanan, Durasi, Unit, dan Status Pemeriksaan. | [ ] Pass<br>[ ] Fail | |
| | | | 2. Ketik kata kunci (misal `SAMARINDA` atau `INNOVA`) pada kotak pencarian, lalu klik tombol **"Antrean Review"**. | 2. Tabel menyaring data sesuai kata kunci dan tombol *Antrean Review* hanya menampilkan baris yang perlu dicek ulang beserta alasannya. | [ ] Pass<br>[ ] Fail | |
| | | | 3. Klik **"Edit"** pada salah satu baris, perbaiki datanya, hilangkan centang *Masih Perlu Review*, lalu klik **"Simpan & Tandai Terverifikasi"**. | 3. Perubahan tersimpan aman ke penyimpanan data hasil koreksi, status baris berubah menjadi terverifikasi/dikoreksi manual, jumlah antrean berkurang, dan dashboard ikut terbarui. | [ ] Pass<br>[ ] Fail | |
| | | | 4. Klik **"Kelola Kamus"**, tambahkan 1 contoh nama armada/singkatan lokasi/kota luar kota baru, lalu hapus kembali contoh tersebut dengan tanda `×`. | 4. Entri baru masuk ke daftar kamus singkatan/lokasi di sistem, tampil pada daftar kamus, dapat dihapus kembali, dan data rute langsung menyesuaikan. | [ ] Pass<br>[ ] Fail | |
| **UAT-1.5** | **Exploratory Data Analysis (EDA)** | Gambaran profil kualitas data, sebaran karakteristik transaksi, statistik deskriptif, serta unduh laporan EDA dalam format Excel. | 1. Klik menu **"5. Exploratory Data Analysis"** pada panel kiri. | 1. Halaman terbuka dan menampilkan 4 kartu profil data (Proporsi Item Perjalanan, Kelengkapan Tanggal & Layanan, Rata-rata & Median Nilai Item, serta Kesiapan Data Bebas Review). | [ ] Pass<br>[ ] Fail | |
| | | | 2. Amati 4 grafik eksplorasi (Distribusi Jumlah Item per Nota, Komposisi Status Kualitas Data, Distribusi Durasi Sewa, dan Rata-rata vs Tarif Maksimum per Kategori Rute). | 2. Keempat grafik tampil rapi, mudah dibaca, dan menampilkan keterangan angka saat kursor diarahkan ke batang/bagian grafik. | [ ] Pass<br>[ ] Fail | |
| | | | 3. Periksa tabel **Statistik Deskriptif Variabel Numerik**. | 3. Tampil ringkasan Jumlah Data, Rata-rata, Median, Minimum, dan Maksimum untuk Nilai Item, Jumlah Unit, Durasi Sewa, serta Waktu Proses OCR. | [ ] Pass<br>[ ] Fail | |
| | | | 4. Klik tombol **"Unduh Laporan EDA (Excel .xlsx)"**, lalu buka berkas yang terunduh di Microsoft Excel. | 4. Berkas Excel (`laporan_eda_suka_jalan.xlsx`) berhasil diunduh dan terbuka rapi berisi 6 lembar (Ringkasan EDA, Statistik Deskriptif, Item per Nota, Status Data, Distribusi Durasi, dan Tarif per Kategori). | [ ] Pass<br>[ ] Fail | |

---

### MODUL 2: DEPLOYMENT

| ID | Fitur / Prosedur Uji | Skenario Pengujian | Langkah-Langkah Pengujian | Hasil yang Diharapkan | Status (Pass/Fail) | Catatan / Kendala |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| **UAT-2.1** | **Fungsional Antarmuka & Navigasi** | Kemudahan membuka aplikasi secara lokal (*offline*) dan berpindah antarhalaman oleh admin maupun pimpinan mitra. | 1. Jalankan aplikasi melalui `run_web.bat`, lalu buka alamat `http://127.0.0.1:8000` di browser. | 1. Aplikasi terbuka lancar tanpa memerlukan internet; logo dan nama CV. Suka Jalan Indonesia tampil jelas di panel kiri. | [ ] Pass<br>[ ] Fail | |
| | | | 2. Klik menu **"1. Data Understanding"** hingga **"8. Panduan & Format"** secara berurutan. | 2. Seluruh 8 halaman terbuka tanpa kesalahan, tata letak rapi, dan penanda menu aktif berpindah sesuai pilihan. | [ ] Pass<br>[ ] Fail | |
| **UAT-2.2** | **Dashboard Analisis Pola Rute & Armada** | Penyajian ringkasan dan grafik pola rute, armada, jenis layanan, serta pendapatan yang dapat disaring sesuai kebutuhan laporan. | 1. Klik menu **"6. Dashboard Pola Rute"**. | 1. Tampil 4 kartu ringkasan (Invoice Aktif, Item Perjalanan, Total Unit Disewa, Total Pendapatan Perjalanan), 4 grafik utama, tabel silang Armada × Kategori Rute, dan daftar nota yang sesuai penyaring. | [ ] Pass<br>[ ] Fail | |
| | | | 2. Pilih kombinasi penyaring pada **Filter Bulan**, **Kategori Rute**, dan **Jenis Armada**. | 2. Seluruh angka ringkasan, keempat grafik, tabel silang, dan daftar nota di bagian bawah otomatis menyesuaikan pilihan penyaring. | [ ] Pass<br>[ ] Fail | |
| | | | 3. Klik salah satu baris pada tabel **Daftar Invoice & Item Terfilter**. | 3. Aplikasi langsung membuka tampilan rincian nota tersebut pada menu **"2. Preprocessing & OCR"**. | [ ] Pass<br>[ ] Fail | |
| | | | 4. Kembali ke menu 6, lalu klik **"Reset Filter"**. | 4. Seluruh penyaring kembali ke pilihan *Semua* dan menampilkan keseluruhan data. | [ ] Pass<br>[ ] Fail | |
| | | | 5. Klik tombol **"Unduh Data Normalisasi (CSV)"**, **"Unduh Rekap Rute (CSV)"**, dan **"Unduh Antrean Review (CSV)"**. | 5. Ketiga berkas rekap berhasil diunduh dan dapat dibuka rapi di Microsoft Excel. | [ ] Pass<br>[ ] Fail | |
| **UAT-2.3** | **Buat Invoice Baru & Cetak PDF** | Kemudahan membuat nota resmi menggunakan tampilan nota CV. Suka Jalan Indonesia, menyimpan ke PDF, dan memasukkannya otomatis ke dashboard. | 1. Klik menu **"7. Buat Invoice"**. | 1. Halaman terbuka menampilkan formulir pembuatan nota dan pratinjau nota resmi CV. Suka Jalan Indonesia. | [ ] Pass<br>[ ] Fail | |
| | | | 2. Isi Nama Pelanggan, pilih Tanggal Invoice, isi item (Armada, Rute, Jenis Layanan, Durasi, Unit, Harga/Unit), lalu klik **"+ Tambah Item"** dan isi Potongan/DP bila diperlukan. | 2. Subtotal, Grand Total, Potongan, DP, dan Sisa terhitung otomatis; pratinjau nota langsung terbarui secara langsung dengan susunan tulisan yang rapi. | [ ] Pass<br>[ ] Fail | |
| | | | 3. Klik tombol **"Cetak / Simpan PDF"**, lalu pilih *Save as PDF* pada jendela cetak. | 3. Tampilan cetak hanya memuat satu lembar nota A4 resmi (tanpa menu samping maupun formulir) dan berkas PDF berhasil disimpan. | [ ] Pass<br>[ ] Fail | |
| | | | 4. Klik **"Simpan ke Sistem & Dashboard"**, lalu periksa menu 1, menu 5 (EDA), dan menu 6 (Dashboard). | 4. Muncul pesan berhasil; nota baru langsung muncul pada Daftar Dokumen (menu 1) dan otomatis masuk dalam hitungan EDA (menu 5) serta Dashboard (menu 6). | [ ] Pass<br>[ ] Fail | |
| **UAT-2.4** | **Panduan & Standar Format** | Ketersediaan petunjuk pemakaian aplikasi dan standar penulisan rute, armada, serta layanan bagi admin operasional. | 1. Klik menu **"8. Panduan & Format"**. | 1. Halaman terbuka menampilkan panduan unggah nota, cara memperbaiki baris yang perlu dicek, contoh penulisan rute, daftar singkatan lokasi (`SMD`, `BPP`, `APT`, dll.), tabel kategori rute, daftar armada, jenis layanan, serta format bulan dan durasi. | [ ] Pass<br>[ ] Fail | |
| | | | 2. Klik tombol pintas **"Ke Upload Invoice"**, **"Ke Antrean Review"**, dan **"Kelola Kamus"**. | 2. Setiap tombol langsung membuka halaman atau jendela pengaturan yang sesuai. | [ ] Pass<br>[ ] Fail | |

---

## Bagian 3: Kuesioner Asesmen Kualitas Software Model ISO/IEC 9126

### Identitas Pengujian Kuesioner

| Keterangan | Detail |
| :--- | :--- |
| **Nama Produk Teknologi Capstone Project** | Sistem Ekstraksi Invoice OCR dan Analisis Pola Rute Menggunakan Metode PaddleOCR dan CLAHE pada CV. Suka Jalan Indonesia |
| **Jenis Capstone Project** | SM (*Scientific Method*) |
| **Mitra** | CV. Suka Jalan Indonesia |
| **Jenis Pengujian** | Asesmen Kualitas Software Model ISO/IEC 9126 |
| **Tanggal Pengujian** | ……………………………… |
| **Nama Penguji** | ……………………………… |
| **Peran / Akses** | ……………………………… |

> **Petunjuk Pengisian:** Berilah tanda centang (`✓`) pada kolom angka yang paling sesuai dengan penilaian Anda.  
> **1** = Sangat Tidak Setuju | **2** = Tidak Setuju | **3** = Ragu-ragu | **4** = Setuju | **5** = Sangat Setuju

### 1. Functionality
*Kemampuan software untuk menyediakan fungsi yang memenuhi kebutuhan yang dinyatakan maupun tersirat saat digunakan dalam kondisi yang telah ditentukan.*

| No. | Sub-Karakteristik | Deskripsi | 1 (STS) | 2 (TS) | 3 (R) | 4 (S) | 5 (SS) |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | Suitability | Software telah menyediakan fungsi-fungsi yang tepat | [ ] | [ ] | [ ] | [ ] | [ ] |
| 2 | Accuracy | Software memberikan hasil yang benar/sesuai | [ ] | [ ] | [ ] | [ ] | [ ] |
| 3 | Security | Software dapat mencegah akses dan modifikasi data yang tidak sah | [ ] | [ ] | [ ] | [ ] | [ ] |
| 4 | Interoperability | Software dapat berinteraksi dengan sistem lain yang telah ditentukan | [ ] | [ ] | [ ] | [ ] | [ ] |
| 5 | Compliance | Software telah memenuhi standar dan kebutuhan sesuai peraturan yang berlaku | [ ] | [ ] | [ ] | [ ] | [ ] |

### 2. Reliability
*Kemampuan software untuk mempertahankan tingkat kinerjanya dalam kondisi tertentu selama jangka waktu tertentu.*

| No. | Sub-Karakteristik | Deskripsi | 1 (STS) | 2 (TS) | 3 (R) | 4 (S) | 5 (SS) |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | Maturity | Software tidak pernah/sangat jarang mengalami kegagalan fungsi | [ ] | [ ] | [ ] | [ ] | [ ] |
| 2 | Fault Tolerance | Software mampu mempertahankan kinerjanya jika terjadi kesalahan | [ ] | [ ] | [ ] | [ ] | [ ] |
| 3 | Recoverability | Software mampu membangun kembali tingkat kinerja ketika terjadi kegagalan sistem, termasuk data dan koneksi jaringan | [ ] | [ ] | [ ] | [ ] | [ ] |
| 4 | Compliance | Software telah memenuhi standar keandalan | [ ] | [ ] | [ ] | [ ] | [ ] |

### 3. Usability
*Kemampuan software untuk dipahami, dipelajari, dan digunakan, serta daya tariknya bagi pengguna.*

| No. | Sub-Karakteristik | Deskripsi | 1 (STS) | 2 (TS) | 3 (R) | 4 (S) | 5 (SS) |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | Understandability | Software mudah dipahami | [ ] | [ ] | [ ] | [ ] | [ ] |
| 2 | Learnability | Software mudah dipelajari | [ ] | [ ] | [ ] | [ ] | [ ] |
| 3 | Operability | Software mudah dioperasikan | [ ] | [ ] | [ ] | [ ] | [ ] |
| 4 | Attractiveness | Software memiliki antarmuka yang menarik bagi pengguna | [ ] | [ ] | [ ] | [ ] | [ ] |
| 5 | Compliance | Software telah memenuhi standar kegunaan | [ ] | [ ] | [ ] | [ ] | [ ] |

### 4. Efficiency
*Kemampuan software untuk memberikan kinerja yang memadai sebanding dengan jumlah sumber daya yang digunakan.*

| No. | Sub-Karakteristik | Deskripsi | 1 (STS) | 2 (TS) | 3 (R) | 4 (S) | 5 (SS) |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | Time behavior | Software mampu memberikan respon dan waktu pengolahan yang sesuai saat melakukan fungsinya | [ ] | [ ] | [ ] | [ ] | [ ] |
| 2 | Resource behavior | Software mampu menggunakan sumber daya yang dimilikinya | [ ] | [ ] | [ ] | [ ] | [ ] |
| 3 | Compliance | Software telah memenuhi standar efisiensi | [ ] | [ ] | [ ] | [ ] | [ ] |

### 5. Maintainability
*Kemampuan software untuk dimodifikasi, termasuk perbaikan, peningkatan, atau adaptasi.*

| No. | Sub-Karakteristik | Deskripsi | 1 (STS) | 2 (TS) | 3 (R) | 4 (S) | 5 (SS) |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | Analyzability | Software mampu mendiagnosis kekurangan atau penyebab kegagalan | [ ] | [ ] | [ ] | [ ] | [ ] |
| 2 | Changeability | Software dapat dimodifikasi | [ ] | [ ] | [ ] | [ ] | [ ] |
| 3 | Stability | Software mampu meminimalkan efek tak terduga dari modifikasi yang dilakukan | [ ] | [ ] | [ ] | [ ] | [ ] |
| 4 | Testability | Software mampu dimodifikasi dan divalidasi dengan software lain | [ ] | [ ] | [ ] | [ ] | [ ] |
| 5 | Compliance | Software telah memenuhi standar pemeliharaan | [ ] | [ ] | [ ] | [ ] | [ ] |

### 6. Portability
*Kemampuan software untuk dipindahkan dari satu lingkungan ke lingkungan lain.*

| No. | Sub-Karakteristik | Deskripsi | 1 (STS) | 2 (TS) | 3 (R) | 4 (S) | 5 (SS) |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | Adaptability | Software mampu diadaptasikan pada lingkungan yang berbeda-beda | [ ] | [ ] | [ ] | [ ] | [ ] |
| 2 | Installability | Software mampu diinstal dalam lingkungan yang berbeda-beda | [ ] | [ ] | [ ] | [ ] | [ ] |
| 3 | Coexistence | Software mampu berdampingan dengan perangkat lunak lainnya dalam satu lingkungan dengan berbagi sumber daya | [ ] | [ ] | [ ] | [ ] | [ ] |
| 4 | Replaceability | Software mampu digunakan sebagai pengganti perangkat lunak lainnya | [ ] | [ ] | [ ] | [ ] | [ ] |
| 5 | Compliance | Software telah memenuhi standar portabilitas | [ ] | [ ] | [ ] | [ ] | [ ] |

---

## Bagian 4: Berita Acara Penerimaan Hasil UAT (*Sign-Off*)

| Institusi | Berita Acara |
| :--- | :--- |
| **PROGRAM STUDI D3 TEKNIK INFORMATIKA**<br>JURUSAN TEKNOLOGI INFORMASI<br>**POLITEKNIK NEGERI SAMARINDA (POLNES)** | **BERITA ACARA PENERIMAAN HASIL UAT (USER ACCEPTANCE TESTING)**<br>**(SIGN – OFF) – CAPSTONE PROJECT TH. 2026** |

| Keterangan | Detail |
| :--- | :--- |
| **Nama Produk Teknologi Capstone Project** | Sistem Ekstraksi Invoice OCR dan Analisis Pola Rute Menggunakan Metode PaddleOCR dan CLAHE pada CV. Suka Jalan Indonesia |
| **Jenis Capstone Project** | SM (*Scientific Method*) |
| **Mitra** | CV. Suka Jalan Indonesia (Pimpinan/Pemilik: Berliano Yusuf K.) |

Berdasarkan pelaksanaan *User Acceptance Testing* (UAT) yang dilakukan pada tanggal ………………………… terhadap Website **Sistem Ekstraksi Invoice OCR dan Analisis Pola Rute Menggunakan Metode PaddleOCR dan CLAHE pada CV. Suka Jalan Indonesia**, dengan hasil sebagai berikut:

1. **Status Beta Testing:** Pass / Fail *(coret yang tidak perlu)*
2. **Asesmen Kualitas Software Model ISO/IEC 9126:** ……… % *(Sangat Baik / Baik)*

maka produk teknologi dinyatakan:

- **[   ] DISETUJUI PENUH:** Seluruh modul bekerja dengan baik secara terpadu dan sistem siap digunakan pada kegiatan operasional mitra.
- **[   ] DISETUJUI DENGAN PERBAIKAN CATATAN:** Sistem dapat digunakan, namun pengembang wajib menyelesaikan kendala ringan (perbaikan minor) maksimal 7 hari kerja setelah penandatanganan ini.
- **[   ] DITOLAK:** Ditemukan kendala utama pada salah satu fungsi inti sistem (seperti gagal membaca nota, gagal menyimpan hasil koreksi, atau dashboard tidak tampil) yang mewajibkan perbaikan menyeluruh sebelum dijadwalkan pengujian ulang.

| Developer | Pimpinan / Pemilik Mitra |
| :---: | :---: |
| <br><br><br> | <br><br><br> |
| **Sayyid Ali Saghir**<br>NIM: 246152023<br>Tanggal: …………………… | **Berliano Yusuf K.**<br>CV. Suka Jalan Indonesia<br>Tanggal: …………………… |
