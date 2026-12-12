import asyncio
import base64
from datetime import datetime
import hashlib
import hmac
import importlib.util
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = BASE_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import analyze_routes  # noqa: E402  (pembangun rekap rute + koreksi manual + rekonsiliasi KPI)
import dataset_registry  # noqa: E402  (registri dataset riset 31 dok vs ruang operasional/sandbox)

IMAGES_DIR = dataset_registry.RESEARCH_IMAGES_DIR
LOGO_PATH = BASE_DIR / "image_logo" / "logo.jpg"
INVOICE_TEMPLATE_PATH = BASE_DIR / "image_logo" / "invoice_template.jpg"
RUNS_DIR = dataset_registry.RUNS_DIR
CLAHE_DIR = dataset_registry.get_run_dir("clahe")
NO_CLAHE_DIR = dataset_registry.get_run_dir("no_clahe")
AUDIT_REPORT_JSON = RUNS_DIR / "data_audit_report.json"

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

IMAGE_EXTS = set(dataset_registry.IMAGE_EXTS)
MAX_UPLOAD_BYTES = 15 * 1024 * 1024

SESSION_COOKIE_NAME = "sji_session"
SESSION_MAX_AGE_SECONDS = 12 * 3600
SESSION_SECRET = os.environ.get("SJI_SESSION_SECRET") or hashlib.sha256(
    str(BASE_DIR).encode("utf-8")
).hexdigest()

ROLE_CONFIG = {
    "mitra": {
        "label": "Mitra (CV. Suka Jalan Indonesia)",
        "pin_env": "ROLE_PIN_MITRA",
        "default_pin": "1111",
        "default_workspace": "business",
        "allowed_workspaces": ["business"],
        "allowed_tabs": ["dashboard", "understanding", "normalization", "create-invoice", "guide"],
        "can_write_operational": True,
        "can_view_research": False,
    },
    "akademik": {
        "label": "Peneliti / Akademik",
        "pin_env": "ROLE_PIN_AKADEMIK",
        "default_pin": "2222",
        "default_workspace": "academic",
        "allowed_workspaces": ["academic", "business"],
        "allowed_tabs": ["understanding", "ocr", "evaluation", "normalization", "eda", "dashboard", "create-invoice", "guide"],
        "can_write_operational": True,
        "can_view_research": True,
    },
}


def _role_pin(role: str) -> str:
    cfg = ROLE_CONFIG.get(role)
    if not cfg:
        return ""
    return os.environ.get(cfg["pin_env"], cfg["default_pin"]).strip()


def _sign_session(role: str) -> str:
    exp = int(datetime.now().timestamp()) + SESSION_MAX_AGE_SECONDS
    payload = json.dumps({"role": role, "exp": exp, "nonce": secrets.token_hex(4)}, separators=(",", ":"))
    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(SESSION_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def _verify_session(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    try:
        b64, sig = token.split(".", 1)
        expected_sig = hmac.new(SESSION_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        role = str(data.get("role", ""))
        exp = int(data.get("exp", 0))
        if role not in ROLE_CONFIG or exp < int(datetime.now().timestamp()):
            return None
        cfg = ROLE_CONFIG[role]
        return {
            "role": role,
            "label": cfg["label"],
            "default_workspace": cfg["default_workspace"],
            "allowed_workspaces": cfg["allowed_workspaces"],
            "allowed_tabs": cfg["allowed_tabs"],
            "can_write_operational": cfg["can_write_operational"],
            "can_view_research": cfg["can_view_research"],
        }
    except Exception:
        return None


def get_current_session(request: Request) -> dict | None:
    return _verify_session(request.cookies.get(SESSION_COOKIE_NAME))


def require_api_session(
    request: Request,
    allowed_roles: tuple[str, ...] | None = None,
    require_operational_write: bool = False,
    scope: str | None = None,
) -> dict:
    sess = get_current_session(request)
    if not sess:
        raise HTTPException(
            status_code=401,
            detail="Sesi login tidak ditemukan atau telah berakhir. Silakan masuk terlebih dahulu.",
        )
    if allowed_roles is not None and sess["role"] not in allowed_roles:
        raise HTTPException(
            status_code=403,
            detail=f"Peran '{sess['label']}' tidak memiliki hak akses ke fitur ini.",
        )
    if require_operational_write and not sess["can_write_operational"]:
        raise HTTPException(
            status_code=403,
            detail=f"Peran '{sess['label']}' hanya memiliki akses baca (read-only).",
        )
    if scope is not None:
        resolved = _resolve_scope_mode(scope)
        if resolved in dataset_registry.RESEARCH_MODES and not sess["can_view_research"]:
            raise HTTPException(
                status_code=403,
                detail="Dataset riset hanya dapat diakses oleh peran Peneliti / Akademik.",
            )
    return sess

ID_MONTH_INDEX = {
    "JANUARI": 1,
    "FEBRUARI": 2,
    "MARET": 3,
    "APRIL": 4,
    "MEI": 5,
    "JUNI": 6,
    "JULI": 7,
    "AGUSTUS": 8,
    "SEPTEMBER": 9,
    "OKTOBER": 10,
    "NOVEMBER": 11,
    "DESEMBER": 12,
}

FIELD_LABELS = {
    "row_all_match": "Row All Match (10 Atribut Aktif)",
    "invoice_id": "Invoice ID",
    "customer": "Customer",
    "invoice_date": "Tanggal Invoice",
    "keterangan": "Keterangan",
    "jml": "Jumlah (Jml)",
    "harga_per_unit": "Harga/Unit",
    "total": "Total Item",
    "potongan": "Potongan",
    "dp": "DP (Uang Muka)",
    "grand_total": "Grand Total",
    "sisa": "Sisa Tagihan",
}


def _month_sort_key(label: str) -> tuple[int, int, str]:
    """Urutkan label 'BULAN YYYY' secara kronologis; 'TANPA TANGGAL' diletakkan paling akhir."""
    s = str(label or "").strip().upper()
    if not s or s == "TANPA TANGGAL":
        return (9999, 99, s)
    m = re.search(
        r"\b(JANUARI|FEBRUARI|MARET|APRIL|MEI|JUNI|JULI|AGUSTUS|SEPTEMBER|OKTOBER|NOVEMBER|DESEMBER)\s+(\d{4})\b",
        s,
    )
    if m:
        return (int(m.group(2)), ID_MONTH_INDEX[m.group(1)], s)
    return (9998, 99, s)


def _resolve_scope_mode(scope: str) -> str:
    """Petakan parameter scope API ke mode direktori penyimpanan tanpa menduplikasi backend.

    - `operational` (default): ruang kerja bisnis CV. Suka Jalan Indonesia (`runs/operational/`)
    - `research`             : dataset resmi penelitian terkunci 31 dok / 96 baris (`runs/clahe/`)
    - `sandbox`              : ruang isolasi khusus invoice uji coba (`runs/sandbox/`)
    """
    sc = str(scope or "operational").strip().lower()
    if sc in ("research", "academic", "clahe"):
        return "clahe"
    if sc in ("sandbox", "test", "uji_coba"):
        return "sandbox"
    if sc in ("operational", "business", "mitra"):
        return "operational"
    raise HTTPException(
        status_code=400,
        detail=f"Scope '{scope}' tidak dikenal. Gunakan 'operational', 'research', atau 'sandbox'.",
    )


_INVOICE_SEQ_LOCK = threading.Lock()
_INV_NUM_RE = re.compile(r"^INV-(\d{8})-(\d{3,})$")
_MANUAL_STEM_TS_RE = re.compile(r"^inv_(?:test_)?manual_(\d{8})_(\d{6})")


def _date_key_from_created_at(created_at: str) -> str:
    raw = str(created_at or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw)
    if m:
        return f"{m.group(1)}{m.group(2)}{m.group(3)}"
    return datetime.now().strftime("%Y%m%d")


def _load_invoice_sequences(run_dir: Path) -> dict[str, int]:
    seq_path = run_dir / "invoice_sequence.json"
    if not seq_path.exists():
        return {}
    try:
        raw = json.loads(seq_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        out: dict[str, int] = {}
        for k, v in raw.items():
            if re.fullmatch(r"\d{8}", str(k)):
                try:
                    out[str(k)] = max(0, int(v))
                except (TypeError, ValueError):
                    continue
        return out
    except Exception:
        return {}


def _save_invoice_sequences(run_dir: Path, seqs: dict[str, int]) -> None:
    seq_path = run_dir / "invoice_sequence.json"
    seq_path.parent.mkdir(parents=True, exist_ok=True)
    ordered = {k: int(seqs[k]) for k in sorted(seqs.keys())}
    seq_path.write_text(json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8")


def _scan_max_seq_for_date(run_dir: Path, date_key: str) -> int:
    json_dir = run_dir / "pred_json"
    if not json_dir.exists():
        return 0
    max_seq = 0
    for p in json_dir.glob("*.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        meta = data.get("_meta", {})
        inv_num = str(meta.get("invoice_number") or data.get("invoice_number") or "").strip()
        m = _INV_NUM_RE.match(inv_num)
        if m and m.group(1) == date_key:
            max_seq = max(max_seq, int(m.group(2)))
    return max_seq


def _peek_next_invoice_number(run_dir: Path, dt: datetime | None = None) -> tuple[str, str]:
    now = dt or datetime.now()
    date_key = now.strftime("%Y%m%d")
    with _INVOICE_SEQ_LOCK:
        seqs = _load_invoice_sequences(run_dir)
        next_seq = max(seqs.get(date_key, 0), _scan_max_seq_for_date(run_dir, date_key)) + 1
    return f"INV-{date_key}-{next_seq:03d}", date_key


def _allocate_invoice_number(run_dir: Path, dt: datetime | None = None) -> tuple[str, str]:
    now = dt or datetime.now()
    created_at = now.isoformat(timespec="seconds")
    date_key = now.strftime("%Y%m%d")
    with _INVOICE_SEQ_LOCK:
        seqs = _load_invoice_sequences(run_dir)
        next_seq = max(seqs.get(date_key, 0), _scan_max_seq_for_date(run_dir, date_key)) + 1
        seqs[date_key] = next_seq
        _save_invoice_sequences(run_dir, seqs)
    return f"INV-{date_key}-{next_seq:03d}", created_at


def _infer_legacy_created_at(doc_path: Path, meta: dict) -> str:
    for key in ("created_at", "seeded_at"):
        val = str(meta.get(key) or "").strip()
        if val:
            return val
    m = _MANUAL_STEM_TS_RE.match(doc_path.stem)
    if m:
        d, t = m.group(1), m.group(2)
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}T{t[:2]}:{t[2:4]}:{t[4:6]}"
    return datetime.fromtimestamp(doc_path.stat().st_mtime).isoformat(timespec="seconds")


def _ensure_operational_invoice_numbers(run_dir: Path) -> None:
    """Pastikan seluruh dokumen di ruang operasional/sandbox memiliki `created_at`, `invoice_number`
    (`INV-YYYYMMDD-XXX` satu urutan bersama untuk OCR & Manual), dan `original_filename`.
    Tidak pernah dijalankan pada mode riset (`clahe` / `no_clahe`).
    """
    json_dir = run_dir / "pred_json"
    if not json_dir.exists():
        return
    json_files = sorted(json_dir.glob("*.json"))
    if not json_files:
        return

    with _INVOICE_SEQ_LOCK:
        seqs = _load_invoice_sequences(run_dir)
        max_by_date: dict[str, int] = dict(seqs)
        docs_info: list[tuple[str, Path, dict, bool]] = []
        need_any_write = not (run_dir / "invoice_sequence.json").exists()

        for p in json_files:
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            meta = data.setdefault("_meta", {})
            source = str(meta.get("source") or "ocr")
            is_manual = source == "manual_web"
            inv_num = str(meta.get("invoice_number") or data.get("invoice_number") or "").strip()
            m = _INV_NUM_RE.match(inv_num)
            has_valid_num = m is not None
            if m:
                dkey, seq_val = m.group(1), int(m.group(2))
                max_by_date[dkey] = max(max_by_date.get(dkey, 0), seq_val)

            created_at = _infer_legacy_created_at(p, meta)
            expected_orig = "" if is_manual else str(meta.get("original_filename") or meta.get("filename") or f"{p.stem}.jpeg")
            needs_meta_fix = (
                not has_valid_num
                or not meta.get("created_at")
                or data.get("invoice_number") != inv_num
                or meta.get("invoice_number") != inv_num
                or meta.get("original_filename") != expected_orig
            )
            if needs_meta_fix:
                need_any_write = True
            docs_info.append((created_at, p, data, has_valid_num))

        if not need_any_write:
            return

        # Urutkan secara deterministik berdasarkan created_at lalu stem agar urutan back-fill konsisten
        docs_info.sort(key=lambda item: (item[0], item[1].stem))
        for created_at, p, data, has_valid_num in docs_info:
            meta = data.setdefault("_meta", {})
            source = str(meta.get("source") or "ocr")
            is_manual = source == "manual_web"
            changed = False

            if not meta.get("created_at"):
                meta["created_at"] = created_at
                changed = True

            inv_num = str(meta.get("invoice_number") or data.get("invoice_number") or "").strip()
            if not has_valid_num:
                dkey = _date_key_from_created_at(meta["created_at"])
                next_seq = max_by_date.get(dkey, 0) + 1
                max_by_date[dkey] = next_seq
                inv_num = f"INV-{dkey}-{next_seq:03d}"
                changed = True

            if meta.get("invoice_number") != inv_num:
                meta["invoice_number"] = inv_num
                changed = True
            if data.get("invoice_number") != inv_num:
                data["invoice_number"] = inv_num
                changed = True
            if is_manual and not str(data.get("invoice_id") or "").strip():
                data["invoice_id"] = inv_num
                changed = True

            expected_orig = "" if is_manual else str(meta.get("original_filename") or meta.get("filename") or f"{p.stem}.jpeg")
            if meta.get("original_filename") != expected_orig:
                meta["original_filename"] = expected_orig
                changed = True

            if changed:
                p.write_text(json.dumps(data, ensure_ascii=False, indent=4), encoding="utf-8")

        if max_by_date != seqs or not (run_dir / "invoice_sequence.json").exists():
            _save_invoice_sequences(run_dir, max_by_date)


def _ensure_mode_ready(mode: str) -> Path:
    run_dir = dataset_registry.get_run_dir(mode)
    if mode == "operational":
        dataset_registry.ensure_operational_workspace()
        _ensure_operational_invoice_numbers(run_dir)
        norm_csv = run_dir / "route_analysis" / "normalized_items.csv"
        kpi_json = run_dir / "route_analysis" / "kpi_definitions.json"
        if not norm_csv.exists() or not kpi_json.exists():
            analyze_routes.rebuild("operational")
    elif mode == "sandbox":
        (run_dir / "pred_json").mkdir(parents=True, exist_ok=True)
        (run_dir / "route_analysis").mkdir(parents=True, exist_ok=True)
        dataset_registry.SANDBOX_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
        _ensure_operational_invoice_numbers(run_dir)
    return run_dir


_CV2_STATE = {"ok": False, "error": ""}


def cv2_status() -> tuple[bool, str]:
    """Cek OpenCV dengan benar-benar mengimpornya (bukan sekadar find_spec)."""
    if _CV2_STATE["ok"]:
        return True, ""
    try:
        import cv2  # noqa: F401

        _CV2_STATE.update(ok=True, error="")
    except Exception as exc:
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
    version="1.2.0",
)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _load_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path, dtype=str).fillna("")


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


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


class LoginPayload(BaseModel):
    role: str
    pin: str
    next: str = ""


def _render_workspace_html(workspace: str, sess: dict) -> HTMLResponse:
    """Render satu template HTML yang sama dengan konfigurasi workspace & peran yang disuntikkan server."""
    if workspace == "academic":
        default_tab = "understanding"
        cfg = {
            "workspace": "academic",
            "scope": "research",
            "title": "Academic Workspace — Riset OCR & Metode Ilmiah",
            "subtitle": "Dataset Resmi Penelitian (31 Dokumen / 96 Baris · Read-Only)",
            "defaultTab": default_tab,
        }
    else:
        default_tab = "dashboard"
        cfg = {
            "workspace": "business",
            "scope": "operational",
            "title": "Business Workspace — Operasional CV. Suka Jalan Indonesia",
            "subtitle": "Operasional Harian, Invoice, & Analitik Rute",
            "defaultTab": default_tab,
        }
    cfg.update(
        {
            "role": sess["role"],
            "roleLabel": sess["label"],
            "allowedWorkspaces": sess["allowed_workspaces"],
            "allowedTabs": sess["allowed_tabs"],
            "canWriteOperational": sess["can_write_operational"],
            "canViewResearch": sess["can_view_research"],
        }
    )
    html = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    boot_script = f"<script>window.__WORKSPACE_CONFIG__ = {json.dumps(cfg, ensure_ascii=False)};</script>"
    if "<!-- __WORKSPACE_BOOT__ -->" in html:
        html = html.replace("<!-- __WORKSPACE_BOOT__ -->", boot_script, 1)
    else:
        html = html.replace("</head>", f"  {boot_script}\n</head>", 1)
    return HTMLResponse(html)


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    sess = get_current_session(request)
    if sess:
        target = "/akademik" if sess["default_workspace"] == "academic" else "/mitra"
        return RedirectResponse(url=target, status_code=307)
    return HTMLResponse((TEMPLATES_DIR / "login.html").read_text(encoding="utf-8"))


@app.post("/api/auth/login")
async def auth_login(payload: LoginPayload):
    role = payload.role.strip().lower()
    if role not in ROLE_CONFIG:
        raise HTTPException(status_code=400, detail="Peran pengguna tidak dikenal.")
    expected_pin = _role_pin(role)
    if not hmac.compare_digest(payload.pin.strip(), expected_pin):
        raise HTTPException(status_code=401, detail="PIN salah. Periksa kembali PIN peran Anda.")

    cfg = ROLE_CONFIG[role]
    default_target = "/akademik" if cfg["default_workspace"] == "academic" else "/mitra"
    next_url = payload.next.strip()
    if next_url == "/akademik" and not cfg["can_view_research"]:
        next_url = default_target
    if next_url not in ("/mitra", "/akademik"):
        next_url = default_target

    token = _sign_session(role)
    resp = JSONResponse(
        {
            "status": "ok",
            "role": role,
            "label": cfg["label"],
            "redirect": next_url,
        }
    )
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
    )
    return resp


@app.post("/api/auth/logout")
async def auth_logout():
    resp = JSONResponse({"status": "ok", "redirect": "/login"})
    resp.delete_cookie(key=SESSION_COOKIE_NAME)
    return resp


@app.get("/api/auth/me")
async def auth_me(request: Request):
    sess = get_current_session(request)
    if not sess:
        return {"authenticated": False}
    return {"authenticated": True, **sess}


@app.get("/", include_in_schema=False)
async def index_redirect(request: Request):
    sess = get_current_session(request)
    if not sess:
        return RedirectResponse(url="/login", status_code=307)
    target = "/akademik" if sess["default_workspace"] == "academic" else "/mitra"
    return RedirectResponse(url=target, status_code=307)


@app.get("/mitra", response_class=HTMLResponse)
async def business_workspace(request: Request):
    sess = get_current_session(request)
    if not sess:
        return RedirectResponse(url="/login?next=/mitra", status_code=307)
    return _render_workspace_html("business", sess)


@app.get("/akademik", response_class=HTMLResponse)
async def academic_workspace(request: Request):
    sess = get_current_session(request)
    if not sess:
        return RedirectResponse(url="/login?next=/akademik", status_code=307)
    if not sess["can_view_research"]:
        denied_html = f"""<!DOCTYPE html><html lang="id"><head><meta charset="UTF-8"><title>Akses Ditolak</title>
        <script src="/static/vendor/tailwind-3.4.17.js"></script></head>
        <body class="min-h-screen bg-[#0C1014] flex items-center justify-center p-4">
          <div class="max-w-md bg-white rounded-2xl p-6 space-y-4 text-center">
            <h1 class="text-lg font-bold text-[#0C1014]">Akses Dibatasi (403)</h1>
            <p class="text-xs text-slate-600">Peran <strong>{sess['label']}</strong> hanya memiliki akses ke <strong>Business Workspace</strong> dan tidak memiliki hak akses ke menu eksperimen Academic Workspace.</p>
            <a href="/mitra" class="inline-block px-4 py-2 rounded-lg text-xs font-bold bg-[#FFA50A] text-[#0C1014]">Kembali ke Business Workspace (/mitra)</a>
          </div>
        </body></html>"""
        return HTMLResponse(denied_html, status_code=403)
    return _render_workspace_html("academic", sess)


@app.get("/api/workspace-info")
async def workspace_info(request: Request, scope: str = Query(default="operational")):
    sess = require_api_session(request, scope=scope)
    mode = _resolve_scope_mode(scope)
    return {
        "scope": scope,
        "mode": mode,
        "role": sess["role"],
        "read_only": mode in dataset_registry.RESEARCH_MODES or not sess["can_write_operational"],
        "official_research_docs": dataset_registry.OFFICIAL_RESEARCH_DOC_COUNT,
        "official_research_rows": dataset_registry.OFFICIAL_RESEARCH_ROW_COUNT,
    }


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
async def get_overview(request: Request, scope: str = Query(default="operational")):
    require_api_session(request, scope=scope)
    mode = _resolve_scope_mode(scope)
    run_dir = _ensure_mode_ready(mode)
    route_dir = run_dir / "route_analysis"

    # Metrik akurasi selalu mengacu pada dataset resmi penelitian (31 dokumen / 96 baris)
    clahe_eval = _load_csv(CLAHE_DIR / "evaluation_rows.csv")
    no_clahe_eval = _load_csv(NO_CLAHE_DIR / "evaluation_rows.csv")
    clahe_acc = _compute_field_accuracy(clahe_eval)
    no_clahe_acc = _compute_field_accuracy(no_clahe_eval)

    norm_df = _load_csv(route_dir / "normalized_items.csv")
    pred_df = _load_csv(run_dir / "predictions.csv")
    kpi_info, _ = analyze_routes.compute_kpi_reconciliation(pred_df, norm_df)

    json_dir = run_dir / "pred_json"
    json_stems = {p.stem for p in json_dir.glob("*.json")} if json_dir.exists() else set()
    if mode == "clahe":
        doc_count = len(
            {s for s in json_stems if dataset_registry.is_official_research_stem(s)}
        )
    else:
        doc_count = len(json_stems) if json_stems else int(kpi_info.get("total_documents", 0))

    total_items = len(norm_df)
    transport_items = (
        int((norm_df["is_transport"].str.lower() == "true").sum()) if not norm_df.empty else 0
    )
    review_items = (
        int((norm_df["perlu_review"].str.lower() == "true").sum()) if not norm_df.empty else 0
    )

    kpi_faktur = float(kpi_info.get("kpi_total_tagihan_faktur", 0.0))
    kpi_transport = float(kpi_info.get("kpi_pendapatan_jasa_transportasi", 0.0))

    return {
        "scope": scope,
        "mode": mode,
        "official_research_docs": dataset_registry.OFFICIAL_RESEARCH_DOC_COUNT,
        "official_research_rows": dataset_registry.OFFICIAL_RESEARCH_ROW_COUNT,
        "total_documents": doc_count,
        "total_items": total_items,
        "transport_items": transport_items,
        "review_items": review_items,
        # 2 KPI Pendapatan Resmi (Tahap 1 Audit Data)
        "kpi_total_tagihan_faktur": kpi_faktur,
        "kpi_pendapatan_jasa_transportasi": kpi_transport,
        "kpi_reconciliation": kpi_info,
        # Kompatibilitas kartu ringkasan UI eksisting (diarahkan ke KPI Resmi 1: Total Tagihan Faktur)
        "total_item_revenue": kpi_faktur,
        "clahe_row_all_match": clahe_acc.get("row_all_match", 0.0),
        "no_clahe_row_all_match": no_clahe_acc.get("row_all_match", 0.0),
    }


@app.get("/api/kpi-reconciliation")
async def get_kpi_reconciliation(request: Request, scope: str = Query(default="operational")):
    require_api_session(request, scope=scope)
    mode = _resolve_scope_mode(scope)
    run_dir = _ensure_mode_ready(mode)
    route_dir = run_dir / "route_analysis"
    norm_df = _load_csv(route_dir / "normalized_items.csv")
    pred_df = _load_csv(run_dir / "predictions.csv")
    kpi_dict, recon_df = analyze_routes.compute_kpi_reconciliation(pred_df, norm_df)
    return {
        "scope": scope,
        "mode": mode,
        "kpis": kpi_dict,
        "table": recon_df.to_dict(orient="records") if not recon_df.empty else [],
    }


@app.get("/api/data-audit")
async def get_data_audit(request: Request):
    require_api_session(request, allowed_roles=("akademik",))
    if AUDIT_REPORT_JSON.exists():
        return _load_json(AUDIT_REPORT_JSON)
    raise HTTPException(
        status_code=404,
        detail="Laporan audit data belum dibuat. Jalankan `python scripts/audit_dataset.py`.",
    )


@app.get("/api/next-invoice-number")
async def get_next_invoice_number(request: Request, scope: str = Query(default="operational")):
    require_api_session(request, scope=scope)
    mode = _resolve_scope_mode(scope)
    run_dir = _ensure_mode_ready(mode)
    next_num, date_key = _peek_next_invoice_number(run_dir)
    return {"scope": scope, "mode": mode, "invoice_number": next_num, "date": date_key}


@app.get("/api/documents")
async def list_documents(request: Request, scope: str = Query(default="operational")):
    sess = require_api_session(request, allowed_roles=("mitra", "akademik"), scope=scope)
    mode = _resolve_scope_mode(scope)
    run_dir = _ensure_mode_ready(mode)
    json_dir = run_dir / "pred_json"
    if not json_dir.exists():
        return {"scope": scope, "mode": mode, "documents": []}

    docs = []
    for p in sorted(json_dir.glob("*.json")):
        if mode == "clahe" and not dataset_registry.is_official_research_stem(p.stem):
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        meta = data.get("_meta", {})
        is_official = dataset_registry.is_official_research_stem(p.stem)
        source = str(meta.get("source", "ocr"))
        is_manual = source == "manual_web"
        invoice_number = str(meta.get("invoice_number") or data.get("invoice_number") or "").strip()
        created_at = str(meta.get("created_at") or meta.get("seeded_at") or "").strip()
        original_filename = (
            ""
            if is_manual
            else str(meta.get("original_filename") or meta.get("filename") or f"{p.stem}.jpeg")
        )
        docs.append(
            {
                "stem": p.stem,
                "filename": meta.get("filename", f"{p.stem}.jpeg"),
                "invoice_number": invoice_number,
                "created_at": created_at,
                "original_filename": original_filename,
                "source_label": "Manual" if is_manual else original_filename,
                "customer": data.get("customer", ""),
                "invoice_date": data.get("invoice_date", ""),
                "grand_total": data.get("grand_total", ""),
                "item_count": len(data.get("items", [])),
                "warning_count": meta.get("warning_count", 0),
                "ocr_seconds": meta.get("ocr_seconds", 0),
                "use_preprocessing": meta.get("use_preprocessing", True),
                "source": source,
                "dataset_origin": meta.get(
                    "dataset_origin",
                    "research_baseline" if is_official else "operational_upload",
                ),
                "is_official_research": is_official,
                "can_delete": (not is_official) and mode in ("operational", "sandbox") and sess["can_write_operational"],
            }
        )
    docs.sort(key=lambda d: (d["created_at"] or "", d["invoice_number"] or "", d["stem"]))
    return {"scope": scope, "mode": mode, "documents": docs}


@app.get("/api/document/{doc_stem}")
async def get_document(request: Request, doc_stem: str, scope: str = Query(default="operational")):
    require_api_session(request, scope=scope)
    mode = _resolve_scope_mode(scope)
    run_dir = _ensure_mode_ready(mode)
    doc_path = run_dir / "pred_json" / f"{doc_stem}.json"
    if not doc_path.exists():
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan.")

    primary_data = json.loads(doc_path.read_text(encoding="utf-8"))
    no_clahe_path = NO_CLAHE_DIR / "pred_json" / f"{doc_stem}.json"
    no_clahe_data = (
        json.loads(no_clahe_path.read_text(encoding="utf-8"))
        if (dataset_registry.is_official_research_stem(doc_stem) and no_clahe_path.exists())
        else None
    )

    has_img = dataset_registry.find_image_for_stem(doc_stem, mode) is not None
    cv2_ok, cv2_err = cv2_status()

    norm_items = []
    norm_df = _load_csv(run_dir / "route_analysis" / "normalized_items.csv")
    if not norm_df.empty and "filename" in norm_df.columns:
        matched = norm_df[
            norm_df["filename"].astype(str).apply(lambda fn: Path(fn).stem == doc_stem)
        ].copy()
        if not matched.empty:
            if "item_no" in matched.columns:
                matched["_item_order"] = pd.to_numeric(matched["item_no"], errors="coerce").fillna(0)
                matched = matched.sort_values("_item_order").drop(columns=["_item_order"])
            norm_items = matched.to_dict(orient="records")

    meta = primary_data.get("_meta", {})
    source = str(meta.get("source", "ocr"))
    is_manual = source == "manual_web"
    invoice_number = str(meta.get("invoice_number") or primary_data.get("invoice_number") or "").strip()
    created_at = str(meta.get("created_at") or meta.get("seeded_at") or "").strip()
    original_filename = (
        ""
        if is_manual
        else str(meta.get("original_filename") or meta.get("filename") or f"{doc_stem}.jpeg")
    )

    return {
        "stem": doc_stem,
        "scope": scope,
        "mode": mode,
        "invoice_number": invoice_number,
        "created_at": created_at,
        "source": source,
        "original_filename": original_filename,
        "is_official_research": dataset_registry.is_official_research_stem(doc_stem),
        "has_image": has_img,
        "has_clahe_preview": cv2_ok,
        "cv2_error": cv2_err,
        "server_python": sys.executable,
        "clahe": primary_data,
        "no_clahe": no_clahe_data,
        "normalized_items": norm_items,
    }


@app.delete("/api/document/{doc_stem}")
async def delete_document(request: Request, doc_stem: str, scope: str = Query(default="operational")):
    """Hapus 1 dokumen invoice operasional/sandbox (dokumen riset 31 baseline dikunci penuh)."""
    require_api_session(request, require_operational_write=True, scope=scope)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", doc_stem):
        raise HTTPException(status_code=400, detail="Nama dokumen tidak valid.")

    mode = _resolve_scope_mode(scope)
    if mode in dataset_registry.RESEARCH_MODES:
        raise HTTPException(
            status_code=403,
            detail="Mode dataset penelitian bersifat read-only; dokumen eksperimen tidak boleh dihapus.",
        )

    if dataset_registry.is_official_research_stem(doc_stem):
        raise HTTPException(
            status_code=403,
            detail=(
                f"Dokumen '{doc_stem}' merupakan bagian dari 31 dataset arsip resmi dan dikunci "
                "agar tidak terhapus. Anda hanya dapat menghapus invoice operasional baru atau uji coba."
            ),
        )

    run_dir = _ensure_mode_ready(mode)
    doc_json = run_dir / "pred_json" / f"{doc_stem}.json"
    write_img_dir = dataset_registry.get_images_write_dir(mode)
    img_path = None
    for ext in IMAGE_EXTS:
        cand = write_img_dir / f"{doc_stem}{ext}"
        if cand.exists():
            img_path = cand
            break

    if not doc_json.exists() and img_path is None:
        raise HTTPException(status_code=404, detail="Dokumen operasional/uji coba tidak ditemukan.")

    target_filename = img_path.name if img_path else f"{doc_stem}.jpeg"
    if doc_json.exists():
        try:
            meta_fn = json.loads(doc_json.read_text(encoding="utf-8")).get("_meta", {}).get("filename")
            if meta_fn:
                target_filename = meta_fn
        except Exception:
            pass
        doc_json.unlink(missing_ok=True)

    if img_path and img_path.exists():
        img_path.unlink(missing_ok=True)

    pred_csv = run_dir / "predictions.csv"
    if pred_csv.exists():
        pred_df = pd.read_csv(pred_csv, dtype=str).fillna("")
        keep_mask = ~(
            (pred_df["filename"] == target_filename)
            | (pred_df["filename"].apply(lambda s: Path(str(s)).stem) == doc_stem)
        )
        pred_df[keep_mask].to_csv(pred_csv, index=False, encoding="utf-8-sig")

    ov_path = analyze_routes.paths_for(mode)["overrides"]
    if ov_path.exists():
        ov_df = pd.read_csv(ov_path, dtype=str).fillna("")
        keep_ov = ~(
            (ov_df["filename"] == target_filename)
            | (ov_df["filename"].apply(lambda s: Path(str(s)).stem) == doc_stem)
        )
        ov_df[keep_ov].to_csv(ov_path, index=False, encoding="utf-8-sig")

    if pred_csv.exists() and len(pd.read_csv(pred_csv, dtype=str)) > 0:
        await asyncio.to_thread(analyze_routes.rebuild, mode)

    return {
        "status": "ok",
        "scope": scope,
        "mode": mode,
        "stem": doc_stem,
        "deleted_filename": target_filename,
        "message": f"Dokumen {target_filename} berhasil dihapus dari ruang {mode}.",
    }


@app.get("/api/image/{doc_stem}")
async def get_original_image(request: Request, doc_stem: str, scope: str = Query(default="operational")):
    require_api_session(request, scope=scope)
    mode = _resolve_scope_mode(scope)
    img_path = dataset_registry.find_image_for_stem(doc_stem, mode)
    if not img_path:
        raise HTTPException(status_code=404, detail="Gambar tidak ditemukan.")
    return FileResponse(img_path)


@app.get("/api/image-clahe/{doc_stem}")
async def get_clahe_image(request: Request, doc_stem: str, scope: str = Query(default="operational")):
    require_api_session(request, scope=scope)
    mode = _resolve_scope_mode(scope)
    img_path = dataset_registry.find_image_for_stem(doc_stem, mode)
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
    # Abaikan field yang dikecualikan karena 0% terisi di GT (kecuali memang gagal/positif palsu)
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
        actual_note = (
            row.get("catatan_evaluasi_aktual", "")
            or row.get("Catatan Evaluasi", "")
        )
        mismatches.append(
            {
                "doc": row.get("_doc_key", ""),
                "item_seq": row.get("_item_seq", ""),
                "failed_fields": failed_fields,
                "note": actual_note,
                "gt_historical_note": row.get("catatan_gt_historis", ""),
                "warnings": row.get("warnings", ""),
            }
        )
    return mismatches


@app.get("/api/evaluation")
async def get_evaluation(request: Request):
    """Evaluasi OCR selalu membaca dataset resmi penelitian (31 dokumen / 96 baris)."""
    require_api_session(request, allowed_roles=("akademik",))
    clahe_df = _load_csv(CLAHE_DIR / "evaluation_rows.csv")
    no_clahe_df = _load_csv(NO_CLAHE_DIR / "evaluation_rows.csv")
    clahe_fields_df = _load_csv(CLAHE_DIR / "evaluation_summary_fields.csv")
    no_clahe_fields_df = _load_csv(NO_CLAHE_DIR / "evaluation_summary_fields.csv")
    clahe_doc_hdr_df = _load_csv(CLAHE_DIR / "evaluation_summary_doc_headers.csv")
    no_clahe_doc_hdr_df = _load_csv(NO_CLAHE_DIR / "evaluation_summary_doc_headers.csv")
    clahe_per_doc_df = _load_csv(CLAHE_DIR / "evaluation_per_doc.csv")
    no_clahe_per_doc_df = _load_csv(NO_CLAHE_DIR / "evaluation_per_doc.csv")

    clahe_acc = _compute_field_accuracy(clahe_df)
    no_clahe_acc = _compute_field_accuracy(no_clahe_df)

    comparison = [
        {
            "key": "row_all_match",
            "label": FIELD_LABELS["row_all_match"],
            "clahe": clahe_acc.get("row_all_match", 0.0),
            "no_clahe": no_clahe_acc.get("row_all_match", 0.0),
            "gt_populated": len(clahe_df),
            "total_rows": len(clahe_df),
            "status": "AKTIF",
        }
    ]

    excluded_empty_fields = []
    sparse_fields = []
    field_details = []

    if not clahe_fields_df.empty and not no_clahe_fields_df.empty:
        nc_map = {str(r["field"]): r for _, r in no_clahe_fields_df.iterrows()}
        for _, crow in clahe_fields_df.iterrows():
            fname = str(crow["field"])
            nrow = nc_map.get(fname, {})
            gt_pop = int(float(crow.get("gt_terisi", 0) or 0))
            gt_emp = int(float(crow.get("gt_kosong", 0) or 0))
            tot_r = int(float(crow.get("total_baris", len(clahe_df)) or len(clahe_df)))
            fp_clahe = int(float(crow.get("positif_palsu_kosong", 0) or 0))
            fp_nc = int(float(nrow.get("positif_palsu_kosong", 0) or 0))
            status = str(crow.get("status_evaluasi", "AKTIF"))
            label = FIELD_LABELS.get(fname, fname)

            c_pop_acc = (
                round(float(crow["akurasi_terisi_persen"]), 2)
                if str(crow.get("akurasi_terisi_persen", "")).strip() != ""
                else None
            )
            n_pop_acc = (
                round(float(nrow["akurasi_terisi_persen"]), 2)
                if str(nrow.get("akurasi_terisi_persen", "")).strip() != ""
                else None
            )
            c_all_acc = round(float(crow.get("akurasi_semua_baris_persen", 0) or 0), 2)
            n_all_acc = round(float(nrow.get("akurasi_semua_baris_persen", 0) or 0), 2)

            detail_obj = {
                "field": fname,
                "label": label,
                "level_atribut": crow.get("level_atribut", ""),
                "status_evaluasi": status,
                "total_rows": tot_r,
                "gt_terisi": gt_pop,
                "gt_kosong": gt_emp,
                "clahe_akurasi_terisi": c_pop_acc,
                "no_clahe_akurasi_terisi": n_pop_acc,
                "clahe_akurasi_semua_baris": c_all_acc,
                "no_clahe_akurasi_semua_baris": n_all_acc,
                "clahe_positif_palsu_kosong": fp_clahe,
                "no_clahe_positif_palsu_kosong": fp_nc,
            }
            field_details.append(detail_obj)

            if gt_pop == 0 and fp_clahe == 0 and fp_nc == 0:
                excluded_empty_fields.append(
                    {
                        "field": fname,
                        "label": label,
                        "gt_terisi": 0,
                        "total_rows": tot_r,
                        "reason": (
                            f"0/{tot_r} baris terisi pada Ground Truth; tidak diikutkan klaim akurasi "
                            "agar tidak menimbulkan ilusi akurasi 100% dari sel kosong."
                        ),
                    }
                )
                continue

            if status == "SAMPEL_TERBATAS":
                sparse_fields.append(
                    {
                        "field": fname,
                        "label": label,
                        "gt_terisi": gt_pop,
                        "total_rows": tot_r,
                    }
                )

            # Grafik perbandingan memakai akurasi pada sampel GT terisi (jujur terhadap ukuran sampel)
            comparison.append(
                {
                    "key": f"{fname}_match",
                    "label": f"{label}*" if status == "SAMPEL_TERBATAS" else label,
                    "clahe": c_pop_acc if c_pop_acc is not None else c_all_acc,
                    "no_clahe": n_pop_acc if n_pop_acc is not None else n_all_acc,
                    "clahe_all_rows": c_all_acc,
                    "no_clahe_all_rows": n_all_acc,
                    "gt_populated": gt_pop,
                    "total_rows": tot_r,
                    "status": status,
                }
            )
    else:
        # Fallback jika CSV ringkasan field belum dibuat
        fallback_fields = [
            ("customer_match", "Customer"),
            ("invoice_date_match", "Tanggal Invoice"),
            ("keterangan_match", "Keterangan"),
            ("jml_match", "Jumlah (Jml)"),
            ("harga_per_unit_match", "Harga/Unit"),
            ("total_match", "Total Item"),
            ("grand_total_match", "Grand Total"),
        ]
        for key, label in fallback_fields:
            comparison.append(
                {
                    "key": key,
                    "label": label,
                    "clahe": clahe_acc.get(key, 0.0),
                    "no_clahe": no_clahe_acc.get(key, 0.0),
                }
            )

    # Ringkasan level dokumen (N = 31)
    def _doc_match_stats(pdoc_df: pd.DataFrame) -> tuple[int, int, float]:
        if pdoc_df.empty:
            return 0, 0, 0.0
        tot = len(pdoc_df)
        if "doc_all_match" in pdoc_df.columns:
            ok = int(pdoc_df["doc_all_match"].astype(str).str.lower().isin(["true", "1", "yes"]).sum())
        else:
            ok = int((pd.to_numeric(pdoc_df["baris_mismatch"], errors="coerce").fillna(1) == 0).sum())
        return ok, tot, round((ok / tot * 100) if tot else 0.0, 2)

    c_doc_ok, c_doc_tot, c_doc_pct = _doc_match_stats(clahe_per_doc_df)
    n_doc_ok, n_doc_tot, n_doc_pct = _doc_match_stats(no_clahe_per_doc_df)

    doc_header_comparison = []
    if not clahe_doc_hdr_df.empty and not no_clahe_doc_hdr_df.empty:
        nh_map = {str(r["field"]): r for _, r in no_clahe_doc_hdr_df.iterrows()}
        for _, ch in clahe_doc_hdr_df.iterrows():
            fn = str(ch["field"])
            nh = nh_map.get(fn, {})
            gt_doc_pop = int(float(ch.get("gt_terisi", 0) or 0))
            tot_doc = int(float(ch.get("total_dokumen", c_doc_tot) or c_doc_tot))
            doc_header_comparison.append(
                {
                    "field": fn,
                    "label": FIELD_LABELS.get(fn, fn),
                    "status_evaluasi": ch.get("status_evaluasi", ""),
                    "gt_terisi_dokumen": gt_doc_pop,
                    "total_dokumen": tot_doc,
                    "clahe_akurasi_terisi": (
                        round(float(ch["akurasi_terisi_persen"]), 2)
                        if str(ch.get("akurasi_terisi_persen", "")).strip() != ""
                        else None
                    ),
                    "no_clahe_akurasi_terisi": (
                        round(float(nh["akurasi_terisi_persen"]), 2)
                        if str(nh.get("akurasi_terisi_persen", "")).strip() != ""
                        else None
                    ),
                    "clahe_akurasi_semua_dokumen": round(
                        float(ch.get("akurasi_semua_dokumen_persen", 0) or 0), 2
                    ),
                    "no_clahe_akurasi_semua_dokumen": round(
                        float(nh.get("akurasi_semua_dokumen_persen", 0) or 0), 2
                    ),
                }
            )

    mismatches = _extract_mismatches(clahe_df)
    mismatches_no_clahe = _extract_mismatches(no_clahe_df)

    def _ocr_time_stats(pred_path: Path, eval_df: pd.DataFrame) -> dict:
        pdf = _load_csv(pred_path)
        if pdf.empty or "ocr_seconds" not in pdf.columns:
            return {"avg": 0.0, "min": 0.0, "max": 0.0, "docs": 0}
        if not eval_df.empty and "_doc_key" in eval_df.columns:
            eval_keys = set(eval_df["_doc_key"].astype(str).str.strip())
            pdf = pdf[pdf["filename"].apply(lambda s: Path(str(s)).stem).isin(eval_keys)]
        doc_df = pdf.drop_duplicates(subset=["filename"]).copy()
        s = pd.to_numeric(doc_df["ocr_seconds"], errors="coerce").dropna()
        s = s[s > 0]
        if s.empty:
            return {"avg": 0.0, "min": 0.0, "max": 0.0, "docs": 0}
        return {
            "avg": round(float(s.mean()), 2),
            "min": round(float(s.min()), 2),
            "max": round(float(s.max()), 2),
            "docs": int(len(s)),
        }

    t_clahe = _ocr_time_stats(CLAHE_DIR / "predictions.csv", clahe_df)
    t_no_clahe = _ocr_time_stats(NO_CLAHE_DIR / "predictions.csv", no_clahe_df)
    diff_sec = round(t_no_clahe["avg"] - t_clahe["avg"], 2) if (t_clahe["avg"] and t_no_clahe["avg"]) else 0.0
    faster_pct = round((diff_sec / t_no_clahe["avg"]) * 100, 1) if t_no_clahe["avg"] else 0.0

    return {
        "official_dataset": {
            "documents": c_doc_tot,
            "rows": len(clahe_df),
            "ground_truth_readonly": True,
        },
        "comparison": comparison,
        "field_details": field_details,
        "excluded_empty_fields": excluded_empty_fields,
        "sparse_fields": sparse_fields,
        "document_level": {
            "total_documents": c_doc_tot,
            "clahe_full_match_docs": c_doc_ok,
            "clahe_full_match_pct": c_doc_pct,
            "no_clahe_full_match_docs": n_doc_ok,
            "no_clahe_full_match_pct": n_doc_pct,
            "headers": doc_header_comparison,
        },
        "total_rows": len(clahe_df),
        "mismatch_rows": len(mismatches),
        "mismatches": mismatches,
        "total_rows_no_clahe": len(no_clahe_df),
        "mismatch_rows_no_clahe": len(mismatches_no_clahe),
        "mismatches_no_clahe": mismatches_no_clahe,
        "timing": {
            "clahe": t_clahe,
            "no_clahe": t_no_clahe,
            "diff_sec": diff_sec,
            "faster_pct": faster_pct,
        },
    }


@app.get("/api/route-analysis")
async def get_route_analysis(
    request: Request,
    bulan: str = Query(default="ALL"),
    kategori_rute: str = Query(default="ALL"),
    armada: str = Query(default="ALL"),
    scope: str = Query(default="operational"),
):
    require_api_session(request, scope=scope)
    mode = _resolve_scope_mode(scope)
    run_dir = _ensure_mode_ready(mode)
    route_dir = run_dir / "route_analysis"
    norm_df = _load_csv(route_dir / "normalized_items.csv")
    pred_df = _load_csv(run_dir / "predictions.csv")

    if norm_df.empty:
        return {
            "scope": scope,
            "mode": mode,
            "filters": {"bulan": [], "kategori_rute": [], "armada": []},
            "kpis": {},
            "kpi_reconciliation": {},
            "items": [],
            "filtered_items": [],
            "review_queue": [],
            "by_route": [],
            "by_armada": [],
            "by_service": [],
            "by_month": [],
            "matrix": {"columns": [], "rows": []},
        }

    kpi_reconciliation, _ = analyze_routes.compute_kpi_reconciliation(pred_df, norm_df)

    norm_df["total_num"] = pd.to_numeric(norm_df["total_num"], errors="coerce").fillna(0.0)
    norm_df["jumlah_unit"] = pd.to_numeric(norm_df["jumlah_unit"], errors="coerce").fillna(0).astype(int)
    norm_df["durasi_hari"] = pd.to_numeric(norm_df["durasi_hari"], errors="coerce").fillna(0).astype(int)

    transport_all = norm_df[norm_df["is_transport"].str.lower() == "true"].copy()
    filter_options = {
        "bulan": sorted((b for b in transport_all["bulan"].unique() if b), key=_month_sort_key),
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

    by_month_df = (
        filtered.groupby("bulan", as_index=False)
        .agg(
            frekuensi=("filename", "count"),
            unit=("jumlah_unit", "sum"),
            pendapatan=("total_num", "sum"),
        )
    )
    by_month_df["_ord"] = by_month_df["bulan"].map(_month_sort_key)
    by_month = by_month_df.sort_values("_ord").drop(columns=["_ord"]).to_dict(orient="records")

    matrix_cols = []
    matrix_rows = []
    if not filtered.empty:
        ct = pd.crosstab(filtered["armada"], filtered["kategori_rute"], margins=True, margins_name="TOTAL")
        matrix_cols = ["armada"] + [str(c) for c in ct.columns]
        for _, r in ct.reset_index().iterrows():
            matrix_rows.append({str(k): (int(v) if k != "armada" else str(v)) for k, v in r.items()})

    review_df = norm_df[norm_df["perlu_review"].str.lower() == "true"]
    filtered_transport_rev = float(filtered["total_num"].sum())

    kpis = {
        "total_invoices": int(filtered["filename"].nunique()),
        "total_items": int(len(filtered)),
        "total_units": int(filtered["jumlah_unit"].sum()),
        # KPI Resmi 2: Pendapatan Jasa Transportasi (terfilter sesuai pilihan pengguna)
        "total_revenue": filtered_transport_rev,
        "kpi_pendapatan_jasa_transportasi": filtered_transport_rev,
        "unfiltered_kpi_total_tagihan_faktur": kpi_reconciliation.get("kpi_total_tagihan_faktur", 0.0),
        "unfiltered_kpi_pendapatan_jasa_transportasi": kpi_reconciliation.get(
            "kpi_pendapatan_jasa_transportasi", 0.0
        ),
    }

    return {
        "scope": scope,
        "mode": mode,
        "filters": filter_options,
        "kpis": kpis,
        "kpi_reconciliation": kpi_reconciliation,
        "items": norm_df.to_dict(orient="records"),
        "filtered_items": filtered.to_dict(orient="records"),
        "review_queue": review_df.to_dict(orient="records"),
        "by_route": by_route,
        "by_armada": by_armada,
        "by_service": by_service,
        "by_month": by_month,
        "matrix": {"columns": matrix_cols, "rows": matrix_rows},
    }


def _compute_eda_data(scope: str = "operational") -> dict:
    mode = _resolve_scope_mode(scope)
    run_dir = _ensure_mode_ready(mode)
    route_dir = run_dir / "route_analysis"
    norm_df = _load_csv(route_dir / "normalized_items.csv")
    pred_df = _load_csv(run_dir / "predictions.csv")

    if norm_df.empty:
        return {
            "scope": scope,
            "mode": mode,
            "summary": {},
            "items_per_doc": [],
            "status_breakdown": [],
            "attribute_completeness": [],
            "duration_dist": [],
            "value_dist": [],
            "tariff_by_category": [],
            "descriptive_stats": [],
        }

    kpi_reconciliation, _ = analyze_routes.compute_kpi_reconciliation(pred_df, norm_df)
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
        "kpi_total_tagihan_faktur": kpi_reconciliation.get("kpi_total_tagihan_faktur", 0.0),
        "kpi_pendapatan_jasa_transportasi": kpi_reconciliation.get("kpi_pendapatan_jasa_transportasi", 0.0),
    }

    per_doc_counts = norm_df.groupby("filename").size().value_counts().sort_index()
    items_per_doc = [
        {"label": f"{int(k)} Item", "jumlah_item": int(k), "jumlah_nota": int(v)}
        for k, v in per_doc_counts.items()
    ]

    status_breakdown = [
        {"status": "Valid Otomatis (Perjalanan)", "jumlah": auto_valid_count},
        {"status": "Dikoreksi Manual", "jumlah": manual_fixed_count},
        {"status": "Perlu Review", "jumlah": review_count},
        {"status": "Non-Perjalanan", "jumlah": non_transport_count},
    ]

    dur_counts = trans_df["durasi_hari"].value_counts().sort_index()
    duration_dist = [
        {"label": f"{int(k)} Hari", "durasi_hari": int(k), "jumlah_item": int(v)}
        for k, v in dur_counts.items()
    ]

    # Kelengkapan atribut ekstraksi (pred_df + jenis_layanan tertulis)
    completeness_fields = [
        ("customer", "Pelanggan (Customer)"),
        ("keterangan", "Keterangan Item"),
        ("total", "Total Item"),
        ("grand_total", "Grand Total Faktur"),
        ("invoice_date", "Tanggal Invoice"),
        ("harga_per_unit", "Harga per Unit"),
        ("jml", "Jumlah Unit (Jml)"),
        ("dp", "DP / Uang Muka"),
        ("sisa", "Sisa Tagihan"),
        ("potongan", "Potongan / Diskon"),
        ("invoice_id", "Nomor Invoice (Invoice ID)"),
    ]
    attribute_completeness = []
    pred_tot = int(len(pred_df))
    for fkey, flabel in completeness_fields:
        if not pred_df.empty and fkey in pred_df.columns:
            filled = int((pred_df[fkey].astype(str).str.strip() != "").sum())
            pct = round((filled / pred_tot) * 100, 1) if pred_tot else 0.0
        else:
            filled = 0
            pct = 0.0
        attribute_completeness.append(
            {"field": fkey, "label": flabel, "filled": filled, "total": pred_tot, "pct": pct}
        )
    attribute_completeness.append(
        {
            "field": "jenis_layanan",
            "label": "Jenis Layanan Tertulis",
            "filled": valid_service_count,
            "total": transport_count,
            "pct": round((valid_service_count / transport_count) * 100, 1) if transport_count else 0.0,
        }
    )
    attribute_completeness.sort(key=lambda x: (-x["pct"], x["label"]))

    # Distribusi nilai item perjalanan (histogram 6 interval)
    val_bins = [0, 1_000_000, 2_000_000, 3_000_000, 5_000_000, 10_000_000, float("inf")]
    val_labels = ["< Rp 1 Jt", "Rp 1 - <2 Jt", "Rp 2 - <3 Jt", "Rp 3 - <5 Jt", "Rp 5 - <10 Jt", ">= Rp 10 Jt"]
    if not trans_df.empty:
        binned = pd.cut(trans_df["total_num"], bins=val_bins, labels=val_labels, right=False)
        v_counts = binned.value_counts().reindex(val_labels, fill_value=0)
        value_dist = [{"label": lbl, "jumlah_item": int(v_counts[lbl])} for lbl in val_labels]
    else:
        value_dist = [{"label": lbl, "jumlah_item": 0} for lbl in val_labels]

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
        "scope": scope,
        "mode": mode,
        "summary": summary,
        "items_per_doc": items_per_doc,
        "status_breakdown": status_breakdown,
        "attribute_completeness": attribute_completeness,
        "duration_dist": duration_dist,
        "value_dist": value_dist,
        "tariff_by_category": tariff_by_category,
        "descriptive_stats": descriptive_stats,
    }


@app.get("/api/eda")
async def get_eda(request: Request, scope: str = Query(default="operational")):
    require_api_session(request, allowed_roles=("akademik",), scope=scope)
    return _compute_eda_data(scope=scope)


@app.get("/api/download/{report_name}")
async def download_report(request: Request, report_name: str, scope: str = Query(default="operational")):
    sess = require_api_session(request, scope=scope)
    if report_name == "predictions.csv" and sess["role"] != "akademik":
        raise HTTPException(status_code=403, detail="File mentah OCR hanya untuk peran Akademik.")
    mode = _resolve_scope_mode(scope)
    run_dir = _ensure_mode_ready(mode)
    route_dir = run_dir / "route_analysis"
    allowed = {
        "normalized_items.csv": route_dir / "normalized_items.csv",
        "review_queue.csv": route_dir / "review_queue.csv",
        "summary_rute.csv": route_dir / "summary_rute.csv",
        "summary_armada.csv": route_dir / "summary_armada.csv",
        "summary_layanan.csv": route_dir / "summary_layanan.csv",
        "matrix_armada_rute.csv": route_dir / "matrix_armada_rute.csv",
        "summary_rekonsiliasi_kpi.csv": route_dir / "summary_rekonsiliasi_kpi.csv",
        "predictions.csv": run_dir / "predictions.csv",
    }
    target = allowed.get(report_name)
    if not target or not target.exists():
        raise HTTPException(status_code=404, detail="File laporan tidak ditemukan.")
    return FileResponse(target, filename=report_name, media_type="text/csv")


@app.post("/api/review/update")
async def update_review_item(
    request: Request,
    payload: ReviewUpdatePayload,
    scope: str = Query(default="operational"),
):
    """Simpan koreksi sebagai override di ruang operasional/sandbox (mode riset dikunci)."""
    require_api_session(request, require_operational_write=True, scope=scope)
    mode = _resolve_scope_mode(scope)
    if mode in dataset_registry.RESEARCH_MODES:
        raise HTTPException(
            status_code=403,
            detail="Dataset resmi penelitian bersifat read-only; koreksi manual hanya diizinkan pada mode operasional.",
        )

    run_dir = _ensure_mode_ready(mode)
    norm_path = run_dir / "route_analysis" / "normalized_items.csv"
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
    analyze_routes.save_override(analyze_routes.paths_for(mode)["overrides"], record)
    await asyncio.to_thread(analyze_routes.rebuild, mode)
    return {
        "status": "ok",
        "scope": scope,
        "mode": mode,
        "message": f"Berhasil memperbarui {payload.filename} (item #{payload.item_no}) di ruang {mode}.",
    }


class DictionaryItemPayload(BaseModel):
    kind: str  # "armada" | "location_alias" | "luar_kota"
    value: str
    target: str = ""


@app.get("/api/dictionary")
async def get_dictionary(request: Request, scope: str = Query(default="operational")):
    require_api_session(request, allowed_roles=("mitra", "akademik"), scope=scope)
    mode = _resolve_scope_mode(scope)
    _ensure_mode_ready(mode)
    custom = analyze_routes.load_custom_dictionary(mode)
    default_armada = [label for _, label in analyze_routes.ARMADA_PATTERNS]
    return {
        "scope": scope,
        "mode": mode,
        "defaults": {
            "armada": default_armada,
            "luar_kota": list(analyze_routes.DEFAULT_LUAR_KOTA),
        },
        "custom": custom,
    }


@app.post("/api/dictionary")
async def add_dictionary_item(
    request: Request,
    payload: DictionaryItemPayload,
    scope: str = Query(default="operational"),
):
    require_api_session(request, require_operational_write=True, scope=scope)
    mode = _resolve_scope_mode(scope)
    if mode in dataset_registry.RESEARCH_MODES:
        raise HTTPException(
            status_code=403,
            detail="Kamus penelitian bersifat deterministik (read-only). Gunakan scope operational.",
        )
    run_dir = _ensure_mode_ready(mode)

    kind = payload.kind.strip().lower()
    val = re.sub(r"\s+", " ", payload.value.strip().upper())
    tgt = re.sub(r"\s+", " ", payload.target.strip().upper())
    if not val:
        raise HTTPException(status_code=400, detail="Nilai tidak boleh kosong.")

    data = analyze_routes.load_custom_dictionary(mode)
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

    saved = analyze_routes.save_custom_dictionary(data, mode=mode)
    if (run_dir / "predictions.csv").exists():
        await asyncio.to_thread(analyze_routes.rebuild, mode)
    return {
        "status": "ok",
        "scope": scope,
        "mode": mode,
        "custom": saved,
        "message": "Kamus operasional berhasil ditambahkan dan data normalisasi diperbarui.",
    }


@app.delete("/api/dictionary")
async def delete_dictionary_item(
    request: Request,
    payload: DictionaryItemPayload,
    scope: str = Query(default="operational"),
):
    require_api_session(request, require_operational_write=True, scope=scope)
    mode = _resolve_scope_mode(scope)
    if mode in dataset_registry.RESEARCH_MODES:
        raise HTTPException(
            status_code=403,
            detail="Kamus penelitian bersifat deterministik (read-only). Gunakan scope operational.",
        )
    run_dir = _ensure_mode_ready(mode)

    kind = payload.kind.strip().lower()
    val = re.sub(r"\s+", " ", payload.value.strip().upper())
    data = analyze_routes.load_custom_dictionary(mode)
    if kind == "armada":
        data["armada"] = [x for x in data["armada"] if x != val]
    elif kind == "luar_kota":
        data["luar_kota"] = [x for x in data["luar_kota"] if x != val]
    elif kind == "location_alias":
        data["location_aliases"].pop(val, None)
    else:
        raise HTTPException(status_code=400, detail="Jenis kamus tidak dikenal.")

    saved = analyze_routes.save_custom_dictionary(data, mode=mode)
    if (run_dir / "predictions.csv").exists():
        await asyncio.to_thread(analyze_routes.rebuild, mode)
    return {
        "status": "ok",
        "scope": scope,
        "mode": mode,
        "custom": saved,
        "message": "Entri kamus dihapus dan data normalisasi diperbarui.",
    }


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
async def create_manual_invoice(
    request: Request,
    payload: ManualInvoicePayload,
    is_test: bool = Query(default=False),
):
    """Buat invoice baru dari web ke ruang `operational` (atau `sandbox` bila `is_test=True`)."""
    require_api_session(request, require_operational_write=True)
    target_mode = "sandbox" if is_test else "operational"
    origin_tag = "sandbox_test" if is_test else "manual_web"
    run_dir = _ensure_mode_ready(target_mode)

    customer = payload.customer.strip().upper()
    inv_date = payload.invoice_date.strip().upper()
    if not customer:
        raise HTTPException(status_code=400, detail="Nama pelanggan tidak boleh kosong.")
    if not inv_date:
        raise HTTPException(status_code=400, detail="Tanggal invoice tidak boleh kosong.")
    if not payload.items:
        raise HTTPException(status_code=400, detail="Minimal harus ada 1 item invoice.")

    json_dir = run_dir / "pred_json"
    json_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    prefix = "inv_test_manual" if is_test else "inv_manual"
    stem = f"{prefix}_{ts}"
    counter = 1
    while (json_dir / f"{stem}.json").exists():
        stem = f"{prefix}_{ts}_{counter}"
        counter += 1
    filename = f"{stem}.manual"

    invoice_number, created_at = _allocate_invoice_number(run_dir)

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
        f"NO INVOICE: {invoice_number}",
    ]
    for idx, bi in enumerate(built_items, start=1):
        raw_lines.append(f"{idx}. {bi['keterangan']} | {bi['jml']} | {bi['harga_per_unit']} | {bi['total']}")
    raw_lines.append(f"GRAND TOTAL: {grand_total_str}")
    if payload.notes.strip():
        raw_lines.append(f"NOTES: {payload.notes.strip()}")

    doc_json = {
        "invoice_id": invoice_number,
        "invoice_number": invoice_number,
        "customer": customer,
        "invoice_date": inv_date,
        "items": built_items,
        "potongan": potongan_str,
        "dp": dp_str,
        "grand_total": grand_total_str,
        "sisa": sisa_str,
        "_meta": {
            "filename": filename,
            "invoice_number": invoice_number,
            "created_at": created_at,
            "original_filename": "",
            "source": "manual_web",
            "dataset_origin": origin_tag,
            "use_preprocessing": False,
            "ocr_seconds": 0.0,
            "parse_ms": 0.0,
            "warning_count": 0,
        },
        "raw_text": "\n".join(raw_lines),
    }
    (json_dir / f"{stem}.json").write_text(json.dumps(doc_json, ensure_ascii=False, indent=4), encoding="utf-8")

    pred_csv = run_dir / "predictions.csv"
    columns = [
        "filename", "item_no", "use_preprocessing", "invoice_id", "customer",
        "invoice_date", "keterangan", "jml", "harga_per_unit", "total",
        "potongan", "dp", "grand_total", "sisa", "ocr_seconds", "parse_ms", "warnings",
        "dataset_origin", "source",
    ]
    new_rows = [
        {
            "filename": filename,
            "item_no": str(idx),
            "use_preprocessing": "False",
            "invoice_id": invoice_number,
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
            "dataset_origin": origin_tag,
            "source": "manual_web",
        }
        for idx, bi in enumerate(built_items, start=1)
    ]

    if pred_csv.exists():
        existing_df = pd.read_csv(pred_csv, dtype=str).fillna("")
        out_df = pd.concat([existing_df, pd.DataFrame(new_rows)], ignore_index=True)
    else:
        out_df = pd.DataFrame(new_rows, columns=columns)
    out_df.to_csv(pred_csv, index=False, encoding="utf-8-sig")

    await asyncio.to_thread(analyze_routes.rebuild, target_mode)

    return {
        "status": "ok",
        "mode": target_mode,
        "dataset_origin": origin_tag,
        "stem": stem,
        "filename": filename,
        "invoice_number": invoice_number,
        "created_at": created_at,
        "source": "manual_web",
        "original_filename": "",
        "item_count": len(built_items),
        "grand_total": grand_total_str,
        "message": f"Invoice {invoice_number} ({len(built_items)} item, {grand_total_str}) disimpan ke ruang {target_mode}.",
    }


def _find_ocr_python() -> str:
    """Cari interpreter Python yang memiliki PaddleOCR."""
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
async def upload_and_process_invoice(
    request: Request,
    filename: str = Query(...),
    use_clahe: bool = Query(default=True),
    is_test: bool = Query(default=False),
):
    """Terima gambar mentah (raw body), simpan ke ruang operasional/sandbox (bukan `images/` riset), lalu proses OCR."""
    require_api_session(request, require_operational_write=True)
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

    target_mode = "sandbox" if is_test else "operational"
    _ensure_mode_ready(target_mode)
    write_img_dir = dataset_registry.get_images_write_dir(target_mode)
    write_img_dir.mkdir(parents=True, exist_ok=True)
    run_json_dir = dataset_registry.get_run_dir(target_mode) / "pred_json"

    safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(orig_name).stem).strip("_") or "invoice_baru"
    # Cegah tabrakan nama dengan 31 dokumen arsip resmi penelitian
    if dataset_registry.is_official_research_stem(safe_stem):
        safe_stem = f"{safe_stem}_upload"

    candidate_stem = safe_stem
    counter = 1
    while (
        (write_img_dir / f"{candidate_stem}{ext}").exists()
        or (run_json_dir / f"{candidate_stem}.json").exists()
        or dataset_registry.is_official_research_stem(candidate_stem)
    ):
        candidate_stem = f"{safe_stem}_{counter}"
        counter += 1

    target_path = write_img_dir / f"{candidate_stem}{ext}"
    target_path.write_bytes(content)

    try:
        ocr_python = await asyncio.to_thread(_find_ocr_python)
    except RuntimeError as exc:
        target_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    script_path = SCRIPTS_DIR / "process_single_invoice.py"
    cmd = [
        ocr_python,
        str(script_path),
        "--image",
        str(target_path),
        "--skip-rebuild",
        "--save-dir-mode",
        target_mode,
    ]
    if not use_clahe:
        cmd.append("--no-clahe")

    proc = await asyncio.to_thread(
        subprocess.run,
        cmd,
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

    run_dir = dataset_registry.get_run_dir(target_mode)
    invoice_number, created_at = _allocate_invoice_number(run_dir)
    doc_json_path = run_dir / "pred_json" / f"{candidate_stem}.json"
    if doc_json_path.exists():
        saved_payload = json.loads(doc_json_path.read_text(encoding="utf-8"))
        saved_payload["invoice_number"] = invoice_number
        saved_meta = saved_payload.setdefault("_meta", {})
        saved_meta["invoice_number"] = invoice_number
        saved_meta["created_at"] = created_at
        saved_meta["original_filename"] = orig_name
        saved_meta.setdefault("source", "ocr")
        doc_json_path.write_text(json.dumps(saved_payload, ensure_ascii=False, indent=4), encoding="utf-8")

    result_payload["invoice_number"] = invoice_number
    result_payload["created_at"] = created_at
    result_payload["original_filename"] = orig_name
    result_payload["source"] = "ocr"

    await asyncio.to_thread(analyze_routes.rebuild, target_mode)
    return {"status": "ok", "mode": target_mode, "result": result_payload}
