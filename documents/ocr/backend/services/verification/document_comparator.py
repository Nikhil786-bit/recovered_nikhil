"""Conservative row-level item comparison across shipment documents."""

import re
from decimal import Decimal, InvalidOperation


_COMPARE_FIELDS = (
    "item_name", "description", "quantity", "uom", "unit_price", "amount", "currency",
)
_NUMERIC_FIELDS = {"quantity", "unit_price", "amount"}


def _key(row):
    values = row.get("values", {})
    for field in ("part_number", "order_number"):
        value = re.sub(r"[^A-Z0-9]+", "", str(values.get(field, "")).upper())
        if value:
            return f"{field}:{value}"
    return ""


def _normalize(field, value):
    normalized = re.sub(r"\s+", " ", str(value or "")).strip().casefold()
    if field in _NUMERIC_FIELDS and normalized:
        try:
            return str(Decimal(normalized.replace(",", "")).normalize())
        except (InvalidOperation, ValueError):
            pass
    return normalized


def compare_item_rows(documents):
    keyed = {}
    unkeyed = []
    for document in documents:
        name = document.get("name", "")
        role = document.get("role", "")
        document_id = document.get("id", name)
        available = document.get("status") in {
            "processed", "verified", "discrepancy", "needs_review",
        }
        occurrences = {}
        for row in document.get("items", []):
            if row.get("row_type") != "item":
                continue
            item_key = _key(row)
            if not item_key:
                unkeyed.append({
                    "document_name": name,
                    "role": role,
                    "page": row.get("page"),
                    "row_index": row.get("row_index"),
                    "values": row.get("values", {}),
                    "status": "MANUAL_REVIEW",
                    "reason": "No stable part/order identifier; positional matching is unsafe.",
                })
                continue
            occurrence = occurrences.get(item_key, 0)
            occurrences[item_key] = occurrence + 1
            stable_key = f"{item_key}#{occurrence + 1}"
            keyed.setdefault(stable_key, {})[document_id] = {
                "document_name": name,
                "role": role,
                "page": row.get("page"),
                "values": row.get("values", {}),
                "available": available,
            }

    comparisons = []
    for item_key, item_documents in sorted(keyed.items()):
        for field in _COMPARE_FIELDS:
            entries = []
            for document in documents:
                entry = item_documents.get(document.get("id", document.get("name", "")))
                document_available = document.get("status") in {
                    "processed", "verified", "discrepancy", "needs_review",
                }
                value = str((entry or {}).get("values", {}).get(field) or "").strip()
                entries.append({
                    "document_name": document.get("name", ""),
                    "role": document.get("role", ""),
                    "value": value,
                    "status": (
                        "NOT_AVAILABLE" if not document_available
                        else "FOUND" if value
                        else "MISSING"
                    ),
                })
            present = [entry for entry in entries if entry["value"]]
            normalized = {
                _normalize(field, entry["value"])
                for entry in present
            }
            if not present:
                status = "NOT_AVAILABLE"
            elif len(normalized) > 1:
                status = "MISMATCH"
            elif any(entry["status"] == "MISSING" for entry in entries):
                status = "MISSING"
            elif any(entry["status"] == "NOT_AVAILABLE" for entry in entries):
                status = "NOT_AVAILABLE"
            elif len(present) == 1:
                status = "MANUAL_REVIEW"
            else:
                status = "MATCH"
            numeric_values = []
            if field in _NUMERIC_FIELDS:
                try:
                    numeric_values = [
                        Decimal(entry["value"].replace(",", ""))
                        for entry in present
                    ]
                except (InvalidOperation, ValueError):
                    numeric_values = []
            comparisons.append({
                "item_key": item_key,
                "field_name": field,
                "status": status,
                "documents": entries,
                "difference": (
                    str(max(numeric_values) - min(numeric_values))
                    if len(numeric_values) > 1
                    else None
                ),
            })
    return {"comparisons": comparisons, "unkeyed_rows": unkeyed}
