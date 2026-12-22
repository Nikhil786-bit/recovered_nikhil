from pathlib import Path
import pandas as pd
import json
import traceback
from paddleocr import PaddleOCRVL

# ==========================================
# CONFIGURATION
# ==========================================

BASE_DIR = Path(__file__).resolve().parent
INVENTORY_FILE = BASE_DIR / "pdf_inventory.csv"
OUTPUT_DIR = BASE_DIR / "output_all_ocr"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ==========================================
# LOAD PDF INVENTORY
# ==========================================

print("=" * 65)
print("PADDLEOCR-VL 1.6 | BATCH OCR")
print("=" * 65)

if not INVENTORY_FILE.exists():
    raise FileNotFoundError(f"Inventory not found: {INVENTORY_FILE}")

df = pd.read_csv(INVENTORY_FILE)

# Exclude duplicate PDFs
df = df[df["Duplicate"].astype(str).str.lower() == "no"].copy()

total_pdfs = len(df)
total_pages = int(df["Pages"].sum())

print(f"\nUnique PDFs: {total_pdfs}")
print(f"Expected pages: {total_pages}")

# Check all source PDFs
missing_files = []

for _, row in df.iterrows():
    pdf_path = BASE_DIR / str(row["Path"])

    if not pdf_path.exists():
        missing_files.append(str(pdf_path))

if missing_files:
    print("\nMissing PDF files:")
    for file in missing_files:
        print(file)

    raise FileNotFoundError("Some source PDFs are missing.")

# ==========================================
# INITIALIZE PADDLEOCR-VL
# ==========================================

print("\nInitializing PaddleOCR-VL 1.6...")

pipeline = PaddleOCRVL(pipeline_version="v1.6")

print("PaddleOCR-VL initialized successfully.")

# ==========================================
# PROCESS ALL PDFs
# ==========================================

successful_pdfs = 0
failed_pdfs = 0
skipped_pdfs = 0
processed_pages = 0

error_log = []

for pdf_index, (_, row) in enumerate(df.iterrows(), start=1):

    pdf_path = BASE_DIR / str(row["Path"])

    country = str(row["Country"])
    pdf_name = pdf_path.stem

    # Country-wise output folder
    country_output = OUTPUT_DIR / country
    country_output.mkdir(parents=True, exist_ok=True)

    # One JSON and TXT file per PDF
    json_file = country_output / f"{pdf_name}.json"
    txt_file = country_output / f"{pdf_name}.txt"

    print("\n" + "=" * 65)
    print(f"PDF {pdf_index}/{total_pdfs}")
    print(f"Country: {country}")
    print(f"File: {pdf_path.name}")
    print("=" * 65)

    # Resume support: skip already completed PDFs
    if json_file.exists() and json_file.stat().st_size > 0:
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                existing_data = json.load(f)

            if (
                isinstance(existing_data, list)
                and len(existing_data) == int(row["Pages"])
                and all("result" in page for page in existing_data)
            ):
                print("Already processed. Skipping.")
                skipped_pdfs += 1
                processed_pages += len(existing_data)
                successful_pdfs += 1
                continue

        except Exception:
            print("Existing JSON is invalid. Reprocessing this PDF.")

    try:
        print("\nRunning OCR on all pages...")

        results = pipeline.predict(input=str(pdf_path))

        all_results = []

        for page_no, result in enumerate(results, start=1):

            print(
                f"PDF {pdf_index}/{total_pdfs} | "
                f"Page {page_no} | "
                f"Processing..."
            )

            result_data = result.json

            if callable(result_data):
                result_data = result_data()

            all_results.append({
                "source_pdf": pdf_path.name,
                "source_path": str(row["Path"]),
                "country": country,
                "page": page_no,
                "result": result_data
            })

        if not all_results:
            raise RuntimeError("OCR returned zero pages.")

        # Save JSON using temporary file first
        temp_json = json_file.with_suffix(".json.tmp")

        with open(temp_json, "w", encoding="utf-8") as f:
            json.dump(
                all_results,
                f,
                ensure_ascii=False,
                indent=2,
                default=str
            )

        temp_json.replace(json_file)

        # Save readable TXT
        with open(txt_file, "w", encoding="utf-8") as f:

            for page in all_results:

                f.write("\n" + "=" * 65 + "\n")
                f.write(f"PDF: {page['source_pdf']}\n")
                f.write(f"COUNTRY: {page['country']}\n")
                f.write(f"PAGE: {page['page']}\n")
                f.write("=" * 65 + "\n")

                f.write(
                    json.dumps(
                        page["result"],
                        ensure_ascii=False,
                        indent=2,
                        default=str
                    )
                )

                f.write("\n")

        page_count = len(all_results)

        processed_pages += page_count
        successful_pdfs += 1

        print("\nOCR completed successfully.")
        print(f"Pages processed: {page_count}")
        print(f"JSON saved: {json_file}")
        print(f"TXT saved: {txt_file}")

    except Exception as e:

        failed_pdfs += 1

        error_message = {
            "pdf": str(row["Path"]),
            "error": str(e),
            "traceback": traceback.format_exc()
        }

        error_log.append(error_message)

        print("\nOCR FAILED!")
        print("Error:", str(e))

# ==========================================
# SAVE ERROR LOG
# ==========================================

if error_log:

    error_file = OUTPUT_DIR / "ocr_errors.json"

    with open(error_file, "w", encoding="utf-8") as f:
        json.dump(
            error_log,
            f,
            ensure_ascii=False,
            indent=2
        )

# ==========================================
# FINAL SUMMARY
# ==========================================

summary = {
    "total_unique_pdfs": total_pdfs,
    "expected_pages": total_pages,
    "successful_pdfs": successful_pdfs,
    "failed_pdfs": failed_pdfs,
    "skipped_pdfs": skipped_pdfs,
    "processed_pages": processed_pages,
    "ocr_output_folder": str(OUTPUT_DIR)
}

summary_file = OUTPUT_DIR / "ocr_summary.json"

with open(summary_file, "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=4)

print("\n" + "=" * 65)
print("BATCH OCR SUMMARY")
print("=" * 65)

for key, value in summary.items():
    print(f"{key}: {value}")

print("=" * 65)
print("BATCH OCR FINISHED")