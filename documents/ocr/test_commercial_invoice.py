from pathlib import Path
from paddleocr import PaddleOCRVL

input_pdf = "commercial_invoice/CNIN00298A.pdf"

output_dir = Path("output_vl16/commercial_invoice")
output_dir.mkdir(parents=True, exist_ok=True)

print("Initializing PaddleOCR-VL 1.6...")

pipeline = PaddleOCRVL(
    pipeline_version="v1.6",
    device="gpu:0"
)

print("Processing Commercial Invoice PDF...")

output = pipeline.predict(input=input_pdf)

for result in output:
    result.save_to_json(save_path=str(output_dir))

print("PDF OCR completed!")
print("Output folder:", output_dir)