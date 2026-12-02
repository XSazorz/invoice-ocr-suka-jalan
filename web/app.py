import asyncio
from datetime import datetime
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = BASE_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import analyze_routes  # noqa: E402  (pembangun rekap rute + koreksi manual)

IMAGES_DIR = BASE_DIR / "images"
LOGO_PATH = BASE_DIR / "image_logo" / "logo.jpg"
INVOICE_TEMPLATE_PATH = BASE_DIR / "image_logo" / "invoice_template.jpg"
RUNS_DIR = BASE_DIR / "runs"
CLAHE_DIR = RUNS_DIR / "clahe"
NO_CLAHE_DIR = RUNS_DIR / "no_clahe"
ROUTE_DIR = CLAHE_DIR / "route_analysis"
WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024

_CV2_STATE = {"ok": False, "error": ""}


def cv2_status() -> tuple[bool, str]:
    """Cek OpenCV dengan benar-benar mengimpornya (bukan sekadar find_spec)."""
    if _CV2_STATE["ok"]:
        return True, ""
    try:
        import cv2  # noqa: F401

        _CV2_STATE.update(ok=True, error="")
    except Exception as exc:  # paket rusak/bentrok juga tertangkap
        _CV2_STATE.update(ok=False, error=f"{type(exc).__name__}: {exc}")
    return _CV2_STATE["ok"], _CV2_STATE["error"]


class ReviewUpdatePayload(BaseModel):
    filename: str
    item_no: str
    bulan: str
    armada: str
    koridor_rute: str
    kategori_rute: str
    jenis_layanan: str
    durasi_hari: int = Field(ge=0)
    jumlah_unit: int = Field(ge=0)
    is_transport: bool
    perlu_review: bool
    alasan_review: str = ""


app = FastAPI(
    title="Invoice OCR & Route Analytics - CV. Suka Jalan Indonesia",
    version="1.1.0",
)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _find_image_path(doc_stem: str) -> Path | None:
    for ext in IMAGE_EXTS:
        candidate = IMAGES_DIR / f"{doc_stem}{ext}"
        if candidate.exists():
            return candidate
    return None


def _load_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path, dtype=str).fillna("")


def _compute_field_accuracy(eval_df: pd.DataFrame) -> dict:
    if eval_df.empty:
        return {}
    metrics = {}
    match_cols = [c for c in eval_df.columns if c.endswith("_match")]
    for col in match_cols:
        series = eval_df[col].astype(str).str.lower().isin(["true", "1", "yes"])
        metrics[col] = round(float(series.mean() * 100), 2)
    if "_row_all_match" in eval_df.columns:
        all_match = eval_df["_row_all_match"].astype(str).str.lower().isin(["true", "1", "yes"])
        metrics["row_all_match"] = round(float(all_match.mean() * 100), 2)
    return metrics


@app.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse((TEMPLATES_DIR / "index.html").read_text(encoding="utf-8"))


@app.get("/api/logo")
async def get_logo():
    if not LOGO_PATH.exists():
        raise HTTPException(status_code=404, detail="Logo tidak ditemukan.")
    return FileResponse(LOGO_PATH)


@app.get("/api/invoice-template")
async def get_invoice_template():
    if not INVOICE_TEMPLATE_PATH.exists():
        raise HTTPException(status_code=404, detail="Template invoice tidak ditemukan.")
    return FileResponse(INVOICE_TEMPLATE_PATH)


@app.get("/api/overview")
async def get_overview():
    clahe_eval = _load_csv(CLAHE_DIR / "evaluation_rows.csv")
    no_clahe_eval = _load_csv(NO_CLAHE_DIR / "evaluation_rows.csv")
    norm_df = _load_csv(ROUTE_DIR / "normalized_items.csv")

    image_count = len([p for p in IMAGES_DIR.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS]) if IMAGES_DIR.exists() else 0
    clahe_acc = _compute_field_accuracy(clahe_eval)
    no_clahe_acc = _compute_field_accuracy(no_clahe_eval)

    total_items = len(norm_df)
    transport_items = int((norm_df["is_transport"].str.lower() == "true").sum()) if not norm_df.empty else 0
    review_items = int((norm_df["perlu_review"].str.lower() == "true").sum()) if not norm_df.empty else 0
    total_revenue = float(pd.to_numeric(norm_df["total_num"], errors="coerce").fillna(0).sum()) if not norm_df.empty else 0.0

    return {
        "total_documents": image_count,
        "total_items": total_items,
        "transport_items": transport_items,
        "review_items": review_items,
        "total_item_revenue": total_revenue,
        "clahe_row_all_match": clahe_acc.get("row_all_match", 0.0),
        "no_clahe_row_all_match": no_clahe_acc.get("row_all_match", 0.0),
    }


@app.get("/api/documents")
async def list_documents():
    json_dir = CLAHE_DIR / "pred_json"
    if not json_dir.exists():
        return {"documents": []}

    docs = []
    for p in sorted(json_dir.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        meta = data.get("_meta", {})
        docs.append(
            {
                "stem": p.stem,
                "filename": meta.get("filename", f"{p.stem}.jpeg"),
                "customer": data.get("customer", ""),
                "invoice_date": data.get("invoice_date", ""),
                "grand_total": data.get("grand_total", ""),
                "item_count": len(data.get("items", [])),
                "warning_count": meta.get("warning_count", 0),
                "ocr_seconds": meta.get("ocr_seconds", 0),
            }
        )
    return {"documents": docs}


@app.get("/api/document/{doc_stem}")
async def get_document(doc_stem: str):
    clahe_path = CLAHE_DIR / "pred_json" / f"{doc_stem}.json"
    if not clahe_path.exists():
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan.")

    clahe_data = json.loads(clahe_path.read_text(encoding="utf-8"))
    no_clahe_path = NO_CLAHE_DIR / "pred_json" / f"{doc_stem}.json"
    no_clahe_data = json.loads(no_clahe_path.read_text(encoding="utf-8")) if no_clahe_path.exists() else None

    cv2_ok, cv2_err = cv2_status()
    return {
        "stem": doc_stem,
        "has_clahe_preview": cv2_ok,
        "cv2_error": cv2_err,
        "server_python": sys.executable,
        "clahe": clahe_data,
        "no_clahe": no_clahe_data,
    }


@app.delete("/api/document/{doc_stem}")
async def delete_document(doc_stem: str):
    """Hapus 1 dokumen invoice (gambar, JSON, baris di predictions.csv & overrides) lalu bangun ulang rekap."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", doc_stem):
        raise HTTPException(status_code=400, detail="Nama dokumen tidak valid.")

    clahe_json = CLAHE_DIR / "pred_json" / f"{doc_stem}.json"
    img_path = _find_image_path(doc_stem)
    if not clahe_json.exists() and img_path is None:
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan.")

    target_filename = img_path.name if img_path else f"{doc_stem}.jpeg"
    if clahe_json.exists():
        try:
            meta_fn = json.loads(clahe_json.read_text(encoding="utf-8")).get("_meta", {}).get("filename")
            if meta_fn:
                target_filename = meta_fn
        except Exception:
            pass
        clahe_json.unlink(missing_ok=True)

    if img_path and img_path.exists():
        img_path.unlink(missing_ok=True)

    # Hapus baris terkait dari predictions.csv
    pred_csv = CLAHE_DIR / "predictions.csv"
    if pred_csv.exists():
        pred_df = pd.read_csv(pred_csv, dtype=str).fillna("")
        keep_mask = ~(
            (pred_df["filename"] == target_filename)
            | (pred_df["filename"].apply(lambda s: Path(str(s)).stem) == doc_stem)
        )
        pred_df[keep_mask].to_csv(pred_csv, index=False, encoding="utf-8-sig")

    # Hapus override terkait bila ada
    ov_path = analyze_routes.paths_for("clahe")["overrides"]
    if ov_path.exists():
        ov_df = pd.read_csv(ov_path, dtype=str).fillna("")
        keep_ov = ~(
            (ov_df["filename"] == target_filename)
            | (ov_df["filename"].apply(lambda s: Path(str(s)).stem) == doc_stem)
        )
        ov_df[keep_ov].to_csv(ov_path, index=False, encoding="utf-8-sig")

    # Bangun ulang normalisasi & rekap rute (jika masih ada baris prediksi)
    if pred_csv.exists() and len(pd.read_csv(pred_csv, dtype=str)) > 0:
        await asyncio.to_thread(analyze_routes.rebuild, "clahe")

    return {
        "status": "ok",
        "stem": doc_stem,
        "deleted_filename": target_filename,
        "message": f"Dokumen {target_filename} berhasil dihapus.",
    }


@app.get("/api/image/{doc_stem}")
async def get_original_image(doc_stem: str):
    img_path = _find_image_path(doc_stem)
    if not img_path:
        raise HTTPException(status_code=404, detail="Gambar tidak ditemukan.")
    return FileResponse(img_path)


@app.get("/api/image-clahe/{doc_stem}")
async def get_clahe_image(doc_stem: str):
    img_path = _find_image_path(doc_stem)
    if not img_path:
        raise HTTPException(status_code=404, detail="Gambar tidak ditemukan.")

    if not cv2_status()[0]:
        return FileResponse(img_path)

    import cv2

    img = cv2.imread(str(img_path))
    if img is None:
        raise HTTPException(status_code=500, detail="Gagal membaca gambar.")
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    ok, buf = cv2.imencode(".png", enhanced)
    if not ok:
        raise HTTPException(status_code=500, detail="Gagal encode gambar CLAHE.")
    return Response(content=io.BytesIO(buf.tobytes()).getvalue(), media_type="image/png")


def _extract_mismatches(eval_df: pd.DataFrame) -> list[dict]:
    mismatches = []
    if eval_df.empty or "_row_all_match" not in eval_df.columns:
        return mismatches
    mm_df = eval_df[~eval_df["_row_all_match"].astype(str).str.lower().isin(["true", "1", "yes"])]
    match_cols = [c for c in eval_df.columns if c.endswith("_match") and c != "_row_all_match"]
    for _, row in mm_df.iterrows():
        failed_fields = []
        for mc in match_cols:
            if str(row[mc]).lower() not in ("true", "1", "yes"):
                f = mc.replace("_match", "")
                failed_fields.append(
                    {
                        "field": f,
                        "gt": row.get(f"{f}_gt", ""),
                        "pred": row.get(f"{f}_pred", ""),
                    }
                )
        mismatches.append(
            {
                "doc": row.get("_doc_key", ""),
                "item_seq": row.get("_item_seq", ""),
                "failed_fields": failed_fields,
                "note": row.get("Catatan Evaluasi", ""),
                "warnings": row.get("warnings", ""),
            }
        )
    return mismatches


@app.get("/api/evaluation")
async def get_evaluation():
    clahe_df = _load_csv(CLAHE_DIR / "evaluation_rows.csv")
    no_clahe_df = _load_csv(NO_CLAHE_DIR / "evaluation_rows.csv")

    clahe_acc = _compute_field_accuracy(clahe_df)
    no_clahe_acc = _compute_field_accuracy(no_clahe_df)

    fields = [
        ("row_all_match", "Row All Match"),
        ("invoice_id_match", "Invoice ID"),
        ("customer_match", "Customer"),
        ("invoice_date_match", "Tanggal Invoice"),
        ("keterangan_match", "Keterangan"),
        ("jml_match", "Jumlah (Jml)"),
        ("harga_per_unit_match", "Harga/Unit"),
        ("total_match", "Total Item"),
        ("grand_total_match", "Grand Total"),
    ]

    comparison = [
        {
            "key": key,
            "label": label,
            "clahe": clahe_acc.get(key, 0.0),
            "no_clahe": no_clahe_acc.get(key, 0.0),
        }
        for key, label in fields
    ]

    mismatches = _extract_mismatches(clahe_df)
    mismatches_no_clahe = _extract_mismatches(no_clahe_df)

    return {
        "comparison": comparison,
        "total_rows": len(clahe_df),
        "mismatch_rows": len(mismatches),
        "mismatches": mismatches,
        "total_rows_no_clahe": len(no_clahe_df),
        "mismatch_rows_no_clahe": len(mismatches_no_clahe),
        "mismatches_no_clahe": mismatches_no_clahe,
    }


@app.get("/api/route-analysis")
async def get_route_analysis(
    bulan: str = Query(default="ALL"),
    kategori_rute: str = Query(default="ALL"),
    armada: str = Query(default="ALL"),
):
    norm_df = _load_csv(ROUTE_DIR / "normalized_items.csv")
    if norm_df.empty:
        return {
            "filters": {"bulan": [], "kategori_rute": [], "armada": []},
            "kpis": {},
            "items": [],
            "filtered_items": [],
            "review_queue": [],
            "by_route": [],
            "by_armada": [],
            "by_service": [],
            "by_month": [],
            "matrix": {"columns": [], "rows": []},
        }

    norm_df["total_num"] = pd.to_numeric(norm_df["total_num"], errors="coerce").fillna(0.0)
    norm_df["jumlah_unit"] = pd.to_numeric(norm_df["jumlah_unit"], errors="coerce").fillna(0).astype(int)
    norm_df["durasi_hari"] = pd.to_numeric(norm_df["durasi_hari"], errors="coerce").fillna(0).astype(int)

    transport_all = norm_df[norm_df["is_transport"].str.lower() == "true"].copy()
    filter_options = {
        "bulan": sorted(b for b in transport_all["bulan"].unique() if b),
        "kategori_rute": sorted(k for k in transport_all["kategori_rute"].unique() if k),
        "armada": sorted(a for a in transport_all["armada"].unique() if a),
    }

    filtered = transport_all.copy()
    if bulan != "ALL":
        filtered = filtered[filtered["bulan"] == bulan]
    if kategori_rute != "ALL":
        filtered = filtered[filtered["kategori_rute"] == kategori_rute]
    if armada != "ALL":
        filtered = filtered[filtered["armada"] == armada]

    by_route = (
        filtered.groupby(["kategori_rute", "koridor_rute"], as_index=False)
        .agg(
            frekuensi=("filename", "count"),
            unit=("jumlah_unit", "sum"),
            pendapatan=("total_num", "sum"),
        )
        .sort_values(by=["frekuensi", "pendapatan"], ascending=[False, False])
        .to_dict(orient="records")
    )

    by_armada = (
        filtered.groupby("armada", as_index=False)
        .agg(
            frekuensi=("filename", "count"),
            unit=("jumlah_unit", "sum"),
            pendapatan=("total_num", "sum"),
        )
        .sort_values(by=["pendapatan", "frekuensi"], ascending=[False, False])
        .to_dict(orient="records")
    )

    by_service = (
        filtered.groupby("jenis_layanan", as_index=False)
        .agg(
            frekuensi=("filename", "count"),
            unit=("jumlah_unit", "sum"),
            pendapatan=("total_num", "sum"),
        )
        .sort_values(by=["frekuensi", "pendapatan"], ascending=[False, False])
        .to_dict(orient="records")
    )

    month_order = {
        "JUNI 2026": 1,
        "JULI 2026": 2,
        "AGUSTUS 2026": 3,
        "SEPTEMBER 2026": 4,
        "OKTOBER 2026": 5,
        "TANPA TANGGAL": 99,
    }
    by_month_df = (
        filtered.groupby("bulan", as_index=False)
        .agg(
            frekuensi=("filename", "count"),
            unit=("jumlah_unit", "sum"),
            pendapatan=("total_num", "sum"),
        )
    )
    by_month_df["_ord"] = by_month_df["bulan"].map(lambda x: month_order.get(x, 50))
    by_month = by_month_df.sort_values("_ord").drop(columns=["_ord"]).to_dict(orient="records")

    matrix_cols = []
    matrix_rows = []
    if not filtered.empty:
        ct = pd.crosstab(filtered["armada"], filtered["kategori_rute"], margins=True, margins_name="TOTAL")
        matrix_cols = ["armada"] + [str(c) for c in ct.columns]
        for idx, r in ct.reset_index().iterrows():
            matrix_rows.append({str(k): (int(v) if k != "armada" else str(v)) for k, v in r.items()})

    review_df = norm_df[norm_df["perlu_review"].str.lower() == "true"]

    kpis = {
        "total_invoices": int(filtered["filename"].nunique()),
        "total_items": int(len(filtered)),
        "total_units": int(filtered["jumlah_unit"].sum()),
        "total_revenue": float(filtered["total_num"].sum()),
    }

    return {
        "filters": filter_options,
        "kpis": kpis,
        "items": norm_df.to_dict(orient="records"),
        "filtered_items": filtered.to_dict(orient="records"),
        "review_queue": review_df.to_dict(orient="records"),
        "by_route": by_route,
        "by_armada": by_armada,
        "by_service": by_service,
        "by_month": by_month,
        "matrix": {"columns": matrix_cols, "rows": matrix_rows},
    }


def _compute_eda_data() -> dict:
    norm_df = _load_csv(ROUTE_DIR / "normalized_items.csv")
    pred_df = _load_csv(CLAHE_DIR / "predictions.csv")

    if norm_df.empty:
        return {
            "summary": {},
            "items_per_doc": [],
            "status_breakdown": [],
            "duration_dist": [],
            "tariff_by_category": [],
            "descriptive_stats": [],
        }

    norm_df["total_num"] = pd.to_numeric(norm_df["total_num"], errors="coerce").fillna(0.0)
    norm_df["jumlah_unit"] = pd.to_numeric(norm_df["jumlah_unit"], errors="coerce").fillna(0).astype(int)
    norm_df["durasi_hari"] = pd.to_numeric(norm_df["durasi_hari"], errors="coerce").fillna(0).astype(int)

    is_trans = norm_df["is_transport"].astype(str).str.lower() == "true"
    is_rev = norm_df["perlu_review"].astype(str).str.lower() == "true"
    is_man = (
        norm_df["dikoreksi_manual"].astype(str).str.lower() == "true"
        if "dikoreksi_manual" in norm_df.columns
        else pd.Series(False, index=norm_df.index)
    )

    trans_df = norm_df[is_trans].copy()
    total_rows = int(len(norm_df))
    total_docs = int(norm_df["filename"].nunique())
    transport_count = int(is_trans.sum())
    non_transport_count = int((~is_trans).sum())
    review_count = int(is_rev.sum())
    manual_fixed_count = int((is_trans & (~is_rev) & is_man).sum())
    auto_valid_count = int((is_trans & (~is_rev) & (~is_man)).sum())

    valid_date_count = int((norm_df["bulan"].astype(str).str.upper() != "TANPA TANGGAL").sum())
    valid_service_count = int(
        (trans_df["jenis_layanan"].astype(str).str.upper() != "TIDAK TERTULIS").sum()
    )

    summary = {
        "total_rows": total_rows,
        "total_docs": total_docs,
        "transport_count": transport_count,
        "non_transport_count": non_transport_count,
        "transport_pct": round((transport_count / total_rows) * 100, 1) if total_rows else 0.0,
        "valid_date_count": valid_date_count,
        "valid_date_pct": round((valid_date_count / total_rows) * 100, 1) if total_rows else 0.0,
        "valid_service_count": valid_service_count,
        "valid_service_pct": round((valid_service_count / transport_count) * 100, 1) if transport_count else 0.0,
        "auto_valid_count": auto_valid_count,
        "manual_fixed_count": manual_fixed_count,
        "review_count": review_count,
        "ready_pct": round(((total_rows - review_count) / total_rows) * 100, 1) if total_rows else 0.0,
        "mean_total": round(float(trans_df["total_num"].mean()), 0) if not trans_df.empty else 0.0,
        "median_total": round(float(trans_df["total_num"].median()), 0) if not trans_df.empty else 0.0,
    }

    # 1. Distribusi jumlah item per nota
    per_doc_counts = norm_df.groupby("filename").size().value_counts().sort_index()
    items_per_doc = [
        {"label": f"{int(k)} Item", "jumlah_item": int(k), "jumlah_nota": int(v)}
        for k, v in per_doc_counts.items()
    ]

    # 2. Komposisi status data
    status_breakdown = [
        {"status": "Valid Otomatis (Perjalanan)", "jumlah": auto_valid_count},
        {"status": "Dikoreksi Manual", "jumlah": manual_fixed_count},
        {"status": "Perlu Review", "jumlah": review_count},
        {"status": "Non-Perjalanan", "jumlah": non_transport_count},
    ]

    # 3. Distribusi durasi sewa (hari)
    dur_counts = trans_df["durasi_hari"].value_counts().sort_index()
    duration_dist = [
        {"label": f"{int(k)} Hari", "durasi_hari": int(k), "jumlah_item": int(v)}
        for k, v in dur_counts.items()
    ]

    # 4. Statistik tarif per kategori rute
    tariff_by_category = []
    if not trans_df.empty:
        grp = (
            trans_df.groupby("kategori_rute", as_index=False)["total_num"]
            .agg(count="count", mean="mean", median="median", min="min", max="max")
            .sort_values("mean", ascending=False)
        )
        for _, r in grp.iterrows():
            tariff_by_category.append(
                {
                    "kategori_rute": str(r["kategori_rute"]),
                    "count": int(r["count"]),
                    "mean": round(float(r["mean"]), 0),
                    "median": round(float(r["median"]), 0),
                    "min": round(float(r["min"]), 0),
                    "max": round(float(r["max"]), 0),
                }
            )

    # 5. Tabel statistik deskriptif numerik
    def _stat_row(name: str, series: pd.Series, decimals: int = 2, is_currency: bool = False) -> dict:
        s = pd.to_numeric(series, errors="coerce").dropna()
        if s.empty:
            return {"variabel": name, "count": 0, "mean": 0, "median": 0, "min": 0, "max": 0, "is_currency": is_currency}
        return {
            "variabel": name,
            "count": int(len(s)),
            "mean": round(float(s.mean()), decimals),
            "median": round(float(s.median()), decimals),
            "min": round(float(s.min()), decimals),
            "max": round(float(s.max()), decimals),
            "is_currency": is_currency,
        }

    ocr_series = pd.Series(dtype=float)
    if not pred_df.empty and "ocr_seconds" in pred_df.columns:
        doc_ocr = pred_df.drop_duplicates(subset=["filename"]).copy()
        s_ocr = pd.to_numeric(doc_ocr["ocr_seconds"], errors="coerce").dropna()
        ocr_series = s_ocr[s_ocr > 0]

    descriptive_stats = [
        _stat_row("Nilai Item Perjalanan (Rp)", trans_df["total_num"], decimals=0, is_currency=True),
        _stat_row("Jumlah Unit per Item", trans_df["jumlah_unit"], decimals=2, is_currency=False),
        _stat_row("Durasi Sewa (Hari)", trans_df["durasi_hari"], decimals=2, is_currency=False),
        _stat_row("Waktu Proses OCR per Nota (Detik)", ocr_series, decimals=2, is_currency=False),
    ]

    return {
        "summary": summary,
        "items_per_doc": items_per_doc,
        "status_breakdown": status_breakdown,
        "duration_dist": duration_dist,
        "tariff_by_category": tariff_by_category,
        "descriptive_stats": descriptive_stats,
    }


@app.get("/api/eda")
async def get_eda():
    return _compute_eda_data()


@app.get("/api/download/eda_report.xlsx")
async def download_eda_excel():
    if importlib.util.find_spec("openpyxl") is None:
        raise HTTPException(status_code=500, detail="Paket openpyxl belum terpasang di server.")

    eda = _compute_eda_data()
    s = eda["summary"]
    if not s:
        raise HTTPException(status_code=404, detail="Data EDA belum tersedia.")

    ringkasan_df = pd.DataFrame(
        [
            {"Indikator": "Total Dokumen Nota", "Nilai": s["total_docs"]},
            {"Indikator": "Total Baris Item", "Nilai": s["total_rows"]},
            {"Indikator": "Item Perjalanan", "Nilai": f"{s['transport_count']} ({s['transport_pct']}%)"},
            {"Indikator": "Item Non-Perjalanan", "Nilai": s["non_transport_count"]},
            {"Indikator": "Baris Bertanggal Lengkap", "Nilai": f"{s['valid_date_count']} ({s['valid_date_pct']}%)"},
            {"Indikator": "Item dengan Jenis Layanan Tertulis", "Nilai": f"{s['valid_service_count']} ({s['valid_service_pct']}%)"},
            {"Indikator": "Baris Siap Pakai (Tidak Perlu Review)", "Nilai": f"{s['total_rows'] - s['review_count']} ({s['ready_pct']}%)"},
            {"Indikator": "Rata-rata Nilai Item Perjalanan (Rp)", "Nilai": s["mean_total"]},
            {"Indikator": "Median Nilai Item Perjalanan (Rp)", "Nilai": s["median_total"]},
        ]
    )

    stats_df = pd.DataFrame(
        [
            {
                "Variabel": r["variabel"],
                "Jumlah Data": r["count"],
                "Rata-rata": r["mean"],
                "Median": r["median"],
                "Minimum": r["min"],
                "Maksimum": r["max"],
            }
            for r in eda["descriptive_stats"]
        ]
    )
    items_doc_df = pd.DataFrame(eda["items_per_doc"]).rename(
        columns={"label": "Kategori", "jumlah_item": "Jumlah Item", "jumlah_nota": "Jumlah Nota"}
    )
    status_df = pd.DataFrame(eda["status_breakdown"]).rename(
        columns={"status": "Status Data", "jumlah": "Jumlah Baris"}
    )
    dur_df = pd.DataFrame(eda["duration_dist"]).rename(
        columns={"label": "Durasi", "durasi_hari": "Hari", "jumlah_item": "Jumlah Item"}
    )
    tariff_df = pd.DataFrame(eda["tariff_by_category"]).rename(
        columns={
            "kategori_rute": "Kategori Rute",
            "count": "Jumlah Item",
            "mean": "Rata-rata Tarif (Rp)",
            "median": "Median Tarif (Rp)",
            "min": "Tarif Minimum (Rp)",
            "max": "Tarif Maksimum (Rp)",
        }
    )

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        sheets = [
            ("Ringkasan_EDA", ringkasan_df),
            ("Statistik_Deskriptif", stats_df),
            ("Item_Per_Nota", items_doc_df),
            ("Status_Data", status_df),
            ("Distribusi_Durasi", dur_df),
            ("Tarif_Per_Kategori", tariff_df),
        ]
        for sheet_name, df_sheet in sheets:
            df_sheet.to_excel(writer, sheet_name=sheet_name, index=False)
            ws = writer.sheets[sheet_name]
            for col_cells in ws.columns:
                max_len = max((len(str(c.value or "")) for c in col_cells), default=10)
                ws.column_dimensions[col_cells[0].column_letter].width = min(max_len + 4, 45)

    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="laporan_eda_suka_jalan.xlsx"'},
    )


@app.get("/api/download/{report_name}")
async def download_report(report_name: str):
    allowed = {
        "normalized_items.csv": ROUTE_DIR / "normalized_items.csv",
        "review_queue.csv": ROUTE_DIR / "review_queue.csv",
        "summary_rute.csv": ROUTE_DIR / "summary_rute.csv",
        "summary_armada.csv": ROUTE_DIR / "summary_armada.csv",
        "summary_layanan.csv": ROUTE_DIR / "summary_layanan.csv",
        "matrix_armada_rute.csv": ROUTE_DIR / "matrix_armada_rute.csv",
        "predictions.csv": CLAHE_DIR / "predictions.csv",
    }
    target = allowed.get(report_name)
    if not target or not target.exists():
        raise HTTPException(status_code=404, detail="File laporan tidak ditemukan.")
    return FileResponse(target, filename=report_name, media_type="text/csv")


@app.post("/api/review/update")
async def update_review_item(payload: ReviewUpdatePayload):
    """Simpan koreksi sebagai override (tahan dijalankan ulang), lalu bangun ulang rekap."""
    norm_path = ROUTE_DIR / "normalized_items.csv"
    if not norm_path.exists():
        raise HTTPException(status_code=404, detail="File normalized_items.csv belum tersedia.")

    norm_df = pd.read_csv(norm_path, dtype=str).fillna("")
    mask = (norm_df["filename"].astype(str) == str(payload.filename)) & (
        norm_df["item_no"].astype(str) == str(payload.item_no)
    )
    if not mask.any():
        raise HTTPException(status_code=404, detail="Baris item tidak ditemukan.")

    keterangan_asli = str(norm_df.loc[mask, "keterangan_asli"].iloc[0]).strip()
    record = {
        "filename": payload.filename,
        "item_no": payload.item_no,
        "keterangan_asli": keterangan_asli,
        "bulan": payload.bulan.strip().upper() or "TANPA TANGGAL",
        "armada": payload.armada.strip().upper(),
        "koridor_rute": payload.koridor_rute.strip().upper(),
        "kategori_rute": payload.kategori_rute.strip().upper(),
        "jenis_layanan": payload.jenis_layanan.strip().upper(),
        "durasi_hari": payload.durasi_hari,
        "jumlah_unit": payload.jumlah_unit,
        "is_transport": payload.is_transport,
        "perlu_review": payload.perlu_review,
        "alasan_review": payload.alasan_review.strip() if payload.perlu_review else "",
    }
    analyze_routes.save_override(analyze_routes.paths_for("clahe")["overrides"], record)
    await asyncio.to_thread(analyze_routes.rebuild, "clahe")
    return {
        "status": "ok",
        "message": f"Berhasil memperbarui {payload.filename} (item #{payload.item_no}).",
    }


class DictionaryItemPayload(BaseModel):
    kind: str  # "armada" | "location_alias" | "luar_kota"
    value: str
    target: str = ""


@app.get("/api/dictionary")
async def get_dictionary():
    custom = analyze_routes.load_custom_dictionary()
    default_armada = [label for _, label in analyze_routes.ARMADA_PATTERNS]
    return {
        "defaults": {
            "armada": default_armada,
            "luar_kota": list(analyze_routes.DEFAULT_LUAR_KOTA),
        },
        "custom": custom,
    }


@app.post("/api/dictionary")
async def add_dictionary_item(payload: DictionaryItemPayload):
    kind = payload.kind.strip().lower()
    val = re.sub(r"\s+", " ", payload.value.strip().upper())
    tgt = re.sub(r"\s+", " ", payload.target.strip().upper())
    if not val:
        raise HTTPException(status_code=400, detail="Nilai tidak boleh kosong.")

    data = analyze_routes.load_custom_dictionary()
    if kind == "armada":
        if val not in data["armada"]:
            data["armada"].append(val)
    elif kind == "luar_kota":
        if val not in data["luar_kota"]:
            data["luar_kota"].append(val)
    elif kind == "location_alias":
        if not tgt:
            raise HTTPException(status_code=400, detail="Nama lokasi tujuan (target) tidak boleh kosong.")
        data["location_aliases"][val] = tgt
    else:
        raise HTTPException(status_code=400, detail="Jenis kamus tidak dikenal.")

    saved = analyze_routes.save_custom_dictionary(data)
    if (CLAHE_DIR / "predictions.csv").exists():
        await asyncio.to_thread(analyze_routes.rebuild, "clahe")
    return {"status": "ok", "custom": saved, "message": "Kamus berhasil ditambahkan dan data normalisasi diperbarui."}


@app.delete("/api/dictionary")
async def delete_dictionary_item(payload: DictionaryItemPayload):
    kind = payload.kind.strip().lower()
    val = re.sub(r"\s+", " ", payload.value.strip().upper())
    data = analyze_routes.load_custom_dictionary()
    if kind == "armada":
        data["armada"] = [x for x in data["armada"] if x != val]
    elif kind == "luar_kota":
        data["luar_kota"] = [x for x in data["luar_kota"] if x != val]
    elif kind == "location_alias":
        data["location_aliases"].pop(val, None)
    else:
        raise HTTPException(status_code=400, detail="Jenis kamus tidak dikenal.")

    saved = analyze_routes.save_custom_dictionary(data)
    if (CLAHE_DIR / "predictions.csv").exists():
        await asyncio.to_thread(analyze_routes.rebuild, "clahe")
    return {"status": "ok", "custom": saved, "message": "Entri kamus dihapus dan data normalisasi diperbarui."}


class ManualInvoiceItem(BaseModel):
    armada: str = ""
    tanggal_perjalanan: str = ""
    durasi_hari: int = Field(default=1, ge=0)
    rute: str = ""
    jenis_layanan: str = "DEDICATED"
    catatan_item: str = ""
    jumlah_unit: int = Field(default=1, ge=1)
    harga_per_unit: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)


class ManualInvoicePayload(BaseModel):
    invoice_id: str = ""
    customer: str
    invoice_date: str
    items: list[ManualInvoiceItem]
    potongan: int = Field(default=0, ge=0)
    dp: int = Field(default=0, ge=0)
    notes: str = "HARGA SUDAH TERMASUK MOBIL, BBM, TOL, & DRIVER"


def _fmt_rp_id(amount: int) -> str:
    if amount <= 0:
        return ""
    return f"Rp {amount:,.0f}".replace(",", ".")


def _build_item_keterangan(it: ManualInvoiceItem) -> str:
    layanan = it.jenis_layanan.strip().upper()
    if layanan == "NON-PERJALANAN":
        return (it.catatan_item.strip() or "OPERASIONAL").upper()

    parts = []
    armada = it.armada.strip().upper()
    if armada:
        parts.append(armada)

    tgl = it.tanggal_perjalanan.strip().upper()
    dur = it.durasi_hari
    if tgl and dur > 1:
        parts.append(f"{tgl} ({dur} DAYS)")
    elif tgl:
        parts.append(tgl)
    elif dur > 1:
        parts.append(f"({dur} DAYS)")

    rute = it.rute.strip().upper()
    if rute:
        parts.append(rute)

    if layanan and layanan not in ("TIDAK TERTULIS", "NON-PERJALANAN"):
        if layanan == "DROP / JEMPUT":
            parts.append("(DROP)")
        elif layanan == "PP (PULANG PERGI)":
            parts.append("(PP)")
        elif layanan == "LEPAS KUNCI":
            parts.append("LEPAS KUNCI")
        else:
            parts.append(f"({layanan})")

    extra = it.catatan_item.strip().upper()
    if extra:
        parts.append(extra)

    return ", ".join(parts) if parts else "ITEM PERJALANAN"


@app.post("/api/create-invoice")
async def create_manual_invoice(payload: ManualInvoicePayload):
    """Buat invoice baru langsung dari web, simpan ke runs/clahe/, dan rebuild analisis rute."""
    customer = payload.customer.strip().upper()
    inv_date = payload.invoice_date.strip().upper()
    if not customer:
        raise HTTPException(status_code=400, detail="Nama pelanggan tidak boleh kosong.")
    if not inv_date:
        raise HTTPException(status_code=400, detail="Tanggal invoice tidak boleh kosong.")
    if not payload.items:
        raise HTTPException(status_code=400, detail="Minimal harus ada 1 item invoice.")

    json_dir = CLAHE_DIR / "pred_json"
    json_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = f"inv_manual_{ts}"
    counter = 1
    while (json_dir / f"{stem}.json").exists():
        stem = f"inv_manual_{ts}_{counter}"
        counter += 1
    filename = f"{stem}.manual"

    subtotal = 0
    built_items = []
    for it in payload.items:
        row_total = it.total if it.total > 0 else (it.jumlah_unit * it.harga_per_unit)
        subtotal += row_total
        built_items.append(
            {
                "keterangan": _build_item_keterangan(it),
                "jml": f"{it.jumlah_unit} UNIT",
                "harga_per_unit": _fmt_rp_id(it.harga_per_unit) or "Rp 0",
                "total": _fmt_rp_id(row_total) or "Rp 0",
            }
        )

    grand_total_val = max(0, subtotal - payload.potongan)
    sisa_val = max(0, grand_total_val - payload.dp) if payload.dp > 0 else 0

    grand_total_str = _fmt_rp_id(grand_total_val) or "Rp 0"
    potongan_str = _fmt_rp_id(payload.potongan)
    dp_str = _fmt_rp_id(payload.dp)
    sisa_str = _fmt_rp_id(sisa_val)

    raw_lines = [
        "INVOICE (DIBUAT DARI WEB)",
        "CV. SUKA JALAN INDONESIA",
        f"KEPADA: {customer}",
        f"TANGGAL: {inv_date}",
    ]
    if payload.invoice_id.strip():
        raw_lines.append(f"NO INVOICE: {payload.invoice_id.strip()}")
    for idx, bi in enumerate(built_items, start=1):
        raw_lines.append(f"{idx}. {bi['keterangan']} | {bi['jml']} | {bi['harga_per_unit']} | {bi['total']}")
    raw_lines.append(f"GRAND TOTAL: {grand_total_str}")
    if payload.notes.strip():
        raw_lines.append(f"NOTES: {payload.notes.strip()}")

    doc_json = {
        "invoice_id": payload.invoice_id.strip(),
        "customer": customer,
        "invoice_date": inv_date,
        "items": built_items,
        "potongan": potongan_str,
        "dp": dp_str,
        "grand_total": grand_total_str,
        "sisa": sisa_str,
        "_meta": {
            "filename": filename,
            "source": "manual_web",
            "use_preprocessing": False,
            "ocr_seconds": 0.0,
            "parse_ms": 0.0,
            "warning_count": 0,
        },
        "raw_text": "\n".join(raw_lines),
    }
    (json_dir / f"{stem}.json").write_text(json.dumps(doc_json, ensure_ascii=False, indent=4), encoding="utf-8")

    # Tambahkan baris ke runs/clahe/predictions.csv
    pred_csv = CLAHE_DIR / "predictions.csv"
    columns = [
        "filename", "item_no", "use_preprocessing", "invoice_id", "customer",
        "invoice_date", "keterangan", "jml", "harga_per_unit", "total",
        "potongan", "dp", "grand_total", "sisa", "ocr_seconds", "parse_ms", "warnings",
    ]
    new_rows = [
        {
            "filename": filename,
            "item_no": str(idx),
            "use_preprocessing": "False",
            "invoice_id": payload.invoice_id.strip(),
            "customer": customer,
            "invoice_date": inv_date,
            "keterangan": bi["keterangan"],
            "jml": bi["jml"],
            "harga_per_unit": bi["harga_per_unit"],
            "total": bi["total"],
            "potongan": potongan_str,
            "dp": dp_str,
            "grand_total": grand_total_str,
            "sisa": sisa_str,
            "ocr_seconds": "0.0",
            "parse_ms": "0.0",
            "warnings": "",
        }
        for idx, bi in enumerate(built_items, start=1)
    ]

    if pred_csv.exists():
        existing_df = pd.read_csv(pred_csv, dtype=str).fillna("")
        out_df = pd.concat([existing_df, pd.DataFrame(new_rows)], ignore_index=True)
    else:
        out_df = pd.DataFrame(new_rows, columns=columns)
    out_df.to_csv(pred_csv, index=False, encoding="utf-8-sig")

    await asyncio.to_thread(analyze_routes.rebuild, "clahe")

    return {
        "status": "ok",
        "stem": stem,
        "filename": filename,
        "item_count": len(built_items),
        "grand_total": grand_total_str,
        "message": f"Invoice {filename} ({len(built_items)} item, {grand_total_str}) berhasil disimpan & masuk ke Dashboard.",
    }


def _find_ocr_python() -> str:
    """Cari interpreter Python yang memiliki PaddleOCR.

    Urutan: variabel lingkungan OCR_PYTHON -> interpreter yang menjalankan server ini ->
    `python` pada PATH.
    """
    candidates = []
    env_py = os.environ.get("OCR_PYTHON", "").strip()
    if env_py:
        candidates.append(env_py)
    if importlib.util.find_spec("paddleocr") is not None:
        return env_py if env_py and Path(env_py).exists() else sys.executable
    path_py = shutil.which("python")
    if path_py:
        candidates.append(path_py)

    probe = "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('paddleocr') else 1)"
    for py in candidates:
        try:
            if subprocess.run([py, "-c", probe], capture_output=True, text=True).returncode == 0:
                return py
        except OSError:
            continue
    raise RuntimeError(
        "PaddleOCR tidak ditemukan. Jalankan server dengan Python yang memiliki paddleocr, "
        "atau set variabel lingkungan OCR_PYTHON ke interpreter tersebut."
    )


@app.get("/api/health")
async def health():
    cv2_ok, cv2_err = cv2_status()
    try:
        ocr_py = await asyncio.to_thread(_find_ocr_python)
        ocr_err = ""
    except RuntimeError as exc:
        ocr_py, ocr_err = "", str(exc)
    return {
        "server_python": sys.executable,
        "cv2_ok": cv2_ok,
        "cv2_error": cv2_err,
        "ocr_python": ocr_py,
        "ocr_error": ocr_err,
    }


@app.post("/api/upload-invoice")
async def upload_and_process_invoice(request: Request, filename: str = Query(...)):
    """Terima gambar mentah (raw body) + nama file via query, lalu proses OCR.

    Memakai raw body (bukan multipart form) agar tidak butuh paket python-multipart.
    """
    orig_name = Path(filename).name
    ext = Path(orig_name).suffix.lower()
    if ext not in IMAGE_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Format file tidak didukung ({ext or 'tanpa ekstensi'}). Gunakan PNG/JPG/JPEG/WEBP.",
        )

    content = await request.body()
    if not content:
        raise HTTPException(status_code=400, detail="File kosong.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Ukuran file melebihi batas 15 MB.")

    cv2_ok, _ = cv2_status()
    if cv2_ok:
        import cv2
        import numpy as np

        if cv2.imdecode(np.frombuffer(content, dtype=np.uint8), cv2.IMREAD_COLOR) is None:
            raise HTTPException(status_code=400, detail="File bukan gambar yang valid.")

    safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(orig_name).stem).strip("_") or "invoice_baru"
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    target_path = IMAGES_DIR / f"{safe_stem}{ext}"
    counter = 1
    while target_path.exists():
        target_path = IMAGES_DIR / f"{safe_stem}_{counter}{ext}"
        counter += 1
    target_path.write_bytes(content)

    try:
        ocr_python = await asyncio.to_thread(_find_ocr_python)
    except RuntimeError as exc:
        target_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    script_path = SCRIPTS_DIR / "process_single_invoice.py"
    proc = await asyncio.to_thread(
        subprocess.run,
        [ocr_python, str(script_path), "--image", str(target_path), "--skip-rebuild"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(BASE_DIR),
        env=env,
    )

    if proc.returncode != 0:
        target_path.unlink(missing_ok=True)
        err_tail = (proc.stderr or proc.stdout or "Gagal memproses OCR.")[-800:]
        raise HTTPException(status_code=500, detail=f"Proses OCR gagal: {err_tail}")

    result_payload = None
    for line in proc.stdout.splitlines():
        if line.startswith("__RESULT_JSON__:"):
            result_payload = json.loads(line.replace("__RESULT_JSON__:", "", 1))
            break
    if not result_payload:
        raise HTTPException(status_code=500, detail="OCR selesai tetapi hasil JSON tidak ditemukan.")

    await asyncio.to_thread(analyze_routes.rebuild, result_payload.get("mode", "clahe"))
    return {"status": "ok", "result": result_payload}
