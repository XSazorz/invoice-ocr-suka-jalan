"""Proses SATU gambar invoice: CLAHE -> PaddleOCR -> parsing -> validasi -> simpan.

Skrip ini sengaja HANYA butuh paddleocr + opencv (tanpa pandas) supaya bisa dipanggil
oleh website sebagai subprocess. Pembaruan normalisasi rute & rekap dilakukan oleh
pemanggil lewat analyze_routes.rebuild() (website otomatis memanggilnya).

Pemakaian CLI:
    python scripts/process_single_invoice.py --image images/inv_baru.jpeg [--no-clahe]
"""

import argparse
import csv
import json
import sys
import time
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
BASE_DIR = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import batch_ocr_save
import dataset_registry


def upsert_predictions_csv(csv_path: Path, filename: str, new_rows: list[dict]):
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    existing_rows = []
    existing_fields: list[str] = []
    if csv_path.exists():
        with csv_path.open("r", newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            existing_fields = list(reader.fieldnames or [])
            for row in reader:
                if row.get("filename") != filename:
                    existing_rows.append(row)

    all_rows = existing_rows + new_rows
    if not all_rows:
        return
    fieldnames = list(existing_fields)
    for k in new_rows[0].keys():
        if k not in fieldnames:
            fieldnames.append(k)
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in all_rows:
            writer.writerow({col: r.get(col, "") for col in fieldnames})


def process_single(
    image_path: Path,
    use_preprocessing: bool = True,
    save_dir_mode: str | None = None,
    dataset_origin: str | None = None,
) -> dict:
    batch_ocr_save.USE_PREPROCESSING = use_preprocessing
    mode_name = save_dir_mode or "operational"
    if mode_name in dataset_registry.RESEARCH_MODES and not dataset_registry.is_official_research_stem(
        image_path.stem
    ):
        raise PermissionError(
            f"Dokumen '{image_path.name}' bukan bagian dari 31 dataset resmi penelitian; "
            f"gunakan --save-dir-mode operational atau sandbox."
        )
    if mode_name == "operational":
        dataset_registry.ensure_operational_workspace()
    run_dir = dataset_registry.get_run_dir(mode_name)
    json_dir = run_dir / "pred_json"
    csv_path = run_dir / "predictions.csv"

    t0_ocr = time.time()
    raw_text = batch_ocr_save.extract_text_with_paddle(image_path)
    elapsed_ocr = time.time() - t0_ocr

    t0_parse = time.time()
    data, item_warnings = batch_ocr_save.parse_invoice(raw_text)
    elapsed_parse = time.time() - t0_parse

    warnings = item_warnings + batch_ocr_save.validate_invoice(data)

    out_json = batch_ocr_save.save_doc_json(
        image_path=image_path,
        raw_text=raw_text,
        data=data,
        warnings=warnings,
        elapsed_ocr=elapsed_ocr,
        elapsed_parse=elapsed_parse,
        use_preprocessing=use_preprocessing,
        json_dir=json_dir,
    )
    origin_tag = dataset_origin or (
        "sandbox_test"
        if mode_name == "sandbox"
        else ("operational_upload" if mode_name == "operational" else "research_baseline")
    )
    try:
        saved_payload = json.loads(out_json.read_text(encoding="utf-8"))
        saved_meta = saved_payload.setdefault("_meta", {})
        saved_meta["source"] = "ocr"
        saved_meta["dataset_origin"] = origin_tag
        out_json.write_text(json.dumps(saved_payload, ensure_ascii=False, indent=4), encoding="utf-8")
    except Exception:
        pass

    doc_rows = batch_ocr_save.build_csv_rows(
        image_path=image_path,
        data=data,
        warnings=warnings,
        elapsed_ocr=elapsed_ocr,
        elapsed_parse=elapsed_parse,
        use_preprocessing=use_preprocessing,
    )
    if mode_name in ("operational", "sandbox"):
        for r in doc_rows:
            r["dataset_origin"] = origin_tag
            r["source"] = "ocr"
    upsert_predictions_csv(csv_path, image_path.name, doc_rows)

    return {
        "mode": mode_name,
        "use_preprocessing": use_preprocessing,
        "stem": image_path.stem,
        "filename": image_path.name,
        "json_path": str(out_json),
        "ocr_seconds": round(elapsed_ocr, 2),
        "parse_ms": round(elapsed_parse * 1000, 2),
        "item_count": len(data.get("items", [])),
        "warning_count": len(warnings),
        "warnings": warnings,
        "data": data,
    }


def main():
    parser = argparse.ArgumentParser(description="Proses 1 gambar invoice dengan PaddleOCR.")
    parser.add_argument("--image", required=True, help="Path ke file gambar invoice.")
    parser.add_argument("--no-clahe", action="store_true", help="Nonaktifkan preprocessing CLAHE.")
    parser.add_argument(
        "--save-dir-mode",
        choices=["operational", "sandbox", "clahe", "no_clahe"],
        default="operational",
        help="Folder tujuan di runs/<mode> (default 'operational' agar riset 31 dokumen tetap terkunci).",
    )
    parser.add_argument(
        "--skip-rebuild",
        action="store_true",
        help="Jangan bangun ulang rekap rute (dipakai website, yang melakukannya sendiri).",
    )
    args = parser.parse_args()

    img_path = Path(args.image).resolve()
    if not img_path.exists():
        raise FileNotFoundError(f"Gambar tidak ditemukan: {img_path}")

    result = process_single(
        img_path,
        use_preprocessing=not args.no_clahe,
        save_dir_mode=args.save_dir_mode,
    )

    if not args.skip_rebuild:
        try:
            import analyze_routes

            analyze_routes.rebuild(result["mode"])
        except ImportError as exc:
            print(f"Catatan: rekap rute tidak diperbarui ({exc}).", file=sys.stderr)

    print("__RESULT_JSON__:" + json.dumps(result))


if __name__ == "__main__":
    main()
