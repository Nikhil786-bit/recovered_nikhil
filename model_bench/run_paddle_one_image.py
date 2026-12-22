#!/usr/bin/env python3
"""PaddleOCR-VL single-image helper used by the ``paddle`` adapter.

Official usage from https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6
("Basic Usage")::

    from paddleocr import PaddleOCRVL
    pipeline = PaddleOCRVL(pipeline_version="v1.6")
    output = pipeline.predict("<image>")
    for res in output:
        res.print(); res.save_to_json(...); res.save_to_markdown(...)

Prints one PaddleOCR-VL page-JSON object to stdout:
{"status":"success","page":1,"result":[{"res":{"parsing_res_list":[...]}}]}
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys

sys.dont_write_bytecode = True


def main() -> int:
    parser = argparse.ArgumentParser(description="PaddleOCR-VL one-image runner")
    parser.add_argument("--image", required=True)
    parser.add_argument("--pipeline-version", default="v1.6")
    args = parser.parse_args()

    # Keep stdout clean: any library chatter goes to stderr.
    with contextlib.redirect_stdout(sys.stderr):
        from paddleocr import PaddleOCRVL

        pipeline = PaddleOCRVL(pipeline_version=args.pipeline_version)
        results = pipeline.predict(input=str(args.image))
        pages = []
        for item in results:
            data = getattr(item, "json", item)
            if callable(data):
                data = data()
            pages.append(data)

    if not pages:
        print("PaddleOCRVL returned no pages", file=sys.stderr)
        return 2
    first = pages[0]
    if isinstance(first, dict) and isinstance(first.get("parsing_res_list"), list):
        res_obj = first
    elif isinstance(first, dict) and isinstance(first.get("res"), dict):
        res_obj = first["res"]
    else:
        res_obj = {"parsing_res_list": []}

    out = {
        "status": "success",
        "page": 1,
        "result": [{"res": res_obj}],
    }
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
