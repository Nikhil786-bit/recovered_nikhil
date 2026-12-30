"""Reference-based OCR accuracy review endpoints."""

import json
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Document, ExtractedField
from ..services import workflow_service
from ..services.verification.field_validator import validate_fields_against_text
from ..services.verification.ocr_accuracy_analyzer import analyze_ocr_accuracy
from ..services.verification.pdf_reference_extractor import extract_pdf_reference
from ..services.verification.complete_content import (
    extract_document_content,
    read_document_content,
)

router = APIRouter(prefix="/accuracy", tags=["accuracy"])


def _get_document(document_id: int, db: Session):
    document = db.get(Document, document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    return document


def _saved_verification(document):
    if not document.ocr_folder:
        return None
    path = Path(document.ocr_folder) / "accuracy_verification.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


@router.post("/verify/{document_id}")
def verify_document(document_id: int, db: Session = Depends(get_db)):
    document = _get_document(document_id, db)
    if not document.stored_path or not Path(document.stored_path).is_file():
        raise HTTPException(status_code=404, detail="Original PDF is not available")
    if not document.ocr_folder or not Path(document.ocr_folder).is_dir():
        raise HTTPException(status_code=409, detail="OCR output is not available yet")

    reference = extract_pdf_reference(document.stored_path)
    content = read_document_content(document.ocr_folder)
    if content is None:
        content = extract_document_content(
            document.ocr_folder,
            pdf_path=document.stored_path,
            expected_page_count=document.page_count,
        )
    metrics = analyze_ocr_accuracy(reference["pages"], content["pages"])
    fields = {field.field_name: field for field in document.fields}
    field_evidence = validate_fields_against_text(
        {name: field.field_value for name, field in fields.items()},
        "\n".join(page["text"] for page in reference["pages"]),
    )
    for evidence in field_evidence:
        evidence["field_id"] = fields[evidence["field_name"]].id
    response = {
        "document_id": document.id,
        "file_name": document.original_filename,
        "metrics": metrics,
        "field_evidence": field_evidence,
        "reference_limitation": reference["limitation"],
    }
    target = Path(document.ocr_folder) / "accuracy_verification.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(response, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(target)
    workflow_service.add_log(
        db,
        "INFO",
        "accuracy_verification",
        f"Selectable-text comparison completed for document {document.id}; visual ground truth not asserted",
    )
    return response


@router.get("/summary")
def accuracy_summary(db: Session = Depends(get_db)):
    docs = db.query(Document).order_by(Document.id).all()
    verified = []
    for document in docs:
        result = _saved_verification(document)
        if result:
            verified.append(result)
    cer_values = [
        item["metrics"]["summary"]["cer"]
        for item in verified
        if item.get("metrics", {}).get("summary", {}).get("cer") is not None
    ]
    wer_values = [
        item["metrics"]["summary"]["wer"]
        for item in verified
        if item.get("metrics", {}).get("summary", {}).get("wer") is not None
    ]
    return {
        "documents": len(docs),
        "verified_documents": len(verified),
        "manual_review_fields": sum(
            1
            for item in verified
            for field in item.get("field_evidence", [])
            if field["status"] == "MANUAL_REVIEW"
        ),
        "mean_selectable_text_cer": sum(cer_values) / len(cer_values) if cer_values else None,
        "mean_selectable_text_wer": sum(wer_values) / len(wer_values) if wer_values else None,
        "ground_truth_confirmed": False,
        "warning": (
            "Selectable PDF text may omit scanned or image-only content; these metrics "
            "are agreement with the text layer, not validated OCR accuracy."
        ),
    }


@router.get("/{document_id}")
def get_accuracy(document_id: int, db: Session = Depends(get_db)):
    document = _get_document(document_id, db)
    result = _saved_verification(document)
    if result is None:
        raise HTTPException(status_code=404, detail="Accuracy verification has not been run")
    return result


@router.put("/correct/{field_id}")
def correct_field(
    field_id: int,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
):
    field = db.get(ExtractedField, field_id)
    if not field:
        raise HTTPException(status_code=404, detail="Extracted field not found")
    if "field_value" not in payload or not isinstance(payload["field_value"], str):
        raise HTTPException(status_code=422, detail="field_value must be a string")

    field.field_value = payload["field_value"].strip()
    field.status = "FOUND" if field.field_value else "MISSING"
    if field.field_name == "invoice_number":
        field.document.invoice_number = field.field_value
    db.commit()
    workflow_service.add_log(
        db,
        "INFO",
        "field_corrected",
        f"Human-reviewed field {field.field_name} corrected for document {field.document_id}",
    )
    return {
        "field_id": field.id,
        "document_id": field.document_id,
        "field_name": field.field_name,
        "field_value": field.field_value,
        "status": field.status,
        "source": "human_correction",
    }


@router.get("/{document_id}/pdf")
def get_original_pdf(document_id: int, db: Session = Depends(get_db)):
    document = _get_document(document_id, db)
    path = Path(document.stored_path or "")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Original PDF is not available")
    return FileResponse(path, media_type="application/pdf", filename=document.original_filename)


@router.get("/export/{document_id}")
def export_document_verification(document_id: int, db: Session = Depends(get_db)):
    document = _get_document(document_id, db)
    if not document.batch_id:
        raise HTTPException(status_code=404, detail="Document is not part of a report batch")
    report_path = Path(config.REPORTS_DIR)
    reports = sorted(
        report_path.glob(f"verification_report_batch_{document.batch_id}_*.xlsx"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    if not reports:
        raise HTTPException(status_code=404, detail="Verification workbook is not available")
    return FileResponse(
        reports[0],
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=reports[0].name,
    )
