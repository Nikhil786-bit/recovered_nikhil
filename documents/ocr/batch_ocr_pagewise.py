from pathlib import Path
import pandas as pd
import pymupdf
import json
import time
import traceback
from paddleocr import PaddleOCRVL

# ==========================================
# CONFIGURATION
# ==========================================

BASE_DIR = Path(__file__).resolve().parent
INVENTORY_FILE = BASE_DIR / "pdf_inventory.csv"
OUTPUT_DIR = BASE_DIR / "output_pagewise"
TEMP_DIR = BASE_DIR / "temp_page_images"

DPI = 150
IMAGE_FORMAT = "png"

OUTPUT_DIR.mkdir(exist_ok=True)
TEMP_DIR.mkdir(exist_ok=True)

# ==========================================
# LOAD INVENTORY
# ==========================================

df = pd.read_csv(INVENTORY_FILE)
df = df[df["Duplicate"].astype(str).str.lower() == "no"]

print("=" * 65)
print("PADDLEOCR-VL 1.6 | PAGE-WISE OCR")
print("=" * 65)

print("Unique PDFs:", len(df))
print("Expected pages:", int(df["Pages"].sum()))

# ==========================================
# INITIALIZE MODEL
# ==========================================

print("\nInitializing PaddleOCR-VL 1.6...")

pipeline = PaddleOCRVL(pipeline_version="v1.6")

print("Model initialized successfully.")

# ==========================================
# PROCESS PDFS
# ==========================================

total_pages = int(df["Pages"].sum())
completed_pages = 0
skipped_pages = 0
failed_pages = 0

error_log = []

for pdf_index, (_, row) in enumerate(df.iterrows(), start=1):

    pdf_path = BASE_DIR / str(row["Path"])
    country = str(row["Country"])
    pdf_name = pdf_path.stem

    pdf_output = OUTPUT_DIR / country / pdf_name
    pdf_output.mkdir(parents=True, exist_ok=True)

    image_folder = TEMP_DIR / country / pdf_name
    image_folder.mkdir(parents=True, exist_ok=True)

    print("\n" + "=" * 65)
    print(f"PDF {pdf_index}/{len(df)}")
    print("Country:", country)
    print("File:", pdf_path.name)
    print("=" * 65)

    try:
        doc = pymupdf.open(pdf_path)

        if len(doc) != int(row["Pages"]):
            print(
                f"WARNING: Inventory pages={row['Pages']}, "
                f"actual pages={len(doc)}"
            )

        for page_index in range(len(doc)):

            page_number = page_index + 1

            json_file = pdf_output / f"page_{page_number:03d}.json"

            # Skip valid existing page output
            if json_file.exists() and json_file.stat().st_size > 0:

                try:
                    with open(json_file, "r", encoding="utf-8") as f:
                        old_data = json.load(f)

                    if old_data.get("status") == "success":
                        skipped_pages += 1
                        completed_pages += 1

                        print(
                            f"Page {page_number}/{len(doc)} "
                            f"already completed. Skipping."
                        )
                        continue

                except Exception:
                    print("Invalid existing JSON. Reprocessing page.")

            print(
                f"\nPDF {pdf_index}/{len(df)} | "
                f"Page {page_number}/{len(doc)}"
            )

            start_time = time.time()

            image_path = image_folder / f"page_{page_number:03d}.png"

            try:
                # Convert only current PDF page to image
                page = doc[page_index]

                pix = page.get_pixmap(
                    dpi=DPI,
                    colorspace=pymupdf.csRGB,
                    alpha=False
                )

                pix.save(image_path)

                # Run PaddleOCR-VL on current page image
                results = pipeline.predict(input=str(image_path))

                result_data = []

                for result in results:

                    data = result.json

                    if callable(data):
                        data = data()

                    result_data.append(data)

                elapsed = round(time.time() - start_time, 2)

                output_data = {
                    "status": "success",
                    "source_pdf": pdf_path.name,
                    "source_path": str(row["Path"]),
                    "country": country,
                    "page": page_number,
                    "dpi": DPI,
                    "processing_time_seconds": elapsed,
                    "result": result_data
                }

                # Save each page immediately
                temp_file = json_file.with_suffix(".json.tmp")

                with open(temp_file, "w", encoding="utf-8") as f:
                    json.dump(
                        output_data,
                        f,
                        ensure_ascii=False,
                        indent=2,
                        default=str
                    )

                temp_file.replace(json_file)

                completed_pages += 1

                print(
                    f"SUCCESS | Time: {elapsed}s | "
                    f"Progress: {completed_pages}/{total_pages}"
                )

            except Exception as page_error:

                failed_pages += 1

                error_data = {
                    "status": "failed",
                    "source_pdf": pdf_path.name,
                    "country": country,
                    "page": page_number,
                    "error": str(page_error),
                    "traceback": traceback.format_exc()
                }

                error_log.append(error_data)

                error_file = pdf_output / (
                    f"page_{page_number:03d}_error.json"
                )

                with open(error_file, "w", encoding="utf-8") as f:
                    json.dump(
                        error_data,
                        f,
                        ensure_ascii=False,
                        indent=2
                    )

                print("PAGE FAILED:", str(page_error))

            finally:

                # Remove temporary page image
                if image_path.exists():
                    image_path.unlink()

        doc.close()

    except Exception as pdf_error:

        print("PDF FAILED:", str(pdf_error))

        error_log.append({
            "source_pdf": pdf_path.name,
            "country": country,
            "error": str(pdf_error),
            "traceback": traceback.format_exc()
        })

# ==========================================
# SAVE FINAL SUMMARY
# ==========================================

summary = {
    "total_pdfs": len(df),
    "expected_pages": total_pages,
    "completed_pages": completed_pages,
    "skipped_pages": skipped_pages,
    "failed_pages": failed_pages,
    "pending_pages": total_pages - completed_pages,
    "dpi": DPI,
    "model": "PaddleOCR-VL 1.6"
}

with open(
    OUTPUT_DIR / "ocr_summary.json",
    "w",
    encoding="utf-8"
) as f:

    json.dump(summary, f, ensure_ascii=False, indent=4)

with open(
    OUTPUT_DIR / "ocr_errors.json",
    "w",
    encoding="utf-8"
) as f:

    json.dump(error_log, f, ensure_ascii=False, indent=4)

print("\n" + "=" * 65)
print("FINAL OCR SUMMARY")
print("=" * 65)

for key, value in summary.items():
    print(f"{key}: {value}")

print("=" * 65)
print("BATCH OCR FINISHED")