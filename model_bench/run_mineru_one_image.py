#!/usr/bin/env python3
"""MinerU2.5-Pro single-image runner (command adapter).

Official API usage from
https://huggingface.co/opendatalab/MinerU2.5-Pro-2605-1.2B
sections "1.2 transformers Example" and "1.3 vllm-engine Example":

    pip install "mineru-vl-utils[transformers]"     # transformers backend
    pip install "mineru-vl-utils[vllm]"             # vllm-engine backend

    model = Qwen2VLForConditionalGeneration.from_pretrained(
        "opendatalab/MinerU2.5-Pro-2605-1.2B", dtype="auto", device_map="auto")
    processor = AutoProcessor.from_pretrained(
        "opendatalab/MinerU2.5-Pro-2605-1.2B", use_fast=True)
    client = MinerUClient(backend="transformers", model=model, processor=processor,
                          image_analysis=False)
    content_list = client.two_step_extract(Image.open("..."))
    md_res = json2md(content_list)

TODO(verify): whether the MinerU 4.x CLI ``mineru parse <image>`` loads exactly
``opendatalab/MinerU2.5-Pro-2605-1.2B`` is not stated on the model card; this
runner therefore uses the documented MinerUClient API.
"""

from __future__ import annotations

import argparse
import contextlib
import sys

sys.dont_write_bytecode = True


def main() -> int:
    parser = argparse.ArgumentParser(description="MinerU2.5-Pro one-image runner")
    parser.add_argument("--image", required=True)
    parser.add_argument("--model", default="opendatalab/MinerU2.5-Pro-2605-1.2B")
    parser.add_argument("--backend", default="transformers", choices=["transformers", "vllm-engine"])
    parser.add_argument("--image-analysis", action="store_true", default=False)
    args = parser.parse_args()

    with contextlib.redirect_stdout(sys.stderr):
        from PIL import Image
        from mineru_vl_utils import MinerUClient
        from mineru_vl_utils.post_process import json2md

        if args.backend == "vllm-engine":
            from vllm import LLM

            try:
                from mineru_vl_utils import MinerULogitsProcessor

                llm = LLM(model=args.model, logits_processors=[MinerULogitsProcessor])
            except ImportError:
                # Card: MinerULogitsProcessor requires vllm>=0.10.1.
                llm = LLM(model=args.model)
            client = MinerUClient(
                backend="vllm-engine",
                vllm_llm=llm,
                image_analysis=args.image_analysis,
            )
        else:
            from transformers import AutoProcessor, Qwen2VLForConditionalGeneration

            # Card: for transformers>=4.56.0
            model = Qwen2VLForConditionalGeneration.from_pretrained(
                args.model, dtype="auto", device_map="auto"
            )
            processor = AutoProcessor.from_pretrained(args.model, use_fast=True)
            client = MinerUClient(
                backend="transformers",
                model=model,
                processor=processor,
                image_analysis=args.image_analysis,
            )

        content_list = client.two_step_extract(Image.open(args.image))
        md_res = json2md(content_list)

    markdown = str(md_res)
    sys.stdout.write(markdown)
    if not markdown.endswith("\n"):
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
