"""OCR service wrapping PaddleOCR-VL page-wise processing.

Mirrors the existing `batch_ocr_pagewise.py` output schema:
    page_NNN.json -> {"status": "success", "source_pdf", "source_path",
                      "country", "page", "dpi", "processing_time_seconds",
                      "result": [ ... ]}
    page_NNN_error.json on failure.

The pipeline is initialized lazily (heavy GPU model) and cached per process.
"""

import ctypes
import gc
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from .. import config
from .verification.complete_content import extract_document_content
from .verification.image_content_extractor import (
    preserve_result_assets,
    write_image_manifest,
)

_pipeline = None
_pipeline_lock = threading.Lock()
_ocr_lock = threading.Lock()  # serializes GPU inference across documents
_cuda_libs_preloaded = False

# PaddleOCR-VL (and Paddle itself) must be initialized AND used from the SAME
# thread. Reusing the cached pipeline from a different thread flips Paddle into
# static graph mode and every page fails with `int(Tensor) is not supported in
# static graph mode`. The backend spawns a new thread per batch, so we route all
# OCR work through one long-lived worker thread that owns the pipeline.
_ocr_worker = None
_ocr_worker_queue = None
_ocr_worker_lock = threading.Lock()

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

            kwargs = {
                # PaddleOCR-VL 1.8
                "pipeline_version": "v1.8",

                # GPU configuration
                "device": config.OCR_DEVICE or "gpu:0",

                # Document processing
                "use_doc_orientation_classify": config.OCR_USE_ORIENTATION,
                "use_doc_unwarping": config.OCR_USE_UNWARPING,

                # Layout detection
                "use_layout_detection": True,

                # OCR recognition
                "use_ocr_for_image_block": True,

                # Seal and stamp recognition
                "use_seal_recognition": config.OCR_USE_SEAL,

                # Preserve formatted block content
                "format_block_content": True,

                # Preserve all layout labels in Markdown
                "markdown_ignore_labels": [],
            }

            print("Initializing PaddleOCR-VL 1.8...")
            print("Device:", kwargs["device"])

            _pipeline = PaddleOCRVL(**kwargs)

            print("PaddleOCR-VL 1.8 initialized successfully.")

        return _pipeline


_STATIC_GRAPH_ERROR_MARKER = "int(Tensor) is not supported in static graph mode"


def reset_pipeline():
    """Discard the cached pipeline and release its CUDA memory.

    WARNING: only call this while no inference is in progress (the caller must
    hold `_ocr_lock`). PaddlePaddle does not reliably re-initialize a model on
    GPU in the same process, so prefer keeping the pipeline alive; this helper
    exists for explicit lifecycle resets only.
    """
    global _pipeline
    with _pipeline_lock:
        old_pipeline = _pipeline
        _pipeline = None
    if old_pipeline is not None:
        del old_pipeline
        gc.collect()
        try:
            import paddle

            paddle.device.cuda.empty_cache()
        except Exception:
            pass


def _predict_page(pipeline, image_path, log_cb=None):
    """Run one page, retrying once on the known static-graph bug.

    The retry reuses the SAME pipeline. Destroying/recreating the pipeline
    in-process corrupts Paddle's device state (`Place(undefined:0)`) and breaks
    every subsequent request, so the pipeline is never reset here.
    """
    predict_kwargs = {}
    if config.OCR_MAX_NEW_TOKENS:
        predict_kwargs["max_new_tokens"] = config.OCR_MAX_NEW_TOKENS
    if config.OCR_MAX_PIXELS:
        predict_kwargs["max_pixels"] = config.OCR_MAX_PIXELS
    try:
        return pipeline.predict(input=image_path, **predict_kwargs)
    except Exception as first_exc:
        if _STATIC_GRAPH_ERROR_MARKER not in str(first_exc):
            raise
        if log_cb:
            log_cb(
                "PaddleOCR-VL static-graph error; retrying once on the same pipeline."
            )
        original_traceback = first_exc.__traceback__
        try:
            return pipeline.predict(input=image_path, **predict_kwargs)
        except Exception:
            # Retry also failed — surface the original error and traceback.
            raise first_exc.with_traceback(original_traceback)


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


def inspect_ocr_progress(pdf_path, output_folder, expected_page_count=0):
    """Inspect page JSONs without initializing or invoking the OCR model."""
    import pymupdf

    pdf_path = Path(pdf_path) if pdf_path else None
    output_folder = Path(output_folder)
    total = int(expected_page_count or 0)
    source_error = ""
    if pdf_path and pdf_path.is_file():
        try:
            with pymupdf.open(pdf_path) as document:
                total = len(document)
        except Exception as exc:
            source_error = f"{type(exc).__name__}: {exc}"
    if total <= 0:
        page_numbers = []
        for path in output_folder.glob("page_*.json"):
            match = re.fullmatch(r"page_(\d+)(?:_error)?", path.stem)
            if match:
                page_numbers.append(int(match.group(1)))
        total = max(page_numbers, default=0)

    successful = []
    failed = []
    pending = []
    processing_time = 0.0
    for page_number in range(1, total + 1):
        page_path = output_folder / f"page_{page_number:03d}.json"
        error_path = output_folder / f"page_{page_number:03d}_error.json"
        data = None
        if page_path.is_file():
            try:
                data = json.loads(page_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = None
        if data and data.get("status") == "success":
            successful.append(page_number)
            processing_time += float(data.get("processing_time_seconds") or 0)
        elif error_path.is_file():
            try:
                error_data = json.loads(error_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                error_data = {"error": "Invalid page error JSON"}
            failed.append({
                "page": page_number,
                "error": error_data.get("error", "Page OCR failed"),
            })
        elif data and data.get("status") == "failed":
            failed.append({
                "page": page_number,
                "error": data.get("error", "Page OCR failed"),
            })
        else:
            pending.append(page_number)
    return {
        "total_pages": total,
        "successful_pages": len(successful),
        "successful_page_numbers": successful,
        "failed_pages": len(failed),
        "failed_page_details": failed,
        "pending_pages": pending,
        "processed_pages": len(successful) + len(failed),
        "processing_time_seconds": round(processing_time, 2),
        "ocr_model": f"PaddleOCR-VL {str(config.OCR_PIPELINE_VERSION).removeprefix('v')}",
        "dpi": config.OCR_DPI,
        "source_error": source_error,
    }


def _gpu_memory_mib():
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        return int(result.stdout.strip().splitlines()[0])
    except Exception:
        return -1


def _ocr_worker_loop():
    """Serialized worker loop: the only thread that ever touches the pipeline."""
    while True:
        job = _ocr_worker_queue.get()
        if job is None:
            break
        fn, args, kwargs, holder = job
        try:
            holder["result"] = fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - must forward to the caller
            holder["error"] = exc
        finally:
            holder["done"].set()


def _ensure_ocr_worker():
    """Start the dedicated OCR worker thread once per process."""
    global _ocr_worker, _ocr_worker_queue
    with _ocr_worker_lock:
        if _ocr_worker is None:
            _ocr_worker_queue = queue.Queue()
            _ocr_worker = threading.Thread(
                target=_ocr_worker_loop,
                daemon=True,
                name="ocr-worker",
            )
            _ocr_worker.start()


def run_ocr_pdf(pdf_path, output_folder, country, source_path_label="", log_cb=None):
    """Run OCR on the dedicated worker thread and block until it finishes.

    PaddleOCR-VL cannot be reused across threads, so this wrapper submits the
    job to a single long-lived worker thread that owns the pipeline and waits
    for the result (including any raised exception).
    """
    _ensure_ocr_worker()
    holder = {"done": threading.Event(), "result": None, "error": None}
    _ocr_worker_queue.put(
        (
            _run_ocr_pdf_impl,
            (pdf_path, output_folder, country, source_path_label, log_cb),
            {},
            holder,
        )
    )
    holder["done"].wait()
    if holder["error"] is not None:
        raise holder["error"]
    return holder["result"]


def _run_ocr_pdf_impl(pdf_path, output_folder, country, source_path_label="", log_cb=None):
    """Render each PDF page to PNG and run PaddleOCR-VL page-wise.

    GPU inference is serialized process-wide via `_ocr_lock` so two documents
    can never use the OCR pipeline concurrently.
    """
    import pymupdf

    with _ocr_lock:
        pdf_path = Path(pdf_path)
        output_folder = Path(output_folder)
        output_folder.mkdir(parents=True, exist_ok=True)

        tmp_dir = output_folder / "_tmp_images"
        tmp_dir.mkdir(parents=True, exist_ok=True)

        timings = {
            "model_init_seconds": 0.0,
            "pdf_open_seconds": 0.0,
            "render_seconds": 0.0,
            "inference_seconds": 0.0,
            "parse_seconds": 0.0,
            "save_seconds": 0.0,
            "total_seconds": 0.0,
        }
        stats = {
            "page_count": 0,
            "success": 0,
            "skipped": 0,
            "failed": 0,
            "errors": [],
            "timings": timings,
            "gpu_memory_before_mib": _gpu_memory_mib(),
            "gpu_memory_after_mib": -1,
        }

        total_start = time.time()

        t0 = time.time()
        pipeline = get_pipeline()
        timings["model_init_seconds"] = round(time.time() - t0, 3)

        t0 = time.time()
        doc = pymupdf.open(pdf_path)
        timings["pdf_open_seconds"] = round(time.time() - t0, 3)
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
                page_phases = {}
                image_path = tmp_dir / f"page_{page_number:03d}.png"
                try:
                    page = doc[page_index]
                    t0 = time.time()
                    pix = page.get_pixmap(
                        dpi=config.OCR_DPI,
                        colorspace=pymupdf.csRGB,
                        alpha=False,
                    )
                    pix.save(str(image_path))
                    page_phases["render_seconds"] = round(time.time() - t0, 3)
                    timings["render_seconds"] += page_phases["render_seconds"]

                    t0 = time.time()
                    results = _predict_page(pipeline, str(image_path), log_cb)
                    page_phases["inference_seconds"] = round(time.time() - t0, 3)
                    timings["inference_seconds"] += page_phases["inference_seconds"]

                    t0 = time.time()
                    result_data = []
                    image_results = []
                    for result_index, result in enumerate(results):
                        data = result.json
                        if callable(data):
                            data = data()
                        result_data.append(data)
                        image_result = preserve_result_assets(
                            result,
                            output_folder,
                            page_number,
                            result_index=result_index,
                        )
                        image_results.append(image_result)
                        if image_result["status"] in ("failed", "unsupported", "partial") and log_cb:
                            log_cb(
                                f"Page {page_number} image preservation "
                                f"{image_result['status']}: {image_result.get('errors', [])}"
                            )
                    page_phases["parse_seconds"] = round(time.time() - t0, 3)
                    timings["parse_seconds"] += page_phases["parse_seconds"]

                    if not result_data:
                        raise RuntimeError("PaddleOCR-VL returned no result for this page")

                    elapsed = round(time.time() - start, 2)
                    output_data = {
                        "status": "success",
                        "source_pdf": pdf_path.name,
                        "source_path": str(source_path_label or pdf_path),
                        "country": country,
                        "page": page_number,
                        "dpi": config.OCR_DPI,
                        "processing_time_seconds": elapsed,
                        "pipeline_version": config.OCR_PIPELINE_VERSION,
                        "device": config.OCR_DEVICE,
                        "timings": page_phases,
                        "image_preservation": image_results,
                        "result": result_data,
                    }

                    t0 = time.time()
                    tmp_file = json_file.with_suffix(".json.tmp")
                    with open(tmp_file, "w", encoding="utf-8") as f:
                        json.dump(output_data, f, ensure_ascii=False, indent=2, default=str)
                    tmp_file.replace(json_file)
                    page_phases["save_seconds"] = round(time.time() - t0, 3)
                    timings["save_seconds"] += page_phases["save_seconds"]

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

        try:
            content = extract_document_content(
                output_folder,
                pdf_path=pdf_path,
                expected_page_count=stats["page_count"],
            )
            stats["image_manifest"] = write_image_manifest(output_folder, content["pages"])
        except Exception as exc:
            stats["image_manifest_error"] = f"{type(exc).__name__}: {exc}"
            if log_cb:
                log_cb(f"Could not build OCR image manifest: {exc}")

        timings["total_seconds"] = round(time.time() - total_start, 3)
        stats["gpu_memory_after_mib"] = _gpu_memory_mib()
        if log_cb:
            log_cb(
                "Document timings: "
                + json.dumps(timings, default=str)
                + f"; GPU before={stats['gpu_memory_before_mib']}MiB "
                f"after={stats['gpu_memory_after_mib']}MiB"
            )

        return stats
