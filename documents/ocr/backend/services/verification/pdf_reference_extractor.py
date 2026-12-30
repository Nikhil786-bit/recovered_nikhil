"""Read selectable PDF text as a reference, not as complete visual ground truth."""

from pathlib import Path


def extract_pdf_reference(pdf_path):
    import pymupdf

    path = Path(pdf_path)
    if not path.is_file():
        raise FileNotFoundError(f"Original PDF not found: {path}")
    pages = []
    with pymupdf.open(path) as document:
        for index, page in enumerate(document, start=1):
            pages.append({
                "page": index,
                "text": page.get_text("text") or "",
                "has_selectable_text": bool((page.get_text("text") or "").strip()),
            })
    return {
        "source_pdf": str(path),
        "reference_type": "selectable_pdf_text",
        "ground_truth_confirmed": False,
        "page_count": len(pages),
        "text_layer_page_count": sum(page["has_selectable_text"] for page in pages),
        "pages": pages,
        "limitation": (
            "Selectable PDF text may omit scanned, handwritten, stamped, faded, or "
            "image-only content; visual review or verified annotations are required."
        ),
    }
