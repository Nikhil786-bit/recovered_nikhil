"""
Enhanced PaddleOCR-VL 1.8 content preservation.

Features:
- Preserves every OCR layout block.
- Extracts text from HTML content.
- Preserves HTML tables and their cell attributes.
- Preserves image references.
- Preserves bounding boxes and block metadata.
- Does not modify original OCR JSON files.
"""

import json
import re
import html
from pathlib import Path
from html.parser import HTMLParser


class ContentHTMLParser(HTMLParser):
    """Extract text and structured HTML tables."""

    def __init__(self):
        super().__init__()

        self.text_parts = []
        self.tables = []

        self.current_table = None
        self.current_row = None
        self.current_cell = None
        self.current_cell_attrs = {}

        self.image_refs = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag == "img":
            src = attrs.get("src")
            if src:
                self.image_refs.append(src)

        elif tag == "table":
            self.current_table = []

        elif tag == "tr" and self.current_table is not None:
            self.current_row = []

        elif tag in ("td", "th") and self.current_row is not None:
            self.current_cell = []
            self.current_cell_attrs = attrs

    def handle_data(self, data):
        value = data.strip()

        if not value:
            return

        self.text_parts.append(value)

        if self.current_cell is not None:
            self.current_cell.append(value)

    def handle_endtag(self, tag):

        if tag in ("td", "th") and self.current_cell is not None:

            cell = {
                "text": " ".join(self.current_cell).strip(),
                "attributes": self.current_cell_attrs.copy()
            }

            self.current_row.append(cell)

            self.current_cell = None
            self.current_cell_attrs = {}

        elif tag == "tr" and self.current_row is not None:

            self.current_table.append(self.current_row)
            self.current_row = None

        elif tag == "table" and self.current_table is not None:

            if self.current_table:
                self.tables.append(self.current_table)

            self.current_table = None


def clean_text(value):
    value = html.unescape(str(value or ""))
    value = value.replace("\xa0", " ")
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def parse_block_content(content):

    parser = ContentHTMLParser()

    try:
        parser.feed(str(content or ""))
        parser.close()

    except Exception:
        pass

    return {
        "text": clean_text(" ".join(parser.text_parts)),
        "tables": parser.tables,
        "image_refs": parser.image_refs
    }


def extract_page_content(json_path):

    json_path = Path(json_path)

    data = json.loads(
        json_path.read_text(encoding="utf-8")
    )

    if data.get("status") != "success":
        raise ValueError(
            f"OCR page is not successful: {json_path.name}"
        )

    all_blocks = []
    all_text = []
    all_tables = []
    all_images = []

    for result_index, result in enumerate(data.get("result", [])):

        res = result.get("res", {})

        blocks = res.get("parsing_res_list", [])

        for block in blocks:

            content = block.get("block_content", "")

            parsed = parse_block_content(content)

            record = {
                "block_id": block.get("block_id"),
                "block_label": block.get("block_label"),
                "block_order": block.get("block_order"),
                "group_id": block.get("group_id"),

                "block_bbox": block.get("block_bbox"),
                "block_quad": block.get("block_quad"),

                "raw_content": content,

                "text": parsed["text"],

                "tables": parsed["tables"],

                "image_refs": parsed["image_refs"],

                "result_index": result_index
            }

            all_blocks.append(record)

            if parsed["text"]:
                all_text.append(parsed["text"])

            for table_index, table in enumerate(parsed["tables"]):

                all_tables.append({
                    "block_id": block.get("block_id"),
                    "block_label": block.get("block_label"),
                    "table_index": table_index,
                    "rows": table
                })

            all_images.extend(parsed["image_refs"])

    return {
        "source_pdf": data.get("source_pdf"),
        "source_path": data.get("source_path"),

        "country": data.get("country"),

        "page": data.get("page"),
        "dpi": data.get("dpi"),

        "processing_time_seconds": data.get(
            "processing_time_seconds"
        ),

        "total_blocks": len(all_blocks),

        "total_tables": len(all_tables),

        "total_images": len(all_images),

        "blocks": all_blocks,

        "tables": all_tables,

        "image_refs": all_images,

        "complete_text": "\n\n".join(all_text)
    }


def process_document(input_folder, output_folder):

    input_folder = Path(input_folder)
    output_folder = Path(output_folder)

    output_folder.mkdir(
        parents=True,
        exist_ok=True
    )

    page_files = sorted(
        input_folder.glob("page_*.json")
    )

    page_files = [
        p for p in page_files
        if not p.stem.endswith("_error")
    ]

    summary = {
        "input_folder": str(input_folder),
        "output_folder": str(output_folder),
        "pages_found": len(page_files),
        "pages_processed": 0,
        "pages_failed": 0,
        "errors": []
    }

    for page_file in page_files:

        try:

            content = extract_page_content(page_file)

            output_file = (
                output_folder /
                f"{page_file.stem}_content.json"
            )

            output_file.write_text(
                json.dumps(
                    content,
                    indent=2,
                    ensure_ascii=False
                ),
                encoding="utf-8"
            )

            summary["pages_processed"] += 1

            print(
                f"Processed {page_file.name}: "
                f"{content['total_blocks']} blocks, "
                f"{content['total_tables']} tables, "
                f"{content['total_images']} images"
            )

        except Exception as exc:

            summary["pages_failed"] += 1

            summary["errors"].append({
                "file": page_file.name,
                "error": str(exc)
            })

            print(
                f"FAILED: {page_file.name}: {exc}"
            )

    summary_file = output_folder / "summary.json"

    summary_file.write_text(
        json.dumps(
            summary,
            indent=2,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

    return summary


if __name__ == "__main__":

    import argparse

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        required=True
    )

    parser.add_argument(
        "--output",
        required=True
    )

    args = parser.parse_args()

    result = process_document(
        args.input,
        args.output
    )

    print("\n" + "=" * 60)
    print("ENHANCED CONTENT EXTRACTION SUMMARY")
    print("=" * 60)

    print(
        json.dumps(
            result,
            indent=2,
            ensure_ascii=False
        )
    )