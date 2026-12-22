#!/usr/bin/env python3
"""OvisOCR2 single-image runner (command adapter).

Inference code follows the official model card verbatim:
https://huggingface.co/ATH-MaaS/OvisOCR2  (section "Inference", Apache-2.0)

Dependencies documented on the card:
    pip install "vllm==0.22.1" pillow
"""

from __future__ import annotations

import argparse
import contextlib
import sys

sys.dont_write_bytecode = True

# Verbatim prompt from https://huggingface.co/ATH-MaaS/OvisOCR2
OVISOCR2_PROMPT = (
    "\nExtract all readable content from the image in natural human reading order and output "
    "the result as a single Markdown document. For charts or images, represent them using an "
    'HTML image tag: <img src="images/bbox_{left}_{top}_{right}_{bottom}.jpg" />, where left, '
    "top, right, bottom are bounding box coordinates scaled to [0, 1000). Format formulas as "
    "LaTeX. Format tables as HTML: <table>...</table>. Transcribe all other text as standard "
    "Markdown. Preserve the original text without translation or paraphrasing."
)


class OvisOCR2Parser:
    """Adapted from the model card's OvisOCR2Parser (stable public API only)."""

    def __init__(self, model_name_or_path: str, gpu_memory_utilization: float = 0.8):
        from vllm import LLM, SamplingParams

        self.model = LLM(
            model=model_name_or_path,
            tensor_parallel_size=1,
            gpu_memory_utilization=gpu_memory_utilization,
            gdn_prefill_backend="triton",
        )
        self.prompt = self.model.get_tokenizer().apply_chat_template(
            [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": OVISOCR2_PROMPT}]}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
        self.sampling_params = SamplingParams(
            max_tokens=16384,
            temperature=0.0,
        )

    def _clean_truncated_repeats(
        self,
        text: str,
        min_text_len: int = 8000,
        max_period: int = 200,
        min_period: int = 1,
        min_repeat_chars: int = 100,
        min_repeat_times: int = 5,
    ) -> str:
        n = len(text)
        if n < min_text_len:
            return text

        max_period = min(max_period, n - 1)
        for unit_len in range(min_period, max_period + 1):
            if text[n - 1] != text[n - 1 - unit_len]:
                continue

            match_len = 1
            idx = n - 2
            while idx >= unit_len and text[idx] == text[idx - unit_len]:
                match_len += 1
                idx -= 1

            total_len = match_len + unit_len
            repeat_times = total_len // unit_len
            tail_len = total_len % unit_len

            if repeat_times >= min_repeat_times and total_len >= min_repeat_chars:
                return text[: n - total_len + unit_len] + text[n - tail_len :]

        return text

    def parse(self, images, filter_imgtags: bool = True) -> list[str]:
        vllm_inputs = [
            {
                "prompt": self.prompt,
                "multi_modal_data": {"image": image},
                "mm_processor_kwargs": {
                    "images_kwargs": {
                        "min_pixels": 448 * 448,
                        "max_pixels": 2880 * 2880,
                    }
                },
            }
            for image in images
        ]
        outputs = self.model.generate(vllm_inputs, self.sampling_params)
        markdowns = []
        for output in outputs:
            text = output.outputs[0].text.strip()
            if filter_imgtags:
                text = "\n\n".join(
                    block
                    for block in text.split("\n\n")
                    if not block.strip().startswith('<img src="images/bbox_')
                )
            markdowns.append(self._clean_truncated_repeats(text))
        return markdowns


def main() -> int:
    parser = argparse.ArgumentParser(description="OvisOCR2 one-image runner")
    parser.add_argument("--image", required=True)
    parser.add_argument("--model", default="ATH-MaaS/OvisOCR2")
    parser.add_argument("--gpu-memory-utilization", type=float, default=0.8)
    args = parser.parse_args()

    with contextlib.redirect_stdout(sys.stderr):
        from PIL import Image

        image = Image.open(args.image).convert("RGB")
        parser_ = OvisOCR2Parser(args.model, gpu_memory_utilization=args.gpu_memory_utilization)
        markdown = parser_.parse([image], filter_imgtags=True)[0]
    sys.stdout.write(markdown)
    if not markdown.endswith("\n"):
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
