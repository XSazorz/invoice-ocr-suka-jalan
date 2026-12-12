import csv
import json
import re
import statistics
import sys
import time
import traceback
from pathlib import Path

import cv2
from paddleocr import PaddleOCR

# =====================================================
# 1. KONFIGURASI & INISIALISASI PADDLEOCR
# =====================================================

BASE_DIR = (
    Path(__file__).resolve().parent.parent
)  # D:\Python\Practice\DataSains\invoice_ocr_project
INPUT_DIR = BASE_DIR / "images"  # Ganti jika folder gambar bernama lain
RUN_ROOT_DIR = BASE_DIR / "runs"
USE_PREPROCESSING = False

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}

print("\nMenginisialisasi PaddleOCR...")
t_init = time.time()
ocr = PaddleOCR(
    lang="id",
    use_doc_orientation_classify=False,
    use_doc_unwarping=False,
    use_textline_orientation=False,
    enable_mkldnn=False,
)
ELAPSED_INIT = time.time() - t_init


# =====================================================
# 2. PREPROCESSING & EKSTRAKSI TEKS PADDLEOCR
# =====================================================


def load_image(image_path: Path):
    img = cv2.imread(str(image_path))
    if img is None:
        raise FileNotFoundError(f"Gambar tidak ditemukan: {image_path}")
    return img


def preprocess_image(img):
    """Grayscale + CLAHE, dikembalikan sebagai 3 channel."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    return cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR)


def get_bbox(box_or_poly):
    """Ubah [x1,y1,x2,y2] atau polygon [[x,y],...] menjadi (x1,y1,x2,y2)."""
    values = list(box_or_poly)
    if values and isinstance(values[0], (list, tuple)):
        xs = [float(p[0]) for p in values]
        ys = [float(p[1]) for p in values]
        return min(xs), min(ys), max(xs), max(ys)
    x1, y1, x2, y2 = [float(v) for v in values[:4]]
    return x1, y1, x2, y2


def group_into_rows(fragments):
    """Kelompokkan potongan teks yang sejajar menjadi satu baris (kiri ke kanan)."""
    if not fragments:
        return []

    median_height = statistics.median(f["h"] for f in fragments)
    tolerance = median_height * 0.6

    fragments = sorted(fragments, key=lambda f: f["yc"])
    rows = []

    for frag in fragments:
        if rows:
            row_center = sum(f["yc"] for f in rows[-1]) / len(rows[-1])
            if abs(frag["yc"] - row_center) <= tolerance:
                rows[-1].append(frag)
                continue
        rows.append([frag])

    lines = []
    for row in rows:
        row.sort(key=lambda f: f["x"])
        lines.append(" | ".join(f["t"] for f in row))
    return lines


def extract_text_with_paddle(image_path: Path):
    img = load_image(image_path)
    ocr_input = preprocess_image(img) if USE_PREPROCESSING else str(image_path)

    results = ocr.predict(input=ocr_input)
    if results is None:
        raise ValueError("Hasil OCR adalah None.")

    all_lines = []
    for result in results:
        data = result.json if hasattr(result, "json") else result
        if isinstance(data, str):
            data = json.loads(data)
        if not isinstance(data, dict):
            raise TypeError(f"Format hasil OCR tidak sesuai: {type(data)}")
        if "res" in data:
            data = data["res"]

        texts = data.get("rec_texts", [])
        boxes = data.get("rec_boxes", [])
        if boxes is None or len(boxes) == 0:
            boxes = data.get("rec_polys", [])

        if len(boxes) == len(texts) and len(texts) > 0:
            fragments = []
            for text, box in zip(texts, boxes):
                if not text or not str(text).strip():
                    continue
                x1, y1, x2, y2 = get_bbox(box)
                fragments.append(
                    {
                        "t": str(text).strip(),
                        "x": x1,
                        "yc": (y1 + y2) / 2,
                        "h": max(y2 - y1, 1.0),
                    }
                )
            all_lines.extend(group_into_rows(fragments))
        else:
            all_lines.extend(str(t).strip() for t in texts if t and str(t).strip())

    raw_text = "\n".join(all_lines)
    if not raw_text.strip():
        raise ValueError("OCR tidak berhasil menemukan teks.")
    return raw_text


# =====================================================
# 3. PARSER BERBASIS ATURAN
# =====================================================

MONTHS = (
    "JANUARI|FEBRUARI|MARET|APRIL|MEI|JUNI|JULI|AGUSTUS|"
    "SEPTEMBER|OKTOBER|NOVEMBER|DESEMBER"
)

RP_PATTERN = r"Rp\.?\s*[\d.,]*\d"
NUM_PATTERN = r"\d{1,3}(?:[.,]\d{3})+"
PRICE_PATTERN = rf"(?:{RP_PATTERN}|{NUM_PATTERN})"
UNITS = r"(?:UNIT|HARI|PAX|ORANG|BUS|PCS|PAKET|MOBIL|TRIP|KALI)"
QTY_PATTERN = rf"\d+(?:[.,]\d+)?\s*{UNITS}"

PAYMENT_LABELS = r"(?:DP|UANG\s*MUKA|POTONGAN|DISKON|SISA|SISA\s*PEMBAYARAN)"
TERMS_LABELS = (
    r"(?:SYARAT\s*(?:&|DAN)?\s*KETENTUAN|KETENTUAN|TERMS(?:\s*&\s*CONDITIONS)?|"
    r"PERHATIAN|ATURAN)"
)
STOP_ITEM_LABELS = (
    rf"(?:GRAND\s*TOTAL|SUB\s*TOTAL|SUBTOTAL|PAJAK|PPN|NOTES|CATATAN|"
    rf"{TERMS_LABELS}|{PAYMENT_LABELS})"
)
CUSTOMER_STOP_WORDS = r"(?:DI\s*TEMPAT|KETERANGAN|HARGA|TOTAL|JML|PIC\b|NO\b|NO\.|INVOICE|TANGGAL|DATE|UP\b)"


def _is_other_summary_label(line, label_pattern):
    upper = line.strip().upper()
    if re.search(
        rf"(?:^|\|\s*){label_pattern}(?:\s*:|\s*\||$)",
        upper,
        flags=re.IGNORECASE,
    ):
        return False
    return bool(
        re.match(
            rf"^(?:\|\s*)?(?:GRAND\s*TOTAL|SUB\s*TOTAL|SUBTOTAL|PAJAK|PPN|NOTES|CATATAN|{PAYMENT_LABELS})\b",
            upper,
            flags=re.IGNORECASE,
        )
    )


def _extract_label_amount(raw_text, label_pattern):
    lines = raw_text.splitlines()
    for index, line in enumerate(lines):
        match_label = re.search(
            rf"(?:^|\|\s*){label_pattern}(?:\s*:|\s*\||$)",
            line.strip(),
            flags=re.IGNORECASE,
        )
        if match_label:
            same_line_tail = line.strip()[match_label.end() :]
            same_match = re.search(PRICE_PATTERN, same_line_tail, flags=re.IGNORECASE)
            if same_match:
                return same_match.group(0).strip()

            for candidate in lines[index + 1 : index + 3]:
                if _is_other_summary_label(candidate, label_pattern):
                    break
                match = re.search(PRICE_PATTERN, candidate, flags=re.IGNORECASE)
                if match:
                    return match.group(0).strip()
    return ""


def parse_invoice_id(raw_text):
    pattern = (
        r"(?:NO\.?\s*INVOICE|NOMOR\s*INVOICE|INVOICE\s*(?:NO\.?|NUMBER|#)|NO\.?\s*INV\.?)"
        r"[\s:.|#-]*([A-Za-z0-9][A-Za-z0-9/\-.]*)"
    )
    for match in re.finditer(pattern, raw_text, flags=re.IGNORECASE):
        candidate = match.group(1).strip(".-/")
        if re.search(r"\d", candidate):
            return candidate
    return ""


def parse_customer(raw_text):
    lines = raw_text.splitlines()
    for i, line in enumerate(lines):
        match = re.search(
            r"(?:KEPADA|CUSTOMER|PELANGGAN)\s*:?\s*(.*)",
            line,
            flags=re.IGNORECASE,
        )
        if match:
            first_part = match.group(1).split("|")[0].strip()
            parts = [first_part] if first_part else []

            for next_line in lines[i + 1 : i + 3]:
                stripped = next_line.split("|")[0].strip()
                if not stripped:
                    continue
                if re.search(
                    rf"^(?:{CUSTOMER_STOP_WORDS})\b", stripped, flags=re.IGNORECASE
                ):
                    break
                if re.search(r"^\d+\s*[.)]", stripped):
                    break
                parts.append(stripped)
                break

            return " ".join(parts).strip()
    return ""


def parse_invoice_date(raw_text):
    pattern = rf"(?:^|\|\s*)[A-Za-z .]+,\s*(\d{{1,2}}\s+(?:{MONTHS})\s+\d{{4}})"
    match = re.search(pattern, raw_text, flags=re.IGNORECASE | re.MULTILINE)
    if match:
        return match.group(1).strip()

    numeric_match = re.search(
        r"(?:TANGGAL|TGL|DATE)\s*:?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        raw_text,
        flags=re.IGNORECASE,
    )
    return numeric_match.group(1).strip() if numeric_match else ""


def parse_items(raw_text):
    items = []
    current = None

    for line in raw_text.splitlines():
        stripped = line.strip()
        upper = stripped.upper()

        if re.match(rf"^(?:\|\s*)?{STOP_ITEM_LABELS}\b", upper):
            break

        start = re.match(r"^(\d{1,3})\s*[.)]\s*(?=[A-Za-z])(.+)$", stripped)
        if start:
            current = {
                "no": start.group(1),
                "name": "",
                "jml": "",
                "prices": [],
                "extra": [],
            }
            items.append(current)
            fragments = [f.strip() for f in start.group(2).split("|")]
            first = True
        elif current is not None:
            fragments = [f.strip() for f in stripped.split("|")]
            first = False
        else:
            continue

        for frag in fragments:
            if not frag:
                continue
            if re.fullmatch(QTY_PATTERN, frag, flags=re.IGNORECASE):
                if not current["jml"]:
                    current["jml"] = frag
            elif re.fullmatch(PRICE_PATTERN, frag, flags=re.IGNORECASE):
                current["prices"].append(frag)
            elif first and not current["name"]:
                current["name"] = frag
            else:
                current["extra"].append(frag)

    result = []
    warnings = []

    for it in items:
        prices = it["prices"]
        if not prices:
            warnings.append(
                f"Item {it['no']} ({it['name']}): harga tidak terbaca, dilewati."
            )
            continue

        parts = [it["name"]] + it["extra"]
        result.append(
            {
                "keterangan": ", ".join(p for p in parts if p),
                "jml": it["jml"],
                "harga_per_unit": prices[0] if len(prices) >= 2 else "",
                "total": prices[-1],
            }
        )

    return result, warnings


def parse_dp(raw_text):
    return _extract_label_amount(raw_text, r"(?:DP|UANG\s*MUKA)")


def parse_potongan(raw_text):
    return _extract_label_amount(raw_text, r"(?:POTONGAN|DISKON)")


def parse_sisa(raw_text):
    return _extract_label_amount(raw_text, r"(?:SISA|SISA\s*PEMBAYARAN)")


def parse_grand_total(raw_text):
    lines = raw_text.splitlines()
    for index, line in enumerate(lines):
        if re.search(r"(?:^|\|\s*)GRAND\s*TOTAL\b", line.strip(), flags=re.IGNORECASE):
            for candidate in lines[index : index + 4]:
                match = re.search(PRICE_PATTERN, candidate, flags=re.IGNORECASE)
                if match:
                    return match.group(0).strip()
    return ""


def parse_invoice(raw_text):
    items, item_warnings = parse_items(raw_text)
    data = {
        "invoice_id": parse_invoice_id(raw_text),
        "customer": parse_customer(raw_text),
        "invoice_date": parse_invoice_date(raw_text),
        "items": items,
        "potongan": parse_potongan(raw_text),
        "dp": parse_dp(raw_text),
        "grand_total": parse_grand_total(raw_text),
        "sisa": parse_sisa(raw_text),
    }
    return data, item_warnings


# =====================================================
# 4. VALIDASI PERHITUNGAN
# =====================================================


def parse_number(value):
    if value is None:
        return None
    cleaned = re.sub(r"[^0-9,.-]", "", str(value))
    if not cleaned:
        return None

    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        if re.search(r",\d{3}(?:\D|$)", cleaned):
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(",", ".")
    elif "." in cleaned:
        if re.search(r"\.\d{3}(?:\D|$)", cleaned):
            cleaned = cleaned.replace(".", "")

    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_quantity(value):
    match = re.search(r"\d+(?:[.,]\d+)?", str(value or ""))
    if not match:
        return None

    raw_qty = match.group(0)
    if "," in raw_qty and "." not in raw_qty:
        if re.search(r",\d{3}(?:\D|$)", raw_qty):
            raw_qty = raw_qty.replace(",", "")
        else:
            raw_qty = raw_qty.replace(",", ".")
    elif "." in raw_qty and "," not in raw_qty:
        if re.search(r"\.\d{3}(?:\D|$)", raw_qty):
            raw_qty = raw_qty.replace(".", "")

    try:
        return float(raw_qty)
    except ValueError:
        return None


def validate_invoice(data):
    warnings = []

    if not data["items"]:
        warnings.append("Tidak ada item yang terbaca.")
    if not data["grand_total"]:
        warnings.append("Grand total tidak ditemukan.")

    total_items = 0.0
    for index, item in enumerate(data["items"], start=1):
        quantity = parse_quantity(item["jml"])
        price = parse_number(item["harga_per_unit"])
        item_total = parse_number(item["total"])

        if not item["jml"]:
            warnings.append(f"Item {index}: jml kosong.")
        if not item["harga_per_unit"]:
            warnings.append(
                f"Item {index}: harga_per_unit kosong (hanya satu harga terbaca)."
            )

        if quantity and price and item_total:
            base = quantity * price
            multiplier = item_total / base
            if multiplier < 1 or abs(multiplier - round(multiplier)) > 1e-6:
                warnings.append(
                    f"Item {index}: total {item_total:,.0f} bukan kelipatan "
                    f"jml x harga ({base:,.0f})"
                )

        if item_total is not None:
            total_items += item_total

    potongan = parse_number(data.get("potongan")) or 0.0
    dp = parse_number(data.get("dp")) or 0.0
    grand_total = parse_number(data.get("grand_total"))
    sisa = parse_number(data.get("sisa"))

    net_after_potongan = total_items - potongan
    if grand_total is not None and net_after_potongan != grand_total:
        warnings.append(
            f"Jumlah item ({total_items:,.0f}) - potongan ({potongan:,.0f}) = "
            f"{net_after_potongan:,.0f}, berbeda dari grand_total ({grand_total:,.0f})"
        )

    if grand_total is not None and sisa is not None and (grand_total - dp) != sisa:
        warnings.append(
            f"Grand total ({grand_total:,.0f}) - DP ({dp:,.0f}) = "
            f"{grand_total - dp:,.0f}, berbeda dari sisa ({sisa:,.0f})"
        )

    return warnings


# =====================================================
# 5. SIMPAN HASIL PER DOKUMEN (JSON) & REKAP (CSV)
# =====================================================


def save_doc_json(
    image_path: Path,
    raw_text: str,
    data: dict,
    warnings: list[str],
    elapsed_ocr: float,
    elapsed_parse: float,
    use_preprocessing: bool,
    json_dir: Path,
):
    json_dir.mkdir(parents=True, exist_ok=True)
    payload = dict(data)
    if warnings:
        payload["_peringatan"] = warnings
    else:
        payload.pop("_peringatan", None)

    payload["_meta"] = {
        "filename": image_path.name,
        "use_preprocessing": use_preprocessing,
        "ocr_seconds": round(elapsed_ocr, 4),
        "parse_ms": round(elapsed_parse * 1000, 2),
        "warning_count": len(warnings),
    }
    payload["raw_text"] = raw_text

    out_json = json_dir / f"{image_path.stem}.json"
    out_json.write_text(
        json.dumps(payload, indent=4, ensure_ascii=False), encoding="utf-8"
    )
    return out_json


def build_csv_rows(
    image_path: Path,
    data: dict,
    warnings: list[str],
    elapsed_ocr: float,
    elapsed_parse: float,
    use_preprocessing: bool,
):
    items = data.get("items") or [
        {"keterangan": "", "jml": "", "harga_per_unit": "", "total": ""}
    ]
    w_text = " | ".join(warnings)
    rows = []

    for idx, item in enumerate(items, start=1):
        rows.append(
            {
                "filename": image_path.name,
                "item_no": idx,
                "use_preprocessing": use_preprocessing,
                "invoice_id": data.get("invoice_id", ""),
                "customer": data.get("customer", ""),
                "invoice_date": data.get("invoice_date", ""),
                "keterangan": item.get("keterangan", ""),
                "jml": item.get("jml", ""),
                "harga_per_unit": item.get("harga_per_unit", ""),
                "total": item.get("total", ""),
                "potongan": data.get("potongan", ""),
                "dp": data.get("dp", ""),
                "grand_total": data.get("grand_total", ""),
                "sisa": data.get("sisa", ""),
                "ocr_seconds": round(elapsed_ocr, 4),
                "parse_ms": round(elapsed_parse * 1000, 2),
                "warnings": w_text,
            }
        )
    return rows


def write_predictions_csv(csv_path: Path, rows: list[dict]):
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    fieldnames = list(rows[0].keys())
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


# =====================================================
# 6. EKSEKUSI BATCH SELURUH DOKUMEN
# =====================================================


def main():
    import dataset_registry

    allow_extra = "--allow-extra" in sys.argv[1:]
    mode_name = "clahe" if USE_PREPROCESSING else "no_clahe"
    run_dir = RUN_ROOT_DIR / mode_name
    json_dir = run_dir / "pred_json"
    csv_path = run_dir / "predictions.csv"

    all_images = sorted(
        p for p in INPUT_DIR.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )
    if allow_extra:
        image_files = all_images
    else:
        image_files = [
            p for p in all_images if dataset_registry.is_official_research_stem(p.stem)
        ]
        skipped = [p.name for p in all_images if p not in image_files]
        if skipped:
            print(
                f"Catatan: melewati {len(skipped)} file non-riset di {INPUT_DIR.name}/ "
                f"(dataset resmi terkunci 31 dokumen): {', '.join(skipped)}"
            )

    if not image_files:
        print(f"Tidak ada file gambar ditemukan di: {INPUT_DIR}")
        return

    print(f"Mode preprocessing : {USE_PREPROCESSING} ({mode_name})")
    print(f"Jumlah gambar      : {len(image_files)}")
    print(f"Inisialisasi model : {ELAPSED_INIT:.2f} detik\n")

    all_csv_rows = []
    start_batch = time.time()

    for idx, img_path in enumerate(image_files, start=1):
        print(f"[{idx}/{len(image_files)}] Memproses {img_path.name}...")
        try:
            t0_ocr = time.time()
            raw_text = extract_text_with_paddle(img_path)
            elapsed_ocr = time.time() - t0_ocr

            t0_parse = time.time()
            data, item_warnings = parse_invoice(raw_text)
            elapsed_parse = time.time() - t0_parse

            warnings = item_warnings + validate_invoice(data)

            save_doc_json(
                image_path=img_path,
                raw_text=raw_text,
                data=data,
                warnings=warnings,
                elapsed_ocr=elapsed_ocr,
                elapsed_parse=elapsed_parse,
                use_preprocessing=USE_PREPROCESSING,
                json_dir=json_dir,
            )

            doc_rows = build_csv_rows(
                image_path=img_path,
                data=data,
                warnings=warnings,
                elapsed_ocr=elapsed_ocr,
                elapsed_parse=elapsed_parse,
                use_preprocessing=USE_PREPROCESSING,
            )
            all_csv_rows.extend(doc_rows)

            print(
                f"   -> Selesai ({elapsed_ocr:.2f}s OCR, {elapsed_parse*1000:.1f}ms parse, "
                f"{len(data['items'])} item, {len(warnings)} peringatan)"
            )

        except Exception as exc:
            print(f"   -> GAGAL memproses {img_path.name}: {exc}")
            traceback.print_exc()
            all_csv_rows.append(
                {
                    "filename": img_path.name,
                    "item_no": 1,
                    "use_preprocessing": USE_PREPROCESSING,
                    "invoice_id": "",
                    "customer": "",
                    "invoice_date": "",
                    "keterangan": "",
                    "jml": "",
                    "harga_per_unit": "",
                    "total": "",
                    "potongan": "",
                    "dp": "",
                    "grand_total": "",
                    "sisa": "",
                    "ocr_seconds": "",
                    "parse_ms": "",
                    "warnings": f"ERROR_OCR: {exc}",
                }
            )

    write_predictions_csv(csv_path, all_csv_rows)
    elapsed_batch = time.time() - start_batch

    print("\n========================================")
    print(f" SELESAI MEMPROSES {len(image_files)} DOKUMEN")
    print(f" Total waktu batch : {elapsed_batch:.2f} detik")
    print(f" Folder JSON       : {json_dir}")
    print(f" File CSV rekap    : {csv_path}")
    print("========================================\n")


if __name__ == "__main__":
    # Pemakaian: python scripts/batch_ocr_save.py [--clahe | --no-clahe]
    # Tanpa argumen -> memakai nilai USE_PREPROCESSING di atas.
    if "--no-clahe" in sys.argv:
        USE_PREPROCESSING = False
    elif "--clahe" in sys.argv:
        USE_PREPROCESSING = True
    main()
