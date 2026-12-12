# Laporan Audit & Pembakuan Data (Tahap 1)

- **Waktu Audit**: `2026-12-05T07:55:26`
- **Status Seluruh Pemeriksaan**: **LULUS (PASS)**
- **Integritas `ground_truth.xlsx` (100% Read-Only)**: `31 dokumen / 96 baris` (SHA-256: `4c16133af5f05415...`, terakhir diubah `2026-12-03T20:20:02`)

## 1. Pemisahan Dataset Riset Resmi vs Operasional & Uji Coba
| Ruang Data | Direktori Citra | Direktori Artefak | Cakupan & Aturan |
| :--- | :--- | :--- | :--- |
| **Dataset Penelitian Resmi** | `images/` (31 citra) | `runs/clahe/` & `runs/no_clahe/` | Terkunci 31 dokumen (`inv_01`..`inv_31`, 96 baris). Read-only terhadap seluruh fitur input/hapus web. |
| **Ruang Kerja Operasional Mitra** | `data/operational/images/` | `runs/operational/` | Disemai dari 31 baseline + menampung upload invoice harian, invoice manual web, koreksi antrean review, & kamus operasional. |
| **Ruang Isolasi Uji Coba (Sandbox)** | `data/sandbox_test/images/` | `runs/sandbox/` | Menampung pengujian upload/input (`is_test=true`) tanpa mengotori KPI operasional maupun riset. |

## 2. Pembakuan Definisi KPI Pendapatan & Rekonsiliasi (Dataset Resmi 31 Dokumen)
| Kode | Komponen Rekonsiliasi | Cakupan | Nominal (Rp) | Keterangan |
| :--- | :--- | :--- | ---: | :--- |
| `A1_ITEM_MENTAH` | Subtotal Nilai Item Tertulis Mentah | 96 baris item | Rp 234,612,220 | Titik awal penjumlahan kolom Total item hasil OCR/GT |
| `A2_KOREKSI_FAKTUR` | Penyesuaian Salah Ketik Faktur Terdokumentasi (inv_08 #9) | 1 baris item (harga satuan & total tertukar di nota asli) | Rp 5,000,000 | Menambah Rp 5.000.000 agar cocok dengan Grand Total faktur inv_08 (Rp 50.000.000) |
| `A3_SUBTOTAL_ITEM_TERKOREKSI` | Subtotal Seluruh Item Terkoreksi (A1 + A2) | 96 baris item (transport + non-transport) | Rp 239,612,220 | Basis nilai kotor seluruh baris sebelum diskon faktur / pemisahan non-transport |
| `B1_POTONGAN_FAKTUR` | Dikurangi: Potongan / Diskon Tingkat Faktur (inv_13) | 31 dokumen faktur | Rp -200,000 | Pengurang di level dokumen faktur (bukan pada item rute tertentu) |
| `KPI_1_TOTAL_TAGIHAN_FAKTUR` | KPI RESMI 1 — Total Tagihan Faktur (Grand Total Dokumen = A3 - Potongan) | 31 dokumen faktur | Rp 239,412,220 | KPI Utama Level Dokumen/Keuangan (Selisih rekonsiliasi: Rp 0) |
| `C1_NON_PERJALANAN` | Dikurangi dari A3: Item Non-Perjalanan (Cancelation Fee, Operasional, Refreshment) | 3 baris item non-perjalanan | Rp -1,962,220 | Dikeluarkan dari analitik rute & armada agar tidak mendistorsi tarif sewa unit |
| `KPI_2_PENDAPATAN_TRANSPORTASI` | KPI RESMI 2 — Pendapatan Jasa Transportasi (A3 - Non-Perjalanan) | 93 baris item perjalanan | Rp 237,650,000 | KPI Utama Dashboard Analitik Rute, Koridor, & Armada |

## 3. Audit Evaluasi Field Kosong & Perbandingan Level Baris vs Dokumen
- **Row All-Match (10 Atribut Aktif, N=96 baris)**: CLAHE **93/96 (96.88%)** vs Tanpa CLAHE **91/96 (94.79%)**
- **Document Full-Match (N=31 dokumen)**: CLAHE **29/31 (93.55%)** vs Tanpa CLAHE **27/31 (87.10%)**

### Ringkasan Akurasi pada Sampel Terisi (Level Baris, N=96)
| Atribut | Level | Status Evaluasi | GT Terisi | CLAHE (Terisi) | Tanpa CLAHE (Terisi) | Positif Palsu (CLAHE / Non) |
| :--- | :--- | :--- | ---: | ---: | ---: | :---: |
| `invoice_id` | header_dokumen | `TIDAK_DIEVALUASI_GT_KOSONG` | 0/96 | N/A (GT Kosong) | N/A (GT Kosong) | 0 / 0 |
| `customer` | header_dokumen | `AKTIF` | 96/96 | 100.00% | 100.00% | 0 / 0 |
| `invoice_date` | header_dokumen | `AKTIF` | 94/96 | 97.87% | 96.81% | 0 / 0 |
| `keterangan` | baris_item | `AKTIF` | 96/96 | 98.96% | 97.92% | 0 / 0 |
| `jml` | baris_item | `AKTIF` | 94/96 | 98.94% | 98.94% | 0 / 0 |
| `harga_per_unit` | baris_item | `AKTIF` | 94/96 | 100.00% | 100.00% | 0 / 0 |
| `total` | baris_item | `AKTIF` | 96/96 | 100.00% | 100.00% | 0 / 0 |
| `potongan` | header_dokumen | `SAMPEL_TERBATAS` | 2/96 | 100.00% | 100.00% | 0 / 0 |
| `dp` | header_dokumen | `SAMPEL_TERBATAS` | 17/96 | 100.00% | 100.00% | 0 / 0 |
| `grand_total` | header_dokumen | `AKTIF` | 96/96 | 100.00% | 100.00% | 0 / 0 |
| `sisa` | header_dokumen | `SAMPEL_TERBATAS` | 17/96 | 100.00% | 100.00% | 0 / 0 |

### Ringkasan Atribut Header Level Dokumen (N=31)
| Atribut Header | Status Evaluasi | Dokumen GT Terisi | CLAHE (Terisi) | Tanpa CLAHE (Terisi) | CLAHE (Semua 31 Dok) | Tanpa CLAHE (Semua 31 Dok) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| `invoice_id` | `TIDAK_DIEVALUASI_GT_KOSONG` | 0/31 | N/A (GT Kosong) | N/A (GT Kosong) | 100.00% | 100.00% |
| `customer` | `AKTIF` | 31/31 | 100.00% | 100.00% | 100.00% | 100.00% |
| `invoice_date` | `AKTIF` | 29/31 | 96.55% | 93.10% | 96.77% | 93.55% |
| `potongan` | `SAMPEL_TERBATAS` | 1/31 | 100.00% | 100.00% | 100.00% | 100.00% |
| `dp` | `SAMPEL_TERBATAS` | 3/31 | 100.00% | 100.00% | 100.00% | 100.00% |
| `grand_total` | `AKTIF` | 31/31 | 100.00% | 100.00% | 100.00% | 100.00% |
| `sisa` | `SAMPEL_TERBATAS` | 3/31 | 100.00% | 100.00% | 100.00% | 100.00% |
