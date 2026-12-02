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


def upsert_predictions_csv(csv_path: Path, filename: str, new_rows: list[dict]):
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    existing_rows = []
    if csv_path.exists():
        with csv_path.open("r", newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row.get("filename") != filename:
                    existing_rows.append(row)

    all_rows = existing_rows + new_rows
    if not all_rows:
        return
    fieldnames = list(new_rows[0].keys())
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)


def process_single(image_path: Path, use_preprocessing: bool = True) -> dict:
    batch_ocr_save.USE_PREPROCESSING = use_preprocessing
    mode_name = "clahe" if use_preprocessing else "no_clahe"
    run_dir = BASE_DIR / "runs" / mode_name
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

    doc_rows = batch_ocr_save.build_csv_rows(
        image_path=image_path,
        data=data,
        warnings=warnings,
        elapsed_ocr=elapsed_ocr,
        elapsed_parse=elapsed_parse,
        use_preprocessing=use_preprocessing,
    )
    upsert_predictions_csv(csv_path, image_path.name, doc_rows)

    return {
        "mode": mode_name,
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
        "--skip-rebuild",
        action="store_true",
        help="Jangan bangun ulang rekap rute (dipakai website, yang melakukannya sendiri).",
    )
    args = parser.parse_args()

    img_path = Path(args.image).resolve()
    if not img_path.exists():
        raise FileNotFoundError(f"Gambar tidak ditemukan: {img_path}")

    result = process_single(img_path, use_preprocessing=not args.no_clahe)

    if not args.skip_rebuild:
        try:
            import analyze_routes

            analyze_routes.rebuild(result["mode"])
        except ImportError as exc:
            print(f"Catatan: rekap rute tidak diperbarui ({exc}).", file=sys.stderr)

    print("__RESULT_JSON__:" + json.dumps(result))


if __name__ == "__main__":
    main()
