# envs/ — one isolated Python environment per model

Nothing here is added to the product `requirements.txt`. Every venv lives
**inside `model_bench/`**. Model commands, package names and versions come from
the official model cards / repos; TODO(verify) notes are listed in
`../unverified.json`.

Run everything from `model_bench/`:

```bash
cd /home/ekak-11/Desktop/Nikhil/model_bench
```

## 0) Benchmark core env (for `bench.py`, `make_report.py`, `pytest`)

```bash
python3 -m venv envs/bench.venv
source envs/bench.venv/bin/activate
python -m pip install -U pip
python -m pip install -r envs/bench_requirements.txt
```

This env only needs PyYAML, PyMuPDF (page rendering), openpyxl (xlsx), matplotlib
(charts) and python-docx (report). It never imports the product backend.

## 1) PaddleOCR-VL-1.6 (`paddle16`)

Source: https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6 ("Install Dependencies")

```bash
python3.11 -m venv envs/paddle16.venv
source envs/paddle16.venv/bin/activate
python -m pip install -U pip
# CUDA 12.6 example from the model card (use the right CUDA build for your GPU):
python -m pip install paddlepaddle-gpu==3.2.1 -i https://www.paddlepaddle.org.cn/packages/stable/cu126/
python -m pip install -U "paddleocr[doc-parser]>=3.6.0"
```

Then uncomment / set in `models.yaml`:

```yaml
paddle16:
  python: "envs/paddle16.venv/bin/python"
```

(If `python` is omitted, `bench.py` expects `paddleocr` to be importable in the
interpreter that runs `bench.py`.)

Verify:

```bash
envs/paddle16.venv/bin/python -c "from paddleocr import PaddleOCRVL; print('ok')"
```

## 2) TeleOCR (`teleocr`)

Source: https://github.com/caipeng328/TeleOCR ("Installation & Usage") and
https://huggingface.co/XingChen-AGI/TeleOCR

```bash
python3.10 -m venv envs/teleocr.venv
source envs/teleocr.venv/bin/activate
python -m pip install -U pip
# Clone the official repo INSIDE model_bench (no writes outside model_bench):
git clone https://github.com/caipeng328/TeleOCR.git envs/TeleOCR-src
python -m pip install -e envs/TeleOCR-src
# TODO(verify): the repo has an out-of-tree vLLM plugin in TeleOCR-vllm/README.md;
# if the vllm backend asks for it, also run:
#   python -m pip install -e envs/TeleOCR-src/TeleOCR-vllm
deactivate
```

`models.yaml` already points to `envs/teleocr.venv/bin/python`.

## 3) OvisOCR2 (`ovisocr2`)

Source: https://huggingface.co/ATH-MaaS/OvisOCR2 ("Inference": `pip install "vllm==0.22.1" pillow`)

```bash
python3.12 -m venv envs/ovisocr2.venv
source envs/ovisocr2.venv/bin/activate
python -m pip install -U pip
python -m pip install "vllm==0.22.1" pillow
deactivate
```

`models.yaml` already points to `envs/ovisocr2.venv/bin/python`.

## 4) GLM-OCR (`glm_ocr`, OpenAI server)

Sources: https://github.com/zai-org/GLM-OCR ("Using vLLM") and
https://recipes.vllm.ai/zai-org/GLM-OCR

```bash
python3.12 -m venv envs/glm_ocr.venv
source envs/glm_ocr.venv/bin/activate
python -m pip install -U pip
# GitHub README:
python -m pip install -U "vllm>=0.19.0"
python -m pip install "transformers>=5.3.0"
# If vLLM lacks GLM-OCR support in your version, the vLLM recipe suggests:
#   python -m pip install -U vllm --pre --extra-index-url https://wheels.vllm.ai/nightly
#   python -m pip install git+https://github.com/huggingface/transformers.git
deactivate
```

Start the server in that venv with `../serve/serve_glm_ocr.sh` (port 8003).
The benchmark core env talks to it over HTTP; no extra package is needed.

## 5) MinerU2.5-Pro (`mineru`)

Source: https://huggingface.co/opendatalab/MinerU2.5-Pro-2605-1.2B
("1.1 Install packages": `pip install "mineru-vl-utils[transformers]"`; card
comment: for `transformers>=4.56.0`)

```bash
python3.12 -m venv envs/mineru.venv
source envs/mineru.venv/bin/activate
python -m pip install -U pip
python -m pip install "mineru-vl-utils[transformers]"
python -m pip install "transformers>=4.56.0" torch
# Optional: the official CLI (GitHub README) if you want to compare pipelines:
#   uv pip install -U "mineru>=4.0,<5"
deactivate
```

`models.yaml` already points to `envs/mineru.venv/bin/python`.

## Quick check of all envs

```bash
ls envs/*.venv/bin/python
for p in envs/*.venv/bin/python; do "$p" --version; done
```
