"""Registri dataset resmi penelitian vs ruang kerja operasional/uji coba.

Aturan tata kelola data (Tahap 1):
1. `ground_truth/ground_truth.xlsx` bersifat 100% READ-ONLY.
2. Dataset resmi penelitian terkunci pada 31 dokumen (`inv_01` s.d. `inv_31`, 96 baris item):
   - Citra sumber riset : `images/inv_01.jpeg` .. `images/inv_31.jpeg`
   - Artefak eksperimen : `runs/clahe/` dan `runs/no_clahe/`
   Folder riset TIDAK BOLEH dimodifikasi oleh fitur unggah invoice, buat invoice manual,
   koreksi antrean review web, maupun hapus dokumen di aplikasi web.
3. Ruang kerja operasional & invoice uji coba dipisahkan ke:
   - Citra unggahan baru : `data/operational/images/`
   - Artefak operasional : `runs/operational/` (`pred_json/`, `predictions.csv`,
     `review_overrides.csv`, `route_analysis/`, `custom_dictionary.json`)
   Saat pertama kali diinisialisasi, `runs/operational/` disemai (seed) dari 31 dokumen
   baseline CLAHE tanpa menyalin ulang citra riset (citra baseline dibaca read-only dari `images/`).
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

RESEARCH_IMAGES_DIR = BASE_DIR / "images"
OPERATIONAL_DATA_DIR = BASE_DIR / "data" / "operational"
OPERATIONAL_IMAGES_DIR = OPERATIONAL_DATA_DIR / "images"
SANDBOX_DATA_DIR = BASE_DIR / "data" / "sandbox_test"
SANDBOX_IMAGES_DIR = SANDBOX_DATA_DIR / "images"

GT_XLSX_PATH = BASE_DIR / "ground_truth" / "ground_truth.xlsx"
RUNS_DIR = BASE_DIR / "runs"

VALID_MODES = ("clahe", "no_clahe", "operational", "sandbox")
RESEARCH_MODES = ("clahe", "no_clahe")

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp")

# 31 dokumen resmi penelitian (inv_01 .. inv_31)
OFFICIAL_RESEARCH_STEMS: tuple[str, ...] = tuple(f"inv_{i:02d}" for i in range(1, 32))
OFFICIAL_RESEARCH_DOC_COUNT = 31
OFFICIAL_RESEARCH_ROW_COUNT = 96


def is_official_research_stem(stem: str) -> bool:
    return str(stem).strip().lower() in OFFICIAL_RESEARCH_STEMS


def get_run_dir(mode: str) -> Path:
    if mode not in VALID_MODES:
        raise ValueError(f"Mode tidak dikenal: {mode!r}. Pilihan valid: {VALID_MODES}")
    return RUNS_DIR / mode


def get_images_write_dir(mode: str) -> Path:
    """Direktori tujuan penyimpanan citra baru (riset dilarang ditulis dari web)."""
    if mode == "operational":
        return OPERATIONAL_IMAGES_DIR
    if mode == "sandbox":
        return SANDBOX_IMAGES_DIR
    raise PermissionError(
        f"Mode penelitian '{mode}' terkunci; citra unggahan baru harus masuk ke operational/sandbox."
    )


def find_image_for_stem(doc_stem: str, mode: str = "operational") -> Path | None:
    """Cari file gambar berdasarkan stem sesuai scope ruang kerja."""
    stem = str(doc_stem).strip()
    search_dirs: list[Path] = []
    if mode == "sandbox":
        search_dirs.extend([SANDBOX_IMAGES_DIR])
    elif mode == "operational":
        search_dirs.extend([OPERATIONAL_IMAGES_DIR, RESEARCH_IMAGES_DIR])
    else:
        # Mode penelitian hanya boleh membaca citra riset resmi
        if not is_official_research_stem(stem):
            return None
        search_dirs.append(RESEARCH_IMAGES_DIR)

    for folder in search_dirs:
        if not folder.exists():
            continue
        for ext in IMAGE_EXTS:
            candidate = folder / f"{stem}{ext}"
            if candidate.exists():
                return candidate
    return None


def ensure_operational_workspace(force_reseed: bool = False) -> dict:
    """Pastikan `runs/operational/` tersedia dan terisi baseline 31 dokumen jika belum ada.

    Baseline disalin satu arah dari `runs/clahe/` (hanya dokumen resmi `inv_01`..`inv_31`),
    dan diberi penanda `_meta.dataset_origin = "research_baseline"` pada JSON operasional
    agar mudah dibedakan dari invoice operasional baru (`operational_upload` / `manual_web`).
    """
    OPERATIONAL_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    op_dir = get_run_dir("operational")
    op_json_dir = op_dir / "pred_json"
    op_pred_csv = op_dir / "predictions.csv"

    if op_pred_csv.exists() and op_json_dir.exists() and any(op_json_dir.glob("*.json")) and not force_reseed:
        return {"seeded": False, "operational_dir": str(op_dir)}

    src_dir = get_run_dir("clahe")
    src_json_dir = src_dir / "pred_json"
    src_pred_csv = src_dir / "predictions.csv"
    if not src_pred_csv.exists() or not src_json_dir.exists():
        raise FileNotFoundError(
            "Artefak baseline runs/clahe/ belum tersedia untuk inisialisasi ruang operasional."
        )

    op_json_dir.mkdir(parents=True, exist_ok=True)

    copied_docs = 0
    for stem in OFFICIAL_RESEARCH_STEMS:
        src_json = src_json_dir / f"{stem}.json"
        if not src_json.exists():
            continue
        payload = json.loads(src_json.read_text(encoding="utf-8"))
        meta = payload.setdefault("_meta", {})
        meta.setdefault("source", "ocr")
        meta["dataset_origin"] = "research_baseline"
        meta["seeded_at"] = datetime.now().isoformat(timespec="seconds")
        (op_json_dir / f"{stem}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=4),
            encoding="utf-8",
        )
        copied_docs += 1

    # Salin hanya baris milik 31 dokumen resmi dari predictions.csv
    import csv

    with src_pred_csv.open("r", newline="", encoding="utf-8-sig") as f_in:
        reader = csv.DictReader(f_in)
        fieldnames = list(reader.fieldnames or [])
        extra_cols = [c for c in ("dataset_origin", "source") if c not in fieldnames]
        out_fields = fieldnames + extra_cols
        kept_rows = []
        for row in reader:
            fn_stem = Path(str(row.get("filename", "")).strip()).stem.lower()
            if fn_stem in OFFICIAL_RESEARCH_STEMS:
                row_copy = dict(row)
                row_copy.setdefault("dataset_origin", "research_baseline")
                row_copy.setdefault("source", "ocr")
                kept_rows.append(row_copy)

    with op_pred_csv.open("w", newline="", encoding="utf-8-sig") as f_out:
        writer = csv.DictWriter(f_out, fieldnames=out_fields)
        writer.writeheader()
        writer.writerows(kept_rows)

    # Salin custom_dictionary awal bila belum ada di runs/operational/
    legacy_dict = RUNS_DIR / "custom_dictionary.json"
    op_dict = op_dir / "custom_dictionary.json"
    if legacy_dict.exists() and not op_dict.exists():
        shutil.copy2(legacy_dict, op_dict)

    return {
        "seeded": True,
        "operational_dir": str(op_dir),
        "seeded_docs": copied_docs,
        "seeded_rows": len(kept_rows),
    }
