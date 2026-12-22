# Toyota Tsusho – AI-Based Document Verification — Web App

Naya FastAPI + React (Vite) web application jo existing `extract_fields.py` / `output_pagewise` pipeline ko reuse karta hai.
Koi existing script, JSON ya PDF modify nahi kiya gaya.

## Structure
```
documents/ocr/
├── backend/            FastAPI + SQLite + services (extract_fields reuse)
│   ├── main.py
│   ├── config.py       paths, OCR settings, roles, static profile
│   ├── database.py     SQLAlchemy engine (SQLite; DATABASE_URL se Postgres-ready)
│   ├── models.py       batches, documents, extracted_fields, comparisons, reports, logs, settings
│   ├── routers/        documents, dashboard, comparison, reports, system
│   ├── services/       extraction, comparison, ocr, excel, workflow
│   └── data/           app.db, uploads/, ocr/, reports/  (runtime generated)
└── frontend/           React + Vite + CSS (KP Screen inspired UI)
    └── src/pages/      Dashboard, Upload, History, Extraction, Comparison,
                        Discrepancies, Excel Reports, Settings, System Logs
```

## Run (single server — production build)
```bash
cd /home/ekak-11/Desktop/Nikhil/documents/ocr
# frontend already built into frontend/dist; rebuild after UI changes:
cd frontend && npm run build && cd ..

# backend deps already installed in shared venv:
/home/ekak-11/Desktop/Nikhil/.venv_paddleocr_vl/bin/python -m uvicorn backend.main:app --host 0.0.0.0 --port 8010
# open http://127.0.0.1:8010
```
> Note: port 8000 is currently used by another process on this machine; use 8010 (or any free port).

## Dev mode (Vite hot reload)
```bash
# terminal 1: backend
cd /home/ekak-11/Desktop/Nikhil/documents/ocr
/home/ekak-11/Desktop/Nikhil/.venv_paddleocr_vl/bin/python -m uvicorn backend.main:app --reload --port 8000

# terminal 2: frontend (proxies /api -> 127.0.0.1:8000)
cd /home/ekak-11/Desktop/Nikhil/documents/ocr/frontend
npm run dev
```

## Workflow
1. **Upload Documents** — Commercial Invoice, Bill of Export, Customs Document (Bill of Entry).
2. **Process Documents** — PaddleOCR-VL 1.6 page-wise OCR (GPU) → extraction → comparison → Excel.
3. **Extraction Results / Document Comparison / Discrepancy Report** — Match / Mismatch / Missing / Needs Review / Not Applicable.
4. **Excel Reports** — download report (existing 7 sheets + Comparison (Rules), Comparison Matrix, Discrepancy Report, Batch Summary).

## Notes
- Existing `output_pagewise/` documents auto-import on first start (`SEED_EXISTING=1`); manual re-import via Settings or `POST /api/sync-existing?force=true`.
- `output_pagewise_json/output_pagewise/` is an identical fallback copy; primary path is `output_pagewise`.
- Document roles and comparison rules: `backend/services/comparison_service.py` (`FIELD_EXPECTED_ROLES`).
- Bill of Export classification: detected by content keywords; if content uncertain → `Bill of Export (Needs Review)` (never guessed).
- `extract_fields.py` standalone still works: `python extract_fields.py`.
