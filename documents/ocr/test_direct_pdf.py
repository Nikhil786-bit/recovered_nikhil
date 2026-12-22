from pathlib import Path
from paddleocr import PaddleOCRVL
import time
import traceback

BASE_DIR = Path(__file__).resolve().parent

PDF_FILE = BASE_DIR / "customs_document" / "HAWB (CNIN00298).pdf"
OUTPUT_DIR = BASE_DIR / "direct_pdf_output"

OUTPUT_DIR.mkdir(exist_ok=True)

if not PDF_FILE.exists():
    raise FileNotFoundError(PDF_FILE)

print("=" * 60)
print("PADDLEOCR-VL 1.6 DIRECT PDF TEST")
print("=" * 60)

print("\n[1] Initializing model...")
init_start = time.time()

ocr = PaddleOCRVL(
    pipeline_version="v1.6",
    device="gpu:0"
)

print(f"Model initialization: {time.time() - init_start:.2f} sec")

print("\n[2] Starting direct PDF prediction...")
print("PDF:", PDF_FILE)

predict_start = time.time()

try:
    results = ocr.predict(input=str(PDF_FILE))

    for page_no, result in enumerate(results, start=1):

        print(f"\n[3] Processing result {page_no}...")

        json_file = OUTPUT_DIR / f"page_{page_no:03d}.json"
        md_file = OUTPUT_DIR / f"page_{page_no:03d}.md"

        result.save_to_json(save_path=str(json_file))
        result.save_to_markdown(save_path=str(md_file))

        print("JSON saved:", json_file)
        print("Markdown saved:", md_file)

    print("\nDIRECT PDF TEST COMPLETED")

except Exception:
    traceback.print_exc()

finally:
    print("\nPrediction time:", round(time.time() - predict_start, 2), "seconds")