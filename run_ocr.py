from pathlib import Path
from paddleocr import PaddleOCRVL
import json

# Input and output folders
BASE_DIR = Path(__file__).resolve().parent
PDF_FILE = BASE_DIR / "9945158 BE-1.pdf"
OUTPUT_DIR = BASE_DIR / "output_vl16"

OUTPUT_DIR.mkdir(exist_ok=True)

# Check PDF
if not PDF_FILE.exists():
    raise FileNotFoundError(f"PDF not found: {PDF_FILE}")

print("Initializing PaddleOCR-VL 1.6...")

pipeline = PaddleOCRVL(pipeline_version="v1.6")

print("\nProcessing PDF:", PDF_FILE.name)

# Run OCR
results = pipeline.predict(input=str(PDF_FILE))

all_results = []

for page_no, result in enumerate(results, start=1):

    print(f"Processing page {page_no}...")

    result_data = result.json
    if callable(result_data):
        result_data = result_data()

    all_results.append({
        "page": page_no,
        "result": result_data
    })

# Save JSON
json_file = OUTPUT_DIR / "9945158_BE-1.json"

with open(json_file, "w", encoding="utf-8") as f:
    json.dump(all_results, f, ensure_ascii=False, indent=2, default=str)

# Save readable text
txt_file = OUTPUT_DIR / "9945158_BE-1.txt"

with open(txt_file, "w", encoding="utf-8") as f:
    for page in all_results:
        f.write(f"\n{'='*60}\n")
        f.write(f"PAGE {page['page']}\n")
        f.write(f"{'='*60}\n")
        f.write(json.dumps(page["result"], ensure_ascii=False, indent=2, default=str))
        f.write("\n")

print("\nOCR completed successfully!")
print("JSON:", json_file)
print("TXT:", txt_file)