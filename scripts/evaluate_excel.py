"""Evaluasi hasil ekstraksi OCR terhadap Ground Truth (`ground_truth.xlsx`).

Prinsip metodologi (Tahap 1 Audit Data):
1. `ground_truth/ground_truth.xlsx` dibaca 100% READ-ONLY (tidak pernah dimodifikasi).
2. Evaluasi hanya dilakukan terhadap 31 dokumen resmi penelitian (`inv_01`..`inv_31`, 96 baris).
3. Memisahkan secara tegas:
   - `gt_terisi` vs `gt_kosong` agar field yang 0% terisi di GT (`invoice_id`) ditandai
     `TIDAK_DIEVALUASI (GT 0% TERISI)` (`akurasi_terisi_persen = None`), BUKAN diklaim 100%.
   - Field dengan keterisian <25% (`potongan`, `dp`, `sisa`) ditandai `SAMPEL_TERBATAS`.
   - Evaluasi **Level Baris Item (`N = 96`)** vs **Level Dokumen (`N = 31`)** untuk atribut header.
   - Diagnosis mismatch otomatis (`catatan_evaluasi_aktual`) per baris sesuai mode (`clahe`/`no_clahe`),
     sehingga catatan historis lama di Excel GT tidak menyesatkan pembacaan error aktual.
"""

import re
import sys
from pathlib import Path
import numpy as np
import pandas as pd

import dataset_registry

# =====================================================
# 1. KONFIGURASI PATH, FILTER DOKUMEN & PEMETAAN KOLOM
# =====================================================

BASE_DIR = Path(__file__).resolve().parent.parent
# Pemakaian: python scripts/evaluate_excel.py clahe|no_clahe  (tanpa argumen -> no_clahe)
MODE_NAME = sys.argv[1] if len(sys.argv) > 1 else "no_clahe"
if MODE_NAME not in ("clahe", "no_clahe"):
    raise SystemExit("Argumen mode harus 'clahe' atau 'no_clahe'.")

# Kosongkan [] untuk menguji seluruh 31 dokumen resmi penelitian.
TARGET_DOCS: list[str] = []

PRED_CSV = BASE_DIR / "runs" / MODE_NAME / "predictions.csv"
GT_XLSX = BASE_DIR / "ground_truth" / "ground_truth.xlsx"
GT_SHEET = 0
OUT_REPORT_ALL = BASE_DIR / "runs" / MODE_NAME / "hasil_evaluasi.xlsx"

COLUMN_MAP = {
    "filename": "filename",
    "file_name": "filename",
    "nama_file": "filename",
    "invoice_id": "invoice_id",
    "customer": "customer",
    "custumer": "customer",
    "invoice_date": "invoice_date",
    "items": "keterangan",
    "keterangan": "keterangan",
    "jml": "jml",
    "harga_per_unit": "harga_per_unit",
    "total": "total",
    "potongan": "potongan",
    "dp": "dp",
    "grand_total": "grand_total",
    "sisa": "sisa",
}

TEXT_FIELDS = {"invoice_id", "customer", "invoice_date", "keterangan", "jml"}
MONEY_FIELDS = {"harga_per_unit", "total", "potongan", "dp", "grand_total", "sisa"}
HEADER_FIELDS = [
    "invoice_id",
    "customer",
    "invoice_date",
    "potongan",
    "dp",
    "grand_total",
    "sisa",
]
ITEM_FIELDS = [
    "keterangan",
    "jml",
    "harga_per_unit",
    "total",
]
ORDERED_FIELDS = [
    "invoice_id",
    "customer",
    "invoice_date",
    "keterangan",
    "jml",
    "harga_per_unit",
    "total",
    "potongan",
    "dp",
    "grand_total",
    "sisa",
]


# =====================================================
# 2. FUNGSI NORMALISASI & PERBANDINGAN
# =====================================================


def make_doc_key(val) -> str:
    """Samakan 'inv_01.jpeg' dan 'inv_01' menjadi 'inv_01'."""
    if pd.isna(val) or val is None:
        return ""
    s = str(val).strip().lower()
    if not s:
        return ""
    return Path(s).stem


def norm_text(val) -> str:
    if pd.isna(val) or val is None:
        return ""
    s = str(val).strip().lower()
    return re.sub(r"\s+", " ", s)


def norm_money(val):
    if pd.isna(val) or val is None or str(val).strip() == "":
        return np.nan
    s = re.sub(r"[^0-9,.-]", "", str(val).strip())
    if not s:
        return np.nan

    if re.search(r"\.\d{1,2}$", s) and "," in s:
        s = s.replace(",", "")
    elif "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = (
            s.replace(",", "")
            if re.search(r",\d{3}(?:\D|$)", s)
            else s.replace(",", ".")
        )
    elif "." in s:
        if re.search(r"\.\d{3}(?:\D|$)", s):
            s = s.replace(".", "")

    try:
        return float(s)
    except ValueError:
        return np.nan


def is_value_populated(field: str, val) -> bool:
    """Cek apakah suatu sel benar-benar berisi nilai (bukan kosong/NaN)."""
    if field in MONEY_FIELDS:
        return not np.isnan(norm_money(val))
    return norm_text(val) != ""


def values_match(field: str, pred_val, gt_val) -> bool:
    if field in MONEY_FIELDS:
        p_num = norm_money(pred_val)
        g_num = norm_money(gt_val)
        if np.isnan(p_num) and np.isnan(g_num):
            return True
        if np.isnan(p_num) or np.isnan(g_num):
            return False
        return abs(p_num - g_num) < 1e-6

    return norm_text(pred_val) == norm_text(gt_val)


def classify_field_status(gt_populated: int, total_units: int) -> str:
    if gt_populated == 0:
        return "TIDAK_DIEVALUASI_GT_KOSONG"
    if total_units > 0 and (gt_populated / total_units) < 0.25:
        return "SAMPEL_TERBATAS"
    return "AKTIF"


def build_actual_mismatch_note(row: pd.Series, eval_fields: list[str]) -> str:
    """Susun penjelasan otomatis yang akurat berdasarkan field yang benar-benar gagal."""
    failed_parts = []
    for f in eval_fields:
        if not bool(row.get(f"{f}_match", True)):
            gt_v = str(row.get(f"{f}_gt", "")).strip()
            pr_v = str(row.get(f"{f}_pred", "")).strip()
            if pr_v == "" and gt_v != "":
                failed_parts.append(f"{f} gagal terekstrak (kosong; GT: '{gt_v}')")
            elif gt_v == "" and pr_v != "":
                failed_parts.append(f"{f} positif palsu (Pred: '{pr_v}'; GT kosong)")
            else:
                failed_parts.append(f"{f} berbeda (GT: '{gt_v}' vs Pred: '{pr_v}')")
    return "; ".join(failed_parts)


def compute_unit_field_summary(
    df: pd.DataFrame, fields: list[str], unit_label: str = "baris"
) -> pd.DataFrame:
    """Hitung ringkasan akurasi yang memisahkan sampel GT terisi vs GT kosong."""
    rows = []
    total_units = len(df)
    for field in fields:
        col_gt = f"{field}_gt"
        col_pred = f"{field}_pred"
        col_match = f"{field}_match"

        gt_pop_mask = df[col_gt].apply(lambda v: is_value_populated(field, v))
        pred_pop_mask = df[col_pred].apply(lambda v: is_value_populated(field, v))
        match_mask = df[col_match].astype(bool)

        gt_terisi = int(gt_pop_mask.sum())
        gt_kosong = int((~gt_pop_mask).sum())

        cocok_terisi = int((gt_pop_mask & match_mask).sum())
        salah_terisi = int((gt_pop_mask & (~match_mask)).sum())
        cocok_kosong = int(((~gt_pop_mask) & (~pred_pop_mask)).sum())
        positif_palsu_kosong = int(((~gt_pop_mask) & pred_pop_mask).sum())
        cocok_semua = int(match_mask.sum())

        acc_terisi = round((cocok_terisi / gt_terisi * 100), 2) if gt_terisi > 0 else np.nan
        spec_kosong = round((cocok_kosong / gt_kosong * 100), 2) if gt_kosong > 0 else np.nan
        acc_semua = round((cocok_semua / total_units * 100), 2) if total_units > 0 else 0.0
        status = classify_field_status(gt_terisi, total_units)
        level = "header_dokumen" if field in HEADER_FIELDS else "baris_item"

        rows.append(
            {
                "field": field,
                "level_atribut": level,
                "unit_evaluasi": unit_label,
                "status_evaluasi": status,
                f"total_{unit_label}": total_units,
                "gt_terisi": gt_terisi,
                "gt_kosong": gt_kosong,
                "cocok_terisi": cocok_terisi,
                "salah_terisi": salah_terisi,
                "cocok_kosong": cocok_kosong,
                "positif_palsu_kosong": positif_palsu_kosong,
                "akurasi_terisi_persen": acc_terisi,
                "spesifisitas_kosong_persen": spec_kosong,
                f"cocok_semua_{unit_label}": cocok_semua,
                f"akurasi_semua_{unit_label}_persen": acc_semua,
                # Kolom kompatibilitas lama: hanya diisi jika gt_terisi > 0 agar tidak klaim semu 100%
                "akurasi_persen": acc_semua if gt_terisi > 0 else np.nan,
                "salah_atau_kosong": total_units - cocok_semua,
            }
        )
    return pd.DataFrame(rows)


def get_suffix_tag(target_keys: list[str]) -> str:
    if not target_keys:
        return ""
    safe_names = "_".join(re.sub(r"[^a-zA-Z0-9_-]+", "", k) for k in target_keys[:3])
    if len(target_keys) > 3:
        safe_names += f"_plus{len(target_keys) - 3}"
    return f"_{safe_names}"


def get_output_report_path(target_keys: list[str]) -> Path:
    if not target_keys:
        return OUT_REPORT_ALL
    return (
        BASE_DIR
        / "runs"
        / MODE_NAME
        / f"hasil_evaluasi{get_suffix_tag(target_keys)}.xlsx"
    )


# =====================================================
# 3. EKSEKUSI EVALUASI
# =====================================================


def main():
    if not PRED_CSV.exists():
        raise FileNotFoundError(f"File predictions.csv tidak ditemukan: {PRED_CSV}")
    if not GT_XLSX.exists():
        raise FileNotFoundError(f"File Excel ground truth tidak ditemukan: {GT_XLSX}")

    pred_df = pd.read_csv(PRED_CSV, dtype=str).fillna("")
    # ground_truth.xlsx dibaca 100% READ-ONLY
    gt_df = pd.read_excel(GT_XLSX, sheet_name=GT_SHEET, dtype=str).fillna("")

    pred_df.columns = [str(c).strip() for c in pred_df.columns]
    gt_df.columns = [str(c).strip() for c in gt_df.columns]

    lower_map = {k.lower(): v for k, v in COLUMN_MAP.items()}
    gt_df = gt_df.rename(columns=lambda c: lower_map.get(c.lower(), c))

    if "filename" not in gt_df.columns:
        raise KeyError(
            f"Kolom 'filename' tidak ditemukan di Excel GT. Kolom yang terbaca: {list(gt_df.columns)}"
        )
    if "filename" not in pred_df.columns:
        raise KeyError(
            f"Kolom 'filename' tidak ditemukan di predictions.csv. Kolom yang terbaca: {list(pred_df.columns)}"
        )

    pred_df["_doc_key"] = pred_df["filename"].apply(make_doc_key)
    gt_df["_doc_key"] = gt_df["filename"].apply(make_doc_key)

    # Kunci ke 31 dokumen resmi penelitian yang ada di Ground Truth
    official_set = set(dataset_registry.OFFICIAL_RESEARCH_STEMS)
    extra_pred_docs = sorted(set(pred_df["_doc_key"]) - official_set)
    if extra_pred_docs:
        print(
            f"PERINGATAN: Mengabaikan {len(extra_pred_docs)} dokumen non-riset di {PRED_CSV.name}: "
            f"{', '.join(extra_pred_docs)}"
        )
        pred_df = pred_df[pred_df["_doc_key"].isin(official_set)].copy()

    pred_df["_item_seq"] = pred_df.groupby("_doc_key").cumcount() + 1
    gt_df["_item_seq"] = gt_df.groupby("_doc_key").cumcount() + 1

    target_keys = []
    if TARGET_DOCS:
        seen = set()
        for doc in TARGET_DOCS:
            key = make_doc_key(doc)
            if key and key not in seen:
                seen.add(key)
                target_keys.append(key)

        gt_df = gt_df[gt_df["_doc_key"].isin(seen)].copy()
        pred_df = pred_df[pred_df["_doc_key"].isin(seen)].copy()

        if gt_df.empty:
            print(f"Tidak ada baris di ground truth untuk dokumen target: {TARGET_DOCS}")
            return

    merged = pd.merge(
        gt_df,
        pred_df,
        on=["_doc_key", "_item_seq"],
        how="left",
        suffixes=("_gt", "_pred"),
    )

    merged["_pasangan_pred_ditemukan"] = merged["filename_pred"].notna()
    for col in pred_df.columns:
        col_pred = f"{col}_pred"
        if col_pred in merged.columns:
            merged[col_pred] = merged[col_pred].fillna("")

    fields_to_eval = [
        f
        for f in ORDERED_FIELDS
        if f"{f}_gt" in merged.columns and f"{f}_pred" in merged.columns
    ]

    for field in fields_to_eval:
        col_gt = f"{field}_gt"
        col_pred = f"{field}_pred"
        col_match = f"{field}_match"
        merged[col_match] = merged.apply(
            lambda r, fl=field, cg=col_gt, cp=col_pred: values_match(fl, r[cp], r[cg]),
            axis=1,
        )

    summary_df = compute_unit_field_summary(merged, fields_to_eval, unit_label="baris")

    # Tentukan atribut aktif untuk perhitungan _row_all_match:
    # Field yang 0% terisi di GT (mis. invoice_id) TIDAK ikut diklaim sebagai faktor keberhasilan,
    # KECUALI jika prediksi menghasilkan positif palsu (tidak kosong saat GT kosong).
    active_fields = []
    excluded_empty_fields = []
    for _, srow in summary_df.iterrows():
        fname = str(srow["field"])
        if int(srow["gt_terisi"]) > 0 or int(srow["positif_palsu_kosong"]) > 0:
            active_fields.append(fname)
        else:
            excluded_empty_fields.append(fname)

    active_match_cols = [f"{f}_match" for f in active_fields]
    merged["_row_all_match"] = merged[active_match_cols].all(axis=1)
    merged["_mismatch_count"] = len(active_fields) - merged[active_match_cols].sum(axis=1)

    # Simpan catatan historis GT apa adanya & buat diagnosis aktual per baris
    if "Catatan Evaluasi" in merged.columns:
        merged["catatan_gt_historis"] = merged["Catatan Evaluasi"]
    else:
        merged["catatan_gt_historis"] = ""
    merged["catatan_evaluasi_aktual"] = merged.apply(
        lambda r: build_actual_mismatch_note(r, active_fields), axis=1
    )
    # Isi kolom 'Catatan Evaluasi' untuk hilir dengan diagnosis aktual (atau fallback catatan GT bila cocok)
    merged["Catatan Evaluasi"] = merged.apply(
        lambda r: r["catatan_evaluasi_aktual"]
        if str(r["catatan_evaluasi_aktual"]).strip()
        else "",
        axis=1,
    )

    mismatch_df = merged[~merged["_row_all_match"]].copy()

    # =====================================================
    # RINGKASAN LEVEL DOKUMEN (N = 31) UNTUK HEADER & FULL-MATCH
    # =====================================================
    doc_first_df = merged.drop_duplicates(subset=["_doc_key"]).copy()
    header_fields_present = [f for f in HEADER_FIELDS if f in fields_to_eval]
    doc_header_summary_df = compute_unit_field_summary(
        doc_first_df, header_fields_present, unit_label="dokumen"
    )

    per_doc_rows = []
    for doc_key, grp in merged.groupby("_doc_key", sort=False):
        n_rows = len(grp)
        n_full_ok = int(grp["_row_all_match"].sum())
        doc_full_match = n_full_ok == n_rows
        rec = {
            "doc_key": doc_key,
            "total_baris": n_rows,
            "baris_cocok_penuh": n_full_ok,
            "baris_mismatch": n_rows - n_full_ok,
            "doc_all_match": doc_full_match,
            "persen_baris_cocok_penuh": round(
                (n_full_ok / n_rows * 100) if n_rows else 0.0, 2
            ),
        }
        for f in active_fields:
            f_ok = int(grp[f"{f}_match"].sum())
            rec[f"{f}_acc_pct"] = round((f_ok / n_rows * 100) if n_rows else 0.0, 2)
        per_doc_rows.append(rec)

    per_doc_df = pd.DataFrame(per_doc_rows)

    ordered_eval_cols = [
        "_doc_key",
        "_item_seq",
        "filename_gt",
        "filename_pred",
        "_pasangan_pred_ditemukan",
        "_row_all_match",
        "_mismatch_count",
        "catatan_evaluasi_aktual",
        "catatan_gt_historis",
    ]
    for f in fields_to_eval:
        ordered_eval_cols.extend([f"{f}_gt", f"{f}_pred", f"{f}_match"])
    if "warnings" in merged.columns:
        ordered_eval_cols.append("warnings")

    existing_eval_cols = [c for c in ordered_eval_cols if c in merged.columns]
    other_cols = [c for c in merged.columns if c not in existing_eval_cols]
    rows_csv_df = merged[existing_eval_cols + other_cols].copy()

    scope_label = (
        f"DOKUMEN TARGET: {', '.join(target_keys)}"
        if target_keys
        else f"DATASET RESMI ({len(per_doc_df)} DOKUMEN / {len(merged)} BARIS)"
    )
    print(f"=== RINGKASAN AKURASI LEVEL BARIS ({scope_label} | MODE: {MODE_NAME}) ===")
    display_cols = [
        "field",
        "level_atribut",
        "status_evaluasi",
        "gt_terisi",
        "cocok_terisi",
        "akurasi_terisi_persen",
        "gt_kosong",
        "positif_palsu_kosong",
        "akurasi_semua_baris_persen",
    ]
    disp_df = summary_df[display_cols].copy()
    disp_df["akurasi_terisi_persen"] = disp_df["akurasi_terisi_persen"].apply(
        lambda v: "N/A (GT kosong)" if pd.isna(v) else f"{v:.2f}%"
    )
    print(disp_df.to_string(index=False))

    print(f"\n=== RINGKASAN ATRIBUT HEADER LEVEL DOKUMEN (N = {len(doc_first_df)} | MODE: {MODE_NAME}) ===")
    doc_disp_cols = [
        "field",
        "status_evaluasi",
        "gt_terisi",
        "cocok_terisi",
        "akurasi_terisi_persen",
        "gt_kosong",
        "positif_palsu_kosong",
        "akurasi_semua_dokumen_persen",
    ]
    doc_disp_df = doc_header_summary_df[doc_disp_cols].copy()
    doc_disp_df["akurasi_terisi_persen"] = doc_disp_df["akurasi_terisi_persen"].apply(
        lambda v: "N/A (GT kosong)" if pd.isna(v) else f"{v:.2f}%"
    )
    print(doc_disp_df.to_string(index=False))

    doc_ok_cnt = int(per_doc_df["doc_all_match"].sum()) if not per_doc_df.empty else 0
    doc_tot_cnt = len(per_doc_df)
    row_ok_cnt = int(merged["_row_all_match"].sum())
    row_tot_cnt = len(merged)

    print(
        f"\nAtribut aktif dievaluasi   : {len(active_fields)} field ({', '.join(active_fields)})"
        f"\nAtribut dikecualikan (GT 0): {', '.join(excluded_empty_fields) or '-'}"
        f"\nRow All-Match (Baris)      : {row_ok_cnt}/{row_tot_cnt} ({(row_ok_cnt/row_tot_cnt*100):.2f}%)"
        f"\nDoc All-Match (Dokumen)    : {doc_ok_cnt}/{doc_tot_cnt} ({(doc_ok_cnt/doc_tot_cnt*100):.2f}%)"
        f"\nBaris ada ketidakcocokan   : {len(mismatch_df)}"
    )

    suffix_tag = get_suffix_tag(target_keys)
    out_report = get_output_report_path(target_keys)
    run_out_dir = BASE_DIR / "runs" / MODE_NAME
    out_rows_csv = run_out_dir / f"evaluation_rows{suffix_tag}.csv"
    out_per_doc_csv = run_out_dir / f"evaluation_per_doc{suffix_tag}.csv"
    out_fields_csv = run_out_dir / f"evaluation_summary_fields{suffix_tag}.csv"
    out_doc_headers_csv = run_out_dir / f"evaluation_summary_doc_headers{suffix_tag}.csv"

    out_report.parent.mkdir(parents=True, exist_ok=True)
    rows_csv_df.to_csv(out_rows_csv, index=False, encoding="utf-8-sig")
    per_doc_df.to_csv(out_per_doc_csv, index=False, encoding="utf-8-sig")
    summary_df.to_csv(out_fields_csv, index=False, encoding="utf-8-sig")
    doc_header_summary_df.to_csv(out_doc_headers_csv, index=False, encoding="utf-8-sig")

    excel_saved_path = out_report
    try:
        import io as _io

        buf = _io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            summary_df.to_excel(writer, sheet_name="Ringkasan_Akurasi", index=False)
            doc_header_summary_df.to_excel(
                writer, sheet_name="Ringkasan_Header_Dokumen", index=False
            )
            per_doc_df.to_excel(writer, sheet_name="Ringkasan_Per_Dokumen", index=False)
            rows_csv_df.to_excel(writer, sheet_name="Detail_Perbandingan", index=False)
            mismatch_df.to_excel(writer, sheet_name="Kasus_Mismatch", index=False)
        xlsx_bytes = buf.getvalue()
        try:
            out_report.unlink(missing_ok=True)
            out_report.write_bytes(xlsx_bytes)
        except OSError:
            alt_report = out_report.with_name(f"{out_report.stem}_updated.xlsx")
            alt_report.write_bytes(xlsx_bytes)
            excel_saved_path = alt_report
            print(
                f"\nPERINGATAN: {out_report.name} sedang terkunci sistem/Excel; "
                f"disimpan ke {alt_report.name}"
            )
    except Exception as exc:
        print(f"\nPERINGATAN: Gagal menyimpan Excel ({exc}); seluruh CSV telah diperbarui.")

    print(f"\nLaporan Excel disimpan ke             : {excel_saved_path}")
    print(f"CSV semua baris evaluasi disimpan ke   : {out_rows_csv}")
    print(f"CSV ringkasan field baris disimpan ke  : {out_fields_csv}")
    print(f"CSV ringkasan header dok disimpan ke   : {out_doc_headers_csv}")
    print(f"CSV ringkasan per dokumen disimpan ke  : {out_per_doc_csv}")


if __name__ == "__main__":
    main()
