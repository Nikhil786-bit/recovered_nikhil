"""Excel report generation.

Preserves the existing extract_fields.create_workbook() output (Master Data,
Country sheets, Shipment Comparison, Page Classification, Field Status,
Missing Data, Raw OCR Text) and adds rule-based comparison + discrepancy sheets.
"""

from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .. import config
from . import extraction_service as es
from .verification.verification_report import add_verification_sheets

# Reuse existing workbook/formatting helpers
ef = es.ef


def generate_report(
    records,
    comparison_rows,
    batch_id=None,
    batch_name="",
    output_path=None,
    item_comparisons=None,
    summary=None,
):
    """Generate an Excel workbook for a batch.

    records: list of extract_fields-compatible record dicts (with raw_text).
    comparison_rows: list of dicts from comparison_service.compare_group().
    """
    groups = defaultdict(list)
    for r in records:
        key = (
            r.get("country") or "Unknown",
            (r.get("invoice_number") or batch_name or "UNGROUPED").upper(),
        )
        groups[key].append(r)

    # Keep Excel cell size under the 32,767 character limit
    safe_records = [
        {**r, "raw_text": str(r.get("raw_text") or "")[:32000]} for r in records
    ]

    # Existing 7-sheet workbook (unchanged functionality)
    wb = ef.create_workbook(safe_records, dict(groups))

    # ----- Improved comparison sheet (field-specific rules) -----
    comp_rows = []
    for row in comparison_rows:
        comp_rows.append([
            row["field_name"],
            row["status"],
            ", ".join(es.config.ROLE_LABELS.get(r, r) for r in row.get("expected_roles", [])),
            row.get("source_count", 0),
            " | ".join(v["value"] for v in row.get("values", [])),
            " | ".join(
                f'{v["document_name"]}: {v["value"]}'
                for v in row.get("values", [])
            ),
        ])

    ef.add_sheet(
        wb,
        "Comparison (Rules)",
        ["Field", "Status", "Expected In", "Source Count", "Values", "Document Values"],
        comp_rows,
    )

    # ----- Comparison matrix: field x document -----
    doc_names = []
    for row in comparison_rows:
        for entry in row.get("documents", []):
            name = f'{entry.get("document_name", "doc")} [{entry.get("role", "")}]'
            if name not in doc_names:
                doc_names.append(name)

    matrix_headers = ["Field", "Overall Status"] + doc_names
    matrix_rows = []
    for row in comparison_rows:
        by_doc = {}
        for entry in row.get("documents", []):
            name = f'{entry.get("document_name", "doc")} [{entry.get("role", "")}]'
            val = entry.get("value", "")
            st = entry.get("status", "")
            if st == "NOT_APPLICABLE":
                by_doc[name] = "N/A"
            elif st == "MISSING":
                by_doc[name] = "MISSING"
            else:
                by_doc[name] = val
        matrix_rows.append(
            [row["field_name"], row["status"]] + [by_doc.get(n, "") for n in doc_names]
        )

    ef.add_sheet(wb, "Comparison Matrix", matrix_headers, matrix_rows)

    # ----- Discrepancy report -----
    disc_headers = ["Field", "Status", "Document", "Role", "Value"]
    disc_rows = []
    for row in comparison_rows:
        if row["status"] not in ("MISMATCH", "MISSING", "NEEDS_REVIEW"):
            continue
        for entry in row.get("documents", []):
            if entry.get("status") in ("FOUND", "MISSING"):
                disc_rows.append([
                    row["field_name"],
                    row["status"],
                    entry.get("document_name", ""),
                    entry.get("role", ""),
                    entry.get("value", "") or "(missing)",
                ])
    ef.add_sheet(wb, "Discrepancy Report", disc_headers, disc_rows)

    # ----- Batch summary -----
    ef.add_sheet(
        wb,
        "Batch Summary",
        ["Item", "Value"],
        [
            ["Batch ID", batch_id if batch_id is not None else ""],
            ["Batch Name", batch_name],
            ["Generated At", datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
            ["Documents", len(records)],
            ["Comparison Fields", len(comparison_rows)],
            ["Matches", sum(1 for r in comparison_rows if r["status"] == "MATCH")],
            ["Mismatches", sum(1 for r in comparison_rows if r["status"] == "MISMATCH")],
            ["Missing", sum(1 for r in comparison_rows if r["status"] == "MISSING")],
            ["Needs Review", sum(1 for r in comparison_rows if r["status"] == "NEEDS_REVIEW")],
            ["Not Applicable", sum(1 for r in comparison_rows if r["status"] == "NOT_APPLICABLE")],
        ],
    )

    add_verification_sheets(
        wb,
        safe_records,
        comparison_rows,
        item_comparisons=item_comparisons,
        summary=summary,
    )

    if output_path is None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        base = Path(config.REPORTS_DIR) / f"verification_report_batch_{batch_id or 'x'}_{stamp}"
        output_path = base.with_suffix(".xlsx")
        suffix = 1
        while output_path.exists():
            output_path = base.with_name(f"{base.name}_{suffix}").with_suffix(".xlsx")
            suffix += 1
    else:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return str(output_path)
