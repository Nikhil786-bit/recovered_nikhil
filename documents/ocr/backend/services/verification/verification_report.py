"""Required workbook sheets for traceable OCR and verification results."""

from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

_STATUS_COLORS = {
    "MATCH": "DCFCE7",
    "MISMATCH": "FEE2E2",
    "MISSING": "FEF3C7",
    "MANUAL_REVIEW": "FEF3C7",
    "MANUAL REVIEW": "FEF3C7",
    "NOT_AVAILABLE": "E5E7EB",
    "NOT AVAILABLE": "E5E7EB",
}
_FIELD_KEYS = (
    "invoice_number", "invoice_date", "invoice_value", "currency",
    "assessment_value", "duty_amount", "item_name", "item_description",
    "item_quantity",
)
_ALIASES_BY_FIELD = {
    "serial_number": "serial_number",
    "order_number": "order_number",
    "part_number": "part_number",
    "item_name": "item_name",
    "description": "description",
    "quantity": "quantity",
    "uom": "uom",
    "unit_price": "unit_price",
    "amount": "amount",
    "currency": "currency",
    "net_weight": "net_weight",
    "gross_weight": "gross_weight",
    "packages": "packages",
    "measurement": "measurement",
    "container_number": "container_number",
}


def _records_fields(record):
    values = dict(record.get("extracted_fields") or {})
    values.update({
        key: record.get(key, "")
        for key in _FIELD_KEYS
        if key in record
    })
    return values


def _item_value(item, key):
    values = item.get("values") or {}
    return values.get(_ALIASES_BY_FIELD.get(key, key), "")


def _styled_sheet(workbook, title, headers, rows):
    if title in workbook.sheetnames:
        ws = workbook[title]
        ws.delete_rows(1, ws.max_row)
    else:
        ws = workbook.create_sheet(title)
    ws.append(headers)
    for row in rows:
        ws.append([str(value) if value is not None else "" for value in row])

    header_fill = PatternFill("solid", fgColor="17365D")
    header_font = Font(color="FFFFFF", bold=True)
    thin_grey = Side(style="thin", color="D9E2F3")
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = Border(bottom=Side(style="medium", color="17365D"))
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = Border(bottom=thin_grey)

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for column in ws.columns:
        values = [len(str(cell.value or "")) for cell in column]
        width = min(max(max(values, default=10) + 2, 12), 48)
        ws.column_dimensions[get_column_letter(column[0].column)].width = width

    if "Status" in headers:
        column = get_column_letter(headers.index("Status") + 1)
        end_row = max(2, ws.max_row)
        for status, color in _STATUS_COLORS.items():
            ws.conditional_formatting.add(
                f"{column}2:{column}{end_row}",
                FormulaRule(
                    formula=[f'{column}2="{status}"'],
                    fill=PatternFill("solid", fgColor=color),
                ),
            )
            for row in range(2, ws.max_row + 1):
                if str(ws[f"{column}{row}"].value).upper() == status:
                    ws[f"{column}{row}"].fill = PatternFill("solid", fgColor=color)
    return ws


def add_verification_sheets(
    workbook,
    records,
    comparison_rows,
    item_comparisons=None,
    summary=None,
):
    """Append the seven requested sheets without removing legacy report sheets."""
    summary = dict(summary or {})
    item_comparisons = item_comparisons or {"comparisons": [], "unkeyed_rows": []}

    total_pages = sum(int(record.get("page_count") or 0) for record in records)
    successful_pages = sum(
        len([page for page in record.get("pages", []) if page.get("status") == "success"])
        for record in records
    )
    failed_pages = sum(max(0, int(record.get("page_count") or 0) - len(record.get("pages", [])))
                       for record in records)
    failed_pages += sum(
        len([page for page in record.get("pages", []) if page.get("status") != "success"])
        for record in records
    )
    mismatches = sum(1 for row in comparison_rows if row.get("status") == "MISMATCH")
    mismatches += sum(
        1 for row in item_comparisons.get("comparisons", [])
        if row.get("status") == "MISMATCH"
    )

    _styled_sheet(
        workbook,
        "Master Summary",
        [
            "Shipment ID", "Document Names", "Processing Status", "Verification Status",
            "Total Pages", "Successful Pages", "Failed Pages", "Processing Time (s)",
            "Total Mismatches", "Missing Fields",
        ],
        [[
            summary.get("shipment_id", ""),
            ", ".join(record.get("document_name", "") for record in records),
            summary.get("processing_status", ""),
            summary.get("verification_status", ""),
            summary.get("total_pages", total_pages),
            summary.get("successful_pages", successful_pages),
            summary.get("failed_pages", failed_pages),
            summary.get("processing_time_seconds", ""),
            summary.get("total_mismatches", mismatches),
            summary.get("missing_fields", ""),
        ]],
    )

    extracted_rows = []
    missing_rows = []
    for record in records:
        common = {
            "shipment_id": summary.get("shipment_id", ""),
            "document": record.get("document_name", ""),
            "role": record.get("role", ""),
            "document_type": record.get("document_type", ""),
        }
        page_for_field = record.get("field_source_pages") or {}
        for field, value in _records_fields(record).items():
            value = str(value or "")
            status = "FOUND" if value.strip() else "MISSING"
            extracted_rows.append([
                common["shipment_id"], common["document"], common["role"],
                common["document_type"], field, value,
                page_for_field.get(field, ""), status,
            ])
            if status == "MISSING":
                missing_rows.append([
                    common["document"], common["role"], page_for_field.get(field, ""),
                    "Structured field", field, "MISSING",
                ])
        for field, value in (record.get("additional_fields") or {}).items():
            extracted_rows.append([
                common["shipment_id"], common["document"], common["role"],
                common["document_type"], field, str(value or ""), "",
                "FOUND" if str(value or "").strip() else "MISSING",
            ])

    _styled_sheet(
        workbook,
        "Extracted Data",
        ["Shipment ID", "Document", "Role", "Document Type", "Field", "Value", "Source Page", "Status"],
        extracted_rows,
    )

    item_headers = [
        "Shipment ID", "Document", "Role", "Page", "Table", "Row", "Sr. No.",
        "Order Number", "Part Number", "Item Name", "Description", "Quantity",
        "UOM", "Unit Price", "Amount", "Currency", "Net Weight", "Gross Weight",
        "Packages", "Measurement", "Container Number", "Missing Fields", "Status",
    ]
    item_rows = []
    for record in records:
        for item in record.get("items", []):
            values = item.get("values") or {}
            item_rows.append([
                summary.get("shipment_id", ""),
                record.get("document_name", ""),
                record.get("role", ""),
                item.get("page", ""),
                item.get("table_index", ""),
                item.get("row_index", ""),
                values.get("serial_number", ""),
                values.get("order_number", ""),
                values.get("part_number", ""),
                values.get("item_name", ""),
                values.get("description", ""),
                values.get("quantity", ""),
                values.get("uom", ""),
                values.get("unit_price", ""),
                values.get("amount", ""),
                values.get("currency", ""),
                values.get("net_weight", ""),
                values.get("gross_weight", ""),
                values.get("packages", ""),
                values.get("measurement", ""),
                values.get("container_number", ""),
                ", ".join(item.get("missing_fields", [])),
                item.get("row_type", ""),
            ])
            if item.get("row_type") == "item" and item.get("missing_fields"):
                missing_rows.append([
                    record.get("document_name", ""), record.get("role", ""),
                    item.get("page", ""), "Item table row",
                    ", ".join(item["missing_fields"]), "MISSING",
                ])
    _styled_sheet(workbook, "Item Details", item_headers, item_rows)

    comparison_data = []
    for row in comparison_rows:
        field = row.get("field_name", "")
        for entry in row.get("documents", []):
            comparison_data.append([
                field, "", entry.get("document_name", ""), entry.get("role", ""),
                entry.get("value", ""), row.get("status", ""),
                ", ".join(row.get("expected_roles", [])), "",
            ])
    for row in item_comparisons.get("comparisons", []):
        for entry in row.get("documents", []):
            comparison_data.append([
                row.get("field_name", ""), row.get("item_key", ""),
                entry.get("document_name", ""), entry.get("role", ""),
                entry.get("value", ""), row.get("status", ""),
                "Cross-document item match", "",
            ])
    for row in item_comparisons.get("unkeyed_rows", []):
        comparison_data.append([
            "item_row", "", row.get("document_name", ""), row.get("role", ""),
            row.get("values", {}), "MANUAL_REVIEW", "", row.get("reason", ""),
        ])
    _styled_sheet(
        workbook,
        "Document Comparison",
        ["Field", "Item Key", "Document", "Role", "Extracted Value", "Status", "Reference", "Difference / Note"],
        comparison_data,
    )

    _styled_sheet(
        workbook,
        "Missing Data",
        ["Document", "Role", "Page", "Section", "Field", "Status"],
        missing_rows,
    )

    raw_rows = []
    max_cell = 32000
    for record in records:
        pages = record.get("pages") or []
        if not pages:
            text = str(record.get("raw_text") or "")
            pages = [{"page": "", "status": record.get("status", ""), "complete_text": text}]
        for page in pages:
            text = str(page.get("complete_text") or "")
            chunks = [text[i:i + max_cell] for i in range(0, len(text), max_cell)] or [""]
            for chunk_index, chunk in enumerate(chunks, start=1):
                raw_rows.append([
                    record.get("document_name", ""), record.get("role", ""),
                    page.get("page", ""), page.get("status", ""),
                    chunk_index, chunk,
                ])
    _styled_sheet(
        workbook,
        "OCR Raw Text",
        ["Document", "Role", "Page", "Page Status", "Text Segment", "Complete OCR Text"],
        raw_rows,
    )

    processing_rows = []
    for record in records:
        pages = record.get("pages") or []
        for page in pages:
            processing_rows.append([
                record.get("document_name", ""), page.get("page", ""),
                page.get("status", ""), page.get("processing_time_seconds", ""),
                page.get("dpi", ""), record.get("ocr_model", ""),
                page.get("error", ""),
            ])
    _styled_sheet(
        workbook,
        "Processing Log",
        ["Document", "Page", "Status", "Processing Time (s)", "DPI", "OCR Model", "Error"],
        processing_rows,
    )
