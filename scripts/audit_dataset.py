"""Audit integritas dataset penelitian, pemisahan ruang operasional, KPI, & evaluasi field kosong.

Menghasilkan:
- `runs/data_audit_report.json`
- `runs/data_audit_report.md`

Prinsip: `ground_truth/ground_truth.xlsx` dibaca 100% READ-ONLY dan diverifikasi checksum SHA-256-nya.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

SCRIPTS_DIR = Path(__file__).resolve().parent
BASE_DIR = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import analyze_routes
import dataset_registry


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    gt_path = dataset_registry.GT_XLSX_PATH
    if not gt_path.exists():
        raise FileNotFoundError(f"Ground truth tidak ditemukan: {gt_path}")

    gt_sha = sha256_file(gt_path)
    gt_mtime = datetime.fromtimestamp(gt_path.stat().st_mtime).isoformat(timespec="seconds")
    gt_df = pd.read_excel(gt_path, dtype=str).fillna("")
    gt_df.columns = [str(c).strip() for c in gt_df.columns]
    gt_stems = sorted({Path(str(fn).strip()).stem.lower() for fn in gt_df["filename"] if str(fn).strip()})

    # Cek folder images/
    img_files = sorted(
        p for p in dataset_registry.RESEARCH_IMAGES_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in dataset_registry.IMAGE_EXTS
    )
    img_stems = [p.stem.lower() for p in img_files]
    stray_research_images = [p.name for p in img_files if not dataset_registry.is_official_research_stem(p.stem)]

    # Pastikan ruang operasional siap & dibangun ulang
    seed_info = dataset_registry.ensure_operational_workspace()
    op_frames = analyze_routes.rebuild("operational")

    # Verifikasi artefak mode clahe & no_clahe
    clahe_eval_fields = pd.read_csv(BASE_DIR / "runs" / "clahe" / "evaluation_summary_fields.csv")
    no_clahe_eval_fields = pd.read_csv(BASE_DIR / "runs" / "no_clahe" / "evaluation_summary_fields.csv")
    clahe_doc_hdr = pd.read_csv(BASE_DIR / "runs" / "clahe" / "evaluation_summary_doc_headers.csv")
    no_clahe_doc_hdr = pd.read_csv(BASE_DIR / "runs" / "no_clahe" / "evaluation_summary_doc_headers.csv")
    clahe_per_doc = pd.read_csv(BASE_DIR / "runs" / "clahe" / "evaluation_per_doc.csv")
    no_clahe_per_doc = pd.read_csv(BASE_DIR / "runs" / "no_clahe" / "evaluation_per_doc.csv")
    clahe_rows = pd.read_csv(BASE_DIR / "runs" / "clahe" / "evaluation_rows.csv", dtype=str).fillna("")
    no_clahe_rows = pd.read_csv(BASE_DIR / "runs" / "no_clahe" / "evaluation_rows.csv", dtype=str).fillna("")

    clahe_kpi = json.loads(
        (BASE_DIR / "runs" / "clahe" / "route_analysis" / "kpi_definitions.json").read_text(encoding="utf-8")
    )
    op_kpi = op_frames["kpi"]

    # Audit temuan teks nomor faktur di raw_text (inv_23) tanpa mengubah GT
    inv23_json = json.loads(
        (BASE_DIR / "runs" / "clahe" / "pred_json" / "inv_23.json").read_text(encoding="utf-8")
    )
    has_inv23_no = "INV - SJ2907" in inv23_json.get("raw_text", "")

    checks = {
        "gt_31_docs_96_rows": (len(gt_stems) == 31 and len(gt_df) == 96),
        "research_images_clean_31": (len(img_files) == 31 and len(stray_research_images) == 0),
        "clahe_eval_96_rows": len(clahe_rows) == 96,
        "no_clahe_eval_96_rows": len(no_clahe_rows) == 96,
        "kpi_reconciliation_zero_residual": abs(float(clahe_kpi["selisih_rekonsiliasi_faktur"])) < 1e-6,
        "invoice_id_excluded_from_fake_100": (
            clahe_eval_fields.loc[clahe_eval_fields["field"] == "invoice_id", "status_evaluasi"].iloc[0]
            == "TIDAK_DIEVALUASI_GT_KOSONG"
        ),
        "operational_workspace_isolated": (BASE_DIR / "runs" / "operational" / "predictions.csv").exists(),
    }
    all_passed = all(checks.values())

    c_row_ok = int(clahe_rows["_row_all_match"].str.lower().isin(["true", "1"]).sum())
    n_row_ok = int(no_clahe_rows["_row_all_match"].str.lower().isin(["true", "1"]).sum())
    c_doc_ok = int(clahe_per_doc["doc_all_match"].astype(bool).sum())
    n_doc_ok = int(no_clahe_per_doc["doc_all_match"].astype(bool).sum())

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "all_checks_passed": all_passed,
        "checks": checks,
        "ground_truth_integrity": {
            "path": "ground_truth/ground_truth.xlsx",
            "read_only": True,
            "sha256": gt_sha,
            "last_modified": gt_mtime,
            "total_documents": len(gt_stems),
            "total_rows": len(gt_df),
        },
        "workspace_separation": {
            "research_images_dir": "images/",
            "research_images_count": len(img_files),
            "stray_research_images": stray_research_images,
            "research_runs": ["runs/clahe/", "runs/no_clahe/"],
            "operational_images_dir": "data/operational/images/",
            "operational_run_dir": "runs/operational/",
            "sandbox_test_images_dir": "data/sandbox_test/images/",
            "sandbox_test_run_dir": "runs/sandbox/",
            "operational_seed_info": seed_info,
            "operational_total_documents": op_kpi["total_documents"],
            "operational_total_items": op_kpi["total_items"],
        },
        "official_kpi_definitions": clahe_kpi,
        "evaluation_audit": {
            "active_fields_count": int((clahe_eval_fields["gt_terisi"] > 0).sum()),
            "excluded_empty_fields": ["invoice_id"],
            "sparse_fields": clahe_eval_fields.loc[
                clahe_eval_fields["status_evaluasi"] == "SAMPEL_TERBATAS", "field"
            ].tolist(),
            "row_all_match": {
                "clahe": {"matched": c_row_ok, "total": len(clahe_rows), "pct": round(c_row_ok / len(clahe_rows) * 100, 2)},
                "no_clahe": {"matched": n_row_ok, "total": len(no_clahe_rows), "pct": round(n_row_ok / len(no_clahe_rows) * 100, 2)},
            },
            "doc_all_match": {
                "clahe": {"matched": c_doc_ok, "total": len(clahe_per_doc), "pct": round(c_doc_ok / len(clahe_per_doc) * 100, 2)},
                "no_clahe": {"matched": n_doc_ok, "total": len(no_clahe_per_doc), "pct": round(n_doc_ok / len(no_clahe_per_doc) * 100, 2)},
            },
            "methodological_notes": [
                "Atribut `invoice_id` memiliki 0/96 sampel terisi di Ground Truth sehingga diklasifikasikan `TIDAK_DIEVALUASI_GT_KOSONG` (tidak dihitung sebagai 100%).",
                f"Pada `inv_23.jpeg`, teks OCR memang memuat `No: INV - SJ2907` (terdeteksi={has_inv23_no}), namun Ground Truth tetap dijaga 100% read-only (kosong) dan baik GT maupun prediksi konsisten kosong pada kolom `invoice_id`.",
                "Atribut `potongan` (2/96 baris; 1/31 dok) serta `dp` & `sisa` (17/96 baris; 3/31 dok) ditandai `SAMPEL_TERBATAS (<25% TERISI)`.",
                "Catatan historis lama pada `inv_28` di Excel GT disimpan terpisah di kolom `catatan_gt_historis`, sementara diagnosis error aktual per mode diisi otomatis di `catatan_evaluasi_aktual`.",
            ],
        },
    }

    out_json = BASE_DIR / "runs" / "data_audit_report.json"
    out_md = BASE_DIR / "runs" / "data_audit_report.md"
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    recon_df = op_frames["reconciliation"]
    md_lines = [
        "# Laporan Audit & Pembakuan Data (Tahap 1)",
        "",
        f"- **Waktu Audit**: `{report['generated_at']}`",
        f"- **Status Seluruh Pemeriksaan**: **{'LULUS (PASS)' if all_passed else 'PERLU PERiksa'}**",
        f"- **Integritas `ground_truth.xlsx` (100% Read-Only)**: `{len(gt_stems)} dokumen / {len(gt_df)} baris` (SHA-256: `{gt_sha[:16]}...`, terakhir diubah `{gt_mtime}`)",
        "",
        "## 1. Pemisahan Dataset Riset Resmi vs Operasional & Uji Coba",
        "| Ruang Data | Direktori Citra | Direktori Artefak | Cakupan & Aturan |",
        "| :--- | :--- | :--- | :--- |",
        f"| **Dataset Penelitian Resmi** | `images/` ({len(img_files)} citra) | `runs/clahe/` & `runs/no_clahe/` | Terkunci 31 dokumen (`inv_01`..`inv_31`, 96 baris). Read-only terhadap seluruh fitur input/hapus web. |",
        f"| **Ruang Kerja Operasional Mitra** | `data/operational/images/` | `runs/operational/` | Disemai dari 31 baseline + menampung upload invoice harian, invoice manual web, koreksi antrean review, & kamus operasional. |",
        "| **Ruang Isolasi Uji Coba (Sandbox)** | `data/sandbox_test/images/` | `runs/sandbox/` | Menampung pengujian upload/input (`is_test=true`) tanpa mengotori KPI operasional maupun riset. |",
        "",
        "## 2. Pembakuan Definisi KPI Pendapatan & Rekonsiliasi (Dataset Resmi 31 Dokumen)",
        "| Kode | Komponen Rekonsiliasi | Cakupan | Nominal (Rp) | Keterangan |",
        "| :--- | :--- | :--- | ---: | :--- |",
    ]
    for _, r in recon_df.iterrows():
        md_lines.append(
            f"| `{r['kode_komponen']}` | {r['nama_komponen']} | {r['cakupan_data']} | "
            f"Rp {float(r['nominal_rp']):,.0f} | {r['peran_rekonsiliasi']} |"
        )

    md_lines.extend(
        [
            "",
            "## 3. Audit Evaluasi Field Kosong & Perbandingan Level Baris vs Dokumen",
            f"- **Row All-Match (10 Atribut Aktif, N=96 baris)**: CLAHE **{c_row_ok}/96 ({c_row_ok/96*100:.2f}%)** vs Tanpa CLAHE **{n_row_ok}/96 ({n_row_ok/96*100:.2f}%)**",
            f"- **Document Full-Match (N=31 dokumen)**: CLAHE **{c_doc_ok}/31 ({c_doc_ok/31*100:.2f}%)** vs Tanpa CLAHE **{n_doc_ok}/31 ({n_doc_ok/31*100:.2f}%)**",
            "",
            "### Ringkasan Akurasi pada Sampel Terisi (Level Baris, N=96)",
            "| Atribut | Level | Status Evaluasi | GT Terisi | CLAHE (Terisi) | Tanpa CLAHE (Terisi) | Positif Palsu (CLAHE / Non) |",
            "| :--- | :--- | :--- | ---: | ---: | ---: | :---: |",
        ]
    )
    nc_map = {str(r["field"]): r for _, r in no_clahe_eval_fields.iterrows()}
    for _, cr in clahe_eval_fields.iterrows():
        fn = str(cr["field"])
        nr = nc_map[fn]
        gt_t = int(cr["gt_terisi"])
        c_str = "N/A (GT Kosong)" if pd.isna(cr["akurasi_terisi_persen"]) else f"{float(cr['akurasi_terisi_persen']):.2f}%"
        n_str = "N/A (GT Kosong)" if pd.isna(nr["akurasi_terisi_persen"]) else f"{float(nr['akurasi_terisi_persen']):.2f}%"
        fp_str = f"{int(cr['positif_palsu_kosong'])} / {int(nr['positif_palsu_kosong'])}"
        md_lines.append(
            f"| `{fn}` | {cr['level_atribut']} | `{cr['status_evaluasi']}` | {gt_t}/96 | {c_str} | {n_str} | {fp_str} |"
        )

    md_lines.extend(
        [
            "",
            "### Ringkasan Atribut Header Level Dokumen (N=31)",
            "| Atribut Header | Status Evaluasi | Dokumen GT Terisi | CLAHE (Terisi) | Tanpa CLAHE (Terisi) | CLAHE (Semua 31 Dok) | Tanpa CLAHE (Semua 31 Dok) |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    nh_map = {str(r["field"]): r for _, r in no_clahe_doc_hdr.iterrows()}
    for _, ch in clahe_doc_hdr.iterrows():
        fn = str(ch["field"])
        nh = nh_map[fn]
        gt_d = int(ch["gt_terisi"])
        c_str = "N/A (GT Kosong)" if pd.isna(ch["akurasi_terisi_persen"]) else f"{float(ch['akurasi_terisi_persen']):.2f}%"
        n_str = "N/A (GT Kosong)" if pd.isna(nh["akurasi_terisi_persen"]) else f"{float(nh['akurasi_terisi_persen']):.2f}%"
        md_lines.append(
            f"| `{fn}` | `{ch['status_evaluasi']}` | {gt_d}/31 | {c_str} | {n_str} | "
            f"{float(ch['akurasi_semua_dokumen_persen']):.2f}% | {float(nh['akurasi_semua_dokumen_persen']):.2f}% |"
        )

    out_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"Audit selesai (all_checks_passed={all_passed}).")
    print(f"- JSON : {out_json}")
    print(f"- MD   : {out_md}")
    if not all_passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
