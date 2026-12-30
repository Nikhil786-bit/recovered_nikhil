"""Tests for the OCR inference retry and the Excel fallback record fix."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BACKEND_DIR = Path(__file__).resolve().parents[1]
OCR_ROOT = BACKEND_DIR.parent
if str(OCR_ROOT) not in sys.path:
    sys.path.insert(0, str(OCR_ROOT))

from backend.services import ocr_service  # noqa: E402

MARKER = ocr_service._STATIC_GRAPH_ERROR_MARKER


class _FakePipeline:
    """Pipeline stub whose predict() pops from a list of responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def predict(self, input=None):
        self.calls += 1
        response = self.responses.pop(0) if self.responses else None
        if isinstance(response, Exception):
            raise response
        return response


class OcrRetryTests(unittest.TestCase):
    def test_normal_success_no_retry(self):
        pipeline = _FakePipeline(["ok"])
        with mock.patch.object(ocr_service, "reset_pipeline") as reset, \
                mock.patch.object(ocr_service, "get_pipeline") as get:
            result = ocr_service._predict_page(pipeline, "page.png")
        self.assertEqual(result, "ok")
        self.assertEqual(pipeline.calls, 1)
        reset.assert_not_called()
        get.assert_not_called()

    def test_static_graph_error_retries_once_and_succeeds(self):
        # Same pipeline fails once, then succeeds — no reset/reinit must occur.
        pipeline = _FakePipeline([
            RuntimeError(f"Exception from the 'vlm' worker: {MARKER}"),
            {"page": 1},
        ])
        with mock.patch.object(ocr_service, "reset_pipeline") as reset, \
                mock.patch.object(ocr_service, "get_pipeline") as get:
            result = ocr_service._predict_page(pipeline, "page.png")
        self.assertEqual(result, {"page": 1})
        self.assertEqual(pipeline.calls, 2)
        reset.assert_not_called()
        get.assert_not_called()

    def test_retry_failure_preserves_original_error(self):
        # Same pipeline fails twice with the static-graph error.
        pipeline = _FakePipeline([
            RuntimeError(f"Exception from the 'vlm' worker: {MARKER}"),
            RuntimeError(f"Exception from the 'vlm' worker: {MARKER}"),
        ])
        with mock.patch.object(ocr_service, "reset_pipeline") as reset, \
                mock.patch.object(ocr_service, "get_pipeline") as get:
            with self.assertRaises(RuntimeError) as ctx:
                ocr_service._predict_page(pipeline, "page.png")
        self.assertIn(MARKER, str(ctx.exception))
        self.assertEqual(pipeline.calls, 2)
        reset.assert_not_called()
        get.assert_not_called()

    def test_unrelated_exception_does_not_retry(self):
        failing = _FakePipeline([ValueError("some unrelated error")])
        with mock.patch.object(ocr_service, "reset_pipeline") as reset, \
                mock.patch.object(ocr_service, "get_pipeline") as get:
            with self.assertRaises(ValueError):
                ocr_service._predict_page(failing, "page.png")
        self.assertEqual(failing.calls, 1)
        reset.assert_not_called()
        get.assert_not_called()


class ExcelFallbackTests(unittest.TestCase):
    def test_report_generates_with_empty_failed_record(self):
        from backend.services import excel_service

        record = {
            "country": "China",
            "document_name": "failed.pdf",
            "document_type": "",
            "role": "commercial_invoice",
            "status": "failed",
            "error_message": "OCR extraction returned no pages",
            "invoice_number": "",
            "invoice_date": "",
            "invoice_value": "",
            "currency": "",
            "assessment_value": "",
            "duty_amount": "",
            "item_name": "",
            "item_description": "",
            "item_quantity": "",
            "source_pages": "",
            "page_count": 0,
            "pages": [],
            "items": [],
            "raw_text": "",
        }
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "report.xlsx"
            path = excel_service.generate_report(
                [record], [], batch_id=1, batch_name="failed batch",
                output_path=str(output_path),
            )
            self.assertTrue(Path(path).is_file())


class SerializationAndTimingTests(unittest.TestCase):
    def test_ocr_lock_is_held_during_run_and_released(self):
        self.assertFalse(ocr_service._ocr_lock.locked())

    def test_lock_released_after_pipeline_init_error(self):
        with mock.patch.object(
            ocr_service, "get_pipeline", side_effect=RuntimeError("init boom")
        ):
            with self.assertRaises(RuntimeError):
                ocr_service.run_ocr_pdf("fake.pdf", "/tmp/ocr_lock_test", "China")
        # The lock must be free again after the exception.
        self.assertTrue(ocr_service._ocr_lock.acquire(blocking=False))
        ocr_service._ocr_lock.release()

    def test_run_ocr_pdf_records_timings_and_gpu_memory(self):
        class _FakeDoc:
            def __len__(self):
                return 1

            def __getitem__(self, _index):
                class _Page:
                    def get_pixmap(self, **kwargs):
                        return self

                    def save(self, _path):
                        return None

                return _Page()

            def close(self):
                return None

        class _FakePipeline:
            def predict(self, input=None):
                class _Result:
                    json = {"res": {"parsing_res_list": []}}

                return [_Result()]

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                ocr_service, "get_pipeline", return_value=_FakePipeline()
            ), mock.patch.object(
                ocr_service, "preserve_result_assets",
                return_value={"status": "ok"},
            ), mock.patch.object(
                ocr_service, "extract_document_content",
                return_value={"pages": []},
            ), mock.patch.object(
                ocr_service, "write_image_manifest", return_value={},
            ), mock.patch.object(
                ocr_service, "_gpu_memory_mib", side_effect=[1000, 1010]
            ), mock.patch("pymupdf.open", return_value=_FakeDoc()):
                stats = ocr_service.run_ocr_pdf("fake.pdf", tmp, "China")

        self.assertEqual(stats["success"], 1)
        self.assertEqual(stats["failed"], 0)
        self.assertEqual(stats["gpu_memory_before_mib"], 1000)
        self.assertEqual(stats["gpu_memory_after_mib"], 1010)
        for key in (
            "model_init_seconds", "pdf_open_seconds", "render_seconds",
            "inference_seconds", "parse_seconds", "save_seconds",
            "total_seconds",
        ):
            self.assertIn(key, stats["timings"])
            self.assertGreaterEqual(stats["timings"][key], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
