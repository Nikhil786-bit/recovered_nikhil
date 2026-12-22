"""OCR service wrapping PaddleOCR-VL 1.6 page-wise processing.

Mirrors the existing `batch_ocr_pagewise.py` output schema:
    page_NNN.json -> {"status": "success", "source_pdf", "source_path",
                      "country", "page", "dpi", "processing_time_seconds",
                      "result": [ ... ]}
    page_NNN_error.json on failure.

The pipeline is initialized lazily (heavy GPU model) and cached per process.
"""

import ctypes
import json
import os
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

from .. import config

_pipeline = None
_pipeline_lock = threading.Lock()
_cuda_libs_preloaded = False

# Order matters: dependencies first, then the libraries that link against them.
_CUDA_PRELOAD_ORDER = [
    "cuda_runtime/lib/libcudart.so.12",
    "nvjitlink/lib/libnvJitLink.so.12",
    "cublas/lib/libcublasLt.so.12",
    "cublas/lib/libcublas.so.12",
    "cudnn/lib/libcudnn_adv.so.9",
    "cudnn/lib/libcudnn_cnn.so.9",
    "cudnn/lib/libcudnn_engines_precompiled.so.9",
    "cudnn/lib/libcudnn_engines_runtime_compiled.so.9",
    "cudnn/lib/libcudnn_graph.so.9",
    "cudnn/lib/libcudnn_heuristic.so.9",
    "cudnn/lib/libcudnn_ops.so.9",
    "cudnn/lib/libcudnn.so.9",
    "cuda_nvrtc/lib/libnvrtc.so.12",
    "cufft/lib/libcufft.so.11",
    "curand/lib/libcurand.so.10",
    "cusparse/lib/libcusparse.so.12",
    "cusolver/lib/libcusolver.so.11",
    "nccl/lib/libnccl.so.2",
]


def _preload_cuda_libs():
    """Preload venv NVIDIA libs (fixes system CUDA 13 libcublas.so.12 conflict)."""
    global _cuda_libs_preloaded
    if _cuda_libs_preloaded:
        return
    _cuda_libs_preloaded = True

    nv_dir = (
        Path(sys.prefix) / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages" / "nvidia"
    )
    if not nv_dir.exists():
        return

    # Help any subprocess / lazily-loaded libs find the right versions
    lib_dirs = [str(p) for p in sorted(nv_dir.glob("*/lib"))]
    current = os.environ.get("LD_LIBRARY_PATH", "")
    os.environ["LD_LIBRARY_PATH"] = ":".join(lib_dirs + ([current] if current else []))

    loaded = set()
    for rel in _CUDA_PRELOAD_ORDER:
        p = nv_dir / rel
        if p.exists():
            try:
                ctypes.CDLL(str(p), mode=ctypes.RTLD_GLOBAL)
                loaded.add(p.name)
            except Exception:
                pass

    # Load any remaining NVIDIA libs that were not explicitly ordered
    for p in sorted(nv_dir.rglob("*.so*")):
        if not p.is_file() or p.name in loaded or ".so" not in p.name:
            continue
        try:
            ctypes.CDLL(str(p), mode=ctypes.RTLD_GLOBAL)
        except Exception:
            pass


def get_pipeline():
    global _pipeline
    with _pipeline_lock:
        if _pipeline is None:
            _preload_cuda_libs()
            from paddleocr import PaddleOCRVL

            kwargs = {"pipeline_version": config.OCR_PIPELINE_VERSION}
            if config.OCR_DEVICE:
                kwargs["device"] = config.OCR_DEVICE
            _pipeline = PaddleOCRVL(**kwargs)
        return _pipeline


def existing_success_pages(output_folder):
    count = 0
    for path in Path(output_folder).glob("page_*.json"):
        if path.stem.endswith("_error"):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("status") == "success":
                count += 1
        except Exception:
            pass
    return count


def run_ocr_pdf(pdf_path, output_folder, country, source_path_label="", log_cb=None):
    """Render each PDF page to PNG and run PaddleOCR-VL page-wise."""
    import pymupdf

    pdf_path = Path(pdf_path)
    output_folder = Path(output_folder)
    output_folder.mkdir(parents=True, exist_ok=True)

    tmp_dir = output_folder / "_tmp_images"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    stats = {"page_count": 0, "success": 0, "skipped": 0, "failed": 0, "errors": []}

    pipeline = get_pipeline()
    doc = pymupdf.open(pdf_path)
    stats["page_count"] = len(doc)

    try:
        for page_index in range(len(doc)):
            page_number = page_index + 1
            json_file = output_folder / f"page_{page_number:03d}.json"

            # Resume support: skip already successful pages
            if json_file.exists() and json_file.stat().st_size > 0:
                try:
                    old = json.loads(json_file.read_text(encoding="utf-8"))
                    if old.get("status") == "success":
                        stats["skipped"] += 1
                        stats["success"] += 1
                        continue
                except Exception:
                    pass

            start = time.time()
            image_path = tmp_dir / f"page_{page_number:03d}.png"
            try:
                page = doc[page_index]
                pix = page.get_pixmap(
                    dpi=config.OCR_DPI,
                    colorspace=pymupdf.csRGB,
                    alpha=False,
                )
                pix.save(str(image_path))

                results = pipeline.predict(input=str(image_path))
                result_data = []
                for result in results:
                    data = result.json
                    if callable(data):
                        data = data()
                    result_data.append(data)

                elapsed = round(time.time() - start, 2)
                output_data = {
                    "status": "success",
                    "source_pdf": pdf_path.name,
                    "source_path": str(source_path_label or pdf_path),
                    "country": country,
                    "page": page_number,
                    "dpi": config.OCR_DPI,
                    "processing_time_seconds": elapsed,
                    "result": result_data,
                }

                tmp_file = json_file.with_suffix(".json.tmp")
                with open(tmp_file, "w", encoding="utf-8") as f:
                    json.dump(output_data, f, ensure_ascii=False, indent=2, default=str)
                tmp_file.replace(json_file)

                stats["success"] += 1
                if log_cb:
                    log_cb(f"Page {page_number}/{len(doc)} OCR done in {elapsed}s")

            except Exception as page_error:
                stats["failed"] += 1
                err = {
                    "status": "failed",
                    "source_pdf": pdf_path.name,
                    "country": country,
                    "page": page_number,
                    "error": str(page_error),
                    "traceback": traceback.format_exc(),
                }
                stats["errors"].append(err)
                error_file = output_folder / f"page_{page_number:03d}_error.json"
                error_file.write_text(
                    json.dumps(err, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                if log_cb:
                    log_cb(f"Page {page_number} OCR failed: {page_error}")

            finally:
                if image_path.exists():
                    try:
                        image_path.unlink()
                    except OSError:
                        pass
    finally:
        doc.close()
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return stats
