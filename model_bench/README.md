# model_bench — isolated OCR/document-parsing benchmark

Yeh folder **completely isolated** hai. Ismein jo bhi likha jaata hai sirf
`model_bench/` ke andar hota hai — product backend (`documents/ocr/backend`),
frontend, database, `output_pagewise*`, API — kuch bhi change nahi hota.
Verifier read-only import hota hai (`sys.path` + `sys.dont_write_bytecode = True`).

Models benchmarked: `paddle16` (PaddleOCR-VL-1.6), `teleocr` (TeleOCR),
`ovisocr2` (OvisOCR2), `glm_ocr` (GLM-OCR), `mineru` (MinerU2.5-Pro).

> **Accuracy sirf aapke labelled documents par run karne se aayegi.**
> Is README mein koi accuracy figure nahi hai; report ke saare numbers
> `bench_report.json` se aate hain. Published OmniDocBench numbers alag
> "published, not measured here" table mein hain (`published_scores.json`).

---

## 6-step runbook

Sab commands `model_bench/` se chalao:

```bash
cd /home/ekak-11/Desktop/Nikhil/model_bench
```

### Step 1 — Envs banao (har model ka apna venv)

Exact commands `envs/README.md` mein hain. Short version:

```bash
# Benchmark core (bench.py / make_report.py / pytest)
python3 -m venv envs/bench.venv
source envs/bench.venv/bin/activate
python -m pip install -U pip
python -m pip install -r envs/bench_requirements.txt
deactivate

# Phir har model ke liye envs/README.md ke commands (paddle16, teleocr,
# ovisocr2, glm_ocr, mineru) alag-alag venvs mein chalao.
```

`models.yaml` mein `python: "envs/<model>.venv/bin/python"` already set hai
(paddle16 ke liye optional comment hai). Product `requirements.txt` ko touch
nahi karna.

### Step 2 — Servers start karo (sirf jahan zaroorat hai)

- `glm_ocr` default `openai` adapter use karta hai → `serve/serve_glm_ocr.sh` (port 8003).
- `paddle16`, `teleocr`, `ovisocr2`, `mineru` ka default local `command`/`paddle`
  adapter hai — inke liye server zaroori nahi.
- Detail/order: `serve/README.md`. GPU limited ho to ek time par ek server chalao.

```bash
source envs/glm_ocr.venv/bin/activate
bash serve/serve_glm_ocr.sh
# doosre terminal mein check:
curl -s http://127.0.0.1:8003/v1/models
```

### Step 3 — Smoke test (3 documents, thode pages)

Pehle `dataset_template.csv` aur `ground_truth_template.csv` ko copy karke
apne documents ke saath `dataset.csv` aur `ground_truth.csv` banao:

- `dataset.csv`: `country,document,pdf,doc_type` (pdf absolute ya relative path)
- `ground_truth.csv`: `country,document,<field1>,<field2>,...` — jo columns
  aapka `verifier.load_ground_truth()` expect karta hai wahi field names rakho.

```bash
source envs/bench.venv/bin/activate

# 3 docs + max 6 pages, sirf 2 models:
python bench.py run \
  --dataset dataset.csv \
  --only glm_ocr,paddle16 \
  --max-docs 3 --max-pages 6 \
  --dpi 150

# check preflight output: pehle 300 chars + block count print hota hai
ls bench_runs/results/glm_ocr/
```

Preflight har selected model ke liye pehla page chala kar print karta hai:
`[preflight] <model>: blocks=... seconds=...` aur `first 300 chars: '...'`.

### Step 4 — Full run (saare 5 models, resumable)

```bash
source envs/bench.venv/bin/activate
python bench.py run \
  --dataset dataset.csv \
  --dpi 150
```

- Resume: jo doc result `bench_runs/results/<model>/` mein pahle se hai wo skip hota hai.
- Fresh run ke liye: `--force`.
- Sirf kuch models: `--only paddle16,teleocr`.
- Rendered pages: `bench_runs/rendered/` (same DPI sab models ke liye).
- Har model ke per-page OCR JSON: `bench_runs/ocr/<model>/<country>__<document>/page_001.json`
  (PaddleOCR-VL page-JSON layout mein).
- Metadata: `bench_runs/manifest.json` (hardware, DPI, model versions, preflight, timings).

### Step 5 — Score (verifier + ground truth)

```bash
source envs/bench.venv/bin/activate
python bench.py score \
  --ground-truth ground_truth.csv \
  --verifier-path /home/ekak-11/Desktop/Nikhil/documents/ocr \
  --work-dir bench_runs \
  --out-dir bench_reports
```

Outputs: `bench_reports/bench_report.json` + `bench_reports/bench_report.xlsx`.

Score mein:
- `verifier.verify_document(...)` + `verifier.evaluate(results, gt)` read-only use hote hain.
- Accuracy definition: field correct tabhi jab normalised value human ground truth
  ke barabar ho; truth mein absent fields denominator se bahar; wrong aur invented
  values alag count hote hain.
- Paired McNemar exact test (best vs others) + bootstrap 95% CI.
- Splits: digital vs scanned PDF (`independent_sources` se), country, doc type, field.
- Models jinke results nahi hain unke liye report mein **`not run`** aata hai.

### Step 6 — Report document banao

```bash
source envs/bench.venv/bin/activate
python make_report.py \
  --report bench_reports/bench_report.json \
  --manifest bench_runs/manifest.json \
  --out-dir bench_reports
```

Outputs:
- `bench_reports/Benchmark_Report.docx`
- `bench_reports/Benchmark_Report.html`
- `bench_reports/charts/*.png` (accuracy CI, per-field, country heatmap, speed vs accuracy)

Saare measured numbers `bench_report.json` se read hote hain; published
OmniDocBench numbers alag table "published, not measured here" mein hain
(`published_scores.json`).

---

## Files

```
model_bench/
├── README.md                       # yeh file
├── models.yaml                     # 5 models config + official sources/prompts
├── adapters.py                     # paddle / openai / command / replay adapters + markdown_to_blocks
├── bench.py                        # run (resumable, preflight) + score (McNemar/bootstrap/splits)
├── bench_stats.py                  # McNemar exact + bootstrap CI + Wilson fallback
├── make_report.py                  # bench_report.json + manifest.json -> DOCX + HTML + charts
├── run_paddle_one_image.py         # PaddleOCR-VL-1.6 single image (official code)
├── run_teleocr_one_image.py        # TeleOCR single image (official pipeline)
├── run_ovisocr2_one_image.py       # OvisOCR2 single image (exact model-card code)
├── run_mineru_one_image.py         # MinerU2.5-Pro single image (MinerUClient API)
├── dataset_template.csv            # country,document,pdf,doc_type
├── ground_truth_template.csv       # human labels
├── published_scores.json           # vendor-published OmniDocBench (NOT measured here)
├── unverified.json                 # TODO(verify) list shown in report appendix
├── serve/                          # serve_<model>.sh (ports 8001..8005) + README
├── envs/                           # per-model venv commands + bench_requirements.txt
└── tests/                          # pytest: hash check, stats, adapters, report
```

## Tests

```bash
cd /home/ekak-11/Desktop/Nikhil/model_bench
envs/bench.venv/bin/python -m pytest tests/ -q
```

`tests/test_bench.py` mein:
- backend folder ka hash check (aur `frontend/` bhi agar path exists; optional `--frontend-dir`)
- McNemar exact + bootstrap unit tests
- adapter tests (markdown_to_blocks, page-JSON, openai/command/replay, paddle conversion)
- fake-model end-to-end: `run` → `score` → `make_report.py` → `.docx` python-docx se open

## Assumptions / unverified / not tested

- Assumptions aur UNVERIFIED list final answer mein + `unverified.json` mein hain.
- Real model GPU runs aur real `verifier.py` integration is machine par test nahi ki gayi
  (real models / GPU / product verifier required).
- Agar aapke paas `model_bench` ka purana zip alag se hai, uski jagah yeh complete
  folder use karo — contracts same hain (`verify_document`, `evaluate`,
  `load_ground_truth`, `wilson_lower`, `samples_needed`).
