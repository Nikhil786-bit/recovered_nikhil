"""Application configuration for ARGUS – AI-Based Document Verification backend."""

import os
from pathlib import Path

# Official project branding
COMPANY_NAME = "ARGUS"
APP_NAME = "AI-Based Document Verification"
APP_TITLE = "ARGUS – AI-Based Document Verification"
TAGLINE = "Intelligent Document Extraction, Cross-Verification & Automation"

# Directory layout
BACKEND_DIR = Path(__file__).resolve().parent
OCR_ROOT = BACKEND_DIR.parent  # documents/ocr

DATA_DIR = BACKEND_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
OCR_OUTPUT_DIR = DATA_DIR / "ocr"
REPORTS_DIR = DATA_DIR / "reports"
DB_PATH = DATA_DIR / "app.db"

for _d in (DATA_DIR, UPLOAD_DIR, OCR_OUTPUT_DIR, REPORTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# Database (SQLite by default; set DATABASE_URL for PostgreSQL later)
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}")

# Existing OCR JSON roots (primary + fallback copy)
OCR_JSON_ROOT = Path(
    os.getenv("OCR_JSON_ROOT", str(OCR_ROOT / "output_pagewise"))
)
OCR_JSON_ROOT_ALT = OCR_ROOT / "output_pagewise_json" / "output_pagewise"

# OCR settings
OCR_PIPELINE_VERSION = os.getenv("OCR_PIPELINE_VERSION", "v1.8")
OCR_DPI = int(os.getenv("OCR_DPI", "200"))
OCR_DEVICE = os.getenv("OCR_DEVICE", "gpu:0")

# Optional preprocessing stages. All enabled by default for maximum accuracy;
# set the env var to "0" to disable any of them for speed.
OCR_USE_ORIENTATION = os.getenv("OCR_USE_ORIENTATION", "1") == "1"
OCR_USE_UNWARPING = os.getenv("OCR_USE_UNWARPING", "1") == "1"
OCR_USE_SEAL = os.getenv("OCR_USE_SEAL", "1") == "1"


def _ocr_int_env(name):
    value = os.getenv(name)
    try:
        return int(value) if value else None
    except ValueError:
        return None


# Optional VL generation caps (None = model default). Lower OCR_MAX_PIXELS
# speeds up vision encoding; OCR_MAX_NEW_TOKENS bounds the output length.
OCR_MAX_NEW_TOKENS = _ocr_int_env("OCR_MAX_NEW_TOKENS")
OCR_MAX_PIXELS = _ocr_int_env("OCR_MAX_PIXELS")

# Import existing output_pagewise documents into the database on first start
SEED_EXISTING = os.getenv("SEED_EXISTING", "1") == "1"

# Countries supported by the existing pipeline
COUNTRIES = ["China", "Hong Kong", "Indonesia", "Japan", "Thailand"]

# Workflow document roles
ROLE_COMMERCIAL_INVOICE = "commercial_invoice"
ROLE_BILL_OF_EXPORT = "bill_of_export"
ROLE_CUSTOMS_DOCUMENT = "customs_document"
ROLE_OTHER = "other"

ROLE_LABELS = {
    ROLE_COMMERCIAL_INVOICE: "Commercial Invoice",
    ROLE_BILL_OF_EXPORT: "Bill of Export",
    ROLE_CUSTOMS_DOCUMENT: "Customs Document / Bill of Entry",
    ROLE_OTHER: "Other",
}

# Static profile shown in the frontend header/sidebar (no auth in v1)
STATIC_USER = {
    "name": "Demo User",
    "role": "Document Controller",
    "company": COMPANY_NAME,
    "customer": APP_NAME,
    "initials": "DU",
}
