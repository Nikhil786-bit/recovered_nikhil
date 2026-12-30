import sys
import json
import time
import traceback
from pathlib import Path

# ==========================================================
# PROJECT CONFIGURATION
# ==========================================================

BASE_DIR = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(BASE_DIR))

from backend import config
from backend.services.ocr_service import run_ocr_pdf

# Force DPI to 300 for this test only
config.OCR_DPI = 150

# Original PDF
PDF_PATH = (
    BASE_DIR
    / "1. Manesar"
    / "27.07.2026"
    / "China"
    / "CNIN00298A.pdf"
)

# Fresh output directory
OUTPUT_DIR = BASE_DIR / "vl18_backend_test_150dpi_run2"


# ==========================================================
# HELPER FUNCTIONS
# ==========================================================

def print_section(title):
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


def check_pdf():

    print_section("PDF VALIDATION")

    print("Project directory:", BASE_DIR)
    print("PDF path:", PDF_PATH)

    if not PDF_PATH.exists():
        raise FileNotFoundError(
            f"Original PDF not found: {PDF_PATH}"
        )

    print("PDF found successfully.")


def prepare_output_directory():

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    existing_files = list(
        OUTPUT_DIR.glob("page_*.json")
    )

    if existing_files:
        raise RuntimeError(
            "Output folder already contains OCR JSON files. "
            "Use a new output folder to avoid skipped pages."
        )

    print("Fresh output directory:", OUTPUT_DIR)


def inspect_ocr_output():

    print_section("OCR OUTPUT INSPECTION")

    json_files = sorted(
        OUTPUT_DIR.glob("page_*.json")
    )

    if not json_files:
        print("No JSON files generated.")
        return

    for file in json_files:

        if file.stem.endswith("_error"):
            print("ERROR FILE:", file.name)
            continue

        try:

            with open(
                file,
                "r",
                encoding="utf-8"
            ) as f:

                data = json.load(f)

            print("\nFile:", file.name)
            print("Status:", data.get("status"))
            print("Page:", data.get("page"))
            print("DPI:", data.get("dpi"))
            print("Size:", file.stat().st_size, "bytes")

            results = data.get("result", [])

            total_blocks = 0
            labels = {}

            for result in results:

                res = result.get("res", {})

                blocks = res.get(
                    "parsing_res_list",
                    []
                )

                total_blocks += len(blocks)

                for block in blocks:

                    label = block.get(
                        "block_label",
                        "unknown"
                    )

                    labels[label] = (
                        labels.get(label, 0) + 1
                    )

            print("Total layout blocks:", total_blocks)
            print("Detected labels:")

            for label, count in labels.items():
                print(f"  {label}: {count}")

        except Exception as error:

            print(
                f"Could not inspect {file.name}: {error}"
            )


# ==========================================================
# MAIN OCR TEST
# ==========================================================

def main():

    print_section(
        "PADDLEOCR-VL 1.8 - 150 DPI TEST"
    )

    print("OCR Model:", config.OCR_PIPELINE_VERSION)
    print("OCR Device:", config.OCR_DEVICE)
    print("OCR DPI:", config.OCR_DPI)

    if config.OCR_DPI != 150:
        raise RuntimeError("DPI is not set to 150!")

    check_pdf()

    prepare_output_directory()

    print_section("STARTING OCR PROCESSING")

    start_time = time.perf_counter()

    result = run_ocr_pdf(
        pdf_path=PDF_PATH,
        output_folder=OUTPUT_DIR,
        country="China",
        source_path_label=str(PDF_PATH),
        log_cb=print
    )

    total_time = time.perf_counter() - start_time

    print_section("OCR PROCESSING SUMMARY")

    print(
        json.dumps(
            result,
            indent=4,
            ensure_ascii=False
        )
    )

    print(f"\nTotal processing time: {total_time:.2f} seconds")

    inspect_ocr_output()

    print_section("FINAL VALIDATION")

    print("Expected DPI: 150")

    json_files = sorted(
        OUTPUT_DIR.glob("page_*.json")
    )

    successful_files = 0
    wrong_dpi_files = []

    for file in json_files:

        if file.stem.endswith("_error"):
            continue

        with open(
            file,
            "r",
            encoding="utf-8"
        ) as f:

            data = json.load(f)

        if data.get("status") == "success":

            successful_files += 1

            if data.get("dpi") != 150:
                wrong_dpi_files.append(file.name)

    print("Successful JSON files:", successful_files)
    print("Wrong DPI files:", wrong_dpi_files)

    if (
        result["success"] == result["page_count"]
        and result["failed"] == 0
        and result["skipped"] == 0
        and not wrong_dpi_files
    ):

        print("\n300 DPI TEST PASSED")

    else:

        print("\n300 DPI TEST NEEDS INVESTIGATION")

    print("\nOutput saved at:")
    print(OUTPUT_DIR)


# ==========================================================
# EXECUTION
# ==========================================================

if __name__ == "__main__":

    try:

        main()

    except Exception as error:

        print_section("TEST FAILED")

        print("Error:", error)

        traceback.print_exc()