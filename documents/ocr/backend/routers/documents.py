"""Upload, batch history, document listing/detail, and processing endpoints."""

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Batch, Comparison, Document, ExtractedField, Report
from ..services import extraction_service as es
from ..services import workflow_service

router = APIRouter(prefix="/documents", tags=["documents"])
batches_router = APIRouter(prefix="/batches", tags=["batches"])

ROLE_FIELD_MAP = {
    "commercial_invoice": "Commercial Invoice",
    "bill_of_export": "Bill of Export",
    "customs_document": "Customs Document / Bill of Entry",
}


def _save_upload(file: UploadFile, dest_dir: Path):
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "document.pdf").name
    dest = dest_dir / safe_name
    with open(dest, "wb") as out:
        while True:
            chunk = file.file.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
    return dest


@router.post("/upload")
async def upload_documents(
    country: str = Form("China"),
    batch_name: str = Form(""),
    commercial_invoice: UploadFile | None = File(None),
    bill_of_export: UploadFile | None = File(None),
    customs_document: UploadFile | None = File(None),
    db: Session = Depends(get_db),
):
    uploads = [
        (config.ROLE_COMMERCIAL_INVOICE, commercial_invoice),
        (config.ROLE_BILL_OF_EXPORT, bill_of_export),
        (config.ROLE_CUSTOMS_DOCUMENT, customs_document),
    ]
    provided = [(role, f) for role, f in uploads if f is not None]
    if not provided:
        raise HTTPException(
            status_code=400,
            detail="At least one document is required "
                   "(Commercial Invoice, Bill of Export, or Customs Document).",
        )

    batch = Batch(
        name=batch_name.strip() or f"{country} upload",
        country=country.strip() or "China",
        source="upload",
        status="uploaded",
        total_documents=len(provided),
        processed_documents=0,
    )
    db.add(batch)
    db.flush()

    saved_docs = []
    for role, file in provided:
        dest = _save_upload(
            file, config.UPLOAD_DIR / f"batch_{batch.id}"
        )
        doc = Document(
            batch_id=batch.id,
            country=batch.country,
            role=role,
            document_type=ROLE_FIELD_MAP.get(role, role),
            original_filename=Path(file.filename or dest.name).name,
            stored_path=str(dest),
            status="uploaded",
        )
        db.add(doc)
        db.flush()
        saved_docs.append(doc)

    db.commit()
    workflow_service.add_log(
        db, "INFO", "documents_uploaded",
        f"Batch {batch.id} ({batch.name}): {len(saved_docs)} document(s) uploaded",
    )

    return {
        "batch_id": batch.id,
        "batch_name": batch.name,
        "country": batch.country,
        "status": batch.status,
        "documents": [
            {
                "id": d.id,
                "role": d.role,
                "document_type": d.document_type,
                "original_filename": d.original_filename,
                "status": d.status,
            }
            for d in saved_docs
        ],
    }


@batches_router.post("/{batch_id}/process")
def process_batch(batch_id: int, db: Session = Depends(get_db)):
    batch = db.get(Batch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    if batch.status == "processing":
        return {"batch_id": batch.id, "status": "processing", "message": "Already processing"}

    # Reset uploaded/failed docs so processing can run again
    docs = db.query(Document).filter(Document.batch_id == batch.id).all()
    for doc in docs:
        if doc.status in ("uploaded", "failed"):
            doc.status = "uploaded"
            doc.error_message = ""
    batch.status = "uploaded"
    batch.error_message = ""
    db.commit()

    workflow_service.start_batch_processing(batch.id)
    workflow_service.add_log(
        db, "INFO", "process_requested", f"Processing queued for batch {batch.id}"
    )
    return {"batch_id": batch.id, "status": "processing"}


@batches_router.get("")
def list_batches(
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    batches = (
        db.query(Batch)
        .order_by(Batch.created_at.desc(), Batch.id.desc())
        .limit(limit)
        .all()
    )
    result = []
    for b in batches:
        doc_count = db.query(Document).filter(Document.batch_id == b.id).count()
        report = (
            db.query(Report)
            .filter(Report.batch_id == b.id)
            .order_by(Report.created_at.desc())
            .first()
        )
        result.append({
            "id": b.id,
            "name": b.name,
            "country": b.country,
            "source": b.source,
            "status": b.status,
            "total_documents": b.total_documents or doc_count,
            "processed_documents": b.processed_documents or 0,
            "error_message": b.error_message or "",
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "completed_at": b.completed_at.isoformat() if b.completed_at else None,
            "report_id": report.id if report else None,
            "excel_path": b.excel_path or "",
        })
    return {"batches": result}


@batches_router.get("/{batch_id}")
def get_batch(batch_id: int, db: Session = Depends(get_db)):
    batch = db.get(Batch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")

    docs = (
        db.query(Document)
        .filter(Document.batch_id == batch.id)
        .order_by(Document.id)
        .all()
    )
    report = (
        db.query(Report)
        .filter(Report.batch_id == batch.id)
        .order_by(Report.created_at.desc())
        .first()
    )
    comparisons = (
        db.query(Comparison)
        .filter(Comparison.batch_id == batch.id)
        .all()
    )
    return {
        "id": batch.id,
        "name": batch.name,
        "country": batch.country,
        "source": batch.source,
        "status": batch.status,
        "total_documents": batch.total_documents,
        "processed_documents": batch.processed_documents,
        "error_message": batch.error_message or "",
        "created_at": batch.created_at.isoformat() if batch.created_at else None,
        "completed_at": batch.completed_at.isoformat() if batch.completed_at else None,
        "report_id": report.id if report else None,
        "documents": [
            {
                "id": d.id,
                "role": d.role,
                "document_type": d.document_type,
                "original_filename": d.original_filename,
                "status": d.status,
                "page_count": d.page_count,
                "invoice_number": d.invoice_number,
                "error_message": d.error_message or "",
            }
            for d in docs
        ],
        "comparison_summary": {
            "total": len(comparisons),
            "matches": sum(1 for c in comparisons if c.status == "MATCH"),
            "mismatches": sum(1 for c in comparisons if c.status == "MISMATCH"),
            "missing": sum(1 for c in comparisons if c.status == "MISSING"),
            "needs_review": sum(1 for c in comparisons if c.status == "NEEDS_REVIEW"),
            "not_applicable": sum(1 for c in comparisons if c.status == "NOT_APPLICABLE"),
        },
    }


@router.get("")
def list_documents(
    batch_id: int | None = Query(None),
    country: str | None = Query(None),
    role: str | None = Query(None),
    status: str | None = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(Document)
    if batch_id is not None:
        q = q.filter(Document.batch_id == batch_id)
    if country:
        q = q.filter(Document.country == country)
    if role:
        q = q.filter(Document.role == role)
    if status:
        q = q.filter(Document.status == status)

    docs = q.order_by(Document.id.desc()).all()
    result = []
    for d in docs:
        fields = {f.field_name: f.field_value for f in d.fields}
        result.append({
            "id": d.id,
            "batch_id": d.batch_id,
            "country": d.country,
            "role": d.role,
            "role_label": config.ROLE_LABELS.get(d.role, d.role),
            "document_type": d.document_type,
            "original_filename": d.original_filename,
            "status": d.status,
            "page_count": d.page_count,
            "source_pages": d.source_pages,
            "invoice_number": d.invoice_number,
            "error_message": d.error_message or "",
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "fields": fields,
        })
    return {"documents": result, "total": len(result)}


@router.get("/{doc_id}")
def get_document(doc_id: int, db: Session = Depends(get_db)):
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    fields = {f.field_name: f.field_value for f in doc.fields}
    record = es.record_from_doc(doc)

    return {
        "id": doc.id,
        "batch_id": doc.batch_id,
        "country": doc.country,
        "role": doc.role,
        "role_label": config.ROLE_LABELS.get(doc.role, doc.role),
        "document_type": doc.document_type,
        "original_filename": doc.original_filename,
        "status": doc.status,
        "page_count": doc.page_count,
        "source_pages": doc.source_pages,
        "invoice_number": doc.invoice_number,
        "error_message": doc.error_message or "",
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "ocr_folder": doc.ocr_folder,
        "fields": fields,
        "field_status": {
            f.field_name: f.status for f in doc.fields
        },
        "raw_text": record.get("raw_text", ""),
    }
