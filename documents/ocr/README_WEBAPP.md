# Toyota Tsusho Document Verification Web App

FastAPI and React/Vite application that processes uploaded PDFs with the configured PaddleOCR-VL pipeline, compares extracted content, and generates Excel reports. The legacy `extract_fields.py` and the original page-wise OCR JSON remain unchanged.

## Project layout

- `backend/routers/`: document, batch, comparison, accuracy, report, dashboard, and system APIs.
- `backend/services/`: OCR orchestration, extraction, comparison, workflow, Excel reports, and modular verification helpers.
- `backend/data/`: runtime database, uploads, OCR outputs, and reports.
- `frontend/`: React/Vite dashboard.

## Environment and startup

Use the existing Python environment and GPU/model configuration:

```bash
cd /home/ekak-11/recovered_nikhil/documents/ocr
source /home/ekak-11/.venvs/ocr_restore/bin/activate
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

For frontend development, run a second terminal:

```bash
cd /home/ekak-11/recovered_nikhil/documents/ocr/frontend
npm run dev
```

Vite serves the UI on port 5173 and proxies `/api` requests to the backend on port 8000. For a single-server deployment, build the UI with `npm run build` from `frontend/`; FastAPI serves `frontend/dist` when present. API documentation is available at `/docs`.

## Processing workflow

1. Upload one or more of the supported shipment PDFs (Commercial Invoice, Bill of Export, Customs Document).
2. Upload starts page-wise OCR automatically. PaddleOCR-VL configuration remains in `backend/config.py`; the existing 1.8 / 200-DPI settings are not changed by this workflow.
3. The Processing page reports page counts, successful/failed pages, elapsed OCR time, model, errors, and report readiness. Failed batches can be retried.
4. Extraction Results shows structured item rows, page-wise text, the original PDF, and image preservation information where available.
5. Document Comparison presents field and stable part/order-key item-row comparisons. Unkeyed rows require manual review; unavailable values are not automatically treated as mismatches.
6. A workbook is generated after processing, comparison, and report generation finish. Download it from the upload, comparison, processing, history, or reports view.
7. Accuracy Verification measures agreement with selectable PDF text and exposes field evidence and explicit human correction. Selectable PDF text is a reference only: it is not complete ground truth for scans, handwriting, stamps, or image-only content.

## APIs

- `POST /api/documents/upload`: validate and save PDF uploads, then queue processing automatically.
- `GET /api/batches` and `GET /api/batches/{batch_id}`: batch state and page-level progress.
- `POST /api/batches/{batch_id}/process`: retry or request processing for an existing batch.
- `GET /api/documents/{document_id}` and `/content`: extracted fields, page content, tables, items, and image manifest.
- `GET /api/documents/{document_id}/assets/{path}`: serve a preserved OCR asset contained in that document's OCR folder.
- `GET /api/comparison?batch_id=...`: field checks and item-row comparisons.
- `POST /api/accuracy/verify/{document_id}`, `GET /api/accuracy/{document_id}`, and `GET /api/accuracy/summary`: reference-based checks and metrics.
- `PUT /api/accuracy/correct/{field_id}`: persist a user-entered correction; it does not silently change OCR output.
- `GET /api/accuracy/{document_id}/pdf` and `/api/accuracy/export/{document_id}`: original PDF and latest available batch workbook.
- Existing `/api/reports` and `/api/reports/{report_id}/download` endpoints remain available.

## Data and safety notes

- OCR JSON is not rewritten to add sidecar content or accuracy data.
- New uploads use collision-resistant stored filenames; original display names remain in the database.
- New report names are unique and existing reports are not overwritten.
- Selectable PDF text, CER, and WER are explicitly labeled as text-layer agreement, not validated visual OCR accuracy.
- Existing OCR results and datasets are retained. Do not use a destructive legacy sync (`force=true`) unless intentionally rebuilding its database records.
- The attached ARTUS reference screenshot was not available in the project workspace; the existing light enterprise dashboard styling is retained and extended.

## Existing-data import

On startup, legacy OCR data may be imported according to `SEED_EXISTING`. The existing sync endpoint remains available at `POST /api/sync-existing`; legacy OCR folders are read-only inputs.
