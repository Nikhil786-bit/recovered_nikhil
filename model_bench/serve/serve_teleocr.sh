#!/usr/bin/env bash
# TeleOCR — port 8001 (optional server; benchmark default is the command adapter)
#
# Official TeleOCR inference (https://github.com/caipeng328/TeleOCR) is the
# pipeline `infer.py` -> TeleOCR.engine.do_parse, which uses vLLM in-process and
# performs layout detection/segmentation internally. The model card does NOT
# document an OpenAI-compatible HTTP server.
#
# TODO(verify): This `vllm serve` launch is a placeholder for a chat-only
# server and is NOT used by the benchmark default (type: command in
# models.yaml). Verify against https://github.com/caipeng328/TeleOCR before
# using it for measurements.
set -euo pipefail

PORT="${PORT:-8001}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
# TeleOCR/config.py defaults (documented in README):
GPU_MEM_UTIL="${GPU_MEM_UTIL:-0.95}"      # GPU_MEMORY_UTILIZATION default 0.95
MAX_MODEL_LEN="${MAX_MODEL_LEN:-16384}"   # MAX_MODEL_LEN default 16384
MODEL_ID="${MODEL_ID:-XingChen-AGI/TeleOCR}"  # StarDoc-AI/TeleOCR redirects here

exec vllm serve "$MODEL_ID" \
  --host 0.0.0.0 \
  --port "$PORT" \
  --served-model-name teleocr \
  --gpu-memory-utilization "$GPU_MEM_UTIL" \
  --max-model-len "$MAX_MODEL_LEN" \
  --trust-remote-code
