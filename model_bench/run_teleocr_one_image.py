#!/usr/bin/env python3
"""TeleOCR single-image runner (command adapter).

Official inference per https://github.com/caipeng328/TeleOCR README
("Inference") and https://huggingface.co/XingChen-AGI/TeleOCR:

    git clone https://github.com/caipeng328/TeleOCR.git
    cd TeleOCR && pip install -e .
    python infer.py --image_sub_path <dir> --result_save_path <dir> --use_async \
        --override model_path="StarDoc-AI/TeleOCR" BACKEND="vllm-async-engine" LAYOUT_MODE="Detection"

This wrapper calls the same official pipeline API used by ``infer.py``
(``TeleOCR.tools.read_file.read_fn`` -> ``TeleOCR.engine.do_parse``) for one
image and prints the resulting markdown to stdout.

TODO(verify): the model card does not document a standalone prompt for direct
chat-style vLLM calls; this runner intentionally uses the official pipeline.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

BENCH_DIR = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(description="TeleOCR one-image runner")
    parser.add_argument("--image", required=True)
    parser.add_argument("--model-path", default="StarDoc-AI/TeleOCR")
    parser.add_argument(
        "--backend",
        default="vllm-engine",
        choices=["vllm-engine", "vllm-async-engine"],
    )
    parser.add_argument("--layout-mode", default="Detection", choices=["Detection", "Segmentation"])
    parser.add_argument("--max-model-len", type=int, default=None)
    parser.add_argument("--gpu-memory-utilization", type=float, default=None)
    parser.add_argument("--work-dir", default=None)
    args = parser.parse_args()

    image_path = Path(args.image).resolve()
    if not image_path.exists():
        print(f"Image not found: {image_path}", file=sys.stderr)
        return 2

    tmp_root = Path(args.work_dir) if args.work_dir else BENCH_DIR / "bench_runs" / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="teleocr_", dir=str(tmp_root)))
    try:
        with contextlib.redirect_stdout(sys.stderr):
            import TeleOCR.config as CONFIG
            from TeleOCR.engine import do_parse
            from TeleOCR.tools.read_file import read_fn

            overrides = [
                f"model_path={args.model_path}",
                f"BACKEND={args.backend}",
                f"LAYOUT_MODE={args.layout_mode}",
            ]
            if args.max_model_len is not None:
                overrides.append(f"MAX_MODEL_LEN={args.max_model_len}")
            if args.gpu_memory_utilization is not None:
                overrides.append(f"GPU_MEMORY_UTILIZATION={args.gpu_memory_utilization}")
            CONFIG.update(overrides)

            data = read_fn(image_path)
            stem = image_path.stem
            do_parse(
                str(run_dir),
                [stem],
                [data],
                valid_page_ids=[None],
            )
        md_files = sorted(run_dir.rglob("*.md"))
        if not md_files:
            print("TeleOCR produced no markdown output", file=sys.stderr)
            return 3
        markdown = md_files[0].read_text(encoding="utf-8", errors="replace")
        sys.stdout.write(markdown)
        if not markdown.endswith("\n"):
            sys.stdout.write("\n")
        return 0
    except Exception as exc:
        print(f"TeleOCR runner failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
