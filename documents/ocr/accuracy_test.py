from pathlib import Path
from extract_fields import load_document_pages

# Original PDF ka extracted text
original_file = Path("accuracy_test/original_text.txt")

# OCR JSON folder
ocr_folder = Path("output_pagewise/China/9945158 BE")

# Original pages
original_text = original_file.read_text(errors="ignore")
original_pages = [
    p for p in original_text.split("\f") if p.strip()
]

# OCR pages
ocr_pages = load_document_pages(ocr_folder)

# Page 4 comparison
page_number = 4

original = original_pages[page_number - 1]
ocr = next(p["text"] for p in ocr_pages if p["page"] == page_number)

# Save both texts
output_folder = Path("accuracy_test/page4_comparison")
output_folder.mkdir(parents=True, exist_ok=True)

(output_folder / "original_page4.txt").write_text(
    original, encoding="utf-8"
)

(output_folder / "ocr_page4.txt").write_text(
    ocr, encoding="utf-8"
)

print("\n========== PAGE 4 COMPARISON ==========")

print("\nORIGINAL PDF TEXT:")
print(original[:5000])

print("\n\nOCR EXTRACTED TEXT:")
print(ocr[:5000])

print("\n=======================================")
print("Both files saved in:", output_folder)