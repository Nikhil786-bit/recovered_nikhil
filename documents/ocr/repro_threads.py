"""Reproduce the failure by running run_ocr_pdf in DIFFERENT threads (like the backend)."""
import shutil
import sys
import threading
from pathlib import Path

sys.path.insert(0, "/home/ekak-11/recovered_nikhil/documents/ocr")

from backend.services import ocr_service

PDF = Path("/home/ekak-11/recovered_nikhil/documents/ocr/backend/data/uploads/batch_4/fdbdb1e11282448392085087120f9303_6689053 BE.pdf")


def run(i):
    out = Path(f"/tmp/ocr_repro_thread{i}")
    shutil.rmtree(out, ignore_errors=True)
    print(f"\n=== thread run #{i} (thread={threading.current_thread().name}) ===", flush=True)
    stats = ocr_service.run_ocr_pdf(
        pdf_path=PDF,
        output_folder=out,
        country="China",
        source_path_label=PDF.name,
        log_cb=lambda m: print("   ", m[:100], flush=True),
    )
    print(f"RESULT #{i}: success={stats['success']} failed={stats['failed']}", flush=True)
    if stats["errors"]:
        print("   first error:", stats["errors"][0]["error"][:200], flush=True)


if __name__ == "__main__":
    t1 = threading.Thread(target=run, args=(1,), name="batch-thread-1")
    t1.start()
    t1.join()
    t2 = threading.Thread(target=run, args=(2,), name="batch-thread-2")
    t2.start()
    t2.join()
    print("\nDONE")
