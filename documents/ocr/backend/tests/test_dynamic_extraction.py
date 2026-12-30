"""Unit tests for the dynamic extraction service and router wiring.

These tests are pure Python: no GPU, no database, no live OCR pipeline.
"""

import unittest
from pathlib import Path

import sys

# Ensure the backend package is importable regardless of the CWD.
BACKEND_DIR = Path(__file__).resolve().parents[1]
OCR_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services import dynamic_extraction_service as des  # noqa: E402


def _importable(module_name):
    try:
        __import__(module_name)
        return True
    except ImportError:
        return False


def _page(page_number, text, block_label="text"):
    return {
        "page": page_number,
        "status": "success",
        "complete_text": text,
        "blocks": [
            {"block_id": i, "block_label": block_label, "text": line}
            for i, line in enumerate(text.split("\n"))
        ],
        "tables": [],
        "images": [],
    }


SAMPLE_CONTENT = {
    "page_count": 2,
    "successful_pages": 2,
    "pages": [
        _page(
            1,
            "Commercial Invoice\n"
            "Invoice No: INV-2026-00123\n"
            "Invoice Date: 27.07.2026\n"
            "Invoice Value USD 1,250.50\n"
            "Currency: USD\n",
        ),
        _page(
            2,
            "Bill of Export\n"
            "BE No: 9945158\n"
            "BE Date: 27.07.2026\n",
        ),
    ],
    "tables": [],
    "items": [],
    "complete_text": (
        "Commercial Invoice\n"
        "Invoice No: INV-2026-00123\n"
        "Invoice Date: 27.07.2026\n"
        "Invoice Value USD 1,250.50\n"
        "Currency: USD\n"
        "Bill of Export\n"
        "BE No: 9945158\n"
        "BE Date: 27.07.2026\n"
    ),
}


class FieldKindTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(des._field_kind("BE Date"), "date")
        self.assertEqual(des._field_kind("Invoice Date"), "date")
        self.assertEqual(des._field_kind("Invoice Number"), "identifier")
        self.assertEqual(des._field_kind("Invoice Value"), "number")
        self.assertEqual(des._field_kind("Currency"), "currency")
        self.assertEqual(des._field_kind("Supplier Name"), "text")
        self.assertEqual(des._field_kind("Port Code"), "identifier")
        self.assertEqual(des._field_kind("Quantity"), "number")


class LabelCandidateTests(unittest.TestCase):
    def test_specific_aliases_first(self):
        candidates = des._label_candidates("Invoice Number", [])
        self.assertIn("invoice number", candidates)
        self.assertEqual(candidates[0], "invoice number")

    def test_custom_hints_used(self):
        candidates = des._label_candidates("BE Date", ["b/e date"])
        self.assertIn("b/e date", candidates)


class ExtractionTests(unittest.TestCase):
    def test_invoice_number(self):
        result = des.extract_field(SAMPLE_CONTENT, "Invoice Number")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "INV-2026-00123")
        self.assertIn(1, result["pages"])

    def test_invoice_date(self):
        result = des.extract_field(SAMPLE_CONTENT, "Invoice Date")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "27.07.2026")
        self.assertEqual(result["pages"], [1])

    def test_invoice_value_with_currency(self):
        result = des.extract_field(SAMPLE_CONTENT, "Invoice Value")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "1,250.50")
        self.assertIn(1, result["pages"])
        self.assertTrue(result["evidence"])

    def test_be_date(self):
        result = des.extract_field(SAMPLE_CONTENT, "BE Date")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "27.07.2026")
        self.assertEqual(result["pages"], [2])

    def test_be_number(self):
        result = des.extract_field(SAMPLE_CONTENT, "BE Number")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "9945158")
        self.assertEqual(result["pages"], [2])

    def test_currency_returns_code_not_number(self):
        result = des.extract_field(SAMPLE_CONTENT, "Currency")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "USD")

    def test_invoice_number_fragment_rejected(self):
        content = {
            "page_count": 1,
            "successful_pages": 1,
            "pages": [_page(1, "Invoice No: 3.INV.\n")],
            "tables": [],
            "items": [],
            "complete_text": "Invoice No: 3.INV.\n",
        }
        result = des.extract_field(content, "Invoice Number")
        self.assertEqual(result["status"], "N/A")

    def test_missing_field(self):
        result = des.extract_field(SAMPLE_CONTENT, "Duty Amount")
        self.assertEqual(result["status"], "N/A")
        self.assertEqual(result["value"], "")

    def test_evidence_contains_context(self):
        result = des.extract_field(SAMPLE_CONTENT, "Invoice Number")
        self.assertIn("INV-2026-00123", result["evidence"])


class TableExtractionTests(unittest.TestCase):
    def test_key_value_table(self):
        content = {
            "page_count": 1,
            "successful_pages": 1,
            "pages": [_page(1, "")],
            "tables": [
                {
                    "page": 1,
                    "table_index": 0,
                    "rows": [
                        [
                            {"text": "Invoice Value", "attributes": {}},
                            {"text": "USD 99,000.00", "attributes": {}},
                        ],
                        [
                            {"text": "Invoice Date", "attributes": {}},
                            {"text": "15.01.2026", "attributes": {}},
                        ],
                    ],
                }
            ],
            "items": [],
        }
        value = des.extract_field(content, "Invoice Value")
        self.assertEqual(value["status"], "FOUND")
        self.assertEqual(value["source"], "table")
        self.assertEqual(value["value"], "99,000.00")

        date = des.extract_field(content, "Invoice Date")
        self.assertEqual(date["status"], "FOUND")
        self.assertEqual(date["value"], "15.01.2026")


ITEMS_CONTENT = {
    "page_count": 1,
    "successful_pages": 1,
    "pages": [_page(1, "")],
    "tables": [],
    "items": [
        {
            "page": 1,
            "row_type": "item",
            "values": {
                "part_number": "P001",
                "item_name": "Product A",
                "description": "Product A",
                "quantity": "100",
                "uom": "PCS",
            },
        },
        {
            "page": 1,
            "row_type": "item",
            "values": {
                "part_number": "P002",
                "item_name": "Product B",
                "description": "Product B",
                "quantity": "250",
                "uom": "PCS",
            },
        },
    ],
    "complete_text": "",
}


class ProductTests(unittest.TestCase):
    def test_quantity_extracts_all_product_rows(self):
        result = des.extract_field(ITEMS_CONTENT, "Quantity")
        self.assertEqual(result["status"], "AMBIGUOUS")
        values = {item["value"] for item in result["possible_values"]}
        self.assertEqual(values, {"100", "250"})
        # Relationship between product and quantity is preserved via context.
        for item in result["possible_values"]:
            self.assertTrue(item.get("context", {}).get("part_number"))
            self.assertEqual(item["context"]["quantity"], item["value"])

    def test_part_number_extracts_all_products(self):
        result = des.extract_field(ITEMS_CONTENT, "Part Number")
        self.assertEqual(result["status"], "AMBIGUOUS")
        values = {item["value"] for item in result["possible_values"]}
        self.assertEqual(values, {"P001", "P002"})

    def test_single_quantity_is_found(self):
        content = {
            "page_count": 1,
            "successful_pages": 1,
            "pages": [_page(1, "")],
            "tables": [],
            "items": [
                {
                    "page": 1,
                    "row_type": "item",
                    "values": {"part_number": "P001", "quantity": "100", "uom": "PCS"},
                },
            ],
            "complete_text": "",
        }
        result = des.extract_field(content, "Quantity")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "100")


BE_PRODUCT_CONTENT = {
    "page_count": 1,
    "successful_pages": 1,
    "pages": [_page(2, "")],
    "tables": [
        {
            "page": 2,
            "table_index": 0,
            "grid": [
                ["", "1.S NO.", "2.CTH", "3.DESCRIPTION", "4.UNIT PRICE",
                 "5.QUANTITY", "6.UQC", "7.AMOUNT"],
                ["", "1", "85051900", "M01C21P1C10 Magnet", ".312000",
                 "40128.000000", "PCS", "12519.94"],
                ["", "2", "85051900", "M01C21P1C10 Magnet", ".285000",
                 "5472.000000", "PCS", "1559.52"],
            ],
        },
    ],
    "items": [],
    "complete_text": "",
}


class BeProductTableTests(unittest.TestCase):
    def test_quantity_extracts_all_be_product_rows(self):
        result = des.extract_field(BE_PRODUCT_CONTENT, "Quantity")
        self.assertEqual(result["status"], "AMBIGUOUS")
        values = {item["value"] for item in result["possible_values"]}
        self.assertEqual(values, {"40128.000000", "5472.000000"})
        for item in result["possible_values"]:
            context = item.get("context", {})
            self.assertTrue(context.get("serial_number"))
            self.assertEqual(context["uom"], "PCS")
            self.assertEqual(context["quantity"], item["value"])

    def test_description_single_when_rows_match(self):
        result = des.extract_field(BE_PRODUCT_CONTENT, "Description")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "M01C21P1C10 Magnet")

    def test_uom_extracted(self):
        result = des.extract_field(BE_PRODUCT_CONTENT, "UOM")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "PCS")

    def test_hs_code_extracted(self):
        result = des.extract_field(BE_PRODUCT_CONTENT, "HS Code")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "85051900")

    def test_part_number_n_a_without_column(self):
        # BE has no genuine Part Number column; S.NO must NOT be used.
        result = des.extract_field(BE_PRODUCT_CONTENT, "Part Number")
        self.assertEqual(result["status"], "N/A")
        self.assertEqual(result["value"], "")

    def test_part_number_extracted_when_column_exists(self):
        content = {
            "page_count": 1,
            "successful_pages": 1,
            "pages": [_page(2, "")],
            "tables": [
                {
                    "page": 2,
                    "table_index": 0,
                    "grid": [
                        ["", "PART NO", "3.DESCRIPTION", "4.UNIT PRICE",
                         "5.QUANTITY", "6.UQC", "7.AMOUNT"],
                        ["", "PN-001", "Widget A", "1.50", "10", "PCS", "15.00"],
                        ["", "PN-002", "Widget B", "2.00", "20", "PCS", "40.00"],
                    ],
                },
            ],
            "items": [],
            "complete_text": "",
        }
        result = des.extract_field(content, "Part Number")
        self.assertEqual(result["status"], "AMBIGUOUS")
        values = {item["value"] for item in result["possible_values"]}
        self.assertEqual(values, {"PN-001", "PN-002"})

    def test_duties_table_not_treated_as_product(self):
        # A duties table has description/qty/uqc but no unit price.
        content = {
            "page_count": 1,
            "successful_pages": 1,
            "pages": [_page(3, "")],
            "tables": [
                {
                    "page": 3,
                    "table_index": 0,
                    "grid": [
                        ["1.INVSNO", "3.CTH", "5.ITEM DESCRIPTION",
                         "15.S.QTY", "16.S.UQC", "Amount"],
                        ["1", "85051900", "M01C21P1C10 Magnet",
                         "40128", "PCS", "12519.94"],
                    ],
                },
            ],
            "items": [],
            "complete_text": "",
        }
        rows = des._extract_be_product_rows(content)
        self.assertEqual(rows, [])


AMBIGUOUS_CONTENT = {
    "page_count": 2,
    "successful_pages": 2,
    "pages": [
        _page(1, "Invoice Value: 1,250.50\n"),
        _page(2, "Invoice Value: 2,500.00\n"),
    ],
    "tables": [],
    "items": [],
    "complete_text": "Invoice Value: 1,250.50\nInvoice Value: 2,500.00\n",
}


class AmbiguityTests(unittest.TestCase):
    def test_ambiguous_field_reports_all_values(self):
        result = des.extract_field(AMBIGUOUS_CONTENT, "Invoice Value")
        self.assertEqual(result["status"], "AMBIGUOUS")
        self.assertEqual(result["value"], "")
        self.assertEqual(result["pages"], [1, 2])
        self.assertEqual(len(result["possible_values"]), 2)
        values = {item["value"] for item in result["possible_values"]}
        self.assertEqual(values, {"1,250.50", "2,500.00"})

    def test_duplicate_same_value_is_not_ambiguous(self):
        content = {
            "page_count": 2,
            "successful_pages": 2,
            "pages": [
                _page(1, "Invoice Value: 1,250.50\n"),
                _page(2, "Invoice Value: 1,250.50\n"),
            ],
            "tables": [],
            "items": [],
            "complete_text": "Invoice Value: 1,250.50\nInvoice Value: 1,250.50\n",
        }
        result = des.extract_field(content, "Invoice Value")
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["value"], "1,250.50")


class ExportTests(unittest.TestCase):
    @unittest.skipUnless(_importable("openpyxl"), "openpyxl not installed")
    def test_export_results_to_excel(self):
        info = {
            "document_name": "invoice.pdf",
            "document_type": "Commercial Invoice",
            "country": "China",
        }
        results = [
            {
                "field": "Invoice Number",
                "status": "FOUND",
                "value": "INV-123",
                "pages": [1],
                "evidence": "Invoice No: INV-123",
            },
            {
                "field": "HS Code",
                "status": "N/A",
                "value": "",
                "pages": [],
                "evidence": "",
            },
            {
                "field": "Invoice Value",
                "status": "AMBIGUOUS",
                "value": "",
                "pages": [1, 2],
                "possible_values": [
                    {"value": "1,250.50", "pages": [1], "evidence": "Invoice Value: 1,250.50"},
                    {"value": "2,500.00", "pages": [2], "evidence": "Invoice Value: 2,500.00"},
                ],
                "evidence": "",
            },
        ]
        data = des.export_results_to_excel(info, results)
        self.assertTrue(data.startswith(b"PK"))  # valid xlsx (zip) signature

        from openpyxl import load_workbook
        import io

        sheet = load_workbook(io.BytesIO(data)).active
        rows = list(sheet.iter_rows(values_only=True))

        self.assertEqual(
            rows[0],
            (
                "Document Name", "Document Type", "Country", "Field Name",
                "Extracted Value", "Page Number", "Status", "Evidence",
            ),
        )
        # FOUND row, N/A row, then two separate AMBIGUOUS rows.
        self.assertEqual(rows[1][3], "Invoice Number")
        self.assertEqual(rows[1][4], "INV-123")
        self.assertEqual(rows[1][6], "Found")

        self.assertEqual(rows[2][3], "HS Code")
        self.assertEqual(rows[2][4], "N/A")
        self.assertEqual(rows[2][5], "-")
        self.assertEqual(rows[2][6], "N/A")

        ambiguous_rows = [row for row in rows if row[6] == "AMBIGUOUS"]
        self.assertEqual(len(ambiguous_rows), 2)
        self.assertEqual({row[4] for row in ambiguous_rows}, {"1,250.50", "2,500.00"})


class RouterWiringTests(unittest.TestCase):
    @unittest.skipUnless(
        _importable("fastapi"),
        "fastapi not installed in this environment",
    )
    def test_extract_routes_registered(self):
        if str(OCR_ROOT) not in sys.path:
            sys.path.insert(0, str(OCR_ROOT))
        from backend.main import app

        schema = app.openapi()
        paths = schema["paths"]
        self.assertIn("/api/documents/{doc_id}/extract", paths)
        self.assertIn("/api/documents/{doc_id}/extract/export", paths)
        self.assertIn("/api/documents/{doc_id}/fields", paths)
        self.assertIn("/api/documents/{doc_id}/info", paths)


@unittest.skipUnless(
    _importable("fastapi") and _importable("httpx"),
    "fastapi/httpx not installed in this environment",
)
class ApiSmokeTests(unittest.TestCase):
    def _make_client(self):
        import json
        import tempfile

        if str(OCR_ROOT) not in sys.path:
            sys.path.insert(0, str(OCR_ROOT))

        from fastapi.testclient import TestClient

        from backend.database import get_db
        from backend.main import app

        class FakeDocument:
            id = 1
            original_filename = "invoice.pdf"
            stored_path = ""
            page_count = 2
            document_type = "Commercial Invoice"
            country = "China"
            status = "processed"
            fields = []

            def __init__(self, ocr_folder):
                self.ocr_folder = str(ocr_folder)

        class FakeDB:
            def __init__(self, document):
                self._document = document

            def get(self, model, identifier):  # noqa: ARG002
                return self._document

        tmp = tempfile.TemporaryDirectory()
        content_path = Path(tmp.name) / "complete_content.json"
        content_path.write_text(json.dumps(SAMPLE_CONTENT), encoding="utf-8")

        app.dependency_overrides[get_db] = lambda: FakeDB(FakeDocument(tmp.name))
        return TestClient(app), app, tmp

    def test_extract_endpoint(self):
        client, app, tmp = self._make_client()
        try:
            response = client.post(
                "/api/documents/1/extract",
                json={"fields": ["Invoice Number", "BE Date", "Duty Amount"]},
            )
        finally:
            app.dependency_overrides.clear()
            tmp.cleanup()

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["document_id"], 1)
        self.assertEqual(payload["content_source"], "saved_ocr")

        by_field = {item["field"]: item for item in payload["results"]}
        self.assertEqual(by_field["Invoice Number"]["value"], "INV-2026-00123")
        self.assertEqual(by_field["Invoice Number"]["status"], "FOUND")
        self.assertEqual(by_field["BE Date"]["value"], "27.07.2026")
        self.assertEqual(by_field["BE Date"]["pages"], [2])
        self.assertEqual(by_field["Duty Amount"]["status"], "N/A")

    def test_info_endpoint(self):
        client, app, tmp = self._make_client()
        try:
            response = client.get("/api/documents/1/info")
        finally:
            app.dependency_overrides.clear()
            tmp.cleanup()

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["document_name"], "invoice.pdf")
        self.assertEqual(payload["document_type"], "Commercial Invoice")
        self.assertEqual(payload["country"], "China")
        self.assertEqual(payload["total_pages"], 2)
        self.assertEqual(payload["ocr_status"], "Completed")

    def test_export_endpoint(self):
        client, app, tmp = self._make_client()
        try:
            response = client.post(
                "/api/documents/1/extract/export",
                json={"fields": ["Invoice Number", "BOE Date"]},
            )
        finally:
            app.dependency_overrides.clear()
            tmp.cleanup()

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            response.headers["content-type"],
        )
        self.assertTrue(response.content.startswith(b"PK"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
