#!/usr/bin/env python3
"""PaddleOCR-VL pagewise JSON extraction and Excel comparison report."""

import json
import re
import html
from html.parser import HTMLParser
from pathlib import Path
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter


BASE_DIR = Path(__file__).resolve().parent
JSON_ROOT = BASE_DIR / "output_pagewise"
OUTPUT_DIR = BASE_DIR / "extraction_output"
OUTPUT_DIR.mkdir(exist_ok=True)
OUTPUT_FILE = OUTPUT_DIR / "document_extraction_report_test.xlsx"

COUNTRIES = ["China", "Hong Kong", "Indonesia", "Japan", "Thailand"]
CURRENCIES = ["USD", "INR", "EUR", "JPY", "CNY", "RMB", "HKD",
              "THB", "IDR", "SGD", "GBP", "AUD", "CAD"]
NUM_RE = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
DATE_RE = (r"(?:\d{1,2}\s*[-./ ]\s*[A-Za-z]{3,9}\s*[-./, ]\s*\d{2,4}"
           r"|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}"
           r"|\d{4}[./-]\d{1,2}[./-]\d{1,2})")


def clean_text(value):
    value = html.unescape(str(value or "")).replace("\xa0", " ")
    value = re.sub(r"<br\s*/?>", " ", value, flags=re.I)
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


class TableParser(HTMLParser):
    """Parse HTML tables into row/cell lists; handles normal OCR tables."""

    def __init__(self):
        super().__init__()
        self.tables, self.table, self.row, self.cell = [], None, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = ""

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(clean_text(self.cell))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            if self.table:
                self.tables.append(self.table)
            self.table = None


def parse_tables(content):
    parser = TableParser()
    try:
        parser.feed(str(content or ""))
    except Exception:
        pass
    return parser.tables


def load_document_pages(folder):
    pages = []
    for path in sorted(folder.glob("page_*.json")):
        if path.stem.endswith("_error"):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("status") != "success":
                continue
            results = data.get("result") or []
            res = results[0].get("res", {}) if results else {}
            blocks = res.get("parsing_res_list", [])
            text_parts, tables = [], []
            for block in blocks:
                content = block.get("block_content", "")
                if not content:
                    continue
                if block.get("block_label") == "table" or "<table" in str(content).lower():
                    tables.extend(parse_tables(content))
                cleaned = clean_text(content)
                if cleaned:
                    text_parts.append(cleaned)
            page_no = data.get("page")
            if page_no is None:
                m = re.search(r"page_(\d+)", path.stem)
                page_no = int(m.group(1)) if m else ""
            pages.append({
                "page": page_no,
                "text": "\n".join(text_parts),
                "tables": tables,
                "file": path.name
            })
        except Exception as exc:
            print(f"JSON ERROR: {path}: {exc}")
    return pages


def all_tables(pages):
    return [t for p in pages for t in p.get("tables", [])]


def table_value_below_label(tables, label_regex):
    """Find a numeric cell in the next row under/near an exact table label."""
    for table in tables or []:
        for ri, row in enumerate(table[:-1]):
            for ci, cell in enumerate(row):
                if re.search(label_regex, clean_text(cell), re.I):
                    next_row = table[ri + 1]
                    # HTML colspan/rowspan can shift indexes; test nearby cells.
                    for idx in (ci, ci - 1, ci + 1, ci - 2, ci + 2):
                        if 0 <= idx < len(next_row):
                            value = clean_text(next_row[idx])
                            if re.fullmatch(r"[\d,]+(?:\.\d+)?", value):
                                return value.replace(",", "")
    return ""


def value_in_label_cell(tables, label_regex):
    """Find numeric value in the same cell as its label (OCR line break case)."""
    for table in tables or []:
        for row in table:
            for cell in row:
                value = clean_text(cell)
                m = re.search(
                    label_regex + r"[\s:=-]*(" + NUM_RE + r")",
                    value,
                    re.I
                )
                if m:
                    return m.group(1).replace(",", "")
    return ""


def identify_document_type(filename, text):
    fn, tx = str(filename).lower(), str(text).lower()

    if "packing" in fn:
        return "Packing List"
    if "hawb" in fn or "house airway" in fn:
        return "HAWB"
    if "bill of lading" in fn:
        return "Bill of Lading"
    if "invoice" in fn and "packing" not in fn:
        return "Commercial Invoice"
    if "bill of entry" in fn or re.search(r"\bbe\b", fn):
        return "Bill of Entry"

    if ("bill of entry for home consumption" in tx
            or "indian customs" in tx
            or "part - iii - duties" in tx):
        return "Bill of Entry"
    if "commercial invoice" in tx or "invoice attached sheets" in tx:
        return "Commercial Invoice"
    if "house airway bill" in tx or re.search(r"\bhawb\b", tx):
        return "HAWB"
    if "bill of lading" in tx:
        return "Bill of Lading"
    if "packing list" in tx or "packing attached sheets" in tx:
        return "Packing List"
    if "certificate of origin" in tx:
        return "Certificate of Origin"
    if re.search(r"\binvoice\s*(?:no|number)\b", tx):
        return "Commercial Invoice"

    return "Other / Needs Review"


def valid_invoice_number(value):
    value = re.sub(r"\s+", "", str(value or "")).strip(" :|#-").upper()
    invalid = {
        "INVOICE", "NUMBER", "NO", "DATE", "VALUE", "DETAILS",
        "ATTACHED", "AND", "TOTAL", "DESCRIPTION", "INDONESIA",
        "THAILAND", "CHINA", "JAPAN", "HONGKONG"
    }
    if value in invalid or value.isdigit() or len(value) < 4:
        return ""
    return value if re.fullmatch(r"[A-Z0-9][A-Z0-9/_-]{2,}", value) else ""
def extract_invoice_number(text, tables=None):
    for table in tables or []:
        for i, row in enumerate(table):
            for j, cell in enumerate(row):
                if re.search(
                    r"INVOICE\s*(?:NO|NUMBER|#)|INV\.?\s*NO",
                    clean_text(cell),
                    re.I
                ):
                    candidates = []
                    if j + 1 < len(row):
                        candidates.append(row[j + 1])
                    if i + 1 < len(table):
                        candidates.extend(table[i + 1][j:j + 2])

                    for candidate in candidates:
                        result = valid_invoice_number(candidate)
                        if result:
                            return result

    for pattern in (
        r"INVOICE\s*(?:NO|NUMBER|#)\.?\s*[:#-]?\s*([A-Z0-9/_-]{4,})",
        r"INV\.?\s*NO\.?\s*[:#-]?\s*([A-Z0-9/_-]{4,})"
    ):
        m = re.search(pattern, text, re.I)
        if m and valid_invoice_number(m.group(1)):
            return valid_invoice_number(m.group(1))

    return ""


def extract_invoice_date(text, tables=None):
    # Bill of Entry invoice date: date is on a row below "INVOICE NO. & DT."
    for table in tables or []:
        for i, row in enumerate(table):
            for cell in row:
                if re.search(
                    r"INVOICE\s*NO\.?\s*&\s*DT|INVOICE\s*DATE",
                    clean_text(cell),
                    re.I
                ):
                    for r in table[i + 1:i + 4]:
                        for candidate in r:
                            m = re.search(DATE_RE, clean_text(candidate), re.I)
                            if m:
                                return m.group(0).strip()

    # Do not match a generic DATE label: it catches manifest dates.
    for pattern in (
        r"(?:INVOICE\s*DATE|DATE\s*&\s*PLACE)\s*[:\-]?\s*(" + DATE_RE + r")",
        r"INVOICE\s*(?:NO\.?\s*&\s*DT\.?|DATE)\s*[:\-]?\s*[A-Z0-9/_-]{4,}\s+(" + DATE_RE + r")"
    ):
        m = re.search(pattern, text, re.I)
        if m:
            return m.group(1).strip()

    return ""


def extract_currency(text):
    patterns = [
        r"GRAND\s*TOTAL.{0,100}?\b(" + "|".join(CURRENCIES) + r")\b",
        r"INVOICE\s*VALUE.{0,100}?\b(" + "|".join(CURRENCIES) + r")\b",
        r"SUB\s*TOTAL.{0,100}?\b(" + "|".join(CURRENCIES) + r")\b",
        r"\bCUR(?:RENCY)?\s*[:\-]?\s*(" + "|".join(CURRENCIES) + r")\b",
        r"\b(" + "|".join(CURRENCIES) + r")\s*[\d,]+\.\d{2}",
    ]

    for pattern in patterns:
        m = re.search(pattern, text, re.I)
        if m:
            return m.group(1).upper()

    return ""


def extract_invoice_value(text, tables=None):
    # Customs Bill of Entry invoice summary.
    value = table_value_below_label(tables, r"\bINV\.?\s*AMT\b")
    if value:
        return value

    clean = re.sub(r"\s+", " ", str(text or ""))

    for label in (
        r"GRAND\s*TOTAL",
        r"TOTAL\s*INVOICE\s*VALUE",
        r"INVOICE\s*VALUE",
        r"INVOICE\s*AMOUNT",
        r"SUB\s*TOTAL"
    ):
        m = re.search(
            label + r"\s*[:\-]?\s*(?:[A-Z]{3}\s*)?(" + NUM_RE + r")",
            clean,
            re.I
        )
        if m:
            return m.group(1).replace(",", "")

    return ""


def extract_assessment_value(text, tables=None):
    # Page 2: "14.ASS. VALUE" and 160565.28 can be in one OCR cell.
    value = value_in_label_cell(tables, r"14\.?\s*ASS\.?\s*VALUE")
    if value:
        return value

    # Page 3 alternate label, value in following row.
    value = table_value_below_label(tables, r"29\.?\s*ASSESS\s*VALUE")
    if value:
        return value

    # Text fallback only uses precise labels; excludes rounded TOT.ASS VAL.
    for pattern in (
        r"14\.?\s*ASS\.?\s*VALUE\s*[:\-]?\s*(" + NUM_RE + r")",
        r"29\.?\s*ASSESS\s*VALUE\s*[:\-]?\s*(" + NUM_RE + r")"
    ):
        m = re.search(pattern, str(text or ""), re.I)
        if m:
            return m.group(1).replace(",", "")

    return ""


def extract_duty_amount(text, tables=None):
    # Explicit total duty from Part III - Duties, not interest/total amount.
    value = table_value_below_label(tables, r"30\.?\s*TOTAL\s*DUTY")
    if value:
        return value

    value = value_in_label_cell(tables, r"30\.?\s*TOTAL\s*DUTY")
    if value:
        return value

    m = re.search(
        r"30\.?\s*TOTAL\s*DUTY\s*[:\-]?\s*(" + NUM_RE + r")",
        str(text or ""),
        re.I
    )
    return m.group(1).replace(",", "") if m else ""


def extract_item_fields(text, tables=None):
    # Find explicit item table with DESCRIPTION and QUANTITY headings.
    for table in tables or []:
        for i, row in enumerate(table[:-1]):
            headers = [clean_text(x).upper() for x in row]

            desc_i = next(
                (j for j, x in enumerate(headers) if "DESCRIPTION" in x),
                None
            )
            qty_i = next(
                (
                    j for j, x in enumerate(headers)
                    if "QUANTITY" in x or re.search(r"\bQTY\b", x)
                ),
                None
            )

            if desc_i is None or qty_i is None:
                continue

            for data_row in table[i + 1:i + 4]:
                if desc_i >= len(data_row):
                    continue

                desc = clean_text(data_row[desc_i])
                qty = clean_text(data_row[qty_i]) if qty_i < len(data_row) else ""

                if desc and not re.search(r"^DESCRIPTION$", desc, re.I):
                    q = re.search(
                        r"[\d,]+(?:\.\d+)?\s*(?:PCS?|KGS?|KG|SETS?|NOS?|BOX(?:ES)?)",
                        qty,
                        re.I
                    )
                    if q:
                        qty = q.group(0).strip()

                    name = desc.split("(")[0].strip()
                    name = " ".join(name.split()[:4]).upper()

                    return {
                        "item_name": name,
                        "item_description": desc,
                        "item_quantity": qty
                    }

    # Conservative fallback; avoid taking consignment/address headings as item names.
    flat = re.sub(r"\s+", " ", str(text or ""))

    m = re.search(
        r"([\d,]+(?:\.\d+)?\s*(?:PCS?|KGS?|KG|SETS?|NOS?|BOX(?:ES)?))",
        flat,
        re.I
    )

    if m:
        qty = m.group(1).strip()
        before = flat[max(0, m.start() - 180):m.start()]
        chunks = re.split(r"DESCRIPTION\s*[:\-]?", before, flags=re.I)
        desc = chunks[-1].strip(" :-|")

        if re.search(r"CONSIGNED\s+TO|SHIP\s+TO|BILL\s+TO", desc, re.I):
            desc = ""

        if len(desc) > 140:
            desc = desc[-140:]

        return {
            "item_name": " ".join(desc.split()[:4]).upper(),
            "item_description": desc,
            "item_quantity": qty
        }

    return {
        "item_name": "",
        "item_description": "",
        "item_quantity": ""
    }


def extract_document_record(country, folder):
    pages = load_document_pages(folder)

    if not pages:
        return None

    text = "\n".join(p["text"] for p in pages)
    tables = all_tables(pages)

    doc_type = identify_document_type(folder.name, text)
    item = extract_item_fields(text, tables)

    return {
        "country": country,
        "document_name": folder.name,
        "document_type": doc_type,
        "invoice_number": extract_invoice_number(text, tables),
        "invoice_date": extract_invoice_date(text, tables),
        "invoice_value": extract_invoice_value(text, tables),
        "currency": extract_currency(text),
        "assessment_value": extract_assessment_value(text, tables),
        "duty_amount": extract_duty_amount(text, tables),
        "item_name": item["item_name"],
        "item_description": item["item_description"],
        "item_quantity": item["item_quantity"],
        "page_count": len(pages),
        "source_pages": ", ".join(str(p["page"]) for p in pages),
        "raw_text": text
    }


def load_all_documents():
    docs = []

    for country in COUNTRIES:
        root = JSON_ROOT / country

        if not root.exists():
            print(f"WARNING: Country folder not found: {country}")
            continue

        print(f"\nProcessing country: {country}")

        for folder in sorted(root.iterdir()):
            if folder.is_dir():
                record = extract_document_record(country, folder)

                if record:
                    docs.append(record)
                    print("  Processed:", folder.name)

    print("\nTotal documents processed:", len(docs))
    return docs
def group_shipments(documents):
    groups = defaultdict(list)

    for d in documents:
        if d.get("invoice_number"):
            groups[
                (d["country"], d["invoice_number"].strip().upper())
            ].append(d)

    return groups


FIELDS = [
    "invoice_number",
    "invoice_date",
    "invoice_value",
    "currency",
    "assessment_value",
    "duty_amount",
    "item_name",
    "item_description",
    "item_quantity"
]

COMPARISON_FIELDS = [
    "invoice_value",
    "currency",
    "assessment_value",
    "item_name",
    "item_description",
    "item_quantity",
    "duty_amount"
]


def compare_field(records, field):
    vals = [
        str(r.get(field, "")).strip()
        for r in records
        if str(r.get(field, "")).strip()
    ]

    unique = {
        re.sub(r"\s+", " ", v.upper())
        for v in vals
    }

    if len(vals) < 2:
        status = "NOT COMPARABLE - LESS THAN 2 SOURCES"
    elif len(unique) == 1:
        status = "MATCH"
    else:
        status = "MISMATCH"

    return status, vals


def build_comparison(groups):
    rows = []

    for (country, invoice), records in groups.items():
        for field in COMPARISON_FIELDS:
            status, vals = compare_field(records, field)

            rows.append([
                country,
                invoice,
                field,
                status,
                len(vals),
                " | ".join(vals),
                " | ".join(
                    r["document_name"]
                    for r in records
                    if r.get(field)
                )
            ])

    return rows


def format_sheet(ws):
    fill = PatternFill(
        fill_type="solid",
        fgColor="1F4E78"
    )

    font = Font(
        bold=True,
        color="FFFFFF",
        size=10
    )

    for c in ws[1]:
        c.fill = fill
        c.font = font
        c.alignment = Alignment(
            horizontal="center",
            vertical="center",
            wrap_text=True
        )

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    for col in ws.columns:
        letter = get_column_letter(col[0].column)

        width = min(
            max(
                max(
                    (len(str(c.value or "")) for c in col),
                    default=12
                ) + 2,
                14
            ),
            45
        )

        ws.column_dimensions[letter].width = width


def add_sheet(wb, title, headers, rows):
    ws = wb.create_sheet(title)
    ws.append(headers)

    for row in rows:
        ws.append(row)

    format_sheet(ws)
    return ws


def create_workbook(documents, groups):
    wb = Workbook()
    wb.remove(wb.active)

    # MASTER DATA SHEET
    master_headers = [
        "Country",
        "Document Name",
        "Document Type",
        "Invoice Number",
        "Invoice Date",
        "Invoice Value",
        "Currency",
        "Assessment Value",
        "Duty Amount",
        "Item Name",
        "Item Description",
        "Item Quantity",
        "Page Count",
        "Source Pages"
    ]

    add_sheet(
        wb,
        "Master Data",
        master_headers,
        [[
            d["country"],
            d["document_name"],
            d["document_type"],
            d["invoice_number"],
            d["invoice_date"],
            d["invoice_value"],
            d["currency"],
            d["assessment_value"],
            d["duty_amount"],
            d["item_name"],
            d["item_description"],
            d["item_quantity"],
            d["page_count"],
            d["source_pages"]
        ] for d in documents]
    )

    # COUNTRY-WISE SHEETS
    for country in COUNTRIES:
        selected = [
            d for d in documents
            if d["country"] == country
        ]

        add_sheet(
            wb,
            country[:31],
            [
                "Document Name",
                "Document Type",
                "Invoice Number",
                "Invoice Date",
                "Invoice Value",
                "Currency",
                "Assessment Value",
                "Duty Amount",
                "Item Name",
                "Item Description",
                "Item Quantity",
                "Page Count"
            ],
            [[
                d["document_name"],
                d["document_type"],
                d["invoice_number"],
                d["invoice_date"],
                d["invoice_value"],
                d["currency"],
                d["assessment_value"],
                d["duty_amount"],
                d["item_name"],
                d["item_description"],
                d["item_quantity"],
                d["page_count"]
            ] for d in selected]
        )

    # SHIPMENT COMPARISON
    add_sheet(
        wb,
        "Shipment Comparison",
        [
            "Country",
            "Invoice Number",
            "Field",
            "Status",
            "Source Count",
            "Extracted Values",
            "Document Names"
        ],
        build_comparison(groups)
    )

    # PAGE CLASSIFICATION
    add_sheet(
        wb,
        "Page Classification",
        [
            "Country",
            "Document Name",
            "Document Type",
            "Page Count",
            "Source Pages"
        ],
        [[
            d["country"],
            d["document_name"],
            d["document_type"],
            d["page_count"],
            d["source_pages"]
        ] for d in documents]
    )

    # FIELD STATUS AND MISSING DATA
    status_rows = []
    missing_rows = []

    for d in documents:
        for field in FIELDS:
            val = d.get(field, "")

            status_rows.append([
                d["country"],
                d["document_name"],
                field,
                val,
                "FOUND" if str(val).strip() else "MISSING"
            ])

            if not str(val).strip():
                missing_rows.append([
                    d["country"],
                    d["document_name"],
                    field,
                    "MISSING"
                ])

    add_sheet(
        wb,
        "Field Status",
        [
            "Country",
            "Document Name",
            "Field",
            "Extracted Value",
            "Status"
        ],
        status_rows
    )

    add_sheet(
        wb,
        "Missing Data",
        [
            "Country",
            "Document Name",
            "Missing Field",
            "Status"
        ],
        missing_rows
    )

    # RAW OCR TEXT
    raw = add_sheet(
        wb,
        "Raw OCR Text",
        [
            "Country",
            "Document Name",
            "Document Type",
            "Raw OCR Text"
        ],
        [[
            d["country"],
            d["document_name"],
            d["document_type"],
            d["raw_text"]
        ] for d in documents]
    )

    raw.column_dimensions["D"].width = 100

    for row in raw.iter_rows(min_row=2):
        row[3].alignment = Alignment(
            wrap_text=True,
            vertical="top"
        )

    return wb


def main():
    print("=" * 60)
    print("OCR DOCUMENT EXTRACTION STARTED")
    print("=" * 60)

    if not JSON_ROOT.exists():
        print("ERROR: OCR output folder not found:", JSON_ROOT)
        return

    docs = load_all_documents()

    if not docs:
        print("ERROR: No documents found.")
        return

    groups = group_shipments(docs)

    wb = create_workbook(docs, groups)
    wb.save(OUTPUT_FILE)

    print("\nOCR EXTRACTION COMPLETED")
    print("Total documents:", len(docs))
    print("Shipment groups:", len(groups))
    print("Excel report:", OUTPUT_FILE)
    print("Sheets:", ", ".join(wb.sheetnames))


if __name__ == "__main__":
    main()