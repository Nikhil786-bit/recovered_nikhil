# Toyota Tsusho – AI-Based Document Verification
**Project Status Report** · 16 December 2026

---

## 1. Objective
Convert the existing Python/OCR pipeline into a web-based **AI-Based Document Verification** application for **Commercial Invoice, Bill of Export and Customs Document (Bill of Entry)** — with automatic OCR, field extraction, cross-document comparison, discrepancy reporting and Excel report download.

## 2. Work Completed

### Analysis & Mapping
- Inspected existing OCR project: **38 documents, 865 page-wise OCR JSONs, 5 countries** (China, Hong Kong, Indonesia, Japan, Thailand).
- Confirmed document mapping:
  - Commercial Invoice → e.g. `CNIN00298A.pdf`
  - Customs Document → Bill of Entry (Indian Customs, e.g. `9945158 BE.pdf`)
  - Bill of Export → no sample available in current data; content-based detection with **"Needs Review"** fallback (HAWB is not treated as Customs Document).

### Backend — FastAPI + SQLite (`documents/ocr/backend/`)
- Reused existing `extract_fields.py` functions (no rewrite; standalone script still works).
- SQLite database (PostgreSQL-ready) storing uploads, history, extracted fields, processing status, comparisons, reports, logs and settings.
- **PaddleOCR-VL 1.6** page-wise OCR integrated on GPU; CUDA library conflict (`libcublas.so.12`) fixed.
- **Field-specific comparison rules**: Match / Mismatch / Missing / Needs Review / Not Applicable. Assessment Value & Duty Amount are expected only in Customs Document (not marked mismatch elsewhere).
- **Excel reports**: existing 7 sheets + Comparison (Rules), Comparison Matrix, Discrepancy Report, Batch Summary.
- Existing data imported: **29 batches, 38 documents, 261 comparisons, 29 Excel reports**.
- APIs: upload, process, history, extraction results, comparison, discrepancies, report download, dashboard, settings, logs.

### Frontend — React + Vite + CSS (`documents/ocr/frontend/`)
- KP Screen-inspired professional UI: sidebar, top header, light-grey background, white rounded cards, green accents, red discrepancy indicators.
- Pages: Dashboard (6 KPI cards), Upload Documents, Document History, Extraction Results, Document Comparison, Discrepancy Report, Excel Reports, Settings, System Logs.
- Official branding: **Toyota Tsusho – AI-Based Document Verification** (tab title, header, dashboard heading, tagline).
- Responsive; static user profile (authentication is Phase 2).

### Bug Fix & Testing
- Fixed OCR startup error (`libcublas.so.12` version conflict) by preloading correct NVIDIA libraries from the project virtualenv.
- End-to-end sample test: `6689053 BE.pdf` (6 pages) → OCR ✅ → extraction ✅ → comparison ✅ → Excel report generated ✅.
- Single-document comparison gave **2 MATCH, 7 NEEDS_REVIEW** (expected, because the other two documents were not uploaded).

## 3. Current Status
- Application is live and working: **http://localhost:8020** (port 8000 is occupied by another service on the machine).
- Complete workflow available through the browser: **Upload → Process → OCR → Extract → Compare → Download Excel**.
- All existing scripts, OCR JSONs and PDFs were preserved (nothing overwritten).

## 4. Pending / Next Steps
1. Full 3-document end-to-end test: Commercial Invoice + Bill of Export + Customs Document in correct slots.
2. Obtain **Bill of Export sample PDFs** from the client to validate extraction/classification (currently flagged "Needs Review" when uncertain).
3. Review and approve comparison rules and Excel report format with the business team.
4. Extraction accuracy tuning on legacy documents (current legacy data: 16 mismatches, 10 missing, 65 needs review).
5. **Phase 2 (optional)**: login/roles/permissions, PostgreSQL migration, notifications, audit enhancements.

## 5. Inputs Required from Client
- Bill of Export sample PDFs (China).
- Confirmation of field comparison rules (which fields are expected in which document).
- Excel report format approval.
- Login/roles requirements for Phase 2.

## 6. Deliverables
- Backend: `/home/ekak-11/Desktop/Nikhil/documents/ocr/backend/`
- Frontend: `/home/ekak-11/Desktop/Nikhil/documents/ocr/frontend/`
- Run instructions: `/home/ekak-11/Desktop/Nikhil/documents/ocr/README_WEBAPP.md`
