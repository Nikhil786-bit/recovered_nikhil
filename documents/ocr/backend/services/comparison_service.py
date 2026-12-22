"""Document-type-aware cross-document comparison.

Rules:
- Each field has expected document roles (Commercial Invoice, Bill of Export,
  Customs Document / Bill of Entry).
- A field is NOT_APPLICABLE when none of the uploaded docs are expected to have it.
- Expected doc missing the value -> MISSING.
- Values differ (after normalization) -> MISMATCH.
- All expected docs present with equal values -> MATCH.
- Only one source found but multiple expected docs uploaded -> NEEDS_REVIEW.
"""

import json
import re
from datetime import datetime

from .. import config
from . import extraction_service as es

COMPARISON_FIELDS = list(es.FIELD_KEYS)

COMMON_FIELDS = {
    config.ROLE_COMMERCIAL_INVOICE,
    config.ROLE_BILL_OF_EXPORT,
    config.ROLE_CUSTOMS_DOCUMENT,
}

FIELD_EXPECTED_ROLES = {
    "invoice_number": set(COMMON_FIELDS),
    "invoice_date": set(COMMON_FIELDS),
    "invoice_value": {
        config.ROLE_COMMERCIAL_INVOICE,
        config.ROLE_CUSTOMS_DOCUMENT,
    },
    "currency": {
        config.ROLE_COMMERCIAL_INVOICE,
        config.ROLE_CUSTOMS_DOCUMENT,
    },
    "assessment_value": {config.ROLE_CUSTOMS_DOCUMENT},
    "duty_amount": {config.ROLE_CUSTOMS_DOCUMENT},
    "item_name": set(COMMON_FIELDS),
    "item_description": set(COMMON_FIELDS),
    "item_quantity": set(COMMON_FIELDS),
}

NUMERIC_FIELDS = {
    "invoice_value",
    "assessment_value",
    "duty_amount",
    "item_quantity",
}
DATE_FIELDS = {"invoice_date"}

ISSUE_STATUSES = {"MISMATCH", "MISSING", "NEEDS_REVIEW"}


def parse_date(value):
    v = re.sub(r"\s+", " ", str(value or "").replace(",", " ")).strip()
    if not v:
        return ""
    for fmt in (
        "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y",
        "%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y",
        "%d-%b-%Y", "%d-%b-%y", "%d %b %y", "%d-%B-%y",
        "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%y", "%d-%m-%y",
    ):
        try:
            return datetime.strptime(v, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", v)
    if m:
        d, mo, y = m.groups()
        if len(y) == 2:
            y = "20" + y
        try:
            return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
        except ValueError:
            pass
    return ""


def normalize_value(field, value):
    v = re.sub(r"\s+", " ", str(value or "")).strip()
    if not v:
        return ""
    if field in NUMERIC_FIELDS:
        cleaned = v.replace(",", "").replace(" ", "")
        m = re.search(r"-?\d+(?:\.\d+)?", cleaned)
        if m:
            try:
                num = f"{float(m.group(0)):.4f}".rstrip("0").rstrip(".")
                return num or "0"
            except ValueError:
                pass
        return v.upper()
    if field in DATE_FIELDS:
        iso = parse_date(v)
        if iso:
            return iso
    return v.upper()


def values_equal(field, a, b):
    na, nb = normalize_value(field, a), normalize_value(field, b)
    if na == nb:
        return True
    if field in ("item_name", "item_description"):
        ca = re.sub(r"[^A-Z0-9 ]", " ", na)
        cb = re.sub(r"[^A-Z0-9 ]", " ", nb)
        ca = re.sub(r"\s+", " ", ca).strip()
        cb = re.sub(r"\s+", " ", cb).strip()
        if ca and cb and (ca in cb or cb in ca):
            return True
    return False


def compare_group(docs):
    """Compare fields across a group of documents.

    docs: list of {id, name, role, values: {field: value}}
    Returns a list of comparison row dicts.
    """
    rows = []

    for field in COMPARISON_FIELDS:
        expected = FIELD_EXPECTED_ROLES[field]
        applicable = [d for d in docs if d.get("role") in expected]

        doc_entries = []
        found_vals = []
        missing_expected = []

        for d in docs:
            val = str((d.get("values") or {}).get(field, "") or "").strip()
            role = d.get("role", config.ROLE_OTHER)

            if role not in expected:
                st = "NOT_APPLICABLE"
            elif val:
                st = "FOUND"
                found_vals.append((d, val))
            else:
                st = "MISSING"
                missing_expected.append(d)

            doc_entries.append({
                "document_id": d.get("id"),
                "document_name": d.get("name", ""),
                "role": role,
                "value": val,
                "status": st,
            })

        if not applicable:
            status = "NOT_APPLICABLE"
        elif not found_vals:
            status = "MISSING"
        else:
            mismatch = False
            for i in range(len(found_vals)):
                for j in range(i + 1, len(found_vals)):
                    if not values_equal(field, found_vals[i][1], found_vals[j][1]):
                        mismatch = True
                        break
                if mismatch:
                    break
            if mismatch:
                status = "MISMATCH"
            elif missing_expected:
                status = "MISSING"
            elif len(found_vals) >= 2:
                status = "MATCH"
            else:
                expected_uploaded = {d.get("role") for d in applicable}
                if expected == expected_uploaded:
                    # single-source field (e.g. duty only in customs doc)
                    status = "MATCH"
                else:
                    status = "NEEDS_REVIEW"

        rows.append({
            "field_name": field,
            "status": status,
            "source_count": len(found_vals),
            "expected_roles": sorted(expected),
            "values": [
                {
                    "document_id": d.get("id"),
                    "document_name": d.get("name", ""),
                    "role": d.get("role", ""),
                    "value": val,
                }
                for d, val in found_vals
            ],
            "documents": doc_entries,
        })

    return rows


def compute_document_statuses(comparison_rows):
    """Return {document_id: 'verified'|'discrepancy'} based on comparison rows."""
    involved_issue = set()
    for row in comparison_rows:
        if row["status"] not in ISSUE_STATUSES:
            continue
        for entry in row.get("documents", []):
            if entry.get("status") in ("FOUND", "MISSING") and entry.get("document_id"):
                involved_issue.add(entry["document_id"])

    verified = set()
    for row in comparison_rows:
        for entry in row.get("documents", []):
            doc_id = entry.get("document_id")
            if doc_id and entry.get("status") in ("FOUND", "MISSING"):
                verified.add(doc_id)

    statuses = {}
    for doc_id in verified:
        statuses[doc_id] = "discrepancy" if doc_id in involved_issue else "verified"
    return statuses


def comparison_row_to_storage(row):
    return {
        "field_name": row["field_name"],
        "status": row["status"],
        "source_count": row["source_count"],
        "values_json": json.dumps(row.get("values", []), ensure_ascii=False),
        "documents_json": json.dumps(row.get("documents", []), ensure_ascii=False),
    }
