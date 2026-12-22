"""Minimal fake verifier used by tests.

Implements the documented verifier contract(s) needed by bench.py:
- load_ground_truth(csv) -> {(country, document): {field: value}}
- verify_document(pdf_path, country, ocr_dir, ocr2_dir=None, doc_type=None) -> dict
- evaluate(results, gt) -> (rows, table)
- wilson_lower(correct, n)
- samples_needed()

It is NOT the product verifier; only for tests.
"""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path

META = {"country", "document", "doc_type", "document_type", "pdf", "path"}


def load_ground_truth(csv_path):
    out = {}
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            country = (row.get("country") or "").strip()
            document = (row.get("document") or "").strip()
            fields = {}
            for key, value in row.items():
                if key is None or key.strip().lower() in META:
                    continue
                if value is not None and str(value).strip():
                    fields[key.strip()] = str(value).strip()
            out[(country, document)] = fields
    return out


def _norm(value):
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _block_texts(page_json):
    texts = []
    if not isinstance(page_json, dict):
        return texts
    result = page_json.get("result")
    if isinstance(result, list):
        for item in result:
            if not isinstance(item, dict):
                continue
            res = item.get("res", item)
            if isinstance(res, dict):
                for block in res.get("parsing_res_list", []) or []:
                    if isinstance(block, dict) and block.get("block_content") is not None:
                        texts.append(str(block["block_content"]))
    return texts


def _extract_fields(ocr_dir):
    fields = {}
    directory = Path(ocr_dir)
    if not directory.is_dir():
        return fields
    for page_file in sorted(directory.glob("page_*.json")):
        if "_error" in page_file.stem:
            continue
        try:
            data = json.loads(page_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        text = "\n".join(_block_texts(data))
        for line in text.splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                key = key.strip()
                if key:
                    fields[key] = value.strip()
    return fields


def verify_document(pdf_path, country, ocr_dir, ocr2_dir=None, doc_type=None):
    extracted = _extract_fields(ocr_dir)
    fields = []
    for field, value in extracted.items():
        fields.append(
            {
                "field": field,
                "label": field,
                "value": value,
                "normalized": _norm(value),
                "status": "MATCH" if str(value).strip() else "MISSING",
                "auto_accept": True,
                "suggestion": "",
            }
        )
    name = str(pdf_path).lower()
    digital = "scanned" not in name and "scanned" not in str(doc_type or "").lower()
    return {
        "fields": fields,
        "items": [],
        "ocr_accuracy": {
            "method": "fake",
            "numeric_token_recall": None,
            "pages": [{"page": 1, "digits_total": 0, "digits_matched": 0}],
        },
        "summary": {"total_fields": len(fields), "country": country},
        "independent_sources": {
            "has_text_layer": digital,
            "is_scanned": not digital,
        },
    }


def evaluate(results, gt):
    rows = []
    for (country, document), truth in gt.items():
        verify = results.get((country, document))
        extracted = {}
        if isinstance(verify, dict):
            for field in verify.get("fields", []) or []:
                if isinstance(field, dict):
                    extracted[str(field.get("field") or "").strip()] = str(field.get("value") or "")
        for field, expected in truth.items():
            got = extracted.get(field, "")
            correct = bool(str(expected).strip()) and _norm(expected) == _norm(got)
            rows.append(
                {
                    "country": country,
                    "document": document,
                    "field": field,
                    "expected": str(expected),
                    "got": got,
                    "correct": correct,
                    "status": "MATCH" if correct else ("MISSING" if not got.strip() else "MISMATCH"),
                    "auto_accept": True,
                }
            )
        for field, got in extracted.items():
            if field not in truth and str(got).strip():
                rows.append(
                    {
                        "country": country,
                        "document": document,
                        "field": field,
                        "expected": "",
                        "got": got,
                        "correct": False,
                        "status": "EXTRA",
                        "auto_accept": True,
                    }
                )
    return rows, rows


def wilson_lower(correct, n, z=1.96):
    if n <= 0:
        return 0.0
    p = correct / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return max(0.0, (centre - margin) / denom)


def samples_needed():
    return 100
