#!/usr/bin/env bash
# GLM-OCR — port 8003 (verified official OpenAI-compatible vLLM server)
# Sources:
#   https://github.com/zai-org/GLM-OCR  ("Using vLLM")
#   https://recipes.vllm.ai/zai-org/GLM-OCR  ("OpenAI SDK" client example)
# Official launch from the README:
#   vllm serve zai-org/GLM-OCR --port 8080 \
#     --speculative-config '{"method": "mtp", "num_speculative_tokens": 3}' \
#     --served-model-name glm-ocr
# README note: "Add --max-model-len and --gpu-memory-utilization according to
# your own machine to handle large image/pdf".
set -euo pipefail

PORT="${PORT:-8003}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
GPU_MEM_UTIL="${GPU_MEM_UTIL:-0.85}"
MAX_MODEL_LEN="${MAX_MODEL_LEN:-32768}"
SPEC_TOKENS="${SPEC_TOKENS:-3}"  # README uses 3; vLLM recipe uses 1

exec vllm serve "zai-org/GLM-OCR" \
  --host 0.0.0.0 \
  --port "$PORT" \
  --served-model-name glm-ocr \
  --gpu-memory-utilization "$GPU_MEM_UTIL" \
  --max-model-len "$MAX_MODEL_LEN" \
  --speculative-config "{\"method\": \"mtp\", \"num_speculative_tokens\": ${SPEC_TOKENS}}"
