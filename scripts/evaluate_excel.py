import re
import sys
from pathlib import Path
import numpy as np
import pandas as pd

# =====================================================
# 1. KONFIGURASI PATH, FILTER DOKUMEN & PEMETAAN KOLOM
# =====================================================

BASE_DIR = (
    Path(__file__).resolve().parent.parent
)  # D:\Python\Practice\DataSains\invoice_ocr_project
# Pemakaian: python scripts/evaluate_excel.py clahe|no_clahe  (tanpa argumen -> no_clahe)
MODE_NAME = sys.argv[1] if len(sys.argv) > 1 else "no_clahe"
if MODE_NAME not in ("clahe", "no_clahe"):
    raise SystemExit("Argumen mode harus 'clahe' atau 'no_clahe'.")

# Kosongkan [] untuk menguji seluruh dokumen.
# Isi nama dokumen untuk menguji per dokumen, misal: ["inv_03"] atau ["inv_01", "inv_05"].
TARGET_DOCS = []

PRED_CSV = BASE_DIR / "runs" / MODE_NAME / "predictions.csv"
GT_XLSX = (
    BASE_DIR / "ground_truth" / "ground_truth.xlsx"
)  # Sesuaikan jika nama file Excel GT berbeda
GT_SHEET = 0  # Atau isi nama sheet secara spesifik, misal "Sheet1"
OUT_REPORT_ALL = BASE_DIR / "runs" / MODE_NAME / "hasil_evaluasi.xlsx"

# Pemetaan nama kolom Excel GT (kiri) -> nama kolom standar prediksi (kanan)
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

    # Tangani format seperti Rp1,500,000.00 (koma ribuan, titik desimal .00)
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
    gt_df = pd.read_excel(GT_XLSX, sheet_name=GT_SHEET, dtype=str).fillna("")

    # Bersihkan spasi tersembunyi pada header kolom (case-insensitive mapping)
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

    # Buat kunci dokumen (_doc_key) dan urutan item per dokumen (_item_seq)
    pred_df["_doc_key"] = pred_df["filename"].apply(make_doc_key)
    gt_df["_doc_key"] = gt_df["filename"].apply(make_doc_key)

    pred_df["_item_seq"] = pred_df.groupby("_doc_key").cumcount() + 1
    gt_df["_item_seq"] = gt_df.groupby("_doc_key").cumcount() + 1

    # Filter per dokumen jika TARGET_DOCS diisi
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
            print(
                f"Tidak ada baris di ground truth untuk dokumen target: {TARGET_DOCS}"
            )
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

    summary_rows = []
    for field in fields_to_eval:
        col_gt = f"{field}_gt"
        col_pred = f"{field}_pred"
        col_match = f"{field}_match"

        merged[col_match] = merged.apply(
            lambda r: values_match(field, r[col_pred], r[col_gt]), axis=1
        )

        total_rows = len(merged)
        matched_rows = int(merged[col_match].sum())
        acc_pct = (matched_rows / total_rows * 100) if total_rows > 0 else 0.0

        summary_rows.append(
            {
                "field": field,
                "cocok": matched_rows,
                "total_baris": total_rows,
                "akurasi_persen": round(acc_pct, 2),
                "salah_atau_kosong": total_rows - matched_rows,
            }
        )

    match_cols = [f"{f}_match" for f in fields_to_eval]
    merged["_row_all_match"] = merged[match_cols].all(axis=1)
    merged["_mismatch_count"] = len(fields_to_eval) - merged[match_cols].sum(axis=1)

    summary_df = pd.DataFrame(summary_rows)
    mismatch_df = merged[~merged["_row_all_match"]]

    # Susun tabel CSV semua baris evaluasi (seperti predictions.csv)
    ordered_eval_cols = [
        "_doc_key",
        "_item_seq",
        "filename_gt",
        "filename_pred",
        "_pasangan_pred_ditemukan",
        "_row_all_match",
        "_mismatch_count",
    ]
    for f in fields_to_eval:
        ordered_eval_cols.extend([f"{f}_gt", f"{f}_pred", f"{f}_match"])
    if "warnings" in merged.columns:
        ordered_eval_cols.append("warnings")

    existing_eval_cols = [c for c in ordered_eval_cols if c in merged.columns]
    other_cols = [c for c in merged.columns if c not in existing_eval_cols]
    rows_csv_df = merged[existing_eval_cols + other_cols].copy()

    # Susun tabel CSV ringkasan per dokumen
    per_doc_rows = []
    for doc_key, grp in merged.groupby("_doc_key", sort=False):
        n_rows = len(grp)
        n_full_ok = int(grp["_row_all_match"].sum())
        rec = {
            "doc_key": doc_key,
            "total_baris": n_rows,
            "baris_cocok_penuh": n_full_ok,
            "baris_mismatch": n_rows - n_full_ok,
            "persen_baris_cocok_penuh": round(
                (n_full_ok / n_rows * 100) if n_rows else 0.0, 2
            ),
        }
        for f in fields_to_eval:
            f_ok = int(grp[f"{f}_match"].sum())
            rec[f"{f}_acc_pct"] = round((f_ok / n_rows * 100) if n_rows else 0.0, 2)
        per_doc_rows.append(rec)

    per_doc_df = pd.DataFrame(per_doc_rows)

    scope_label = (
        f"DOKUMEN TARGET: {', '.join(target_keys)}"
        if target_keys
        else "SELURUH DOKUMEN"
    )
    print(f"=== RINGKASAN AKURASI PER FIELD ({scope_label} | MODE: {MODE_NAME}) ===")
    print(summary_df.to_string(index=False))
    print(
        f"\nTotal baris GT dievaluasi : {len(merged)}"
        f"\nBaris tanpa pasangan pred : {int((~merged['_pasangan_pred_ditemukan']).sum())}"
        f"\nBaris ada ketidakcocokan  : {len(mismatch_df)}"
    )

    # Cetak rincian per baris saat menguji dokumen tertentu
    if target_keys:
        print("\n=== DETAIL PER BARIS (DOKUMEN TARGET) ===")
        for idx, row in merged.iterrows():
            doc_id = row["_doc_key"]
            seq = row["_item_seq"]
            print(
                f"\n[{doc_id} | item_seq={seq} | pred_ditemukan={row['_pasangan_pred_ditemukan']}]"
            )
            for field in fields_to_eval:
                is_ok = row[f"{field}_match"]
                status = "OK" if is_ok else "MISMATCH"
                gt_val = row[f"{field}_gt"]
                pred_val = row[f"{field}_pred"]
                if not is_ok or len(target_keys) == 1:
                    print(
                        f"  - {field:15s} [{status:8s}] GT: {gt_val!r} | PRED: {pred_val!r}"
                    )
            if "warnings" in row and str(row["warnings"]).strip():
                print(f"  - warnings       : {row['warnings']}")

    suffix_tag = get_suffix_tag(target_keys)
    out_report = get_output_report_path(target_keys)
    out_rows_csv = BASE_DIR / "runs" / MODE_NAME / f"evaluation_rows{suffix_tag}.csv"
    out_per_doc_csv = (
        BASE_DIR / "runs" / MODE_NAME / f"evaluation_per_doc{suffix_tag}.csv"
    )

    out_report.parent.mkdir(parents=True, exist_ok=True)
    rows_csv_df.to_csv(out_rows_csv, index=False, encoding="utf-8-sig")
    per_doc_df.to_csv(out_per_doc_csv, index=False, encoding="utf-8-sig")

    with pd.ExcelWriter(out_report, engine="openpyxl") as writer:
        summary_df.to_excel(writer, sheet_name="Ringkasan_Akurasi", index=False)
        per_doc_df.to_excel(writer, sheet_name="Ringkasan_Per_Dokumen", index=False)
        rows_csv_df.to_excel(writer, sheet_name="Detail_Perbandingan", index=False)
        mismatch_df.to_excel(writer, sheet_name="Kasus_Mismatch", index=False)

    print(f"\nLaporan Excel disimpan ke          : {out_report}")
    print(f"CSV semua baris evaluasi disimpan ke : {out_rows_csv}")
    print(f"CSV ringkasan per dokumen disimpan ke: {out_per_doc_csv}")


if __name__ == "__main__":
    main()
