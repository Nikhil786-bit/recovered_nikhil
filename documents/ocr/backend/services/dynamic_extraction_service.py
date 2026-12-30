"""Dynamic field extraction from saved OCR content.

This service never invokes the GPU OCR pipeline. It reads the saved
`complete_content.json` sidecar (or recomputes it from the page JSONs that the
OCR pipeline already produced) and answers arbitrary field queries such as
"BE Date", "Invoice Number", "Invoice Value", or any custom field.

Each result includes the extracted value, the page number(s) where it was
found, and a short evidence snippet so a reviewer can verify the answer.
"""

import re
from pathlib import Path

from .verification.complete_content import (
    extract_document_content,
    read_document_content,
    write_document_content,
)

MAX_MATCHES = 20
EVIDENCE_RADIUS = 80

# Value patterns (kept in sync with extract_fields.py conventions).
_DATE_RE = (
    r"(?:\d{1,2}\s*[-./]\s*[A-Za-z]{3,9}\s*[-./, ]\s*\d{2,4}"
    r"|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}"
    r"|\d{4}[./-]\d{1,2}[./-]\d{1,2})"
)
_NUM_RE = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_CUR_RE = r"(?:USD|EUR|INR|JPY|CNY|RMB|HKD|THB|IDR|SGD|GBP|AUD|CAD|₹|\$|€|¥|£)"
# Identifier values: a letter-led code (e.g. INV-2026-00123, CNIN00298A) or a
# pure numeric run of 4+ digits (e.g. 9945158). Deliberately excludes short
# fragments such as "3.INV." or bare "1".
_ID_RE = r"(?:[A-Za-z]{1,8}[\s/._-]?\d[\dA-Za-z/._-]{2,}|\d{4,})"


def _normalize(value):
    """Lowercase, keep only letters/digits, collapse whitespace."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", str(value or "").lower())).strip()


def _field_kind(name):
    n = _normalize(name)
    if "date" in n:
        return "date"
    if "currency" in n or "cur" in n.split():
        return "currency"
    if any(
        k in n
        for k in (
            "number", "no", "code", "reference", "ref", "gstin", "iec",
            "challan", "mawb", "hawb", "hs code",
        )
    ):
        return "identifier"
    if any(
        k in n
        for k in (
            "value", "amount", "total", "price", "duty", "assessment",
            "quantity", "qty", "weight", "net", "gross", "measurement",
            "wt", "kg",
        )
    ):
        return "number"
    return "text"


# Specific aliases first; generic fallbacks are added per kind later.
_ALIASES = {
    "invoice number": ["invoice number", "invoice no", "inv no", "inv. no"],
    "invoice date": ["invoice date", "inv date", "date of invoice", "invoice dt"],
    "invoice value": ["invoice value", "total invoice value", "invoice total", "inv value"],
    "invoice amount": ["invoice amount", "inv amt", "inv.amt"],
    "amount": ["amount"],
    "grand total": ["grand total", "g total", "grand total (inr)"],
    "total": ["total"],
    "currency": ["currency", "cur", "curr"],
    "assessment value": ["assessment value", "assessable value", "ass value"],
    "duty amount": ["duty amount", "total duty", "customs duty"],
    "be number": ["be number", "be no", "bill of export no", "b/e no"],
    "be date": ["be date", "bill of export date", "b/e date"],
    "be type": ["be type", "bill of export type"],
    "port code": ["port code"],
    "iec br": ["iec/br", "iec", "iec no", "br no"],
    "gstin type": ["gstin/type", "gstin", "gst no", "gstin no"],
    "cb code": ["cb code", "cb no"],
    "ad code": ["ad code", "ad no"],
    "challan number": ["challan number", "challan no"],
    "port of loading": ["port of loading", "loading port", "pol"],
    "mawb number": ["mawb number", "mawb no", "master awb", "mawb"],
    "hawb number": ["hawb number", "hawb no", "house awb", "hawb"],
    "package": ["package", "pkg", "packages", "no of packages"],
    "number of boxes": ["number of boxes", "no of boxes", "boxes"],
    "country of origin": ["country of origin", "origin country"],
    "g wt kgs": ["g wt kgs", "g wt", "gwt", "g. wt", "g.wt", "g wt (kgs)"],
    "net weight": ["net weight", "net wt", "n wt", "n.wt"],
    "gross weight": [
        "gross weight", "gross wt", "gr wt",
        "g wt kgs", "g wt", "g.wt",
    ],
    "measurement": ["measurement", "m'ment", "mment", "volume"],
    "order number": ["order number", "order no", "customer order", "po no", "purchase order"],
    "part number": ["part number", "part no", "part code", "material code", "item code"],
    "description": ["description", "goods description", "item description"],
    "quantity": ["quantity", "qty"],
    "uom": ["uom", "unit of measure", "unit"],
    "unit price usd": ["unit price", "unit price usd", "u price", "rate"],
    "amount usd": ["amount usd", "line total"],
    "customer order reference number": [
        "customer order reference number", "customer order ref", "cor no",
    ],
    "hs code": ["hs code", "hs no", "harmonized code", "cth"],
}

def _label_candidates(name, hints):
    """Return raw label strings (deduped by their normalized form).

    Only specific aliases + user hints + the field name itself are used.
    Generic words such as "no"/"date"/"value" are intentionally excluded so
    that an unrelated label elsewhere in the document is never misread.
    """
    seen = set()
    raw_items = []

    def add(items):
        for item in items:
            item = str(item or "").strip()
            if not item:
                continue
            key = item.lower()
            if key and key not in seen:
                seen.add(key)
                raw_items.append(item)

    add(_ALIASES.get(_normalize(name), []))
    add(hints or [])
    add([name])
    return raw_items


def _label_regex(label):
    parts = [re.escape(part) for part in re.split(r"\s+", label.strip()) if part]
    # Tolerant joiners so "G.WT (KGS)" matches "g wt kgs" and vice versa.
    joiner = r"[\s.\-/()]*"
    return joiner.join(parts) + r"[\s:.#/()]*"


def _value_pattern(kind):
    if kind == "date":
        return _DATE_RE
    if kind == "number":
        return (
            r"(?:(?:" + _CUR_RE + r")\s*)?"
            + _NUM_RE
            + r"(?:\s*(?:" + _CUR_RE + r"))?"
        )
    if kind == "currency":
        # Currency must be a currency code/symbol, never a bare number.
        return _CUR_RE
    if kind == "identifier":
        return _ID_RE
    return None


def _label_pattern(label, kind):
    value = _value_pattern(kind)
    if kind == "text":
        # Stop at a line/double-space boundary or at the next numbered section
        # (e.g. "CHINA 14.COUNTRY..."), so the captured value stays short.
        return re.compile(
            _label_regex(label) + r"(?P<value>.{1,80}?)(?=\s{2,}|\n|$|\s+\d{1,2}\s*[./)])",
            re.IGNORECASE | re.DOTALL,
        )
    return re.compile(
        _label_regex(label) + r"(?P<value>" + value + r")",
        re.IGNORECASE,
    )


def _left_label_pattern(label, kind):
    """Pattern for a value written to the LEFT of its label (e.g. '326 G.WT')."""
    value = _value_pattern(kind)
    if not value:
        return None
    parts = [re.escape(part) for part in re.split(r"\s+", label.strip()) if part]
    label_re = r"\s*".join(parts)
    return re.compile(
        r"(?P<value>" + value + r")\s+[:#]?\s*" + label_re + r"(?![a-z0-9])",
        re.IGNORECASE,
    )


def _valid_value(value, kind):
    value = (value or "").strip()
    if not value:
        return False
    if kind == "currency":
        # Currency must be an actual currency code/symbol, never text or a number.
        return re.fullmatch(_CUR_RE, value, re.IGNORECASE) is not None
    if kind in ("number", "date") and not any(ch.isdigit() for ch in value):
        return False
    if kind == "number":
        # Reject OCR cells that concatenate extra text (e.g. '326 BE0030120261516').
        return re.fullmatch(_NUM_RE, value) is not None
    if kind == "identifier":
        if not any(ch.isdigit() for ch in value):
            return False
        # Reject values that are really dates or decimal amounts, and long
        # multi-word prose that happened to sit next to the label.
        if re.fullmatch(_DATE_RE, value, re.IGNORECASE):
            return False
        if re.fullmatch(r"\d+\.\d+", value):
            return False
        if len(value) > 60 or value.count(" ") > 3:
            return False
        digits = sum(ch.isdigit() for ch in value)
        if digits < 2:
            # Allow strong letter-led codes (e.g. INDEL4) but reject section
            # numbers such as "3.INV.", "1.BCD", "3.INV. AMT".
            letters = sum(ch.isalpha() for ch in value)
            if not (letters >= 3 and not value[0].isdigit()):
                return False
        return True
    return True


def _strip_currency(value, kind):
    """Remove a leading/trailing currency token from numeric values."""
    if kind != "number":
        return value
    value = (value or "").strip()
    match = re.match(r"^(" + _CUR_RE + r")\s*(.*)$", value, re.IGNORECASE)
    if match:
        value = match.group(2).strip()
    match = re.match(r"^(.*?)\s*(" + _CUR_RE + r")$", value, re.IGNORECASE)
    if match:
        value = match.group(1).strip()
    return value


def _clean_identifier(value):
    return (value or "").strip().strip(".,;:/- ").strip()


def _evidence_window(text, start, end, radius=EVIDENCE_RADIUS):
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    return re.sub(r"\s+", " ", text[left:right]).strip()


def _page_text(page):
    text = page.get("complete_text") or ""
    if not text:
        text = "\n".join(
            block.get("text", "")
            for block in page.get("blocks", [])
            if block.get("text")
        )
    return text or ""


def _find_block(page, value, label):
    if not value:
        return None
    for block in page.get("blocks", []):
        if value in (block.get("text") or ""):
            return block
    for block in page.get("blocks", []):
        if label and _normalize(label) and _normalize(label) in _normalize(block.get("text")):
            return block
    return None


def _match_from_text(page, text, match, label, kind, source):
    value = _strip_currency((match.group("value") or "").strip(), kind)
    if kind == "identifier":
        value = _clean_identifier(value)
    if not _valid_value(value, kind):
        return None
    if _normalize(value) == _normalize(label):
        return None
    block = _find_block(page, value, label)
    return {
        "page": page.get("page"),
        "value": value,
        "matched_label": label,
        "source": source,
        "block_label": block.get("block_label") if block else None,
        "block_id": block.get("block_id") if block else None,
        "evidence": _evidence_window(text, match.start(), match.end()),
    }


def _cell_matches(cell_norm, label_norm):
    if cell_norm == label_norm:
        return True
    # Allow section-prefixed headers like "14.TOTAL DUTY" to match "total duty".
    if len(label_norm) >= 4:
        return re.search(r"\b" + re.escape(label_norm) + r"\b", cell_norm) is not None
    return False


def _clean_table_value(raw, kind):
    value = _strip_currency(raw, kind)
    if kind == "identifier":
        value = _clean_identifier(value)
    elif kind == "number":
        # OCR sometimes concatenates a trailing token (e.g. '326 BE0030120261516');
        # keep just the leading numeric amount.
        match = re.search(_NUM_RE, value)
        if match:
            value = match.group(0)
    return value


def _dedupe_cells(cells):
    out = []
    for cell in cells:
        cell = str(cell or "").strip()
        if not cell:
            continue
        if not out or out[-1] != cell:
            out.append(cell)
    return out


def _column_evidence(header_row, value_row):
    header = " | ".join(_dedupe_cells(header_row))
    values = " | ".join(_dedupe_cells(value_row))
    return re.sub(r"\s+", " ", f"{header} => {values}").strip()


# All known field labels (used to avoid mistaking a label for a value).
_ALL_LABELS = {_normalize(label) for labels in _ALIASES.values() for label in labels}
_ALL_LABELS |= {_normalize(key) for key in _ALIASES}


def _looks_like_label(value):
    raw = str(value or "").strip()
    # Section headers such as "1.IMPORTER NAME & ADDRESS".
    if re.match(r"^\d{1,2}\s*[.)]", raw):
        return True
    norm = _normalize(value)
    for label in _ALL_LABELS:
        if len(label) < 4:
            continue
        if re.search(r"\b" + re.escape(label) + r"\b", norm):
            return True
    return False


def _extract_from_tables(content, candidates, kind):
    """Return all table matches (list of dicts) across every page/table.

    For each cell that matches a label, the value may sit below it
    (column-aligned), to its right, or to its left (key/value layouts).
    All valid hits are collected so multi-page documents are scanned fully.
    """
    matches = []
    for table in content.get("tables", []):
        # Use the span-expanded grid first; it preserves column alignment for
        # header-row/value-row tables better than the raw rows.
        grid = table.get("grid") or table.get("rows") or []
        page = table.get("page")
        rows = [
            [c.get("text", "") if isinstance(c, dict) else str(c) for c in row]
            for row in grid
        ]

        for label in candidates:
            label_norm = _normalize(label)
            if len(label_norm) < 3:
                continue
            for r_idx, row in enumerate(rows):
                for c_idx, cell in enumerate(row):
                    if not _cell_matches(_normalize(cell), label_norm):
                        continue

                    found = False

                    # 0) Inline: the value sits in the SAME cell right after the
                    #    label (e.g. "TOTAL GROSS WEIGHT: 325.000 KGS").
                    inline_match = _label_pattern(label, kind).search(cell)
                    if inline_match:
                        value = _clean_table_value(
                            (inline_match.group("value") or "").strip(), kind
                        )
                        if _valid_value(value, kind) and _normalize(value) != label_norm:
                            if not (kind == "text" and _looks_like_label(value)):
                                matches.append({
                                    "page": page,
                                    "value": value,
                                    "matched_label": label,
                                    "source": "table",
                                    "block_label": "table",
                                    "block_id": table.get("table_index"),
                                    "evidence": re.sub(r"\s+", " ", cell).strip(),
                                })
                                found = True

                    # 1) Column-aligned: the value directly below the label cell.
                    if not found:
                        for below in rows[r_idx + 1:]:
                            if c_idx < len(below) and below[c_idx].strip():
                                value = _clean_table_value(below[c_idx], kind)
                                if kind == "text" and _looks_like_label(value):
                                    break  # header row without a value row
                                if _valid_value(value, kind):
                                    matches.append({
                                        "page": page,
                                        "value": value,
                                        "matched_label": label,
                                        "source": "table",
                                        "block_label": "table",
                                        "block_id": table.get("table_index"),
                                        "evidence": _column_evidence(row, below),
                                    })
                                    found = True
                                break

                    # 2) Key/value: the value sits in the next non-empty cell to
                    #    the right. Free-text values are guarded against being
                    #    another label.
                    if not found:
                        for j in range(c_idx + 1, len(row)):
                            if row[j].strip():
                                value = _clean_table_value(row[j], kind)
                                if kind == "text" and _looks_like_label(value):
                                    break
                                if _valid_value(value, kind):
                                    evidence = re.sub(
                                        r"\s+", " ",
                                        " | ".join(c for c in row if c.strip()),
                                    ).strip()
                                    matches.append({
                                        "page": page,
                                        "value": value,
                                        "matched_label": label,
                                        "source": "table",
                                        "block_label": "table",
                                        "block_id": table.get("table_index"),
                                        "evidence": evidence,
                                    })
                                    found = True
                                break

                    # 3) Key/value: the value sits in the previous non-empty cell
                    #    to the LEFT (e.g. '326 | G.WT (KGS)').
                    if not found:
                        for j in range(c_idx - 1, -1, -1):
                            if row[j].strip():
                                value = _clean_table_value(row[j], kind)
                                if kind == "text" and _looks_like_label(value):
                                    break
                                if _valid_value(value, kind):
                                    evidence = re.sub(
                                        r"\s+", " ",
                                        " | ".join(c for c in row if c.strip()),
                                    ).strip()
                                    matches.append({
                                        "page": page,
                                        "value": value,
                                        "matched_label": label,
                                        "source": "table",
                                        "block_label": "table",
                                        "block_id": table.get("table_index"),
                                        "evidence": evidence,
                                    })
                                    found = True
                                break
    return matches


def _distinct_values(matches):
    """Group matches by their normalized value, keeping first-seen order."""
    groups = {}
    for match in matches:
        key = _normalize(match.get("value"))
        if key not in groups:
            groups[key] = []
        groups[key].append(match)

    distinct = []
    for group in groups.values():
        pages = sorted({m.get("page") for m in group if m.get("page") is not None})
        first = group[0]
        distinct.append({
            "value": first["value"],
            "pages": pages,
            "evidence": first.get("evidence", ""),
            "count": len(group),
            "matched_label": first.get("matched_label"),
            "source": first.get("source"),
            "context": first.get("context"),
        })
    return distinct


# Product-table columns that map to structured item rows from the OCR content.
_ITEM_COLUMN_MAP = {
    "quantity": "quantity",
    "qty": "quantity",
    "part number": "part_number",
    "part no": "part_number",
    "serial number": "serial_number",
    "s no": "serial_number",
    "hs code": "hs_code",
    "description": "description",
    "item name": "item_name",
    "uom": "uom",
    "unit price usd": "unit_price",
    "unit price": "unit_price",
    "amount usd": "amount",
}

# BE (Bill of Export) product/item table columns and their header markers.
_BE_COLUMN_MARKERS = {
    "serial_number": ("s no", "s.no", "sr no", "serial no", "sl no", "slno"),
    "hs_code": ("cth", "hs code", "harmonized", "tariff"),
    "part_number": ("part no", "part number", "item code", "material code"),
    "description": ("description", "item description", "goods description"),
    "unit_price": ("unit price", "u price", "rate"),
    "quantity": ("quantity", "qty"),
    "uom": ("uqc", "uom", "unit of measure", "unit quantity"),
    "amount": ("amount",),
}


def _be_header_mapping(cells):
    mapping = {}
    for index, cell in enumerate(cells):
        norm = _normalize(cell)
        if not norm:
            continue
        for key, markers in _BE_COLUMN_MARKERS.items():
            if key in mapping:
                continue
            for marker in markers:
                if re.search(r"\b" + re.escape(marker) + r"\b", norm):
                    mapping[key] = index
                    break
    return mapping


def _is_be_product_header(mapping):
    # The BE product table always carries these four columns; the page-3
    # duties table has description/qty/uqc but no unit price.
    return all(key in mapping for key in ("description", "quantity", "uom", "unit_price"))


def _extract_be_product_rows(content):
    """Parse the BE product table and return every product row separately."""
    for table in content.get("tables", []):
        grid = table.get("grid") or table.get("rows") or []
        page = table.get("page")
        for header_index, header_row in enumerate(grid):
            header_cells = [
                c.get("text", "") if isinstance(c, dict) else str(c)
                for c in header_row
            ]
            mapping = _be_header_mapping(header_cells)
            if not _is_be_product_header(mapping):
                continue

            rows = []
            for data_row in grid[header_index + 1:]:
                data_cells = [
                    c.get("text", "") if isinstance(c, dict) else str(c)
                    for c in data_row
                ]
                description = (
                    data_cells[mapping["description"]].strip()
                    if mapping["description"] < len(data_cells)
                    else ""
                )
                if not description:
                    break  # end of product rows

                values = {}
                for key, column in mapping.items():
                    values[key] = (
                        data_cells[column].strip()
                        if column < len(data_cells)
                        else ""
                    )
                values.setdefault("item_name", values.get("description", ""))
                # Part Number is only populated when a genuine part-number
                # column exists in the header. Never fall back to S.NO.
                rows.append({
                    "page": page,
                    "table_index": table.get("table_index"),
                    "row_index": header_index,
                    "values": values,
                    "evidence": _column_evidence(header_cells, data_cells),
                })
            if rows:
                return rows
    return []

_ROW_LABELS = {
    "part_number": "Part No",
    "item_name": "Item",
    "description": "Description",
    "quantity": "Quantity",
    "uom": "UOM",
    "unit_price": "Unit Price",
    "amount": "Amount",
    "currency": "Currency",
}


def _row_evidence(values):
    parts = []
    for key, label in _ROW_LABELS.items():
        value = str(values.get(key, "") or "").strip()
        if value:
            parts.append(f"{label}: {value}")
    return " | ".join(parts)


def _extract_from_items(content, field_name, column):
    """Extract all product rows for a table column (e.g. quantity, part no)."""
    rows = [
        row for row in content.get("items", [])
        if row.get("row_type") == "item" and row.get("values")
    ]
    if not rows:
        rows = [row for row in content.get("items", []) if row.get("values")]

    matches = []
    for row in rows:
        values = row.get("values") or {}
        value = str(values.get(column, "") or "").strip()
        if not value:
            continue
        context = {
            key: str(values.get(key, "") or "").strip()
            for key in (
                "part_number", "serial_number", "hs_code",
                "item_name", "description", "quantity", "uom",
            )
        }
        matches.append({
            "page": row.get("page"),
            "value": value,
            "matched_label": column,
            "source": "table_item",
            "evidence": _row_evidence(values),
            "context": context,
        })
    return matches


def _extract_item_matches(content, field_name, column):
    """BE product table first, then the generic table_extractor item rows."""
    matches = []
    for row in _extract_be_product_rows(content):
        values = row["values"]
        value = str(values.get(column, "") or "").strip()
        if not value:
            continue
        context = {
            key: str(values.get(key, "") or "").strip()
            for key in (
                "part_number", "serial_number", "hs_code",
                "item_name", "description", "quantity", "uom",
            )
        }
        matches.append({
            "page": row["page"],
            "value": value,
            "matched_label": column,
            "source": "table_item",
            "evidence": row["evidence"],
            "context": context,
        })
    if matches:
        return matches
    return _extract_from_items(content, field_name, column)


def extract_field(content, field_name, hints=None):
    """Extract one field from saved content. Returns a result dict."""
    kind = _field_kind(field_name)
    candidates = _label_candidates(field_name, hints or [])
    matches = []

    # 0) Structured item-row extraction for product-table columns.
    item_column = _ITEM_COLUMN_MAP.get(_normalize(field_name))
    if item_column:
        matches = _extract_item_matches(content, field_name, item_column)

    # 1) Structured table extraction (column-aligned header/value tables are
    #    more reliable than free text for BE/Customs layouts). Values may sit
    #    below, right, or left of the label; all pages are scanned.
    if not matches:
        matches.extend(_extract_from_tables(content, candidates, kind))

    # 2) Label-based matches across pages (value to the right of, or below, the
    #    label on a line — and, for non-text kinds, value to the left too).
    if not matches:
        for page in content.get("pages", []):
            if page.get("status") != "success":
                continue
            text = _page_text(page)
            if not text:
                continue
            for label in candidates:
                match = _label_pattern(label, kind).search(text)
                if not match and kind != "text":
                    left = _left_label_pattern(label, kind)
                    if left:
                        match = left.search(text)
                if match:
                    result = _match_from_text(page, text, match, label, kind, "label_match")
                    if result:
                        matches.append(result)
                        break  # first matching label wins on this page
            if len(matches) >= MAX_MATCHES:
                break

    if not matches:
        return {
            "field": field_name,
            "status": "N/A",
            "value": "",
            "pages": [],
            "page": None,
            "evidence": "",
            "possible_values": [],
        }

    distinct = _distinct_values(matches)
    pages = sorted({m["page"] for m in matches if m.get("page") is not None})

    # Ambiguous: multiple distinct values were found — report all of them with
    # their evidence instead of silently picking one.
    if len(distinct) > 1:
        return {
            "field": field_name,
            "status": "AMBIGUOUS",
            "value": "",
            "pages": pages,
            "page": pages[0] if pages else None,
            "evidence": "",
            "possible_values": distinct,
            "matches": matches[:MAX_MATCHES],
        }

    chosen = distinct[0]
    return {
        "field": field_name,
        "status": "FOUND",
        "value": chosen["value"],
        "pages": chosen["pages"],
        "page": chosen["pages"][0] if chosen["pages"] else None,
        "evidence": chosen["evidence"],
        "matched_label": chosen.get("matched_label"),
        "source": chosen.get("source"),
        "possible_values": distinct,
        "matches": matches[:MAX_MATCHES],
    }


def extract_fields(content, field_requests):
    """Extract many fields from saved content."""
    results = []
    for request in field_requests:
        name = request.get("name", "").strip()
        if not name:
            continue
        results.append(
            extract_field(content, name, hints=request.get("hints") or [])
        )
    return results


def load_document_content(document):
    """Return (content, source) using saved OCR data, never the GPU pipeline."""
    folder = Path(document.ocr_folder) if document.ocr_folder else None
    if not folder or not folder.is_dir():
        raise ValueError("OCR output is not available")

    content = read_document_content(folder)
    source = "saved_ocr"

    if content is None:
        content = extract_document_content(
            folder,
            pdf_path=(
                document.stored_path
                if document.stored_path and Path(document.stored_path).is_file()
                else None
            ),
            expected_page_count=document.page_count,
        )
        source = "recomputed_from_page_json"
        # Best-effort, non-destructive caching of the sidecar for next time.
        try:
            write_document_content(folder, content)
            source = "saved_ocr_after_recompute"
        except OSError:
            pass

    if not content.get("page_count") and not content.get("pages"):
        raise ValueError("OCR has not produced any pages yet")

    return content, source


_STATUS_DISPLAY = {
    "FOUND": "Found",
    "N/A": "N/A",
    "AMBIGUOUS": "AMBIGUOUS",
}


def _export_rows(document_name, document_type, country, results):
    rows = []
    for result in results:
        status = result.get("status", "N/A")
        field_name = result.get("field", "")

        if status == "N/A":
            rows.append([
                document_name, document_type, country, field_name,
                "N/A", "-", "N/A", "-",
            ])
        elif status == "AMBIGUOUS":
            possible = result.get("possible_values", [])
            if not possible:
                rows.append([
                    document_name, document_type, country, field_name,
                    "N/A", "-", "N/A", "-",
                ])
                continue
            for candidate in possible:
                page = ", ".join(str(p) for p in candidate.get("pages", [])) or "-"
                rows.append([
                    document_name, document_type, country, field_name,
                    candidate.get("value", ""),
                    page,
                    "AMBIGUOUS",
                    candidate.get("evidence", "") or "-",
                ])
        else:  # FOUND
            page = ", ".join(str(p) for p in result.get("pages", [])) or "-"
            rows.append([
                document_name, document_type, country, field_name,
                result.get("value", ""),
                page,
                "Found",
                result.get("evidence", "") or "-",
            ])
    return rows


def export_results_to_excel(document_info, results):
    """Render extraction results as an .xlsx workbook (bytes)."""
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Extracted Fields"

    headers = [
        "Document Name",
        "Document Type",
        "Country",
        "Field Name",
        "Extracted Value",
        "Page Number",
        "Status",
        "Evidence",
    ]
    sheet.append(headers)

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="2c3e50", end_color="2c3e50", fill_type="solid")
    for cell in sheet[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    document_name = document_info.get("document_name", "")
    document_type = document_info.get("document_type") or "Not Identified"
    country = document_info.get("country") or "Not Identified"

    for row in _export_rows(document_name, document_type, country, results):
        sheet.append(row)

    widths = [28, 24, 16, 24, 28, 14, 18, 70]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[chr(64 + index)].width = width

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
