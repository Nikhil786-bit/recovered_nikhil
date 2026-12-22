# serve/ — optional model servers

The benchmark does **not** require servers for every model:

| Model | Port | Server needed? | Script | Status |
|---|---|---|---|---|
| TeleOCR | 8001 | No (default: `type: command`, official pipeline) | `serve_teleocr.sh` | TODO(verify) — placeholder only |
| OvisOCR2 | 8002 | No (default: `type: command`, official vLLM LLM API) | `serve_ovisocr2.sh` | TODO(verify) — card does not document `vllm serve` |
| GLM-OCR | 8003 | Yes for `type: openai` | `serve_glm_ocr.sh` | Verified from GitHub README + vLLM recipe |
| MinerU2.5-Pro | 8004 | No (default: `type: command`, MinerUClient API) | `serve_mineru.sh` | TODO(verify) — port not documented |
| PaddleOCR-VL-1.6 | 8005 | No (default: `type: paddle`, local pipeline) | `serve_paddle16.sh` | Official genai_server command; pip/GPU flags TODO(verify) |

## Order to run (one at a time if GPU memory is limited)

All five models are ~0.8B–1.2B parameters, but each server loads extra weights
and KV cache; on a single GPU with limited VRAM run **one at a time**:

1. `serve_glm_ocr.sh` (needed for the `openai` adapter of `glm_ocr`)
2. `serve_paddle16.sh` (only if you want the external VLM server; default paddle adapter is local)
3. `serve_ovisocr2.sh` (optional — default uses the command runner)
4. `serve_teleocr.sh` (placeholder — default uses the command runner)
5. `serve_mineru.sh` (optional — default uses the command runner)

Start from the `model_bench/` folder using the matching model venv, e.g.:

```bash
cd /home/ekak-11/Desktop/Nikhil/model_bench
source envs/glm_ocr.venv/bin/activate
bash serve/serve_glm_ocr.sh
```

Wait until the server answers before running the benchmark:

```bash
curl -s http://127.0.0.1:8003/v1/models
```

Stop the server (Ctrl-C) before starting the next model on the same GPU.
**Important:** for `glm_ocr` the `models.yaml` `base_url` points at
`http://127.0.0.1:8003/v1` and `model: "glm-ocr"` (matching
`--served-model-name glm-ocr` in `serve_glm_ocr.sh`).

GPU memory is controlled by environment variables:

- `CUDA_VISIBLE_DEVICES` (all scripts)
- `GPU_MEM_UTIL` (GLM-OCR → `--gpu-memory-utilization`, OvisOCR2 → `--gpu-memory-utilization`)
- `MAX_MODEL_LEN` (GLM-OCR / OvisOCR2 / TeleOCR placeholder → `--max-model-len`)
- TeleOCR official config defaults: `GPU_MEMORY_UTILIZATION=0.95`, `MAX_MODEL_LEN=16384` (see `TeleOCR/config.py`)
