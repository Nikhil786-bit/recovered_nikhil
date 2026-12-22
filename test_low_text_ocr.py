from pathlib import Path
from paddleocr import PaddleOCRVL

# Input PDFs
pdf_files = [
    "1. Manesar/27.07.2026/Indonesia/KT-UINNSA0078 SURR.pdf",
    "1. Manesar/China/MCG02062231.pdf",
    "1. Manesar/Indonesia/SURR KT-9INNSA0046.pdf",
]

# Output directory
output_dir = Path("output_low_text_test")
output_dir.mkdir(parents=True, exist_ok=True)

# Initialize PaddleOCR-VL
pipeline = PaddleOCRVL(
    pipeline_version="v1.6",
    device="gpu:0"
)

for pdf in pdf_files:
    pdf_path = Path(pdf)

    print(f"\nProcessing: {pdf_path.name}")

    try:
        results = pipeline.predict(input=str(pdf_path))

        document_output = output_dir / pdf_path.stem
        document_output.mkdir(parents=True, exist_ok=True)

        for result in results:
            result.save_to_json(save_path=str(document_output))

        print(f"Completed: {pdf_path.name}")

    except Exception as e:
        print(f"ERROR: {pdf_path.name}")
        print(e)

print("\nAll PDF processing completed.")