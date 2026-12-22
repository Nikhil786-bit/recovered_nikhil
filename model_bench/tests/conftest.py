from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True

MODEL_BENCH_DIR = Path(__file__).resolve().parents[1]
if str(MODEL_BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(MODEL_BENCH_DIR))


def pytest_addoption(parser):
    parser.addoption(
        "--backend-dir",
        action="store",
        default=None,
        help="Optional backend folder to hash-check (default: documents/ocr/backend).",
    )
    parser.addoption(
        "--frontend-dir",
        action="store",
        default=None,
        help="Optional frontend folder to hash-check if it exists (default: documents/ocr/frontend).",
    )
