#!/usr/bin/env bash
# OvisOCR2 — port 8002 (optional server; benchmark default is the command adapter)
#
# The OvisOCR2 model card (https://huggingface.co/ATH-MaaS/OvisOCR2) documents
# the in-process vLLM API:
#   LLM(model=..., tensor_parallel_size=1, gpu_memory_utilization=0.8,
#       gdn_prefill_backend="triton")
# It does NOT document `vllm serve`.
# TODO(verify): confirm this OpenAI-compatible server works before using
# type: openai for ovisocr2. The benchmark default uses
# run_ovisocr2_one_image.py with the exact card code.
set -euo pipefail

PORT="${PORT:-8002}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
GPU_MEM_UTIL="${GPU_MEM_UTIL:-0.80}"    # model card: gpu_memory_utilization=0.8
MAX_MODEL_LEN="${MAX_MODEL_LEN:-16384}" # first guess; card does not state a server max-model-len
# TODO(verify): MAX_MODEL_LEN default is not documented on the model card.

exec vllm serve "ATH-MaaS/OvisOCR2" \
  --host 0.0.0.0 \
  --port "$PORT" \
  --served-model-name ovisocr2 \
  --gpu-memory-utilization "$GPU_MEM_UTIL" \
  --max-model-len "$MAX_MODEL_LEN"
