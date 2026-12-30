"""Extraction service.

Reuses the existing `extract_fields.py` functions (no rewrite) and adds
role-aware document type resolution + Bill of Export detection.
"""

import re
import sys
from pathlib import Path

from .. import config
from .verification.complete_content import (
    extract_document_content,
    read_document_content,
)

# Make the existing extract_fields.py importable
if str(config.OCR_ROOT) not in sys.path:
    sys.path.insert(0, str(config.OCR_ROOT))

import extract_fields as ef  # noqa: E402

# Field keys stored in DB / returned by the API
FIELD_KEYS = [
    "invoice_number",
    "invoice_date",
    "invoice_value",
    "currency",
    "assessment_value",
    "duty_amount",
    "item_name",
    "item_description",
    "item_quantity",
]

BILL_OF_EXPORT_KEYWORDS = [
    "bill of export",
    "shipping bill",
    "export declaration",
    "export goods declaration",
    "出口货物报关单",
    "中华人民共和国海关",
]


def detect_bill_of_export(text):
    low = str(text or "").lower()
    return any(k in low for k in BILL_OF_EXPORT_KEYWORDS)


def resolve_document_type(role, detected_type, text):
    """Resolve a role-aware document type. Uncertain -> Needs Review (never guess)."""
    tx = str(text or "").lower()
    detected = str(detected_type or "")

    if role == config.ROLE_BILL_OF_EXPORT:
        if detect_bill_of_export(tx):
            return "Bill of Export"
        return "Bill of Export (Needs Review)"

    if role == config.ROLE_COMMERCIAL_INVOICE:
        if ("commercial invoice" in tx or "invoice attached sheets" in tx
                or "invoice no" in tx or "invoice number" in tx
                or detected in ("Commercial Invoice", "Multi-Document")):
            return "Commercial Invoice"
        return "Commercial Invoice (Needs Review)"

    if role == config.ROLE_CUSTOMS_DOCUMENT:
        if (detected == "Bill of Entry" or "bill of entry" in tx
                or "indian customs" in tx or "part - iii - duties" in tx):
            return "Bill of Entry"
        if (detected == "HAWB" or "hawb" in tx or "house airway" in tx):
            return "Needs Review (HAWB not Customs Document)"
        return "Customs Document (Needs Review)"

    return detected or "Other / Needs Review"


def infer_role(document_type, text=""):
    """Map a detected document type to a workflow role (used for legacy sync)."""
    dt = str(document_type or "").lower()
    tx = str(text or "").lower()

    if "bill of export" in dt:
        return config.ROLE_BILL_OF_EXPORT
    if "bill of entry" in dt:
        return config.ROLE_CUSTOMS_DOCUMENT
    if "commercial invoice" in dt:
        return config.ROLE_COMMERCIAL_INVOICE
    if dt == "multi-document" and ("invoice" in tx or "commercial invoice" in tx):
        return config.ROLE_COMMERCIAL_INVOICE
    if "bill of export" in tx:
        return config.ROLE_BILL_OF_EXPORT
    return config.ROLE_OTHER


BOE_INVOICE_NO_REJECT = {
    "ITEMNO", "ITEM", "AMT", "INV", "CUR", "INVOICE", "NUMBER",
    "DATE", "NO", "VALUE", "DETAILS", "TOTAL",
}


def _fallback_invoice_number(text):
    """Pick a valid invoice number token near an INVOICE NO label."""
    for m in re.finditer(r"INVOICE\s*NO\.?", text, re.I):
        window = text[m.end(): m.end() + 140].upper()
        for tok in re.findall(r"[A-Z0-9][A-Z0-9/_-]{3,}", window):
            if tok in BOE_INVOICE_NO_REJECT or not any(c.isdigit() for c in tok):
                continue
            value = ef.valid_invoice_number(tok)
            if value:
                return value
    return ""


def _fallback_boe_item(text):
    """Parse Bill of Entry item line: S.NO CTH DESCRIPTION U.PRICE QUANTITY UQC AMOUNT."""
    pattern = re.compile(
        r"\b\d+\s+\d{6,8}\s+([A-Z0-9]+)\s+(.+?)\s+([\d.]+)\s+"
        r"([\d.,]+)\s+(PCS|KGS?|NOS?|SETS?|BOX(?:ES)?)\s+([\d.,]+)",
        re.I,
    )
    m = pattern.search(str(text or ""))
    if not m:
        return None
    desc = re.sub(r"\s+", " ", m.group(2)).strip()
    num = m.group(4).replace(",", "")
    name = desc.split("(")[0].strip()
    name = " ".join(name.split()[:4]).upper()
    return {
        "item_name": name,
        "item_description": desc,
        "item_quantity": num,
    }


def _improve_fields(record, role):
    """Conservative post-processing without modifying extract_fields.py."""
    text = record.get("raw_text", "")

    inv_no = str(record.get("invoice_number", "") or "")
    if (not inv_no or inv_no.upper() in BOE_INVOICE_NO_REJECT
            or not any(c.isdigit() for c in inv_no)):
        fallback = _fallback_invoice_number(text)
        if fallback:
            record["invoice_number"] = fallback

    item_name = str(record.get("item_name", "") or "")
    item_desc = str(record.get("item_description", "") or "")
    if (not item_desc or re.fullmatch(r"[\d.,]+", item_desc)
            or re.fullmatch(r"[\d.,]+", item_name)
            or item_name.upper() in {"PCS", "KGS", "KG", "NOS"}):
        fallback = _fallback_boe_item(text)
        if fallback:
            record.update(fallback)


def extract_record(folder, country, filename=None, role=None):
    """Extract a full record from a page-wise OCR folder using existing functions."""
    folder = Path(folder)
    if not folder.exists():
        return None

    # Reuse existing extraction pipeline
    record = ef.extract_document_record(country, folder)
    if not record:
        return None

    detected = record.get("document_type", "")
    text = record.get("raw_text", "")

    if role:
        record["document_type"] = resolve_document_type(role, detected, text)

    _improve_fields(record, role)

    content = read_document_content(folder)
    if content is None:
        content = extract_document_content(folder)
    record["raw_text"] = content.get("complete_text", record.get("raw_text", ""))
    record["pages"] = content.get("pages", [])
    record["tables"] = content.get("tables", [])
    record["items"] = content.get("items", [])
    record["image_refs"] = content.get("image_refs", [])
    manifest_path = Path(folder) / "image_manifest.json"
    if manifest_path.is_file():
        import json

        record["image_manifest"] = json.loads(manifest_path.read_text(encoding="utf-8"))

    if filename:
        record["document_name"] = Path(filename).stem

    record["detected_document_type"] = detected
    record["source_folder"] = str(folder)
    return record


def record_to_fields(record):
    return [
        {
            "field_name": key,
            "field_value": str(record.get(key, "") or "").strip(),
            "status": "FOUND" if str(record.get(key, "") or "").strip() else "MISSING",
        }
        for key in FIELD_KEYS
    ]


def fields_to_values(fields):
    return {f["field_name"]: f["field_value"] for f in fields}


def record_from_doc(doc):
    """Build an extract_fields-compatible record dict from a DB Document row.

    `doc.fields` must be loaded (relationship). raw_text is loaded from the
    stored OCR folder when available (used by the Excel Raw OCR Text sheet).
    """
    values = {f.field_name: f.field_value for f in doc.fields}
    raw_text = ""
    if doc.ocr_folder and Path(doc.ocr_folder).exists():
        try:
            pages = ef.load_document_pages(Path(doc.ocr_folder))
            raw_text = "\n".join(p.get("text", "") for p in pages)
        except Exception:
            raw_text = ""
    content = None
    image_manifest = None
    if doc.ocr_folder and Path(doc.ocr_folder).exists():
        content = read_document_content(doc.ocr_folder)
        if content is None:
            content = extract_document_content(
                doc.ocr_folder,
                pdf_path=(
                    doc.stored_path
                    if doc.stored_path and Path(doc.stored_path).is_file()
                    else None
                ),
                expected_page_count=doc.page_count,
            )
        if content:
            raw_text = content.get("complete_text", raw_text)
        manifest_path = Path(doc.ocr_folder) / "image_manifest.json"
        if manifest_path.is_file():
            import json

            image_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return {
        "country": doc.country,
        "document_name": doc.original_filename or f"document_{doc.id}",
        "document_type": doc.document_type,
        "invoice_number": values.get("invoice_number", doc.invoice_number or ""),
        "invoice_date": values.get("invoice_date", ""),
        "invoice_value": values.get("invoice_value", ""),
        "currency": values.get("currency", ""),
        "assessment_value": values.get("assessment_value", ""),
        "duty_amount": values.get("duty_amount", ""),
        "item_name": values.get("item_name", ""),
        "item_description": values.get("item_description", ""),
        "item_quantity": values.get("item_quantity", ""),
        "page_count": doc.page_count,
        "source_pages": doc.source_pages,
        "raw_text": raw_text,
        "pages": content.get("pages", []) if content else [],
        "tables": content.get("tables", []) if content else [],
        "items": content.get("items", []) if content else [],
        "image_refs": content.get("image_refs", []) if content else [],
        "image_manifest": image_manifest,
        "role": doc.role,
        "document_id": doc.id,
    }


def doc_payload_for_comparison(doc):
    """Compact document payload used by comparison_service."""
    values = {f.field_name: f.field_value for f in doc.fields}
    return {
        "id": doc.id,
        "name": doc.original_filename or f"document_{doc.id}",
        "role": doc.role,
        "document_type": doc.document_type,
        "values": values,
    }
