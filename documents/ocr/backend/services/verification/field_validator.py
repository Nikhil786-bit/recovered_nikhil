"""Field-level evidence checks that never silently correct OCR values."""

import re


def _canonical(value):
    return re.sub(r"[^A-Z0-9]+", "", str(value or "").upper())


def validate_fields_against_text(fields, reference_text):
    normalized_reference = _canonical(reference_text)
    results = []
    for name, value in fields.items():
        extracted = str(value or "").strip()
        if not extracted:
            status = "MISSING"
            evidence = ""
        elif not normalized_reference:
            status = "NOT_AVAILABLE"
            evidence = ""
        elif _canonical(extracted) and _canonical(extracted) in normalized_reference:
            status = "MANUAL_REVIEW"
            evidence = "Exact normalized value occurs in selectable PDF text; not proof of correctness."
        else:
            status = "MANUAL_REVIEW"
            evidence = "Value not found in selectable PDF text; inspect original page."
        results.append({
            "field_name": name,
            "extracted_value": extracted,
            "status": status,
            "evidence": evidence,
        })
    return results
