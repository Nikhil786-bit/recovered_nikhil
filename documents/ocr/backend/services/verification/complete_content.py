"""Complete page-wise OCR content extraction into a non-destructive sidecar."""

import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

from .image_content_extractor import image_references
from .table_extractor import extract_item_rows, parse_table_content


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        value = re.sub(r"\s+", " ", data).strip()
        if value:
            self.parts.append(value)


def _text_from_content(value):
    parser = _TextParser()
    try:
        parser.feed(str(value or ""))
        parser.close()
        text = " ".join(parser.parts)
    except (ValueError, AssertionError):
        text = str(value or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _result_objects(value):
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _page_error_files(folder):
    errors = {}
    for path in Path(folder).glob("page_*_error.json"):
        match = re.search(r"page_(\d+)_error", path.stem)
        if not match:
            continue
        try:
            errors[int(match.group(1))] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors[int(match.group(1))] = {"status": "failed", "error": str(exc)}
    return errors


def extract_document_content(ocr_folder, pdf_path=None, expected_page_count=None):
    """Read every page/result/block, retaining raw markup and table structure."""
    folder = Path(ocr_folder)
    page_files = {}
    for path in folder.glob("page_*.json"):
        if path.stem.endswith("_error"):
            continue
        match = re.fullmatch(r"page_(\d+)", path.stem)
        if match:
            page_files[int(match.group(1))] = path

    errors = _page_error_files(folder)
    if expected_page_count is None and pdf_path:
        import pymupdf

        with pymupdf.open(pdf_path) as pdf:
            expected_page_count = len(pdf)
    page_count = expected_page_count or max([0, *page_files, *errors])

    pages = []
    all_tables = []
    all_blocks = []
    for page_number in range(1, page_count + 1):
        page_file = page_files.get(page_number)
        if page_file is None:
            error = errors.get(page_number, {"error": "OCR page output is missing"})
            pages.append({
                "page": page_number,
                "status": "failed",
                "processing_time_seconds": None,
                "dpi": None,
                "blocks": [],
                "tables": [],
                "images": [],
                "complete_text": "",
                "error": error.get("error", "OCR page output is missing"),
            })
            continue

        try:
            page_data = json.loads(page_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            pages.append({
                "page": page_number,
                "status": "failed",
                "processing_time_seconds": None,
                "dpi": None,
                "blocks": [],
                "tables": [],
                "images": [],
                "complete_text": "",
                "error": f"{type(exc).__name__}: {exc}",
            })
            continue

        status = page_data.get("status", "failed")
        page_blocks = []
        page_tables = []
        page_text = []
        page_images = []
        if status == "success":
            for result_index, result in enumerate(_result_objects(page_data.get("result"))):
                result_payload = result.get("res", result)
                if not isinstance(result_payload, dict):
                    continue
                blocks = result_payload.get("parsing_res_list", [])
                if not isinstance(blocks, list):
                    continue
                for block_index, block in enumerate(blocks):
                    if not isinstance(block, dict):
                        continue
                    raw_content = block.get("block_content", "")
                    text = _text_from_content(raw_content)
                    refs = sorted(set(image_references(raw_content)))
                    block_tables = parse_table_content(
                        raw_content,
                        page=page_number,
                        table_index=len(page_tables),
                    ) if (
                        block.get("block_label") == "table"
                        or "<table" in str(raw_content).lower()
                        or (isinstance(raw_content, str) and "|" in raw_content)
                    ) else []
                    for table in block_tables:
                        table["block_id"] = block.get("block_id")
                        table["block_label"] = block.get("block_label")
                        table["result_index"] = result_index
                    page_tables.extend(block_tables)
                    page_images.extend(refs)
                    if text:
                        page_text.append(text)
                    page_blocks.append({
                        "block_id": block.get("block_id"),
                        "block_label": block.get("block_label"),
                        "block_order": block.get("block_order"),
                        "block_bbox": block.get("block_bbox"),
                        "block_quad": block.get("block_quad"),
                        "result_index": result_index,
                        "block_index": block_index,
                        "raw_content": raw_content,
                        "text": text,
                        "tables": block_tables,
                        "image_refs": refs,
                    })
        else:
            error = errors.get(page_number, page_data)
            page_data["error"] = error.get("error", "OCR page marked as failed")

        page_record = {
            "page": page_number,
            "status": status,
            "processing_time_seconds": page_data.get("processing_time_seconds"),
            "dpi": page_data.get("dpi"),
            "blocks": page_blocks,
            "tables": page_tables,
            "images": sorted(set(page_images)),
            "complete_text": "\n".join(page_text),
            "error": page_data.get("error", ""),
            "source_json": page_file.name,
        }
        pages.append(page_record)
        all_tables.extend(page_tables)
        all_blocks.extend(page_blocks)

    successful = [page for page in pages if page["status"] == "success"]
    failed = [page for page in pages if page["status"] != "success"]
    return {
        "source_pdf": Path(pdf_path).name if pdf_path else None,
        "source_path": str(pdf_path) if pdf_path else None,
        "ocr_folder": str(folder),
        "page_count": page_count,
        "successful_pages": len(successful),
        "failed_pages": len(failed),
        "pages": pages,
        "blocks": all_blocks,
        "tables": all_tables,
        "items": extract_item_rows(all_tables),
        "image_refs": sorted({ref for page in pages for ref in page["images"]}),
        "complete_text": "\n\n".join(page["complete_text"] for page in pages if page["complete_text"]),
    }


def write_document_content(ocr_folder, content):
    folder = Path(ocr_folder)
    target = folder / "complete_content.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(content, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    temporary.replace(target)
    return target


def read_document_content(ocr_folder):
    path = Path(ocr_folder) / "complete_content.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
