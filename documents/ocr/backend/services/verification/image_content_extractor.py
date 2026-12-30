"""Non-destructive preservation and manifest generation for OCR image assets."""

import json
import re
from pathlib import Path


_IMAGE_REF_RE = re.compile(r"(?:src\s*=\s*[\"']|[\"'( ]?)(imgs/[A-Za-z0-9_.\-/\\]+)", re.I)


def image_references(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from image_references(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from image_references(child)
    elif isinstance(value, str):
        for match in _IMAGE_REF_RE.finditer(value):
            ref = match.group(1).replace("\\", "").lstrip("/")
            if ref.startswith("imgs/") and ".." not in Path(ref).parts:
                yield ref


def preserve_result_assets(result, output_folder, page_number, result_index=0):
    """Save PaddleOCR-VL's Markdown/images without changing its JSON result."""
    root = Path(output_folder)
    page_dir = root / "assets" / f"page_{page_number:03d}" / f"result_{result_index:02d}"
    markdown_path = page_dir / f"page_{page_number:03d}.md"
    references = sorted(set(image_references(getattr(result, "json", {}))))
    saver = getattr(result, "save_to_markdown", None)
    if not callable(saver):
        return {
            "status": "unsupported",
            "references": references,
            "preserved": [],
            "errors": ["PaddleOCR result does not provide save_to_markdown"],
        }
    try:
        page_dir.mkdir(parents=True, exist_ok=True)
        saver(str(markdown_path))
    except Exception as exc:
        return {
            "status": "failed",
            "references": references,
            "preserved": [],
            "errors": [f"{type(exc).__name__}: {exc}"],
        }

    saved = []
    for reference in references:
        path = (page_dir / reference).resolve()
        if path.is_file() and path.is_relative_to(root.resolve()):
            saved.append(reference)
    return {
        "status": "complete" if len(saved) == len(references) else "partial",
        "references": references,
        "preserved": saved,
        "errors": [],
    }


def build_image_manifest(ocr_folder, pages):
    root = Path(ocr_folder).resolve()
    assets = []
    for page in pages:
        page_number = page.get("page")
        page_refs = sorted(set(image_references(page.get("blocks", []))))
        for reference in page_refs:
            candidates = [
                root / "assets" / f"page_{int(page_number):03d}" / f"result_{index:02d}" / reference
                for index in range(10)
            ] if isinstance(page_number, int) else []
            candidates.extend([root / f"page_{reference}", root / reference])
            resolved = next(
                (path.resolve() for path in candidates if path.is_file() and path.resolve().is_relative_to(root)),
                None,
            )
            entry = {
                "source_page": page_number,
                "source_reference": reference,
                "filename": Path(reference).name,
                "preserved": resolved is not None,
                "relative_path": str(resolved.relative_to(root)) if resolved else None,
                "width": None,
                "height": None,
                "file_size_bytes": resolved.stat().st_size if resolved else None,
            }
            if resolved:
                try:
                    import pymupdf

                    image = pymupdf.Pixmap(str(resolved))
                    entry["width"] = image.width
                    entry["height"] = image.height
                except Exception as exc:
                    entry["metadata_error"] = f"{type(exc).__name__}: {exc}"
            assets.append(entry)

    preserved = sum(1 for entry in assets if entry["preserved"])
    return {
        "source_folder": str(root),
        "reference_count": len(assets),
        "preserved_count": preserved,
        "missing_count": len(assets) - preserved,
        "assets": assets,
    }


def write_image_manifest(ocr_folder, pages):
    root = Path(ocr_folder)
    manifest = build_image_manifest(root, pages)
    target = root / "image_manifest.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(target)
    return manifest
