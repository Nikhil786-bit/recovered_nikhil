"""CER/WER evaluation against explicitly identified reference text."""

import re


def _normalize(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def _edit_distance(reference, hypothesis):
    if len(reference) < len(hypothesis):
        reference, hypothesis = hypothesis, reference
    previous = list(range(len(hypothesis) + 1))
    for row, ref_char in enumerate(reference, start=1):
        current = [row]
        for column, hyp_char in enumerate(hypothesis, start=1):
            current.append(min(
                current[-1] + 1,
                previous[column] + 1,
                previous[column - 1] + (ref_char != hyp_char),
            ))
        previous = current
    return previous[-1]


def _rate(reference, hypothesis, unit):
    ref_units = list(reference) if unit == "character" else reference.split()
    hyp_units = list(hypothesis) if unit == "character" else hypothesis.split()
    if not ref_units:
        return {"available": False, "errors": None, "units": 0, "rate": None}
    errors = _edit_distance(ref_units, hyp_units)
    return {
        "available": True,
        "errors": errors,
        "units": len(ref_units),
        "rate": errors / len(ref_units),
    }


def analyze_ocr_accuracy(reference_pages, ocr_pages):
    ocr_by_page = {page.get("page"): page for page in ocr_pages}
    results = []
    total_reference_chars = total_char_errors = 0
    total_reference_words = total_word_errors = 0
    reference_text_pages = 0

    for reference in reference_pages:
        page_number = reference.get("page")
        source_text = _normalize(reference.get("text"))
        ocr_text = _normalize((ocr_by_page.get(page_number) or {}).get("complete_text"))
        if source_text:
            reference_text_pages += 1
        cer = _rate(source_text, ocr_text, "character")
        wer = _rate(source_text, ocr_text, "word")
        if cer["available"]:
            total_reference_chars += cer["units"]
            total_char_errors += cer["errors"]
        if wer["available"]:
            total_reference_words += wer["units"]
            total_word_errors += wer["errors"]
        results.append({
            "page": page_number,
            "reference_characters": len(source_text),
            "ocr_characters": len(ocr_text),
            "cer": cer,
            "wer": wer,
        })

    total_pages = len(reference_pages)
    return {
        "reference_type": "selectable_pdf_text",
        "ground_truth_confirmed": False,
        "pages": results,
        "summary": {
            "pdf_pages": total_pages,
            "pages_with_selectable_text": reference_text_pages,
            "text_layer_coverage": reference_text_pages / total_pages if total_pages else None,
            "cer": total_char_errors / total_reference_chars if total_reference_chars else None,
            "wer": total_word_errors / total_reference_words if total_reference_words else None,
            "reference_characters": total_reference_chars,
            "reference_words": total_reference_words,
        },
        "warning": (
            "These CER/WER values measure agreement with the selectable PDF text layer only; "
            "they are not validated OCR accuracy for scanned or image-only regions."
        ),
    }
