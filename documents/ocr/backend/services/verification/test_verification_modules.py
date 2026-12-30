import json
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook

from backend.services.verification.complete_content import extract_document_content
from backend.services.verification.document_comparator import compare_item_rows
from backend.services.verification.field_validator import validate_fields_against_text
from backend.services.verification.image_content_extractor import build_image_manifest
from backend.services.verification.ocr_accuracy_analyzer import analyze_ocr_accuracy
from backend.services.verification.table_extractor import parse_table_content
from backend.services.verification.verification_report import add_verification_sheets
from backend.services.comparison_service import values_equal


class TableExtractionTests(unittest.TestCase):
    def test_preserves_spans_empty_rows_and_item_rows(self):
        markup = (
            "<table><tr><th>Part No</th><th>Description</th><th>Quantity</th></tr>"
            '<tr><td rowspan="2">P-1</td><td>MAGNET</td><td>2,000</td></tr>'
            "<tr><td>MAGNET B</td><td>3,000</td></tr>"
            '<tr><td colspan="3"></td></tr>'
            '<tr><td colspan="2">TOTAL</td><td>5,000</td></tr></table>'
        )
        table = parse_table_content(markup, page=1)[0]
        rows = table["item_rows"]

        self.assertEqual(table["column_mapping"]["part_number"], 0)
        self.assertEqual(rows[0]["row_type"], "item")
        self.assertEqual(rows[1]["values"]["part_number"], "P-1")
        self.assertTrue(table["grid"][2][0]["merged"])
        self.assertEqual(rows[2]["row_type"], "empty")
        self.assertEqual(rows[3]["row_type"], "total")


class ComparisonTests(unittest.TestCase):
    def test_scalar_comparison_preserves_numeric_precision_and_exact_text(self):
        self.assertFalse(values_equal("invoice_value", "1.23451", "1.23452"))
        self.assertTrue(values_equal("invoice_value", "32,993.280 USD", "32993.28"))
        self.assertFalse(values_equal("item_description", "MAGNET", "MAGNETIC"))

    def test_exact_numeric_comparison_and_unavailable_document(self):
        common = {
            "row_type": "item",
            "values": {
                "part_number": "P-1",
                "quantity": "92,160",
                "amount": "32,993.280",
            },
        }
        documents = [
            {"id": 1, "name": "invoice.pdf", "role": "invoice", "status": "processed", "items": [common]},
            {"id": 2, "name": "export.pdf", "role": "export", "status": "processed", "items": [
                {**common, "values": {**common["values"], "quantity": "92160", "amount": "32993.28"}},
            ]},
            {"id": 3, "name": "customs.pdf", "role": "customs", "status": "uploaded", "items": []},
        ]

        result = compare_item_rows(documents)
        quantity = next(row for row in result["comparisons"] if row["field_name"] == "quantity")
        amount = next(row for row in result["comparisons"] if row["field_name"] == "amount")

        self.assertEqual(quantity["status"], "NOT_AVAILABLE")
        self.assertEqual(amount["status"], "NOT_AVAILABLE")
        self.assertEqual(amount["difference"], "0.000")

    def test_detects_missing_rows_without_labeling_them_mismatch(self):
        documents = [
            {
                "id": 1, "name": "invoice.pdf", "role": "invoice", "status": "processed",
                "items": [{"row_type": "item", "values": {"part_number": "P-1", "uom": "PC"}}],
            },
            {"id": 2, "name": "export.pdf", "role": "export", "status": "processed", "items": []},
        ]
        result = compare_item_rows(documents)
        uom = next(row for row in result["comparisons"] if row["field_name"] == "uom")
        self.assertEqual(uom["status"], "MISSING")


class AccuracyTests(unittest.TestCase):
    def test_accuracy_metrics_are_explicitly_not_visual_ground_truth(self):
        result = analyze_ocr_accuracy(
            [{"page": 1, "text": "Invoice 123"}, {"page": 2, "text": ""}],
            [
                {"page": 1, "complete_text": "Invoice 12X"},
                {"page": 2, "complete_text": "scanned content"},
            ],
        )
        self.assertFalse(result["ground_truth_confirmed"])
        self.assertEqual(result["summary"]["pages_with_selectable_text"], 1)
        self.assertEqual(result["pages"][1]["cer"]["available"], False)
        self.assertIn("selectable PDF text layer only", result["warning"])

    def test_field_check_does_not_autocorrect_or_claim_verified(self):
        result = validate_fields_against_text(
            {"invoice_number": "INV-123", "invoice_date": ""},
            "",
        )
        self.assertEqual(result[0]["status"], "NOT_AVAILABLE")
        self.assertEqual(result[1]["status"], "MISSING")
        self.assertEqual(result[0]["extracted_value"], "INV-123")


class CompleteContentTests(unittest.TestCase):
    def test_reads_multiple_results_all_pages_and_missing_page_state(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            pages = [
                {
                    "status": "success",
                    "page": 1,
                    "result": [
                        {"res": {"parsing_res_list": [{"block_label": "text", "block_content": "Header"}]}},
                        {"res": {"parsing_res_list": [{"block_label": "text", "block_content": "Body"}]}},
                    ],
                },
                {
                    "status": "success",
                    "page": 2,
                    "result": {"res": {"parsing_res_list": [{"block_label": "text", "block_content": "Footer"}]}},
                },
            ]
            for index, page in enumerate(pages, 1):
                (folder / f"page_{index:03d}.json").write_text(
                    json.dumps(page), encoding="utf-8"
                )

            content = extract_document_content(folder, expected_page_count=3)

        self.assertEqual(content["page_count"], 3)
        self.assertEqual(content["successful_pages"], 2)
        self.assertEqual(content["failed_pages"], 1)
        self.assertEqual(len(content["pages"][0]["blocks"]), 2)
        self.assertIn("Header", content["complete_text"])
        self.assertIn("Body", content["complete_text"])
        self.assertEqual(content["pages"][2]["status"], "failed")

    def test_image_manifest_records_preserved_and_missing_references(self):
        import pymupdf

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image_path = root / "assets/page_001/result_00/imgs/preserved.png"
            image_path.parent.mkdir(parents=True)
            pixmap = pymupdf.Pixmap(
                pymupdf.csRGB,
                pymupdf.IRect(0, 0, 3, 2),
                0,
            )
            pixmap.save(image_path)
            manifest = build_image_manifest(root, [{
                "page": 1,
                "blocks": [
                    {"raw_content": "![preserved](imgs/preserved.png)"},
                    {"raw_content": "![missing](imgs/missing.png)"},
                ],
            }])

        self.assertEqual(manifest["reference_count"], 2)
        self.assertEqual(manifest["preserved_count"], 1)
        preserved = next(asset for asset in manifest["assets"] if asset["preserved"])
        self.assertEqual((preserved["width"], preserved["height"]), (3, 2))


class WorkbookTests(unittest.TestCase):
    def test_adds_required_sheets_and_page_wise_raw_text(self):
        workbook = Workbook()
        record = {
            "document_name": "invoice.pdf",
            "role": "commercial_invoice",
            "document_type": "Commercial Invoice",
            "invoice_number": "CN-1",
            "page_count": 1,
            "pages": [{
                "page": 1, "status": "success", "complete_text": "Full page OCR text",
                "processing_time_seconds": 2.1, "dpi": 200,
            }],
            "items": [{
                "page": 1, "table_index": 0, "row_index": 1, "row_type": "item",
                "values": {"part_number": "P-1", "quantity": "2"},
                "missing_fields": [],
            }],
            "raw_text": "Full page OCR text",
        }
        add_verification_sheets(
            workbook,
            [record],
            [],
            summary={"shipment_id": "S-1", "processing_status": "Verification Completed"},
        )

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "report.xlsx"
            workbook.save(path)
            loaded = load_workbook(path, read_only=True)
            self.assertTrue({
                "Master Summary", "Extracted Data", "Item Details",
                "Document Comparison", "Missing Data", "OCR Raw Text",
                "Processing Log",
            }.issubset(loaded.sheetnames))
            raw_sheet = loaded["OCR Raw Text"]
            self.assertEqual(raw_sheet["F2"].value, "Full page OCR text")
            self.assertEqual(loaded["Item Details"]["I2"].value, "P-1")
            loaded.close()


if __name__ == "__main__":
    unittest.main()
