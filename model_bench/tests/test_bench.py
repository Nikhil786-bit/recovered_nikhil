"""Tests for the isolated OCR benchmark.

Covers:
- backend/frontend folder hash check (frontend optional via --frontend-dir / path)
- McNemar exact + bootstrap unit tests on known small inputs
- adapter tests (markdown_to_blocks, page JSON conversion, command/replay/openai/paddle)
- end-to-end fake-model run -> score -> make_report -> DOCX opens with python-docx
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
MODEL_BENCH = TESTS_DIR.parent
WORKSPACE = MODEL_BENCH.parent

import adapters  # noqa: E402
import bench  # noqa: E402
import bench_stats  # noqa: E402
import make_report  # noqa: E402

BASELINE_PATH = TESTS_DIR / "baseline_hashes.json"

EXCLUDE_DIR_NAMES = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    "dist",
}


# ---------------------------------------------------------------------------
# Hash helpers
# ---------------------------------------------------------------------------


def tree_hash(root: Path, exclude_top_prefixes: tuple[str, ...] = ()) -> str:
    """Deterministic hash of files under *root* (relative path + bytes)."""
    root = Path(root)
    digest = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIR_NAMES)
        rel_dir = Path(dirpath).relative_to(root)
        if exclude_top_prefixes and rel_dir.parts and rel_dir.parts[0] in exclude_top_prefixes:
            dirnames[:] = []
            continue
        for name in sorted(filenames):
            if name.endswith(".pyc") or name == ".DS_Store":
                continue
            file_path = Path(dirpath) / name
            rel = file_path.relative_to(root).as_posix()
            digest.update(rel.encode("utf-8"))
            digest.update(b"\0")
            with file_path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            digest.update(b"\0")
    return "sha256:" + digest.hexdigest()


def _resolve_optional_dir(
    option_value: str | None, env_name: str, candidates: list[Path]
) -> Path:
    if option_value:
        p = Path(option_value)
        return p if p.is_absolute() else (WORKSPACE / p)
    env = os.environ.get(env_name)
    if env:
        p = Path(env)
        return p if p.is_absolute() else (WORKSPACE / p)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def _backend_dir(pytestconfig) -> Path:
    return _resolve_optional_dir(
        pytestconfig.getoption("--backend-dir"),
        "MB_BACKEND_DIR",
        [
            WORKSPACE / "documents" / "ocr" / "backend",
            WORKSPACE / "doc_verifier",
            WORKSPACE / "backend",
        ],
    )


def _frontend_dir(pytestconfig) -> Path:
    return _resolve_optional_dir(
        pytestconfig.getoption("--frontend-dir"),
        "MB_FRONTEND_DIR",
        [
            WORKSPACE / "documents" / "ocr" / "frontend",
            WORKSPACE / "frontend",
        ],
    )


def _baseline() -> dict:
    if not BASELINE_PATH.exists():
        return {}
    return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))


def test_backend_folder_unchanged(pytestconfig):
    backend = _backend_dir(pytestconfig)
    if not backend.exists():
        pytest.skip(f"backend folder not present: {backend}")
    baseline = _baseline().get("backend", {})
    assert baseline.get("hash"), "tests/baseline_hashes.json is missing the backend hash"
    # Runtime data (SQLite/uploads) is intentionally excluded from the hash.
    current = tree_hash(backend, exclude_top_prefixes=("data",))
    assert current == baseline["hash"], (
        f"Backend folder changed! expected {baseline['hash']} got {current} ({backend})"
    )


def test_frontend_folder_unchanged_if_exists(pytestconfig):
    frontend = _frontend_dir(pytestconfig)
    if not frontend.exists():
        pytest.skip(f"frontend folder not present: {frontend}")
    baseline = _baseline().get("frontend", {})
    assert baseline.get("hash"), "tests/baseline_hashes.json is missing the frontend hash"
    # node_modules/ and dist/ are excluded (third-party/build output).
    current = tree_hash(frontend, exclude_top_prefixes=("node_modules", "dist"))
    assert current == baseline["hash"], (
        f"Frontend folder changed! expected {baseline['hash']} got {current} ({frontend})"
    )


# ---------------------------------------------------------------------------
# Stats tests
# ---------------------------------------------------------------------------


def test_mcnemar_exact_known_values():
    assert bench_stats.mcnemar_exact(0, 0) == 1.0
    assert bench_stats.mcnemar_exact(1, 0) == pytest.approx(1.0)
    assert bench_stats.mcnemar_exact(5, 0) == pytest.approx(2 * (1 / 32))
    assert bench_stats.mcnemar_exact(6, 0) == pytest.approx(2 * (1 / 64))
    assert bench_stats.mcnemar_exact(10, 0) == pytest.approx(2 * (1 / 1024))
    assert bench_stats.mcnemar_exact(3, 3) == pytest.approx(1.0)
    assert bench_stats.mcnemar_exact(2, 7) == bench_stats.mcnemar_exact(7, 2)
    assert bench_stats.mcnemar_exact(5, 0) > 0.05
    assert bench_stats.mcnemar_exact(6, 0) < 0.05


def test_paired_mcnemar_counts():
    a = {"x": True, "y": True, "z": False}
    b = {"x": True, "y": False, "z": True}
    res = bench_stats.paired_mcnemar(a, b)
    assert res["n_paired"] == 3
    assert res["b_a_correct_b_wrong"] == 1
    assert res["c_a_wrong_b_correct"] == 1
    assert res["p_value"] == pytest.approx(1.0)
    assert res["significant"] is False


def test_bootstrap_ci_small_known_inputs():
    all_true = bench_stats.bootstrap_accuracy_ci([True] * 20, n_boot=200, seed=1)
    assert all_true["accuracy"] == 1.0
    assert all_true["ci_low"] == 1.0
    assert all_true["ci_high"] == 1.0
    all_false = bench_stats.bootstrap_accuracy_ci([False] * 10, n_boot=200, seed=1)
    assert all_false["accuracy"] == 0.0
    assert all_false["ci_low"] == 0.0
    assert all_false["ci_high"] == 0.0
    mixed = [True] * 8 + [False] * 2
    ci1 = bench_stats.bootstrap_accuracy_ci(mixed, n_boot=500, seed=42)
    ci2 = bench_stats.bootstrap_accuracy_ci(mixed, n_boot=500, seed=42)
    assert ci1 == ci2  # deterministic seed
    assert ci1["accuracy"] == pytest.approx(0.8)
    assert 0.0 <= ci1["ci_low"] <= ci1["accuracy"] <= ci1["ci_high"] <= 1.0
    empty = bench_stats.bootstrap_accuracy_ci([], n_boot=10)
    assert empty["accuracy"] is None and empty["ci_low"] is None


def test_wilson_fallback_and_normalization():
    assert bench_stats.wilson_lower_fallback(0, 0) == 0.0
    lo = bench_stats.wilson_lower_fallback(8, 10)
    assert 0.0 < lo < 0.8
    assert bench_stats.normalize_wilson_value(0.5) == pytest.approx(0.5)
    assert bench_stats.normalize_wilson_value(50) == pytest.approx(0.5)
    assert bench_stats.normalize_wilson_value(None) is None


# ---------------------------------------------------------------------------
# Adapter tests
# ---------------------------------------------------------------------------


def test_markdown_to_blocks_pipe_table_formula_image():
    md = (
        "# Invoice\n\n"
        "Total amount due on **2026-01-15**.\n\n"
        "| Item | Qty |\n"
        "|---|---|\n"
        "| Bolt | 2 |\n"
        "| Nut | 5 |\n\n"
        "$$E = mc^2$$\n\n"
        "![logo](logo.png)\n"
    )
    blocks = adapters.markdown_to_blocks(md)
    labels = [b["block_label"] for b in blocks]
    assert labels[0] == "doc_title"
    assert blocks[0]["block_content"] == "Invoice"
    assert "table" in labels
    table_block = next(b for b in blocks if b["block_label"] == "table")
    assert "<table>" in table_block["block_content"]
    assert "<td>Bolt</td>" in table_block["block_content"]
    assert "<td>2</td>" in table_block["block_content"]
    assert "formula" in labels
    assert next(b for b in blocks if b["block_label"] == "formula")["block_content"] == "E = mc^2"
    assert "image" in labels
    for block in blocks:
        assert set(["block_label", "block_bbox", "block_content"]).issubset(block.keys())

    page = adapters.page_json_from_blocks(blocks, page=2)
    assert page["status"] == "success"
    assert page["page"] == 2
    assert adapters.parsing_res_list(page) == blocks
    assert "Invoice" in adapters.page_json_text(page)


def test_markdown_html_table_kept():
    md = "<table><tr><td>A</td><td>B</td></tr></table>"
    blocks = adapters.markdown_to_blocks(md)
    assert len(blocks) == 1
    assert blocks[0]["block_label"] == "table"
    assert blocks[0]["block_content"].startswith("<table>")


def test_normalize_and_paddle_conversion():
    blocks = [{"block_label": "text", "block_bbox": [0, 0, 1, 1], "block_content": "hello"}]
    direct = {"parsing_res_list": blocks}
    page = adapters.paddle_result_to_page_json(direct, page=3)
    assert page == {"status": "success", "page": 3, "result": [{"res": {"parsing_res_list": blocks}}]}

    raw_list = [{"res": {"parsing_res_list": blocks}}]
    assert adapters.normalize_to_page_json(raw_list, page=1)["result"][0]["res"]["parsing_res_list"] == blocks

    wrapped = {"status": "success", "page": 1, "result": [{"res": {"parsing_res_list": blocks}}]}
    assert adapters.normalize_to_page_json(wrapped, page=5)["page"] == 1

    assert adapters.normalize_to_page_json({"foo": "bar"}) is None
    with pytest.raises(ValueError):
        adapters.paddle_result_to_page_json({"foo": "bar"})


def test_command_adapter_markdown_and_json(tmp_path):
    image = tmp_path / "page.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")

    md_script = tmp_path / "emit_md.py"
    md_script.write_text(
        "import sys\n"
        "print('# Model Out')\n"
        "print()\n"
        "print('| A | B |')\n"
        "print('|---|---|')\n"
        "print('| 1 | 2 |')\n",
        encoding="utf-8",
    )
    adapter = adapters.CommandAdapter(
        "cmd_md",
        {"type": "command", "command": [sys.executable, str(md_script), "{image}"], "prompt": "P"},
        MODEL_BENCH,
    )
    res = adapter.run_page(image, 1)
    assert res["block_count"] == 2
    labels = [b["block_label"] for b in adapters.parsing_res_list(res["page_json"])]
    assert labels == ["doc_title", "table"]
    assert "Model Out" in res["raw_text"]

    json_script = tmp_path / "emit_json.py"
    json_script.write_text(
        "import json\n"
        "print(json.dumps({'status': 'success', 'page': 1, 'result': "
        "[{'res': {'parsing_res_list': [{'block_label': 'text', 'block_bbox': [0,0,1,1], 'block_content': 'hello'}]}}]}))\n",
        encoding="utf-8",
    )
    adapter_json = adapters.CommandAdapter(
        "cmd_json",
        {"type": "command", "command": [sys.executable, str(json_script), "{image}"]},
        MODEL_BENCH,
    )
    res_json = adapter_json.run_page(image, 1)
    assert res_json["block_count"] == 1
    assert res_json["raw_text"] == "hello"

    fail_script = tmp_path / "fail.py"
    fail_script.write_text("import sys; sys.stderr.write('boom'); sys.exit(2)\n", encoding="utf-8")
    adapter_fail = adapters.CommandAdapter(
        "cmd_fail", {"type": "command", "command": [sys.executable, str(fail_script)]}, MODEL_BENCH
    )
    with pytest.raises(adapters.AdapterError):
        adapter_fail.run_page(image, 1)


def test_replay_adapter_md_and_json(tmp_path):
    image = tmp_path / "page.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    replay_dir = tmp_path / "replay"
    replay_dir.mkdir()
    (replay_dir / "page_001.md").write_text("invoice_number: INV-1\n", encoding="utf-8")
    adapter = adapters.ReplayAdapter("r", {"type": "replay", "dir": str(replay_dir)}, MODEL_BENCH)
    res = adapter.run_page(image, 1)
    assert res["block_count"] == 1
    assert "INV-1" in res["raw_text"]

    (replay_dir / "page_001.json").write_text(
        json.dumps(
            {
                "status": "success",
                "page": 1,
                "result": [
                    {"res": {"parsing_res_list": [
                        {"block_label": "text", "block_bbox": [0, 0, 1, 1], "block_content": "json text"}
                    ]}}
                ],
            }
        ),
        encoding="utf-8",
    )
    res2 = adapter.run_page(image, 1)
    assert res2["raw_text"] == "json text"

    empty = adapters.ReplayAdapter("r2", {"type": "replay", "dir": str(tmp_path / "missing")}, MODEL_BENCH)
    with pytest.raises(adapters.AdapterError):
        empty.run_page(image, 1)


def test_openai_adapter_roundtrip(tmp_path):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            received.append({"path": self.path, "payload": payload})
            body = json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": "# Response\n\n| A | B |\n|---|---|\n| 1 | 2 |"
                            }
                        }
                    ]
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            body = json.dumps({"data": [{"id": "fake-model"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        image = tmp_path / "page.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\n")
        adapter = adapters.OpenAIAdapter(
            "fake",
            {
                "type": "openai",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "model": "fake-model",
                "prompt": "Text Recognition:",
                "max_tokens": 123,
                "temperature": 0.0,
                "api_key": "EMPTY",
            },
            MODEL_BENCH,
        )
        res = adapter.run_page(image, 1)
        assert res["block_count"] == 2
        assert "Response" in res["raw_text"]
        assert received and received[0]["path"].endswith("/chat/completions")
        payload = received[0]["payload"]
        assert payload["model"] == "fake-model"
        assert payload["max_tokens"] == 123
        assert payload["temperature"] == 0.0
        content = payload["messages"][0]["content"]
        assert content[0]["type"] == "image_url"
        assert content[0]["image_url"]["url"].startswith("data:image/png;base64,")
        assert content[1] == {"type": "text", "text": "Text Recognition:"}
        info = adapter.model_info()
        assert info["data"][0]["id"] == "fake-model"
    finally:
        server.shutdown()
        server.server_close()


def test_paddle_adapter_conversion_and_import_guard(tmp_path):
    blocks = [{"block_label": "text", "block_bbox": [0, 0, 1, 1], "block_content": "x"}]
    page = adapters.PaddleAdapter("p", {"type": "paddle", "pipeline_version": "v1.6"}, MODEL_BENCH)
    # In this bench env paddleocr is not installed -> AdapterError with guidance.
    try:
        import paddleocr  # noqa: F401

        has_paddle = True
    except Exception:
        has_paddle = False
    if not has_paddle:
        image = tmp_path / "page.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\n")
        with pytest.raises(adapters.AdapterError):
            page.run_page(image, 1)
    # Pure conversion helper always works.
    converted = adapters.paddle_result_to_page_json({"parsing_res_list": blocks}, page=1)
    assert adapters.parsing_res_list(converted) == blocks


def test_models_yaml_has_all_five_models():
    models = adapters.load_models_yaml(MODEL_BENCH / "models.yaml")
    assert {"paddle16", "teleocr", "ovisocr2", "glm_ocr", "mineru"}.issubset(models.keys())
    assert models["paddle16"]["type"] == "paddle"
    assert str(models["paddle16"]["pipeline_version"]) == "v1.6"
    assert models["glm_ocr"]["type"] == "openai"
    assert models["glm_ocr"]["prompt"] == "Text Recognition:"
    assert "Extract all readable content" in models["ovisocr2"]["prompt"]
    assert models["teleocr"]["huggingface_id"] == "XingChen-AGI/TeleOCR"
    assert models["mineru"]["model_id"] == "opendatalab/MinerU2.5-Pro-2605-1.2B"


# ---------------------------------------------------------------------------
# End-to-end fake-model test (run -> score -> make_report -> docx)
# ---------------------------------------------------------------------------


def _make_pdf(path: Path, text: str) -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()


@pytest.fixture()
def fake_bench_env(tmp_path):
    import yaml

    docs_dir = tmp_path / "documents"
    docs_dir.mkdir()
    pdf_digital = docs_dir / "doc_digital.pdf"
    pdf_scanned = docs_dir / "doc_scanned.pdf"
    _make_pdf(pdf_digital, "invoice_number: INV-001")
    _make_pdf(pdf_scanned, "invoice_number: INV-001")

    replay_a = tmp_path / "replay_a"
    replay_b = tmp_path / "replay_b"
    replay_none = tmp_path / "replay_none"
    for d in (replay_a, replay_b, replay_none):
        d.mkdir()
    (replay_a / "page_001.md").write_text(
        "invoice_number: INV-001\ninvoice_date: 2026-01-15\ninvoice_value: 100.00\n",
        encoding="utf-8",
    )
    (replay_b / "page_001.md").write_text(
        "invoice_number: INV-999\ninvoice_date: 2026-01-15\ninvoice_value: 100.00\nextra_field: JUNK\n",
        encoding="utf-8",
    )

    models_yaml = tmp_path / "models.yaml"
    models_yaml.write_text(
        yaml.safe_dump(
            {
                "models": {
                    "fake_a": {"display_name": "Fake A", "type": "replay", "dir": str(replay_a)},
                    "fake_b": {"display_name": "Fake B", "type": "replay", "dir": str(replay_b)},
                    "fake_none": {"display_name": "Fake None", "type": "replay", "dir": str(replay_none)},
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    dataset_csv = tmp_path / "dataset.csv"
    dataset_csv.write_text(
        "country,document,pdf,doc_type\n"
        f"India,doc_digital,{pdf_digital},commercial_invoice\n"
        f"China,doc_scanned,{pdf_scanned},air_waybill\n",
        encoding="utf-8",
    )
    gt_csv = tmp_path / "ground_truth.csv"
    gt_csv.write_text(
        "country,document,invoice_number,invoice_date,invoice_value\n"
        "India,doc_digital,INV-001,2026-01-15,100.00\n"
        "China,doc_scanned,INV-001,2026-01-15,100.00\n",
        encoding="utf-8",
    )

    verifier_dir = tmp_path / "verifier_src"
    verifier_dir.mkdir()
    shutil.copy(TESTS_DIR / "fake_verifier.py", verifier_dir / "verifier.py")

    work_dir = tmp_path / "work"
    report_dir = tmp_path / "reports"

    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    run_cmd = [
        sys.executable,
        str(MODEL_BENCH / "bench.py"),
        "run",
        "--models-file",
        str(models_yaml),
        "--dataset",
        str(dataset_csv),
        "--work-dir",
        str(work_dir),
        "--dpi",
        "72",
        "--only",
        "fake_a,fake_b",
    ]
    run_proc = subprocess.run(run_cmd, capture_output=True, text=True, env=env, cwd=str(MODEL_BENCH))
    assert run_proc.returncode == 0, run_proc.stdout + "\n" + run_proc.stderr
    assert "[preflight] fake_a" in run_proc.stdout
    assert "first 300 chars" in run_proc.stdout

    score_cmd = [
        sys.executable,
        str(MODEL_BENCH / "bench.py"),
        "score",
        "--models-file",
        str(models_yaml),
        "--ground-truth",
        str(gt_csv),
        "--verifier-path",
        str(verifier_dir),
        "--work-dir",
        str(work_dir),
        "--out-dir",
        str(report_dir),
    ]
    score_proc = subprocess.run(score_cmd, capture_output=True, text=True, env=env, cwd=str(MODEL_BENCH))
    assert score_proc.returncode == 0, score_proc.stdout + "\n" + score_proc.stderr
    report_json = report_dir / "bench_report.json"
    assert report_json.exists()
    assert (report_dir / "bench_report.xlsx").exists()

    report_cmd = [
        sys.executable,
        str(MODEL_BENCH / "make_report.py"),
        "--report",
        str(report_json),
        "--manifest",
        str(work_dir / "manifest.json"),
        "--out-dir",
        str(report_dir),
    ]
    report_proc = subprocess.run(report_cmd, capture_output=True, text=True, env=env, cwd=str(MODEL_BENCH))
    assert report_proc.returncode == 0, report_proc.stdout + "\n" + report_proc.stderr

    return {
        "tmp": tmp_path,
        "work_dir": work_dir,
        "report_dir": report_dir,
        "report": json.loads(report_json.read_text(encoding="utf-8")),
        "models_yaml": models_yaml,
        "gt_csv": gt_csv,
        "verifier_dir": verifier_dir,
    }


def test_end_to_end_report_docx_opens(fake_bench_env):
    from docx import Document

    report = fake_bench_env["report"]
    lb = {entry["model"]: entry for entry in report["leaderboard"]}

    assert lb["fake_a"]["accuracy"] == pytest.approx(1.0)
    assert lb["fake_b"]["accuracy"] == pytest.approx(4 / 6)
    assert lb["fake_b"]["wrong"] == 2
    assert lb["fake_b"]["invented"] == 2
    assert lb["fake_a"]["significance"] == "best"
    assert lb["fake_b"]["significance"] == "NOT significantly different from best"
    assert lb["fake_none"]["status"] == "not run"
    assert lb["fake_none"]["accuracy"] is None
    assert report["best_model"] == "fake_a"
    assert len(report["per_field"]) > 0
    assert len(report["per_country"]) > 0
    source_types = {row["source_type"] for row in report["by_source_type"]}
    assert {"digital", "scanned"}.issubset(source_types)
    assert report["top_errors"]
    assert report["paired_comparisons"]

    manifest = json.loads((fake_bench_env["work_dir"] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dpi"] == 72
    assert "hardware" in manifest
    assert "fake_a" in manifest["models"]
    assert manifest["models"]["fake_a"]["preflight"]["status"] == "ok"

    docx_path = fake_bench_env["report_dir"] / "Benchmark_Report.docx"
    html_path = fake_bench_env["report_dir"] / "Benchmark_Report.html"
    assert docx_path.exists() and html_path.exists()
    charts_dir = fake_bench_env["report_dir"] / "charts"
    assert (charts_dir / "accuracy_ci.png").exists()
    assert (charts_dir / "per_field.png").exists()
    assert (charts_dir / "country_heatmap.png").exists()

    doc = Document(str(docx_path))
    texts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            for cell_obj in row.cells:
                texts.append(cell_obj.text)
    full_text = "\n".join(texts)
    assert "Executive Summary" in full_text
    assert "Leaderboard" in full_text
    assert "Method" in full_text
    assert "Limitations" in full_text
    assert "UNVERIFIED" in full_text
    assert "Fake A" in full_text
    assert "not run" in full_text
    assert f"{1.0 * 100:.1f}%" in full_text
    assert f"{(4 / 6) * 100:.1f}%" in full_text
    assert "published, not measured here" in full_text.lower()
    html_text = html_path.read_text(encoding="utf-8")
    assert "Executive Summary" in html_text
    assert "not run" in html_text
    assert "data:image/png;base64," in html_text


def test_make_report_all_not_run(tmp_path):
    from docx import Document

    report = {
        "generated_at": "2026-01-01T00:00:00+00:00",
        "dpi": 150,
        "dataset": {"documents": 0, "pages": 0, "labelled_fields": 0, "countries": [], "doc_types": []},
        "models": ["paddle16", "teleocr"],
        "leaderboard": [
            {
                "model": "paddle16",
                "display_name": "PaddleOCR-VL-1.6",
                "status": "not run",
                "accuracy": None,
                "ci_low": None,
                "ci_high": None,
                "wrong": 0,
                "missing": 0,
                "invented": 0,
                "auto_accept_precision": None,
                "seconds_per_page": None,
                "failed_pages": 0,
                "significance": None,
            },
            {
                "model": "teleocr",
                "display_name": "TeleOCR",
                "status": "not run",
                "accuracy": None,
                "ci_low": None,
                "ci_high": None,
                "wrong": 0,
                "missing": 0,
                "invented": 0,
                "auto_accept_precision": None,
                "seconds_per_page": None,
                "failed_pages": 0,
                "significance": None,
            },
        ],
        "per_field": [],
        "per_country": [],
        "per_doc_type": [],
        "by_source_type": [],
        "top_errors": [],
        "disagreements": [],
        "paired_comparisons": [],
        "manifest": {},
    }
    report_path = tmp_path / "bench_report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    out_dir = tmp_path / "reports"
    import make_report as mr

    rc = mr.main(["--report", str(report_path), "--out-dir", str(out_dir), "--manifest", str(tmp_path / "missing.json")])
    assert rc == 0
    docx_path = out_dir / "Benchmark_Report.docx"
    assert docx_path.exists()
    doc = Document(str(docx_path))
    text = "\n".join([p.text for p in doc.paragraphs])
    assert "not run" in text
    assert "No model has results" in text
    assert not (out_dir / "charts" / "accuracy_ci.png").exists()
