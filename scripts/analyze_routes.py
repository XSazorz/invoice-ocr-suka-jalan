import importlib.util
import json
import re
import sys
from datetime import datetime
from pathlib import Path
import pandas as pd

import dataset_registry

# =====================================================
# 1. KONFIGURASI PATH & KAMUS NORMALISASI
# =====================================================

BASE_DIR = Path(__file__).resolve().parent.parent
CUSTOM_DICT_PATH = BASE_DIR / "runs" / "operational" / "custom_dictionary.json"
LEGACY_CUSTOM_DICT_PATH = BASE_DIR / "runs" / "custom_dictionary.json"

DEFAULT_LUAR_KOTA = (
    "BONTANG",
    "BERAU",
    "TANJUNG BATU",
    "SANGATTA",
    "KUTAI BARAT",
    "TENGGARONG",
    "BATUAN",
    "IKN",
)

# Urutan spesifik (panjang) ke umum agar tidak tertimpa
ARMADA_PATTERNS = [
    (r"\bHIACE\s*COMMUTER\b", "HIACE COMMUTER"),
    (r"\bHIACE\s*PREMIO\b", "HIACE PREMIO"),
    (r"\bHIACE\s*14\s*SEAT\b", "HIACE 14 SEAT"),
    (r"\bHIACE\b", "HIACE"),
    (r"\bINNOVA\s*REBORN\b", "INNOVA REBORN"),
    (r"\bINNOVA\s*ZENIX\b", "INNOVA ZENIX"),
    (r"\bINNOVA\b", "INNOVA"),
    (r"\bAVANZA\b", "AVANZA"),
    (r"\bFORTUNER\b", "FORTUNER"),
    (r"\bHILUX\b", "HILUX"),
    (r"\bBLINDVAN\b", "BLINDVAN"),
    (r"\bTRAGA\s*BOX\b", "TRAGA BOX"),
    (r"\bTRUCK\s*BOX\b", "TRUCK BOX"),
]

NON_TRANSPORT_KEYWORDS = (
    r"\b(?:CANCELATION\s*FEE|CANCELLATION\s*FEE|REFRESHMENT|OPERASIONAL)\b"
)

MONTH_NAMES = (
    r"(?:JAN(?:UARI)?|FEB(?:RUARI)?|MAR(?:ET)?|APR(?:IL)?|MEI|JUN(?:I)?|"
    r"JUL(?:I)?|AGU(?:STUS)?|SEP(?:TEMBER|T)?|OKT(?:OBER)?|NOV(?:EMBER)?|DES(?:EMBER)?)"
)

LOCATION_ALIASES = [
    (r"\bSMD\s*-\s*AREA\b", "SAMARINDA AREA"),
    (r"\bSMD\s+AREA\b", "SAMARINDA AREA"),
    (r"\bSAMARINDA\s+AREA\b", "SAMARINDA AREA"),
    (r"\bBPP\s+AREA\b", "BALIKPAPAN AREA"),
    (r"\bSAMKOT\b", "SAMARINDA KOTA"),
    (r"\bSMD\b", "SAMARINDA"),
    (r"\bBPP\b", "BALIKPAPAN"),
    (r"\bAPT\b", "BANDARA"),
    (r"\bSGT\b", "SANGATTA"),
    (r"\bTGR\b", "TENGGARONG"),
    (r"\bKUBAR\b", "KUTAI BARAT"),
    (r"\bTJ\.?\s*BATU\b", "TANJUNG BATU"),
]

# Koreksi nilai baris yang terdokumentasi untuk analisis pendapatan rute
# (ground_truth.xlsx OCR TIDAK diubah).
# Kunci: (filename, item_no) -> koreksi diterapkan hanya bila nilai OCR cocok dengan nilai asli.
DOCUMENTED_TOTAL_CORRECTIONS = {
    ("inv_08.jpeg", "9"): {
        "harga_asli": 10_000_000.0,
        "harga_terkoreksi": 5_000_000.0,
        "total_asli": 5_000_000.0,
        "total_terkoreksi": 10_000_000.0,
        "alasan": (
            "Koreksi harga satuan dan total tertukar pada faktur asli "
            "(tertulis: 2 UNIT, harga Rp10.000.000, total Rp5.000.000; "
            "seharusnya: harga Rp5.000.000, total Rp10.000.000; "
            "rekonsiliasi terhadap grand_total Rp50.000.000)"
        ),
    }
}


def _empty_custom_dictionary() -> dict:
    return {"armada": [], "location_aliases": {}, "luar_kota": []}


def _clean_custom_dictionary(raw: dict | None) -> dict:
    if not isinstance(raw, dict):
        return _empty_custom_dictionary()
    armada = sorted(
        {re.sub(r"\s+", " ", str(x).strip().upper()) for x in (raw.get("armada") or []) if str(x).strip()},
        key=lambda s: (-len(s), s),
    )
    luar_kota = sorted(
        {re.sub(r"\s+", " ", str(x).strip().upper()) for x in (raw.get("luar_kota") or []) if str(x).strip()}
    )
    aliases = {}
    for k, v in (raw.get("location_aliases") or {}).items():
        ck = re.sub(r"\s+", " ", str(k).strip().upper())
        cv = re.sub(r"\s+", " ", str(v).strip().upper())
        if ck and cv:
            aliases[ck] = cv
    return {"armada": armada, "location_aliases": aliases, "luar_kota": luar_kota}


def custom_dict_path_for(mode: str = "operational") -> Path | None:
    """Mode riset (clahe/no_clahe) tidak membaca kamus dinamis operasional agar hasil eksperimen 100% deterministik."""
    if mode in dataset_registry.RESEARCH_MODES:
        return None
    if mode == "sandbox":
        return dataset_registry.get_run_dir("sandbox") / "custom_dictionary.json"
    return CUSTOM_DICT_PATH


def load_custom_dictionary(mode: str = "operational") -> dict:
    target = custom_dict_path_for(mode)
    if target is None:
        return _empty_custom_dictionary()
    if not target.exists() and mode == "operational" and LEGACY_CUSTOM_DICT_PATH.exists():
        target = LEGACY_CUSTOM_DICT_PATH
    if not target.exists():
        return _empty_custom_dictionary()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return _clean_custom_dictionary(data)
    except Exception:
        return _empty_custom_dictionary()


def save_custom_dictionary(data: dict, mode: str = "operational") -> dict:
    target = custom_dict_path_for(mode)
    if target is None:
        raise PermissionError("Kamus mode riset bersifat deterministik dan tidak dapat diubah.")
    cleaned = _clean_custom_dictionary(data)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
    return cleaned


def _word_regex(phrase: str) -> str:
    parts = [re.escape(p) for p in phrase.split() if p]
    return r"\b" + r"\s+".join(parts) + r"\b"


# =====================================================
# 2. FUNGSI PARSING & NORMALISASI HYBRID
# =====================================================


def parse_money(val) -> float:
    """Konversi teks nominal (misal 'Rp 1.500.000') menjadi float."""
    if pd.isna(val) or val is None or str(val).strip() == "":
        return 0.0
    s = re.sub(r"[^0-9,.-]", "", str(val).strip())
    if not s:
        return 0.0
    if re.search(r"\.\d{1,2}$", s) and "," in s:
        s = s.replace(",", "")
    elif "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", "") if re.search(r",\d{3}(?:\D|$)", s) else s.replace(",", ".")
    elif "." in s and re.search(r"\.\d{3}(?:\D|$)", s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_unit_count(jml_str: str, keterangan: str) -> tuple[int, str]:
    """Ambil jumlah unit dari kolom jml; fallback cek teks keterangan jika kosong."""
    if jml_str:
        m = re.search(r"(\d+)", str(jml_str))
        if m:
            return int(m.group(1)), ""
    fallback = re.search(r"(\d+)\s*UNIT\b", str(keterangan or ""), flags=re.IGNORECASE)
    if fallback:
        return int(fallback.group(1)), "jml kosong (dipulihkan dari keterangan)"
    return 0, "jml kosong"


def extract_armada(upper_text: str, custom_armada: list[str] | None = None) -> str:
    for label in (custom_armada or []):
        if re.search(_word_regex(label), upper_text):
            return label
    for pattern, label in ARMADA_PATTERNS:
        if re.search(pattern, upper_text):
            return label
    if re.search(r"\bADD\s*ON\b", upper_text):
        return "ADD ON (TAMBAHAN)"
    return "TIDAK DIKENALI"


def extract_duration_days(upper_text: str) -> int:
    match = re.search(r"\((\d+)\s*(?:DAYS?|HARI)\)", upper_text)
    if match:
        return int(match.group(1))
    range_match = re.search(rf"\b(\d{{1,2}})\s*-\s*(\d{{1,2}})\s+{MONTH_NAMES}\b", upper_text)
    if range_match:
        d1, d2 = int(range_match.group(1)), int(range_match.group(2))
        if d2 >= d1:
            return d2 - d1 + 1
    return 1


def extract_service_type(upper_text: str) -> str:
    if re.search(r"\bLEPAS\s*KUNC[IJ]\b", upper_text):
        return "LEPAS KUNCI"
    if re.search(r"\bDEDICATED\b", upper_text):
        return "DEDICATED"
    if re.search(r"\b(?:DROP|JEMPUT)\b", upper_text):
        return "DROP / JEMPUT"
    if re.search(r"(?:\bPP\b|PULANG\s*PERGI)", upper_text):
        return "PP (PULANG PERGI)"
    return "TIDAK TERTULIS"


def extract_route_fields(
    upper_text: str,
    armada: str,
    service_type: str,
    is_transport: bool,
    custom_dict: dict | None = None,
) -> dict:
    if not is_transport:
        return {
            "rute_raw": "",
            "rute_standar": "NON-PERJALANAN",
            "koridor_rute": "NON-PERJALANAN",
            "kategori_rute": "NON-PERJALANAN",
            "asal": "",
            "tujuan": "",
        }

    cleaned = upper_text
    cleaned = re.sub(r",?\s*SYARAT\s*&?\s*KETENTUAN\s*:?.*$", "", cleaned)
    if armada not in ("TIDAK DIKENALI", "ADD ON (TAMBAHAN)"):
        cleaned = re.sub(rf"^\s*{re.escape(armada)}\s*,?\s*", "", cleaned)
    else:
        cleaned = re.sub(r"^\s*ADD\s*ON\s*,?\s*", "", cleaned)

    # Hapus bagian tanggal perjalanan & durasi
    cleaned = re.sub(
        rf"\b\d{{1,2}}(?:\s*-\s*\d{{1,2}})?\s+{MONTH_NAMES}\s+\d{{4}}\s*(?:\([^)]+\))?(?:\s*\d+\s*UNIT)?",
        "",
        cleaned,
    )
    # Hapus keterangan layanan dalam kurung & teks lepas kunci / PP
    cleaned = re.sub(r"\([^)]*\)", "", cleaned)
    cleaned = re.sub(r"\bSEWA\s+LEPAS\s+KUNCI\b|\bLEPAS\s*KUNC[IJ]\b", "", cleaned)
    cleaned = re.sub(r"\b\d+\s*X\s*PULANG\s*PERGI\b|\bPULANG\s*PERGI\b|\bPP\b", "", cleaned)
    cleaned = re.sub(r"\bDROP\s+OFF\b", "", cleaned)
    cleaned = re.sub(r"\s*,\s*", " ", cleaned).strip(" ,.-")
    cleaned = re.sub(r"^\s*DROP\s+", "", cleaned)
    cleaned = re.sub(r"\s*-\s*DROP\s+", " - ", cleaned)

    # Rapikan tanda baca sisa
    rute_raw = re.sub(r"\s+", " ", cleaned).strip(" ,.-")

    if not rute_raw and service_type == "LEPAS KUNCI":
        return {
            "rute_raw": "",
            "rute_standar": "TIDAK TERTULIS (LEPAS KUNCI)",
            "koridor_rute": "LEPAS KUNCI (TANPA RUTE)",
            "kategori_rute": "LEPAS KUNCI (TANPA RUTE)",
            "asal": "",
            "tujuan": "",
        }

    custom = custom_dict or _empty_custom_dictionary()
    rute_std = rute_raw
    for alias in sorted(custom["location_aliases"].keys(), key=lambda s: (-len(s), s)):
        rute_std = re.sub(_word_regex(alias), custom["location_aliases"][alias], rute_std)
    for pat, repl in LOCATION_ALIASES:
        rute_std = re.sub(pat, repl, rute_std)
    rute_std = re.sub(r"\s*-\s*", " - ", rute_std)
    rute_std = re.sub(r"\s+", " ", rute_std).strip(" -")

    # Ekstrak asal & tujuan sederhana dari pemisah " - "
    segs = [s.strip() for s in rute_std.split(" - ") if s.strip()]
    asal = segs[0] if segs else ""
    tujuan = segs[-1] if len(segs) >= 2 else ""

    luar_kota_keywords = tuple(DEFAULT_LUAR_KOTA) + tuple(custom["luar_kota"])

    # Klasifikasi koridor & kategori rute
    if "BANDARA" in rute_std:
        koridor = rute_std if " - " in rute_std else "BANDARA (APT)"
        kategori = "BANDARA (APT)"
    elif "SAMBOJA" in rute_std:
        koridor = "BALIKPAPAN <-> SAMBOJA"
        kategori = "LUAR KOTA"
    elif any(k in rute_std for k in luar_kota_keywords):
        koridor = rute_std
        kategori = "LUAR KOTA"
    elif "SAMARINDA" in rute_std and "BALIKPAPAN" in rute_std:
        koridor = "SAMARINDA <-> BALIKPAPAN"
        kategori = "ANTAR KOTA (SMD-BPP)"
    elif rute_std in ("SAMARINDA AREA", "BALIKPAPAN AREA") or "AREA" in rute_std:
        koridor = rute_std
        kategori = "DALAM KOTA / AREA"
    elif rute_std:
        koridor = rute_std
        kategori = "PERLU REVIEW"
    else:
        koridor = "PERLU REVIEW"
        kategori = "PERLU REVIEW"

    return {
        "rute_raw": rute_raw,
        "rute_standar": rute_std or "PERLU REVIEW",
        "koridor_rute": koridor,
        "kategori_rute": kategori,
        "asal": asal,
        "tujuan": tujuan,
    }


def extract_month_label(invoice_date: str) -> str:
    upper = str(invoice_date or "").upper()
    m = re.search(
        r"\b(JANUARI|FEBRUARI|MARET|APRIL|MEI|JUNI|JULI|AGUSTUS|SEPTEMBER|OKTOBER|NOVEMBER|DESEMBER)\s+(\d{4})\b",
        upper,
    )
    if m:
        return f"{m.group(1)} {m.group(2)}"
    return "TANPA TANGGAL"


def normalize_row(row: pd.Series, custom_dict: dict | None = None) -> dict:
    ket = str(row.get("keterangan", "")).strip()
    upper = ket.upper()
    custom = custom_dict if custom_dict is not None else load_custom_dictionary()

    is_transport = not bool(re.search(NON_TRANSPORT_KEYWORDS, upper))
    armada = extract_armada(upper, custom.get("armada")) if is_transport else "NON-ARMADA"
    durasi = extract_duration_days(upper) if is_transport else 0
    service_type = extract_service_type(upper) if is_transport else "NON-PERJALANAN"
    route_info = extract_route_fields(upper, armada, service_type, is_transport, custom)
    unit_count, unit_note = parse_unit_count(row.get("jml", ""), ket)
    total_num_asli = parse_money(row.get("total", ""))
    harga_num_asli = parse_money(row.get("harga_per_unit", ""))
    total_num = total_num_asli
    harga_num = harga_num_asli
    catatan_koreksi_pendapatan = ""
    corr_key = (str(row.get("filename", "")).strip(), str(row.get("item_no", "")).strip())
    corr_rule = DOCUMENTED_TOTAL_CORRECTIONS.get(corr_key)
    if (
        corr_rule
        and abs(total_num_asli - corr_rule["total_asli"]) < 1e-6
        and abs(harga_num_asli - corr_rule["harga_asli"]) < 1e-6
    ):
        total_num = corr_rule["total_terkoreksi"]
        harga_num = corr_rule["harga_terkoreksi"]
        catatan_koreksi_pendapatan = corr_rule["alasan"]
    bulan = extract_month_label(row.get("invoice_date", ""))

    # Catatan: item non-perjalanan (refreshment, cancelation fee, operasional) sudah
    # diklasifikasikan otomatis (is_transport=False) sehingga BUKAN lagi masuk antrean review.
    reasons = []
    if armada in ("TIDAK DIKENALI", "ADD ON (TAMBAHAN)"):
        reasons.append(f"Armada: {armada}")
    if route_info["kategori_rute"] == "PERLU REVIEW":
        reasons.append("Pola rute belum dikenal kamus")
    if is_transport and unit_note:
        reasons.append(unit_note)
    if bulan == "TANPA TANGGAL":
        reasons.append("Tanggal invoice kosong")
    if "SYARAT" in upper and "KETENTUAN" in upper:
        reasons.append("Teks syarat & ketentuan masih menempel di keterangan OCR")

    audit_layanan = (
        "Layanan tidak tertulis di nota"
        if (is_transport and service_type == "TIDAK TERTULIS")
        else ""
    )

    return {
        "filename": row.get("filename", ""),
        "item_no": row.get("item_no", ""),
        "dataset_origin": row.get("dataset_origin", "research_baseline"),
        "source": row.get("source", "ocr"),
        "invoice_date": row.get("invoice_date", ""),
        "bulan": bulan,
        "customer": row.get("customer", ""),
        "keterangan_asli": ket,
        "is_transport": is_transport,
        "armada": armada,
        "durasi_hari": durasi,
        "jumlah_unit": unit_count,
        "jenis_layanan": service_type,
        "rute_raw": route_info["rute_raw"],
        "rute_standar": route_info["rute_standar"],
        "koridor_rute": route_info["koridor_rute"],
        "kategori_rute": route_info["kategori_rute"],
        "asal": route_info["asal"],
        "tujuan": route_info["tujuan"],
        "harga_per_unit_num_asli": harga_num_asli,
        "harga_per_unit_num": harga_num,
        "total_num_asli": total_num_asli,
        "total_num": total_num,
        "catatan_koreksi_pendapatan": catatan_koreksi_pendapatan,
        "perlu_review": len(reasons) > 0,
        "alasan_review": " | ".join(reasons),
        "catatan_sop_nota": audit_layanan,
        "dikoreksi_manual": False,
    }


# =====================================================
# 3. KOREKSI MANUAL (OVERRIDES) YANG TAHAN DIJALANKAN ULANG
# =====================================================
# Koreksi dari website disimpan di runs/<mode>/review_overrides.csv, TERPISAH dari
# normalized_items.csv. Dengan begitu, menjalankan ulang skrip ini tidak menghapus koreksi.
# Koreksi hanya diterapkan jika teks keterangan OCR baris tersebut masih sama (aman dari
# salah tempel saat OCR dijalankan ulang dan teksnya berubah).

OVERRIDE_TEXT_FIELDS = (
    "bulan",
    "armada",
    "koridor_rute",
    "kategori_rute",
    "jenis_layanan",
    "alasan_review",
)
OVERRIDE_INT_FIELDS = ("durasi_hari", "jumlah_unit")
OVERRIDE_BOOL_FIELDS = ("is_transport", "perlu_review")
OVERRIDE_COLUMNS = (
    ["filename", "item_no", "keterangan_asli"]
    + list(OVERRIDE_TEXT_FIELDS)
    + list(OVERRIDE_INT_FIELDS)
    + list(OVERRIDE_BOOL_FIELDS)
    + ["updated_at"]
)


def paths_for(mode: str) -> dict:
    run_dir = dataset_registry.get_run_dir(mode)
    return {
        "pred_csv": run_dir / "predictions.csv",
        "out_dir": run_dir / "route_analysis",
        "overrides": run_dir / "review_overrides.csv",
    }


def _to_bool(value) -> bool:
    return str(value).strip().lower() in ("true", "1", "yes")


def load_overrides(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=OVERRIDE_COLUMNS)
    return pd.read_csv(path, dtype=str).fillna("")


def save_override(path: Path, record: dict) -> None:
    df = load_overrides(path)
    if not df.empty:
        same = (df["filename"] == str(record["filename"])) & (
            df["item_no"] == str(record["item_no"])
        )
        df = df[~same]
    row = {c: str(record.get(c, "")) for c in OVERRIDE_COLUMNS}
    row["updated_at"] = datetime.now().isoformat(timespec="seconds")
    df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")


def apply_overrides(norm_df: pd.DataFrame, overrides_df: pd.DataFrame):
    """Terapkan koreksi manual. Mengembalikan (norm_df, daftar_override_basi)."""
    norm_df = norm_df.copy()
    if "dikoreksi_manual" not in norm_df.columns:
        norm_df["dikoreksi_manual"] = False
    stale = []
    if norm_df.empty or overrides_df.empty:
        return norm_df, stale

    for _, ov in overrides_df.iterrows():
        mask = (
            (norm_df["filename"].astype(str) == ov["filename"])
            & (norm_df["item_no"].astype(str) == ov["item_no"])
            & (norm_df["keterangan_asli"].astype(str).str.strip() == ov["keterangan_asli"].strip())
        )
        if not mask.any():
            stale.append(f"{ov['filename']} #{ov['item_no']}")
            continue
        idx = norm_df.index[mask]
        for f in OVERRIDE_TEXT_FIELDS:
            norm_df.loc[idx, f] = ov[f]
        for f in OVERRIDE_INT_FIELDS:
            norm_df.loc[idx, f] = int(float(ov[f] or 0))
        for f in OVERRIDE_BOOL_FIELDS:
            norm_df.loc[idx, f] = _to_bool(ov[f])
        norm_df.loc[idx, "dikoreksi_manual"] = True
    return norm_df, stale


# =====================================================
# 4. PEMBANGUNAN ULANG HASIL & REKAP (DIPAKAI CLI, WEBSITE, & UPLOAD)
# =====================================================


def build_normalized(mode: str = "clahe"):
    if mode == "operational":
        dataset_registry.ensure_operational_workspace()
    p = paths_for(mode)
    if not p["pred_csv"].exists():
        raise FileNotFoundError(f"File predictions.csv tidak ditemukan: {p['pred_csv']}")
    pred_df = pd.read_csv(p["pred_csv"], dtype=str).fillna("")
    if mode in dataset_registry.RESEARCH_MODES and not pred_df.empty:
        pred_df = pred_df[
            pred_df["filename"].apply(
                lambda fn: dataset_registry.is_official_research_stem(Path(str(fn)).stem)
            )
        ].copy()
    custom_dict = load_custom_dictionary(mode)
    records = [normalize_row(row, custom_dict) for _, row in pred_df.iterrows()]
    norm_df = pd.DataFrame(records)
    # Mode riset tidak menerapkan override interaktif web agar eksperimen murni reproducible
    overrides_df = (
        pd.DataFrame(columns=OVERRIDE_COLUMNS)
        if mode in dataset_registry.RESEARCH_MODES
        else load_overrides(p["overrides"])
    )
    norm_df, stale = apply_overrides(norm_df, overrides_df)
    return norm_df, pred_df, stale


def compute_kpi_reconciliation(pred_df: pd.DataFrame, norm_df: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    """Hitung 2 KPI Pendapatan Resmi dan jembatan rekonsiliasi lengkap tanpa selisih."""
    if norm_df.empty:
        empty_kpi = {
            "total_documents": 0,
            "total_items": 0,
            "transport_items": 0,
            "non_transport_items": 0,
            "kpi_total_tagihan_faktur": 0.0,
            "kpi_pendapatan_jasa_transportasi": 0.0,
            "subtotal_item_tertulis_mentah": 0.0,
            "koreksi_salah_ketik_faktur": 0.0,
            "subtotal_seluruh_item_terkoreksi": 0.0,
            "potongan_tingkat_faktur": 0.0,
            "nilai_item_non_perjalanan": 0.0,
            "total_dp_diterima": 0.0,
            "total_sisa_tagihan": 0.0,
            "selisih_rekonsiliasi_faktur": 0.0,
        }
        return empty_kpi, pd.DataFrame()

    raw_items_sum = float(pd.to_numeric(norm_df["total_num_asli"], errors="coerce").fillna(0.0).sum())
    corr_items_sum = float(pd.to_numeric(norm_df["total_num"], errors="coerce").fillna(0.0).sum())
    corr_delta = corr_items_sum - raw_items_sum

    is_trans = norm_df["is_transport"].map(_to_bool)
    trans_sum = float(pd.to_numeric(norm_df.loc[is_trans, "total_num"], errors="coerce").fillna(0.0).sum())
    non_trans_sum = float(pd.to_numeric(norm_df.loc[~is_trans, "total_num"], errors="coerce").fillna(0.0).sum())

    if not pred_df.empty and "filename" in pred_df.columns:
        doc_df = pred_df.drop_duplicates(subset=["filename"]).copy()
        grand_total_sum = float(doc_df["grand_total"].apply(parse_money).sum())
        potongan_sum = float(doc_df["potongan"].apply(parse_money).sum())
        dp_sum = float(doc_df["dp"].apply(parse_money).sum())
        sisa_sum = float(doc_df["sisa"].apply(parse_money).sum())
        doc_count = int(len(doc_df))
    else:
        grand_total_sum = corr_items_sum
        potongan_sum = 0.0
        dp_sum = 0.0
        sisa_sum = 0.0
        doc_count = int(norm_df["filename"].nunique())

    reconciled_invoice_net = corr_items_sum - potongan_sum
    invoice_residual = round(reconciled_invoice_net - grand_total_sum, 2)

    kpi_dict = {
        "total_documents": doc_count,
        "total_items": int(len(norm_df)),
        "transport_items": int(is_trans.sum()),
        "non_transport_items": int((~is_trans).sum()),
        # KPI RESMI 1 (Level Dokumen / Faktur)
        "kpi_total_tagihan_faktur": round(grand_total_sum, 2),
        # KPI RESMI 2 (Level Analitik Rute & Armada)
        "kpi_pendapatan_jasa_transportasi": round(trans_sum, 2),
        # Jembatan Rekonsiliasi Lengkap
        "subtotal_item_tertulis_mentah": round(raw_items_sum, 2),
        "koreksi_salah_ketik_faktur": round(corr_delta, 2),
        "subtotal_seluruh_item_terkoreksi": round(corr_items_sum, 2),
        "potongan_tingkat_faktur": round(potongan_sum, 2),
        "nilai_item_non_perjalanan": round(non_trans_sum, 2),
        "total_dp_diterima": round(dp_sum, 2),
        "total_sisa_tagihan": round(sisa_sum, 2),
        "selisih_rekonsiliasi_faktur": invoice_residual,
        "definisi_resmi": {
            "kpi_total_tagihan_faktur": (
                "Jumlah Grand Total tercetak pada seluruh dokumen faktur "
                "(setara dengan Subtotal Seluruh Item Terkoreksi dikurangi Potongan Tingkat Faktur)."
            ),
            "kpi_pendapatan_jasa_transportasi": (
                "Jumlah nilai item khusus layanan perjalanan/sewa armada (is_transport=True) "
                "setelah koreksi salah ketik faktur terdokumentasi, tidak termasuk biaya "
                "reimbursement/non-perjalanan (refreshment, operasional non-unit, cancelation fee) "
                "dan sebelum potongan tingkat faktur."
            ),
        },
    }

    recon_rows = [
        {
            "kode_komponen": "A1_ITEM_MENTAH",
            "nama_komponen": "Subtotal Nilai Item Tertulis Mentah",
            "cakupan_data": f"{len(norm_df)} baris item",
            "nominal_rp": round(raw_items_sum, 2),
            "peran_rekonsiliasi": "Titik awal penjumlahan kolom Total item hasil OCR/GT",
        },
        {
            "kode_komponen": "A2_KOREKSI_FAKTUR",
            "nama_komponen": "Penyesuaian Salah Ketik Faktur Terdokumentasi (inv_08 #9)",
            "cakupan_data": "1 baris item (harga satuan & total tertukar di nota asli)",
            "nominal_rp": round(corr_delta, 2),
            "peran_rekonsiliasi": "Menambah Rp 5.000.000 agar cocok dengan Grand Total faktur inv_08 (Rp 50.000.000)",
        },
        {
            "kode_komponen": "A3_SUBTOTAL_ITEM_TERKOREKSI",
            "nama_komponen": "Subtotal Seluruh Item Terkoreksi (A1 + A2)",
            "cakupan_data": f"{len(norm_df)} baris item (transport + non-transport)",
            "nominal_rp": round(corr_items_sum, 2),
            "peran_rekonsiliasi": "Basis nilai kotor seluruh baris sebelum diskon faktur / pemisahan non-transport",
        },
        {
            "kode_komponen": "B1_POTONGAN_FAKTUR",
            "nama_komponen": "Dikurangi: Potongan / Diskon Tingkat Faktur (inv_13)",
            "cakupan_data": f"{doc_count} dokumen faktur",
            "nominal_rp": round(-potongan_sum, 2),
            "peran_rekonsiliasi": "Pengurang di level dokumen faktur (bukan pada item rute tertentu)",
        },
        {
            "kode_komponen": "KPI_1_TOTAL_TAGIHAN_FAKTUR",
            "nama_komponen": "KPI RESMI 1 — Total Tagihan Faktur (Grand Total Dokumen = A3 - Potongan)",
            "cakupan_data": f"{doc_count} dokumen faktur",
            "nominal_rp": round(grand_total_sum, 2),
            "peran_rekonsiliasi": f"KPI Utama Level Dokumen/Keuangan (Selisih rekonsiliasi: Rp {invoice_residual:,.0f})",
        },
        {
            "kode_komponen": "C1_NON_PERJALANAN",
            "nama_komponen": "Dikurangi dari A3: Item Non-Perjalanan (Cancelation Fee, Operasional, Refreshment)",
            "cakupan_data": f"{int((~is_trans).sum())} baris item non-perjalanan",
            "nominal_rp": round(-non_trans_sum, 2),
            "peran_rekonsiliasi": "Dikeluarkan dari analitik rute & armada agar tidak mendistorsi tarif sewa unit",
        },
        {
            "kode_komponen": "KPI_2_PENDAPATAN_TRANSPORTASI",
            "nama_komponen": "KPI RESMI 2 — Pendapatan Jasa Transportasi (A3 - Non-Perjalanan)",
            "cakupan_data": f"{int(is_trans.sum())} baris item perjalanan",
            "nominal_rp": round(trans_sum, 2),
            "peran_rekonsiliasi": "KPI Utama Dashboard Analitik Rute, Koridor, & Armada",
        },
    ]
    return kpi_dict, pd.DataFrame(recon_rows)


def _agg(df: pd.DataFrame, keys, sort_by, ascending):
    return (
        df.groupby(keys, as_index=False)
        .agg(
            frekuensi_item=("filename", "count"),
            total_unit=("jumlah_unit", "sum"),
            total_pendapatan=("total_num", "sum"),
            rata_rata_tarif=("total_num", "mean"),
        )
        .sort_values(by=sort_by, ascending=ascending)
    )


def write_outputs(norm_df: pd.DataFrame, out_dir: Path, pred_df: pd.DataFrame | None = None) -> dict:
    """Tulis normalized_items, review_queue, rekonsiliasi KPI, seluruh rekap CSV, dan Excel."""
    norm_df = norm_df.copy()
    norm_df["total_num"] = pd.to_numeric(norm_df["total_num"], errors="coerce").fillna(0.0)
    norm_df["total_num_asli"] = pd.to_numeric(norm_df["total_num_asli"], errors="coerce").fillna(0.0)
    norm_df["jumlah_unit"] = pd.to_numeric(norm_df["jumlah_unit"], errors="coerce").fillna(0).astype(int)
    norm_df["durasi_hari"] = pd.to_numeric(norm_df["durasi_hari"], errors="coerce").fillna(0).astype(int)
    for col in ("is_transport", "perlu_review", "dikoreksi_manual"):
        norm_df[col] = norm_df[col].map(_to_bool)

    transport_df = norm_df[norm_df["is_transport"]].copy()
    review_df = norm_df[norm_df["perlu_review"]].copy()
    kpi_dict, recon_df = compute_kpi_reconciliation(
        pred_df if pred_df is not None else pd.DataFrame(), norm_df
    )

    rekap_koridor = _agg(
        transport_df, ["kategori_rute", "koridor_rute"],
        ["frekuensi_item", "total_pendapatan"], [False, False],
    )
    rekap_armada = _agg(
        transport_df, "armada", ["total_pendapatan", "frekuensi_item"], [False, False]
    )
    rekap_layanan = _agg(
        transport_df, "jenis_layanan", ["frekuensi_item", "total_pendapatan"], [False, False]
    )
    matriks = (
        pd.crosstab(
            transport_df["armada"],
            transport_df["kategori_rute"],
            margins=True,
            margins_name="TOTAL",
        ).reset_index()
        if not transport_df.empty
        else pd.DataFrame()
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    norm_df.to_csv(out_dir / "normalized_items.csv", index=False, encoding="utf-8-sig")
    review_df.to_csv(out_dir / "review_queue.csv", index=False, encoding="utf-8-sig")
    rekap_koridor.to_csv(out_dir / "summary_rute.csv", index=False, encoding="utf-8-sig")
    rekap_armada.to_csv(out_dir / "summary_armada.csv", index=False, encoding="utf-8-sig")
    rekap_layanan.to_csv(out_dir / "summary_layanan.csv", index=False, encoding="utf-8-sig")
    matriks.to_csv(out_dir / "matrix_armada_rute.csv", index=False, encoding="utf-8-sig")
    recon_df.to_csv(out_dir / "summary_rekonsiliasi_kpi.csv", index=False, encoding="utf-8-sig")
    (out_dir / "kpi_definitions.json").write_text(
        json.dumps(kpi_dict, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    excel_path = out_dir / "route_analysis_report.xlsx"
    if importlib.util.find_spec("openpyxl") is not None:
        import io as _io

        buf = _io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            recon_df.to_excel(writer, sheet_name="Rekonsiliasi_KPI", index=False)
            norm_df.to_excel(writer, sheet_name="Normalized_Items", index=False)
            review_df.to_excel(writer, sheet_name="Perlu_Review", index=False)
            rekap_koridor.to_excel(writer, sheet_name="Rekap_Rute", index=False)
            rekap_armada.to_excel(writer, sheet_name="Rekap_Armada", index=False)
            rekap_layanan.to_excel(writer, sheet_name="Rekap_Layanan", index=False)
            matriks.to_excel(writer, sheet_name="Matriks_Armada_x_Rute", index=False)
        xlsx_bytes = buf.getvalue()
        try:
            excel_path.unlink(missing_ok=True)
            excel_path.write_bytes(xlsx_bytes)
        except OSError:
            alt_xlsx = out_dir / "route_analysis_report_updated.xlsx"
            alt_xlsx.write_bytes(xlsx_bytes)
            excel_path = alt_xlsx
    else:
        excel_path = None

    return {
        "norm": norm_df,
        "transport": transport_df,
        "review": review_df,
        "koridor": rekap_koridor,
        "armada": rekap_armada,
        "layanan": rekap_layanan,
        "matriks": matriks,
        "kpi": kpi_dict,
        "reconciliation": recon_df,
        "excel_path": excel_path,
    }


def rebuild(mode: str = "clahe") -> dict:
    """Bangun ulang normalisasi (+ koreksi manual), rekonsiliasi KPI, CSV, dan Excel untuk satu mode."""
    norm_df, pred_df, stale = build_normalized(mode)
    frames = write_outputs(norm_df, paths_for(mode)["out_dir"], pred_df=pred_df)
    frames["stale_overrides"] = stale
    return frames


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "clahe"
    if mode not in dataset_registry.VALID_MODES:
        raise SystemExit(
            f"Argumen mode harus salah satu dari: {', '.join(dataset_registry.VALID_MODES)}."
        )

    frames = rebuild(mode)
    out_dir = paths_for(mode)["out_dir"]
    norm_df, transport_df, review_df = frames["norm"], frames["transport"], frames["review"]
    excel_path = frames["excel_path"]
    kpi = frames["kpi"]

    total_rows = len(norm_df)
    non_transport_cnt = int((~norm_df["is_transport"]).sum())
    route_unknown_cnt = int((transport_df["kategori_rute"] == "PERLU REVIEW").sum())

    print(f"=== RINGKASAN EKSTRAKSI & NORMALISASI HYBRID (MODE: {mode}) ===")
    print(f"Total dokumen faktur          : {kpi['total_documents']}")
    print(f"Total baris diproses          : {total_rows}")
    print(f"Item perjalanan (transport)   : {len(transport_df)}")
    print(f"Item non-perjalanan (otomatis): {non_transport_cnt}")
    print(f"Rute langsung dikenali kamus  : {len(transport_df) - route_unknown_cnt}/{len(transport_df)}")
    print(f"Ditandai untuk review         : {len(review_df)}/{total_rows}")
    print(f"Dikoreksi manual (override)   : {int(norm_df['dikoreksi_manual'].sum())}")
    print(f"KPI 1 - Total Tagihan Faktur  : Rp {kpi['kpi_total_tagihan_faktur']:,.0f}")
    print(f"KPI 2 - Pendapatan Transport  : Rp {kpi['kpi_pendapatan_jasa_transportasi']:,.0f}")
    print(f"Selisih Rekonsiliasi Faktur   : Rp {kpi['selisih_rekonsiliasi_faktur']:,.0f}")
    if frames["stale_overrides"]:
        print(f"PERINGATAN override basi (teks OCR berubah, tidak diterapkan): {frames['stale_overrides']}")
    print("\n--- TOP 7 KATEGORI & KORIDOR RUTE ---")
    print(frames["koridor"].head(7).to_string(index=False))
    print("\n--- REKAP ARMADA ---")
    print(frames["armada"].to_string(index=False))
    print("\n--- REKAP JENIS LAYANAN ---")
    print(frames["layanan"].to_string(index=False))
    print(f"\nLaporan CSV disimpan ke: {out_dir}")
    if excel_path is not None:
        print(f"Laporan Excel disimpan ke: {excel_path}")
    else:
        print("Catatan: openpyxl belum terpasang, ekspor Excel dilewati.")


if __name__ == "__main__":
    main()
