"""Reproduce the full run_ocr_pdf path twice, like two uploads."""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, "/home/ekak-11/recovered_nikhil/documents/ocr")

from backend.services import ocr_service

PDF = Path("/home/ekak-11/recovered_nikhil/documents/ocr/backend/data/uploads/batch_4/fdbdb1e11282448392085087120f9303_6689053 BE.pdf")

for i in (1, 2):
    out = Path(f"/tmp/ocr_repro_run{i}")
    shutil.rmtree(out, ignore_errors=True)
    print(f"\n=== run_ocr_pdf call #{i} ===")
    stats = ocr_service.run_ocr_pdf(
        pdf_path=PDF,
        output_folder=out,
        country="China",
        source_path_label=PDF.name,
        log_cb=lambda m: print("   ", m[:120]),
    )
    print(f"RESULT #{i}: success={stats['success']} failed={stats['failed']} skipped={stats['skipped']}")
    if stats["errors"]:
        print("   first error:", stats["errors"][0]["error"][:200])
