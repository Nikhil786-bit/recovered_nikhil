"""Reproduce the PaddleOCR-VL second-predict failure and test use_queues behavior."""
import sys
import time
from pathlib import Path

import pymupdf

sys.path.insert(0, "/home/ekak-11/recovered_nikhil/documents/ocr")

PDF = Path("/home/ekak-11/recovered_nikhil/documents/ocr/backend/data/uploads/batch_4/fdbdb1e11282448392085087120f9303_6689053 BE.pdf")
OUT = Path("/tmp/ocr_repro")
OUT.mkdir(parents=True, exist_ok=True)

# Render two pages
imgs = []
with pymupdf.open(PDF) as doc:
    for i in range(min(2, len(doc))):
        pix = doc[i].get_pixmap(dpi=200, colorspace=pymupdf.csRGB, alpha=False)
        p = OUT / f"page_{i}.png"
        pix.save(str(p))
        imgs.append(str(p))


def make_pipeline(use_queues):
    import paddle
    from paddleocr import PaddleOCRVL
    kwargs = {
        "pipeline_version": "v1.8",
        "device": "gpu:0",
        "use_doc_orientation_classify": True,
        "use_doc_unwarping": True,
        "use_layout_detection": True,
        "use_ocr_for_image_block": True,
        "use_seal_recognition": True,
        "format_block_content": True,
        "markdown_ignore_labels": [],
        "use_queues": use_queues,
    }
    return PaddleOCRVL(**kwargs), paddle


def run(pipeline, paddle, label):
    for i, img in enumerate(imgs):
        before = paddle.in_dynamic_mode()
        t0 = time.time()
        try:
            res = pipeline.predict(input=img)
            n = len(res)
            print(f"[{label}] predict #{i+1}: OK ({n} results) in {time.time()-t0:.1f}s, dynamic_before={before}, dynamic_after={paddle.in_dynamic_mode()}")
        except Exception as e:
            msg = str(e)
            print(f"[{label}] predict #{i+1}: FAIL in {time.time()-t0:.1f}s, dynamic_before={before}, dynamic_after={paddle.in_dynamic_mode()}")
            print(f"    error: {msg[:300]}")


if __name__ == "__main__":
    use_queues = (sys.argv[1] if len(sys.argv) > 1 else "true").lower() == "true"
    label = f"queues={use_queues}"
    print(f"=== Test: use_queues={use_queues} ===")
    p, pd = make_pipeline(use_queues)
    run(p, pd, label)
