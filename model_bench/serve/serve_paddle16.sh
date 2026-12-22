#!/usr/bin/env bash
# PaddleOCR-VL-1.6 — port 8005 (optional server; benchmark default is type: paddle,
# which runs PaddleOCRVL locally and needs no server).
#
# Official card https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6
# ("Accelerate VLM Inference via Optimized Inference Servers", Method 1):
#   docker run --rm --gpus all --network host \
#     ccr-2vdh3abv-pub.cnc.bj.baidubce.com/paddlepaddle/paddleocr-genai-vllm-server:latest-nvidia-gpu \
#     paddleocr genai_server --model_name PaddleOCR-VL-1.6-0.9B --host 0.0.0.0 --port 8080 --backend vllm
# Then call the pipeline with:
#   paddleocr doc_parser -i <image> --pipeline_version v1.6 \
#     --vl_rec_backend vllm-server --vl_rec_server_url http://127.0.0.1:8005/v1
#
# TODO(verify): the card shows this command inside the Docker image; verify the
# local pip CLI and how to set GPU memory (no documented GPU-memory flag/env on
# the card). GPU_MEM_UTIL below is exported for reference only.
set -euo pipefail

PORT="${PORT:-8005}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
GPU_MEM_UTIL="${GPU_MEM_UTIL:-0.85}"  # TODO(verify): not wired to a documented flag
echo "GPU_MEM_UTIL=${GPU_MEM_UTIL} (see TODO(verify) in this script)" >&2

exec paddleocr genai_server \
  --model_name "${PADDLE_VL_MODEL_NAME:-PaddleOCR-VL-1.6-0.9B}" \
  --host 0.0.0.0 \
  --port "$PORT" \
  --backend vllm
