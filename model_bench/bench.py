#!/usr/bin/env python3
"""Isolated OCR benchmark runner/scorer.

Read-only with respect to the product: this script only writes inside the
``model_bench/`` folder (defaults) and never writes bytecode caches.

Commands
--------
run    Render each page once at the same DPI and run the selected adapters.
score  Run the project verifier against the collector results and write
       ``bench_report.json`` + ``bench_report.xlsx``.

Examples
--------
python bench.py run --only paddle16,glm_ocr --max-pages 6 --dataset dataset.csv
python bench.py score --ground-truth ground_truth.csv --verifier-path ../documents/ocr
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import math
import os
import platform
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

BENCH_DIR = Path(__file__).resolve().parent
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import bench_stats  # noqa: E402
from adapters import get_adapter, load_models_yaml  # noqa: E402

DEFAULT_MODELS_FILE = BENCH_DIR / "models.yaml"
DEFAULT_WORK_DIR = BENCH_DIR / "bench_runs"
DEFAULT_REPORT_DIR = BENCH_DIR / "bench_reports"
DEFAULT_DPI = 150

META_FIELD_NAMES = {
    "country",
    "document",
    "doc",
    "file",
    "filename",
    "doc_type",
    "document_type",
    "role",
    "pdf",
    "path",
    "pdf_path",
    "pages",
    "page",
}


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_key(*parts: str) -> str:
    raw = "__".join(str(p or "") for p in parts)
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("_")
    return cleaned or "item"


def sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with Path(path).open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def atomic_json_dump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, default=str)
    os.replace(tmp, path)


def load_json(path: Path, default: Any = None) -> Any:
    try:
        with Path(path).open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return default


def boolish(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


# ---------------------------------------------------------------------------
# PyMuPDF / rendering
# ---------------------------------------------------------------------------


def get_pymupdf():
    try:
        import pymupdf  # type: ignore

        return pymupdf
    except Exception:
        import fitz  # type: ignore

        return fitz


def count_pdf_pages(pdf_path: Path) -> int:
    try:
        pymupdf = get_pymupdf()
        with pymupdf.open(str(pdf_path)) as doc:
            return int(doc.page_count)
    except Exception:
        return 0


def render_document_pages(
    key: str,
    pdf_path: Path,
    page_numbers: list[int],
    rendered_root: Path,
    dpi: int,
) -> tuple[list[dict[str, Any]], int]:
    """Render requested 1-based pages to ``rendered_root/<key>/page_NNN.png``."""
    out_dir = rendered_root / key
    out_dir.mkdir(parents=True, exist_ok=True)
    meta_path = out_dir / "meta.json"
    meta = load_json(meta_path, {}) or {}
    same_dpi = int(meta.get("dpi", -1)) == int(dpi) and str(meta.get("source")) == str(pdf_path)
    rendered_pages: dict[str, str] = dict(meta.get("rendered_pages", {})) if same_dpi else {}
    pymupdf = get_pymupdf()
    with pymupdf.open(str(pdf_path)) as doc:
        total_pages = int(doc.page_count)
        for page_no in page_numbers:
            if page_no < 1 or page_no > total_pages:
                continue
            png_path = out_dir / f"page_{page_no:03d}.png"
            rel = png_path.name
            if not (same_dpi and rel in rendered_pages and png_path.exists()):
                pix = doc[page_no - 1].get_pixmap(dpi=int(dpi))
                pix.save(str(png_path))
                rendered_pages[rel] = now_iso()
    atomic_json_dump(
        meta_path,
        {
            "source": str(pdf_path),
            "dpi": int(dpi),
            "total_pages": total_pages,
            "rendered_pages": rendered_pages,
            "updated_at": now_iso(),
        },
    )
    pages = []
    for page_no in page_numbers:
        if 1 <= page_no <= total_pages:
            pages.append({"page": page_no, "image": out_dir / f"page_{page_no:03d}.png"})
    return pages, total_pages


# ---------------------------------------------------------------------------
# Dataset / manifest / hardware
# ---------------------------------------------------------------------------


def load_dataset(csv_path: Path, pdf_root: str | Path | None = None) -> list[dict[str, Any]]:
    csv_path = Path(csv_path)
    if not csv_path.exists():
        raise FileNotFoundError(
            f"Dataset CSV not found: {csv_path}. Columns required: "
            "country,document,pdf,doc_type"
        )
    pdf_root_path = Path(pdf_root).resolve() if pdf_root else None
    rows: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"{csv_path} has no header row")
        norm_fieldnames = {name.strip().lower(): name for name in reader.fieldnames}
        pdf_col = next(
            (norm_fieldnames[k] for k in ("pdf", "pdf_path", "path", "file", "filename") if k in norm_fieldnames),
            None,
        )
        country_col = norm_fieldnames.get("country")
        document_col = next(
            (norm_fieldnames[k] for k in ("document", "doc", "name", "document_name") if k in norm_fieldnames),
            None,
        )
        doc_type_col = next(
            (norm_fieldnames[k] for k in ("doc_type", "document_type", "type", "role") if k in norm_fieldnames),
            None,
        )
        if not pdf_col:
            raise ValueError(f"{csv_path} is missing a pdf/path column")
        for raw in reader:
            pdf_raw = (raw.get(pdf_col) or "").strip()
            if not pdf_raw:
                continue
            pdf_name = Path(pdf_raw).name
            candidates = []
            p = Path(pdf_raw)
            if p.is_absolute():
                candidates.append(p)
            candidates.append(csv_path.parent / p)
            if pdf_root_path:
                candidates.append(pdf_root_path / p)
            candidates.append(BENCH_DIR.parent / p)
            chosen = next((c for c in candidates if c.exists()), candidates[0] if candidates else p)
            rows.append(
                {
                    "country": (raw.get(country_col) or "").strip() if country_col else "",
                    "document": ((raw.get(document_col) or "").strip() if document_col else "") or Path(pdf_name).stem,
                    "pdf_path": chosen.resolve(),
                    "doc_type": (raw.get(doc_type_col) or "").strip() if doc_type_col else "",
                }
            )
    return rows


def collect_hardware() -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python_version": sys.version.split()[0],
        "python_executable": sys.executable,
        "cpu_count": os.cpu_count(),
    }
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
        match = re.search(r"^model name\s*:\s*(.+)$", cpuinfo, re.MULTILINE)
        if match:
            info["cpu_model"] = match.group(1).strip()
    except OSError:
        pass
    try:
        meminfo = Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace")
        match = re.search(r"^MemTotal:\s*(\d+)\s*kB", meminfo, re.MULTILINE)
        if match:
            info["ram_total_gb"] = round(int(match.group(1)) / (1024 * 1024), 2)
    except OSError:
        pass
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=index,name,memory.total,driver_version",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            gpus = []
            for line in proc.stdout.strip().splitlines():
                parts = [part.strip() for part in line.split(",")]
                if len(parts) >= 4:
                    gpus.append(
                        {"index": parts[0], "name": parts[1], "memory_total": parts[2], "driver": parts[3]}
                    )
                else:
                    gpus.append({"raw": line.strip()})
            info["gpus"] = gpus
        else:
            info["gpus"] = []
    except Exception:
        info["gpu_query_error"] = "nvidia-smi not available"
        info["gpus"] = []
    return info


PACKAGE_NAMES = [
    "paddleocr",
    "paddlex",
    "paddlepaddle",
    "paddlepaddle-gpu",
    "vllm",
    "transformers",
    "torch",
    "mineru-vl-utils",
    "mineru",
    "glmocr",
    "openai",
    "requests",
]


def _package_versions_for_python(python_exe: str | None = None) -> dict[str, str]:
    code = (
        "import json, importlib.metadata as m\n"
        "names = " + json.dumps(PACKAGE_NAMES) + "\n"
        "out = {}\n"
        "for n in names:\n"
        "    try: out[n] = m.version(n)\n"
        "    except Exception: pass\n"
        "print(json.dumps(out))\n"
    )
    try:
        if python_exe and Path(str(python_exe)).exists() and str(python_exe) != sys.executable:
            proc = subprocess.run(
                [str(python_exe), "-c", code], capture_output=True, text=True, timeout=15
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return json.loads(proc.stdout.strip().splitlines()[-1])
        # current interpreter
        from importlib import metadata

        out = {}
        for name in PACKAGE_NAMES:
            try:
                out[name] = metadata.version(name)
            except Exception:
                pass
        return out
    except Exception:
        return {}


def describe_model(name: str, cfg: dict[str, Any], adapter: Any | None = None) -> dict[str, Any]:
    model_id = (
        cfg.get("model_id")
        or cfg.get("repo_id")
        or cfg.get("model")
        or cfg.get("pipeline_version")
        or cfg.get("huggingface_id")
    )
    versions = {
        "adapter_type": cfg.get("type"),
        "model_id_or_version": model_id,
        "env_packages": _package_versions_for_python(cfg.get("python")),
    }
    if adapter is not None and hasattr(adapter, "model_info"):
        info = adapter.model_info()
        if info is not None:
            versions["server_models"] = info
    return versions


# ---------------------------------------------------------------------------
# run command
# ---------------------------------------------------------------------------


def select_documents(
    dataset: list[dict[str, Any]], max_docs: int | None, max_pages: int | None
) -> list[dict[str, Any]]:
    docs = dataset[:max_docs] if max_docs and max_docs > 0 else dataset
    remaining = max_pages if max_pages and max_pages > 0 else None
    selected = []
    for doc in docs:
        total = int(doc.get("total_pages") or 0)
        if total <= 0:
            total = count_pdf_pages(doc["pdf_path"])
            doc["total_pages"] = total
        if total <= 0:
            continue
        n = total if remaining is None else min(total, remaining)
        if n <= 0:
            break
        selected.append(
            {
                **doc,
                "key": safe_key(doc["country"], doc["document"]),
                "page_numbers": list(range(1, n + 1)),
            }
        )
        if remaining is not None:
            remaining -= n
            if remaining <= 0:
                break
    return selected


def cmd_run(args: argparse.Namespace) -> int:
    if args.verifier_path:
        # Kept for CLI compatibility; run never imports the verifier.
        pass
    work_dir = Path(args.work_dir).resolve()
    results_root = work_dir / "results"
    ocr_root = work_dir / "ocr"
    rendered_root = work_dir / "rendered"
    commands_root = work_dir / "commands"
    for p in (work_dir, results_root, ocr_root, rendered_root, commands_root):
        p.mkdir(parents=True, exist_ok=True)

    models = load_models_yaml(args.models_file)
    if args.only:
        selected = [m.strip() for m in args.only.split(",") if m.strip()]
        unknown = [m for m in selected if m not in models]
        if unknown:
            raise SystemExit(f"Unknown model(s) in --only: {unknown}. Known: {sorted(models)}")
    else:
        selected = list(models)

    dataset = load_dataset(args.dataset, args.pdf_root)
    if not dataset:
        raise SystemExit(f"No rows loaded from dataset: {args.dataset}")
    for doc in dataset:
        doc["total_pages"] = count_pdf_pages(doc["pdf_path"])
    dataset_pages_total = sum(int(d.get("total_pages") or 0) for d in dataset)

    work_docs = select_documents(dataset, args.max_docs, args.max_pages)
    if not work_docs:
        raise SystemExit("No renderable pages selected from the dataset.")

    manifest_path = work_dir / "manifest.json"
    manifest = load_json(manifest_path, {}) or {}
    manifest.update(
        {
            "updated_at": now_iso(),
            "run_date": now_iso(),
            "dpi": int(args.dpi),
            "verifier_path": str(args.verifier_path) if args.verifier_path else manifest.get("verifier_path"),
            "hardware": collect_hardware(),
            "dataset": {
                "csv": str(Path(args.dataset).resolve()),
                "csv_sha256": sha256_file(Path(args.dataset)),
                "pdf_root": str(Path(args.pdf_root).resolve()) if args.pdf_root else None,
                "documents": len(dataset),
                "pages": dataset_pages_total,
                "selected_documents": len(work_docs),
                "selected_pages": sum(len(d["page_numbers"]) for d in work_docs),
                "countries": sorted({str(d["country"]) for d in dataset}),
                "doc_types": sorted({str(d["doc_type"]) for d in dataset if d.get("doc_type")}),
            },
            "commands": {
                "last_run": " ".join([sys.executable, str(Path(__file__).resolve())] + sys.argv[1:]),
                "full_run": (
                    f"{sys.executable} {Path(__file__).resolve()} run "
                    f"--dataset {Path(args.dataset).resolve()} --dpi {int(args.dpi)}"
                ),
                "smoke_test": (
                    f"{sys.executable} {Path(__file__).resolve()} run "
                    f"--dataset {Path(args.dataset).resolve()} --max-docs 3 --max-pages 6 "
                    f"--dpi {int(args.dpi)}"
                ),
            },
        }
    )
    manifest.setdefault("models", {})
    manifest.setdefault("run_history", [])
    atomic_json_dump(manifest_path, manifest)

    # Render every requested page once for all models.
    print(f"[render] dpi={args.dpi} documents={len(work_docs)} pages={manifest['dataset']['selected_pages']}")
    for doc in work_docs:
        pages, total = render_document_pages(
            doc["key"], doc["pdf_path"], doc["page_numbers"], rendered_root, args.dpi
        )
        doc["rendered_pages"] = pages
        doc["total_pages"] = total or doc.get("total_pages", 0)
    first_doc = work_docs[0]
    first_page = first_doc["rendered_pages"][0]

    overall_started = now_iso()
    for model_name in selected:
        cfg = models[model_name]
        adapter = get_adapter(model_name, cfg, BENCH_DIR)
        model_info = describe_model(model_name, cfg, adapter)

        # ---- Per-model preflight -----------------------------------------
        preflight: dict[str, Any] = {}
        if not args.skip_preflight:
            try:
                res = adapter.run_page(first_page["image"], first_page["page"])
                preview = str(res.get("raw_text") or "")[:300]
                print(
                    f"[preflight] {model_name}: page={first_page['page']} "
                    f"blocks={res.get('block_count')} seconds={res.get('seconds', 0):.2f}"
                )
                print(f"[preflight] {model_name}: first 300 chars: {preview!r}")
                preflight = {
                    "status": "ok",
                    "page": first_page["page"],
                    "blocks": res.get("block_count"),
                    "seconds": round(float(res.get("seconds", 0.0)), 3),
                    "preview": preview,
                }
            except Exception as exc:
                print(f"[preflight] {model_name}: FAILED: {exc}")
                preflight = {"status": "failed", "error": str(exc)}

        model_started = now_iso()
        seconds_total = 0.0
        pages_done = 0
        failed_pages = 0
        documents_done = 0

        for doc in work_docs:
            result_file = results_root / model_name / f"{doc['key']}.json"
            existing = None if args.force else load_json(result_file)
            doc_result = existing if isinstance(existing, dict) else {
                "model": model_name,
                "country": doc["country"],
                "document": doc["document"],
                "doc_type": doc.get("doc_type", ""),
                "pdf_path": str(doc["pdf_path"]),
                "key": doc["key"],
                "pages": [],
            }
            doc_result.update(
                {
                    "model": model_name,
                    "country": doc["country"],
                    "document": doc["document"],
                    "doc_type": doc.get("doc_type", ""),
                    "pdf_path": str(doc["pdf_path"]),
                    "key": doc["key"],
                }
            )
            pages_by_no: dict[int, dict[str, Any]] = {}
            for page in doc_result.get("pages", []):
                if isinstance(page, dict) and "page" in page:
                    pages_by_no[int(page["page"])] = page
            ocr_doc_dir = ocr_root / model_name / doc["key"]
            ocr_doc_dir.mkdir(parents=True, exist_ok=True)

            for pinfo in doc["rendered_pages"]:
                page_no = int(pinfo["page"])
                prior = pages_by_no.get(page_no)
                if prior and prior.get("status") == "success" and not args.force:
                    continue
                print(f"[run] {model_name} | {doc['country']} | {doc['document']} | page {page_no}")
                try:
                    res = adapter.run_page(pinfo["image"], page_no)
                    page_json = res["page_json"]
                    # Add product-like metadata; keep required keys intact.
                    stored_page_json = {
                        "status": "success",
                        "source_pdf": Path(str(doc["pdf_path"])).name,
                        "country": doc["country"],
                        "page": page_no,
                        "dpi": int(args.dpi),
                        "processing_time_seconds": round(float(res["seconds"]), 3),
                        "result": page_json.get("result", []),
                    }
                    atomic_json_dump(ocr_doc_dir / f"page_{page_no:03d}.json", stored_page_json)
                    error_file = ocr_doc_dir / f"page_{page_no:03d}_error.json"
                    if error_file.exists():
                        error_file.unlink()
                    pages_by_no[page_no] = {
                        "page": page_no,
                        "status": "success",
                        "blocks": int(res["block_count"]),
                        "seconds": round(float(res["seconds"]), 3),
                        "image": str(pinfo["image"]),
                        "preview": str(res["raw_text"])[:300],
                    }
                except Exception as exc:
                    error_text = f"{type(exc).__name__}: {exc}"
                    print(f"[run] {model_name} | page {page_no} FAILED: {error_text}")
                    atomic_json_dump(
                        ocr_doc_dir / f"page_{page_no:03d}_error.json",
                        {"status": "failed", "page": page_no, "error": error_text},
                    )
                    pages_by_no[page_no] = {
                        "page": page_no,
                        "status": "failed",
                        "seconds": 0.0,
                        "image": str(pinfo["image"]),
                        "error": error_text,
                    }
                doc_result["pages"] = [pages_by_no[k] for k in sorted(pages_by_no)]
                doc_result["seconds_total"] = round(
                    sum(float(p.get("seconds", 0.0)) for p in doc_result["pages"]), 3
                )
                doc_result["failed_pages"] = sum(
                    1 for p in doc_result["pages"] if p.get("status") != "success"
                )
                atomic_json_dump(result_file, doc_result)

            doc_result["pages"] = [pages_by_no[k] for k in sorted(pages_by_no)]
            doc_result["seconds_total"] = round(
                sum(float(p.get("seconds", 0.0)) for p in doc_result["pages"]), 3
            )
            doc_result["failed_pages"] = sum(
                1 for p in doc_result["pages"] if p.get("status") != "success"
            )
            atomic_json_dump(result_file, doc_result)

        # Aggregate stats from result files for the selected docs.
        for doc in work_docs:
            result_file = results_root / model_name / f"{doc['key']}.json"
            doc_result = load_json(result_file)
            if not isinstance(doc_result, dict):
                continue
            documents_done += 1
            for page in doc_result.get("pages", []):
                if int(page.get("page", -1)) not in doc["page_numbers"]:
                    continue
                pages_done += 1
                seconds_total += float(page.get("seconds", 0.0))
                if page.get("status") != "success":
                    failed_pages += 1

        manifest["models"][model_name] = {
            "display_name": cfg.get("display_name", model_name),
            "adapter_type": cfg.get("type"),
            "config": {k: v for k, v in cfg.items() if k not in {"api_key", "env"}},
            "versions": model_info,
            "preflight": preflight,
            "documents_done": documents_done,
            "pages_done": pages_done,
            "failed_pages": failed_pages,
            "seconds_total": round(seconds_total, 3),
            "seconds_per_page": round(seconds_total / pages_done, 3) if pages_done else None,
            "started_at": model_started,
            "finished_at": now_iso(),
        }
        manifest["updated_at"] = now_iso()
        atomic_json_dump(manifest_path, manifest)
        print(
            f"[run] {model_name} done: docs={documents_done} pages={pages_done} "
            f"failed={failed_pages} seconds/page="
            f"{(seconds_total / pages_done if pages_done else float('nan')):.2f}"
        )

    manifest["run_history"].append(
        {
            "started_at": overall_started,
            "finished_at": now_iso(),
            "models": selected,
            "max_docs": args.max_docs,
            "max_pages": args.max_pages,
            "dpi": int(args.dpi),
            "force": bool(args.force),
        }
    )
    manifest["updated_at"] = now_iso()
    atomic_json_dump(manifest_path, manifest)
    print(f"[run] manifest written: {manifest_path}")
    return 0


# ---------------------------------------------------------------------------
# score command
# ---------------------------------------------------------------------------


def load_verifier(verifier_path: str | None) -> Any:
    if verifier_path:
        p = Path(verifier_path).resolve()
        target = p if p.is_dir() else p.parent
        if str(target) not in sys.path:
            sys.path.insert(0, str(target))
    # Never write __pycache__ into the product folder.
    sys.dont_write_bytecode = True
    return importlib.import_module("verifier")


def rows_to_its_records(rows: Any) -> list[dict[str, Any]]:
    if rows is None:
        return []
    if hasattr(rows, "to_dict"):
        try:
            records = rows.to_dict("records")
            if isinstance(records, list):
                return [dict(r) for r in records]
        except Exception:
            pass
    if isinstance(rows, dict):
        # dict of columns -> records, else list(values)
        values = list(rows.values())
        if values and all(isinstance(v, list) for v in values):
            keys = list(rows.keys())
            length = min(len(v) for v in values)
            return [{k: rows[k][i] for k in keys} for i in range(length)]
        return [dict(v) if isinstance(v, dict) else {"value": v} for v in values]
    if isinstance(rows, (list, tuple)):
        out = []
        for item in rows:
            if isinstance(item, dict):
                out.append(dict(item))
            elif hasattr(item, "_asdict"):
                out.append(dict(item._asdict()))
            else:
                out.append({"value": item})
        return out
    return []


def _lower_map(record: dict[str, Any]) -> dict[str, Any]:
    return {str(k).strip().lower(): v for k, v in record.items()}


def _first_value(mapping: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return str(value).strip() == ""


def _norm_text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip().casefold()


def _parse_correct(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return None
        return bool(value)
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y", "correct", "match", "pass", "ok"}:
        return True
    if text in {"false", "0", "no", "n", "incorrect", "mismatch", "fail", "missing", "wrong"}:
        return False
    return None


def canonicalize_row(row: dict[str, Any], doc_meta: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    m = _lower_map(row)
    country = str(_first_value(m, ("country",)) or "").strip()
    document = str(
        _first_value(m, ("document", "doc", "file", "filename", "file_name", "document_name", "pdf", "pdf_name"))
        or ""
    ).strip()
    field = str(_first_value(m, ("field", "field_name", "name")) or "").strip()
    expected = _first_value(
        m,
        (
            "expected",
            "ground_truth",
            "ground_truth_value",
            "truth",
            "truth_value",
            "reference",
            "reference_value",
            "human_value",
            "gt",
            "expected_value",
        ),
    )
    got = _first_value(
        m,
        (
            "got",
            "value",
            "normalized",
            "normalized_value",
            "ocr_value",
            "prediction",
            "predicted",
            "predicted_value",
            "model_value",
            "extracted",
            "ocr",
        ),
    )
    explicit_correct = _parse_correct(_first_value(m, ("correct", "is_correct", "match", "matched")))
    status = _first_value(m, ("status", "match_status", "result"))
    auto_accept = boolish(_first_value(m, ("auto_accept", "auto_accepted")))

    meta = doc_meta.get((country, document)) or doc_meta.get((country, Path(document).stem)) or {}
    if not country:
        country = str(meta.get("country") or "")
    if not document:
        document = str(meta.get("document") or "")
    doc_type = str(_first_value(m, ("doc_type", "document_type")) or meta.get("doc_type") or "")
    source_type = str(meta.get("source_type") or "unknown")

    truth_present = not _is_blank(expected)
    if explicit_correct is not None:
        correct: bool | None = explicit_correct
    elif status is not None:
        s = str(status).strip().upper()
        if s in {"MATCH", "CORRECT", "TRUE", "PASS", "OK", "PASSED"}:
            correct = True
        elif s in {"MISMATCH", "WRONG", "FALSE", "FAIL", "MISSING", "INCORRECT"}:
            correct = False
        else:
            correct = None
    else:
        correct = None
    if truth_present and correct is None:
        correct = _norm_text(expected) == _norm_text(got)

    error_type = None
    if not truth_present:
        if not _is_blank(got):
            error_type = "invented"
        else:
            error_type = "absent"
        correct = None
    else:
        if _is_blank(got):
            correct = False
            error_type = "missing"
        elif correct:
            error_type = "correct"
        else:
            error_type = "wrong"

    return {
        "country": country,
        "document": document,
        "doc_type": doc_type,
        "source_type": source_type,
        "field": field,
        "expected": "" if expected is None else str(expected),
        "got": "" if got is None else str(got),
        "truth_present": truth_present,
        "correct": correct,
        "error_type": error_type,
        "auto_accept": auto_accept,
    }


def classify_source(verify_result: Any) -> str:
    """Best-effort digital vs scanned classification from ``independent_sources``.

    Recognizes explicit flags (scanned/is_scanned/ocr_only vs digital/
    has_text_layer/text_layer), text-char counts, and common source lists.
    Falls back to "unknown" instead of guessing.
    """
    if not isinstance(verify_result, dict):
        return "unknown"
    ind = verify_result.get("independent_sources")
    if ind is None:
        return "unknown"
    if isinstance(ind, dict):
        for key in ("is_scanned", "scanned", "scan", "ocr_only"):
            if key in ind and boolish(ind.get(key)):
                return "scanned"
        for key in ("is_digital", "digital", "has_text_layer", "text_layer"):
            if key in ind and boolish(ind.get(key)):
                return "digital"
        for key in ("text_chars", "page_text_chars", "text_layer_chars", "num_text_chars"):
            if key in ind:
                try:
                    return "digital" if float(ind[key]) > 0 else "scanned"
                except (TypeError, ValueError):
                    pass
        st = ind.get("type") or ind.get("source_type") or ind.get("classification") or ind.get("kind")
        if st:
            text = str(st).strip().lower()
            if "scan" in text or "image" in text or "ocr" in text:
                return "scanned"
            if "digital" in text or "text" in text:
                return "digital"
        sources = ind.get("sources") or ind.get("independent_sources")
        if sources is not None:
            txt = json.dumps(sources, default=str).lower()
            if ("pdf_text" in txt or "text_layer" in txt or "digital" in txt) and "ocr_only" not in txt:
                return "digital"
            if "scanned" in txt or "ocr_only" in txt:
                return "scanned"
    elif isinstance(ind, list):
        txt = json.dumps(ind, default=str).lower()
        has_digital = any(token in txt for token in ("pdf_text", "text_layer", "digital", "embedded_text"))
        has_scan = any(token in txt for token in ("scanned", "scan", "ocr"))
        if has_digital and not has_scan:
            return "digital"
        if has_scan and not has_digital:
            return "scanned"
    return "unknown"


def count_ground_truth_fields(gt: Any) -> int:
    total = 0
    if not isinstance(gt, dict):
        return 0
    for _, row in gt.items():
        if hasattr(row, "to_dict"):
            try:
                row = row.to_dict()
            except Exception:
                continue
        if not isinstance(row, dict):
            continue
        for key, value in row.items():
            if str(key).strip().lower() in META_FIELD_NAMES:
                continue
            if _is_blank(value):
                continue
            total += 1
    return total


def _grouped_rows(records: list[dict[str, Any]], key_name: str) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        key = str(rec.get(key_name) or "unknown")
        groups.setdefault(key, []).append(rec)
    out = []
    for key in sorted(groups):
        items = groups[key]
        n = len(items)
        correct = sum(1 for item in items if item.get("correct"))
        out.append(
            {
                key_name: key,
                "n": n,
                "correct": correct,
                "accuracy": (correct / n) if n else None,
            }
        )
    return out


def compute_model_score(
    model_name: str,
    cfg: dict[str, Any],
    verify_results: dict[tuple[str, str], dict[str, Any]],
    doc_meta: dict[tuple[str, str], dict[str, Any]],
    gt: Any,
    gt_fields_by_doc: dict[tuple[str, str], set[str]],
    run_pages: int,
    run_seconds: float,
    run_failed_pages: int,
    verifier: Any,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rows_raw, _table = verifier.evaluate(verify_results, gt)
    raw_records = rows_to_its_records(rows_raw)
    canonical = [canonicalize_row(row, doc_meta) for row in raw_records]

    # Enrich invented values from verify_document fields when evaluate omits them.
    seen_invented = {
        (r["country"], r["document"], r["field"])
        for r in canonical
        if not r["truth_present"] and r["error_type"] == "invented"
    }
    for key, verify_result in verify_results.items():
        if not isinstance(verify_result, dict):
            continue
        meta = doc_meta.get(key) or {}
        truth_fields = gt_fields_by_doc.get(key, set())
        for field_rec in verify_result.get("fields", []) or []:
            if not isinstance(field_rec, dict):
                continue
            field = str(field_rec.get("field") or field_rec.get("field_name") or "").strip()
            value = field_rec.get("value")
            if not field or _is_blank(value):
                continue
            if field in truth_fields:
                continue
            canon_key = (key[0], key[1], field)
            if canon_key in seen_invented:
                continue
            seen_invented.add(canon_key)
            canonical.append(
                {
                    "country": key[0],
                    "document": key[1],
                    "doc_type": meta.get("doc_type", ""),
                    "source_type": meta.get("source_type", "unknown"),
                    "field": field,
                    "expected": "",
                    "got": str(value),
                    "truth_present": False,
                    "correct": None,
                    "error_type": "invented",
                    "auto_accept": boolish(field_rec.get("auto_accept")),
                }
            )
            # Also enrich auto_accept on existing truth rows if evaluate didn't carry it.
    # Map auto_accept from verify_document fields onto canonical truth rows.
    auto_accept_map: dict[tuple[str, str, str], bool] = {}
    for key, verify_result in verify_results.items():
        if not isinstance(verify_result, dict):
            continue
        for field_rec in verify_result.get("fields", []) or []:
            if not isinstance(field_rec, dict):
                continue
            field = str(field_rec.get("field") or field_rec.get("field_name") or "").strip()
            if field:
                auto_accept_map[(key[0], key[1], field)] = boolish(field_rec.get("auto_accept"))
    for rec in canonical:
        if not rec.get("auto_accept"):
            rec["auto_accept"] = auto_accept_map.get(
                (rec["country"], rec["document"], rec["field"]), False
            )

    truth_rows = [r for r in canonical if r["truth_present"]]
    flags = [bool(r["correct"]) for r in truth_rows]
    n = len(truth_rows)
    correct = sum(1 for f in flags if f)
    wrong = sum(1 for r in truth_rows if not r["correct"] and r["error_type"] == "wrong")
    missing = sum(1 for r in truth_rows if not r["correct"] and r["error_type"] == "missing")
    invented_rows = [r for r in canonical if not r["truth_present"] and r["error_type"] == "invented"]
    invented = len(invented_rows)
    accuracy = (correct / n) if n else None

    # Wilson lower bound from the verifier contract (fallback if absent).
    wilson = None
    if n:
        try:
            wilson = bench_stats.normalize_wilson_value(verifier.wilson_lower(correct, n))
        except Exception:
            wilson = None
        if wilson is None:
            wilson = bench_stats.wilson_lower_fallback(correct, n)

    boot = bench_stats.bootstrap_accuracy_ci(flags) if n else {
        "n": 0, "accuracy": None, "ci_low": None, "ci_high": None, "n_boot": 2000
    }
    auto_rows = [r for r in truth_rows if r.get("auto_accept")]
    auto_accept_precision = (
        sum(1 for r in auto_rows if r["correct"]) / len(auto_rows) if auto_rows else None
    )

    entry = {
        "model": model_name,
        "display_name": cfg.get("display_name", model_name),
        "status": "run",
        "documents": len(verify_results),
        "pages": int(run_pages),
        "labelled_fields": n,
        "correct": correct,
        "wrong": wrong,
        "missing": missing,
        "invented": invented,
        "accuracy": accuracy,
        "ci_low": boot["ci_low"],
        "ci_high": boot["ci_high"],
        "wilson_lower": wilson,
        "auto_accept_precision": auto_accept_precision,
        "auto_accept_n": len(auto_rows),
        "seconds_per_page": (run_seconds / run_pages) if run_pages else None,
        "failed_pages": int(run_failed_pages),
        "p_vs_best": None,
        "significance": None,
    }

    # Attach grouping info to rows for later splits.
    for rec in canonical:
        rec["_model"] = model_name
        rec["_correct_flag"] = bool(rec["correct"]) if rec["truth_present"] else None
    return entry, canonical


def write_xlsx(path: Path, report: dict[str, Any]) -> None:
    from openpyxl import Workbook

    def to_cell(value: Any) -> Any:
        if value is None:
            return ""
        if isinstance(value, (dict, list, tuple)):
            return json.dumps(value, ensure_ascii=False, default=str)
        return value

    def add_sheet(wb: Workbook, title: str, rows: list[dict[str, Any]], columns: list[str] | None = None):
        ws = wb.create_sheet(title=title[:31])
        if not rows:
            ws.append(["notice"])
            ws.append(["no data"])
            return
        if columns is None:
            columns = []
            for row in rows:
                for key in row.keys():
                    if key not in columns:
                        columns.append(key)
        ws.append(columns)
        for row in rows:
            ws.append([to_cell(row.get(col)) for col in columns])

    wb = Workbook()
    wb.remove(wb.active)

    leaderboard_cols = [
        "model",
        "display_name",
        "status",
        "accuracy",
        "ci_low",
        "ci_high",
        "wilson_lower",
        "labelled_fields",
        "correct",
        "wrong",
        "missing",
        "invented",
        "auto_accept_precision",
        "seconds_per_page",
        "failed_pages",
        "p_vs_best",
        "significance",
    ]
    add_sheet(wb, "Leaderboard", report.get("leaderboard", []), leaderboard_cols)
    add_sheet(wb, "Per Field", report.get("per_field", []))
    add_sheet(wb, "Per Country", report.get("per_country", []))
    add_sheet(wb, "Per Doc Type", report.get("per_doc_type", []))
    add_sheet(wb, "By Source Type", report.get("by_source_type", []))
    add_sheet(wb, "Paired Comparisons", report.get("paired_comparisons", []))
    add_sheet(wb, "Top Errors", report.get("top_errors", []))
    add_sheet(wb, "Disagreements", report.get("disagreements", []))

    # Manifest sheet as key/value pairs.
    ws = wb.create_sheet(title="Manifest")
    ws.append(["key", "value"])
    manifest = report.get("manifest", {})
    for key, value in manifest.items():
        if key == "models" and isinstance(value, dict):
            for model_name, model_info in value.items():
                ws.append([f"models.{model_name}", to_cell(model_info)])
        else:
            ws.append([key, to_cell(value)])

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))


def cmd_score(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    results_root = work_dir / "results"
    ocr_root = work_dir / "ocr"
    out_dir = Path(args.out_dir).resolve() if args.out_dir else work_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    models = load_models_yaml(args.models_file)
    manifest = load_json(Path(args.manifest).resolve() if args.manifest else work_dir / "manifest.json", {}) or {}
    verifier = load_verifier(args.verifier_path)

    gt = verifier.load_ground_truth(args.ground_truth)
    gt_fields_by_doc: dict[tuple[str, str], set[str]] = {}
    if isinstance(gt, dict):
        for key, row in gt.items():
            if hasattr(row, "to_dict"):
                try:
                    row = row.to_dict()
                except Exception:
                    continue
            fields = set()
            if isinstance(row, dict):
                for field, value in row.items():
                    if str(field).strip().lower() in META_FIELD_NAMES:
                        continue
                    if not _is_blank(value):
                        fields.add(str(field))
            gt_fields_by_doc[(str(key[0]), str(key[1]))] = fields

    leaderboard: list[dict[str, Any]] = []
    all_canonical: list[dict[str, Any]] = []
    model_flags: dict[str, dict[tuple[str, str, str], bool]] = {}
    model_errors: dict[str, str] = {}

    selected_models = list(models.keys())
    if args.only:
        selected_models = [m.strip() for m in args.only.split(",") if m.strip()]

    for model_name in selected_models:
        cfg = models.get(model_name, {})
        model_results_dir = results_root / model_name
        result_files = sorted(model_results_dir.glob("*.json")) if model_results_dir.is_dir() else []
        if not result_files:
            leaderboard.append(
                {
                    "model": model_name,
                    "display_name": cfg.get("display_name", model_name),
                    "status": "not run",
                    "documents": 0,
                    "pages": 0,
                    "labelled_fields": 0,
                    "correct": 0,
                    "wrong": 0,
                    "missing": 0,
                    "invented": 0,
                    "accuracy": None,
                    "ci_low": None,
                    "ci_high": None,
                    "wilson_lower": None,
                    "auto_accept_precision": None,
                    "seconds_per_page": None,
                    "failed_pages": 0,
                    "p_vs_best": None,
                    "significance": None,
                }
            )
            continue

        verify_results: dict[tuple[str, str], dict[str, Any]] = {}
        doc_meta: dict[tuple[str, str], dict[str, Any]] = {}
        run_pages = 0
        run_seconds = 0.0
        run_failed_pages = 0
        for result_file in result_files:
            doc_result = load_json(result_file)
            if not isinstance(doc_result, dict):
                continue
            country = str(doc_result.get("country") or "")
            document = str(doc_result.get("document") or "")
            pdf_path = str(doc_result.get("pdf_path") or "")
            doc_type = str(doc_result.get("doc_type") or "")
            ocr_dir = ocr_root / model_name / str(doc_result.get("key") or safe_key(country, document))
            ocr2_dir = None
            if args.ocr2_root:
                candidate = Path(args.ocr2_root) / country / document
                if candidate.is_dir():
                    ocr2_dir = candidate
            for page in doc_result.get("pages", []) or []:
                if isinstance(page, dict) and page.get("status") == "success":
                    run_pages += 1
                    run_seconds += float(page.get("seconds", 0.0) or 0.0)
                elif isinstance(page, dict):
                    run_failed_pages += 1
            try:
                verify_res = verifier.verify_document(
                    pdf_path,
                    country,
                    str(ocr_dir),
                    ocr2_dir=str(ocr2_dir) if ocr2_dir else None,
                    doc_type=doc_type or None,
                )
            except Exception as exc:
                model_errors[model_name] = f"verify_document failed for {country}/{document}: {exc}"
                verify_res = {"fields": [], "items": [], "ocr_accuracy": {}, "summary": {}, "independent_sources": None}
            verify_results[(country, document)] = verify_res
            doc_meta[(country, document)] = {
                "country": country,
                "document": document,
                "doc_type": doc_type,
                "source_type": classify_source(verify_res),
                "pdf_path": pdf_path,
            }

        try:
            entry, canonical = compute_model_score(
                model_name,
                cfg,
                verify_results,
                doc_meta,
                gt,
                gt_fields_by_doc,
                run_pages,
                run_seconds,
                run_failed_pages,
                verifier,
            )
        except Exception as exc:
            model_errors[model_name] = f"evaluate failed: {exc}"
            entry = {
                "model": model_name,
                "display_name": cfg.get("display_name", model_name),
                "status": "error",
                "error": str(exc),
                "accuracy": None,
                "ci_low": None,
                "ci_high": None,
                "wilson_lower": None,
                "wrong": 0,
                "missing": 0,
                "invented": 0,
                "auto_accept_precision": None,
                "seconds_per_page": (run_seconds / run_pages) if run_pages else None,
                "failed_pages": run_failed_pages,
                "documents": len(verify_results),
                "pages": run_pages,
                "labelled_fields": 0,
                "correct": 0,
                "p_vs_best": None,
                "significance": None,
            }
            canonical = []
        leaderboard.append(entry)
        all_canonical.extend(canonical)
        flags = {}
        for rec in canonical:
            if rec["truth_present"]:
                flags[(rec["country"], rec["document"], rec["field"])] = bool(rec["correct"])
        model_flags[model_name] = flags

    # ---- Paired comparisons / significance vs best -----------------------
    run_entries = [e for e in leaderboard if e.get("accuracy") is not None]
    best_entry = max(run_entries, key=lambda e: e["accuracy"]) if run_entries else None
    best_model = best_entry["model"] if best_entry else None
    paired: list[dict[str, Any]] = []
    if best_model:
        best_flags = model_flags.get(best_model, {})
        for entry in leaderboard:
            if entry["model"] == best_model:
                entry["significance"] = "best"
                continue
            if entry.get("accuracy") is None:
                entry["significance"] = "not run"
                continue
            res = bench_stats.paired_mcnemar(best_flags, model_flags.get(entry["model"], {}))
            entry["p_vs_best"] = res["p_value"]
            entry["significance"] = (
                "significantly different from best"
                if res["p_value"] < 0.05
                else "NOT significantly different from best"
            )
            paired.append(
                {
                    "model_a": best_model,
                    "model_b": entry["model"],
                    "n_paired": res["n_paired"],
                    "a_correct_b_wrong": res["b_a_correct_b_wrong"],
                    "a_wrong_b_correct": res["c_a_wrong_b_correct"],
                    "p_value": res["p_value"],
                    "significant": res["significant"],
                    "note": "best vs model",
                }
            )
        # All-pairs matrix for completeness.
        run_models = [e["model"] for e in run_entries]
        for i in range(len(run_models)):
            for j in range(i + 1, len(run_models)):
                a, b = run_models[i], run_models[j]
                if best_model in (a, b):
                    continue
                res = bench_stats.paired_mcnemar(model_flags.get(a, {}), model_flags.get(b, {}))
                paired.append(
                    {
                        "model_a": a,
                        "model_b": b,
                        "n_paired": res["n_paired"],
                        "a_correct_b_wrong": res["b_a_correct_b_wrong"],
                        "a_wrong_b_correct": res["c_a_wrong_b_correct"],
                        "p_value": res["p_value"],
                        "significant": res["significant"],
                        "note": "pairwise",
                    }
                )

    # ---- Splits ----------------------------------------------------------
    truth_rows_all = [r for r in all_canonical if r["truth_present"]]
    per_field = []
    per_country = []
    per_doc_type = []
    per_source = []
    for model_name in selected_models:
        rows_m = [r for r in truth_rows_all if r["_model"] == model_name]
        if not rows_m:
            continue
        for rec in _grouped_rows(rows_m, "field"):
            per_field.append({"model": model_name, **rec})
        for rec in _grouped_rows(rows_m, "country"):
            per_country.append({"model": model_name, **rec})
        for rec in _grouped_rows(rows_m, "doc_type"):
            per_doc_type.append({"model": model_name, **rec})
        for rec in _grouped_rows(rows_m, "source_type"):
            per_source.append({"model": model_name, **rec})

    # ---- Errors / disagreements -----------------------------------------
    error_rows: list[dict[str, Any]] = []
    for rec in all_canonical:
        if rec["truth_present"] and not rec["correct"]:
            error_rows.append(
                {
                    "model": rec["_model"],
                    "country": rec["country"],
                    "document": rec["document"],
                    "field": rec["field"],
                    "expected": rec["expected"],
                    "got": rec["got"],
                    "error_type": rec["error_type"],
                }
            )
        elif not rec["truth_present"] and rec["error_type"] == "invented":
            error_rows.append(
                {
                    "model": rec["_model"],
                    "country": rec["country"],
                    "document": rec["document"],
                    "field": rec["field"],
                    "expected": "",
                    "got": rec["got"],
                    "error_type": "invented",
                }
            )
    agg: dict[tuple, dict[str, Any]] = {}
    for row in error_rows:
        key = (row["model"], row["field"], row["error_type"], row["expected"], row["got"])
        if key not in agg:
            agg[key] = {**row, "count": 0}
        agg[key]["count"] += 1
    top_errors = sorted(agg.values(), key=lambda r: (-r["count"], r["model"], r["field"]))[:50]

    # Disagreements: fields where models produced different values.
    by_field: dict[tuple[str, str, str], dict[str, Any]] = {}
    for rec in truth_rows_all:
        key = (rec["country"], rec["document"], rec["field"])
        item = by_field.setdefault(
            key,
            {"country": rec["country"], "document": rec["document"], "field": rec["field"],
             "expected": rec["expected"], "models": {}},
        )
        item["models"][rec["_model"]] = rec["got"]
    disagreements = []
    for item in by_field.values():
        distinct = {_norm_text(v) for v in item["models"].values()}
        if len(distinct) > 1:
            disagreements.append(item)
    disagreements.sort(key=lambda x: (x["country"], x["document"], x["field"]))
    disagreements = disagreements[:500]

    # ---- Dataset summary -------------------------------------------------
    dataset_info = dict(manifest.get("dataset") or {})
    dataset_info["labelled_fields"] = count_ground_truth_fields(gt)
    dataset_info.setdefault("documents", len(gt) if isinstance(gt, dict) else 0)
    dataset_info.setdefault("pages", manifest.get("dataset", {}).get("pages", 0))
    dataset_info.setdefault("countries", sorted({k[0] for k in gt.keys()})) if isinstance(gt, dict) else None
    if not dataset_info.get("doc_types"):
        dataset_info["doc_types"] = manifest.get("dataset", {}).get("doc_types", [])

    report = {
        "generated_at": now_iso(),
        "dpi": manifest.get("dpi", args.dpi if hasattr(args, "dpi") else None),
        "dataset": dataset_info,
        "models": selected_models,
        "best_model": best_model,
        "leaderboard": leaderboard,
        "paired_comparisons": paired,
        "per_field": per_field,
        "per_country": per_country,
        "per_doc_type": per_doc_type,
        "by_source_type": per_source,
        "top_errors": top_errors,
        "errors_total": len(error_rows),
        "errors": error_rows[:2000],
        "disagreements": disagreements,
        "score_errors": model_errors,
        "manifest": manifest,
    }

    json_path = out_dir / "bench_report.json"
    xlsx_path = out_dir / "bench_report.xlsx"
    manifest_path_res = (
        Path(args.manifest).resolve() if args.manifest else work_dir / "manifest.json"
    )
    report["commands"] = {
        "smoke_test": (manifest.get("commands") or {}).get("smoke_test"),
        "full_run": (manifest.get("commands") or {}).get("full_run"),
        "last_run": (manifest.get("commands") or {}).get("last_run"),
        "score": " ".join([sys.executable, str(Path(__file__).resolve())] + sys.argv[1:]),
        "make_report": (
            f"{sys.executable} {BENCH_DIR / 'make_report.py'} --report {json_path} "
            f"--manifest {manifest_path_res} --out-dir {out_dir}"
        ),
        "tests": f"{sys.executable} -m pytest {BENCH_DIR / 'tests'} -q",
    }
    report["commands"] = {k: v for k, v in report["commands"].items() if v}
    atomic_json_dump(json_path, report)
    try:
        write_xlsx(xlsx_path, report)
    except Exception as exc:
        print(f"[score] WARNING: could not write xlsx: {exc}")
    print(f"[score] wrote {json_path}")
    print(f"[score] wrote {xlsx_path}")
    print("\nLeaderboard:")
    for entry in leaderboard:
        if entry.get("accuracy") is None:
            print(f"  {entry['model']:<12} not run")
        else:
            print(
                f"  {entry['model']:<12} acc={entry['accuracy'] * 100:.2f}% "
                f"CI=[{entry['ci_low'] * 100:.2f}, {entry['ci_high'] * 100:.2f}] "
                f"n={entry['labelled_fields']} sig={entry.get('significance')}"
            )
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Isolated OCR model benchmark")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--models-file", default=str(DEFAULT_MODELS_FILE), help="models.yaml path")
    common.add_argument("--only", default="", help="comma-separated model names")
    common.add_argument("--verifier-path", default=None, help="folder containing read-only verifier.py")

    run = sub.add_parser("run", parents=[common], help="run benchmark models")
    run.add_argument("--dataset", required=True, help="dataset CSV: country,document,pdf,doc_type")
    run.add_argument("--pdf-root", default=None, help="optional root for relative pdf paths")
    run.add_argument("--work-dir", default=str(DEFAULT_WORK_DIR), help="output folder under model_bench/")
    run.add_argument("--dpi", type=int, default=DEFAULT_DPI)
    run.add_argument("--max-pages", type=int, default=None, help="cap total pages (smoke test)")
    run.add_argument("--max-docs", type=int, default=None, help="cap documents (smoke test)")
    run.add_argument("--force", action="store_true", help="ignore existing results")
    run.add_argument("--skip-preflight", action="store_true", help="skip 1-page preflight check")
    run.set_defaults(func=cmd_run)

    score = sub.add_parser("score", parents=[common], help="score results with verifier")
    score.add_argument("--ground-truth", required=True, help="ground_truth.csv path")
    score.add_argument("--work-dir", default=str(DEFAULT_WORK_DIR), help="folder containing results/ocr")
    score.add_argument("--manifest", default=None, help="manifest.json path (default work_dir/manifest.json)")
    score.add_argument("--out-dir", default=None, help="report output folder (default work_dir)")
    score.add_argument("--ocr2-root", default=None, help="optional second OCR source root")
    score.set_defaults(func=cmd_score)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
