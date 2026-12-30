"""Dynamic data extraction endpoints.

Users can ask for any fields (BE Date, Invoice Number, custom fields, ...)
and the backend answers from the saved OCR content with page references and
evidence. This is read-only: it never re-runs OCR and never mutates existing
extracted fields.
"""

from typing import List, Union

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Document
from ..services import dynamic_extraction_service as des

router = APIRouter(prefix="/documents", tags=["extraction"])


class DynamicField(BaseModel):
    name: str
    hints: List[str] = Field(default_factory=list)


class ExtractRequest(BaseModel):
    fields: List[Union[str, DynamicField]]


def _normalize_requests(fields):
    requests = []
    for item in fields:
        if isinstance(item, str):
            name = item.strip()
            hints = []
        else:
            name = (item.name or "").strip()
            hints = [h.strip() for h in (item.hints or []) if h and h.strip()]
        if name:
            requests.append({"name": name, "hints": hints})
    return requests


def _document_info(document):
    doc_type = (document.document_type or "").strip()
    if doc_type.lower() in ("", "other"):
        doc_type = "Not Identified"
    country = (document.country or "").strip() or "Not Identified"
    return {
        "document_name": document.original_filename or f"document_{document.id}",
        "document_type": doc_type,
        "country": country,
    }


def _ocr_status(document, content):
    total = content.get("page_count", 0) or document.page_count or 0
    success = content.get("successful_pages", 0)
    if document.status == "failed":
        return "Failed"
    if total and success and success >= total:
        return "Completed"
    if document.status == "processing":
        return "Processing"
    if success:
        return "Partially Completed"
    return "Not Started"


def _resolve_extraction(doc_id, payload, db):
    document = db.get(Document, doc_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    requests = _normalize_requests(payload.fields)
    if not requests:
        raise HTTPException(
            status_code=422,
            detail="At least one field name is required.",
        )

    try:
        content, source = des.load_document_content(document)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    results = des.extract_fields(content, requests)
    return document, content, source, results


@router.post("/{doc_id}/extract")
def extract_dynamic_fields(
    doc_id: int,
    payload: ExtractRequest,
    db: Session = Depends(get_db),
):
    document, content, source, results = _resolve_extraction(doc_id, payload, db)

    return {
        "document_id": document.id,
        "original_filename": document.original_filename,
        "content_source": source,
        "page_count": content.get("page_count", 0),
        "successful_pages": content.get("successful_pages", 0),
        "results": results,
    }


@router.post("/{doc_id}/extract/export")
def export_dynamic_fields(
    doc_id: int,
    payload: ExtractRequest,
    db: Session = Depends(get_db),
):
    document, _content, _source, results = _resolve_extraction(doc_id, payload, db)

    data = des.export_results_to_excel(_document_info(document), results)
    filename = f"document_{document.id}_extraction.xlsx"
    return Response(
        content=data,
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{doc_id}/info")
def get_document_info(doc_id: int, db: Session = Depends(get_db)):
    """STEP 2: identify the document (name, type, country, pages, OCR status)."""
    document = db.get(Document, doc_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        content, _source = des.load_document_content(document)
    except ValueError:
        content = {}

    info = _document_info(document)
    return {
        "document_id": document.id,
        "document_name": info["document_name"],
        "document_type": info["document_type"],
        "country": info["country"],
        "total_pages": content.get("page_count", document.page_count or 0),
        "ocr_status": _ocr_status(document, content),
    }


@router.get("/{doc_id}/fields")
def list_extractable_fields(doc_id: int, db: Session = Depends(get_db)):
    """Return both the existing extracted fields and a suggested dynamic list."""
    document = db.get(Document, doc_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        content, source = des.load_document_content(document)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    existing = [
        {"field_name": field.field_name, "field_value": field.field_value}
        for field in document.fields
    ]
    return {
        "document_id": document.id,
        "content_source": source,
        "existing_fields": existing,
        "suggested_fields": [
            "Invoice Number",
            "Invoice Date",
            "Invoice Value",
            "Invoice Amount (INV.AMT)",
            "Currency (CUR)",
            "Amount",
            "Grand Total",
            "Total",
            "BE Number",
            "BE Date",
            "BE Type",
            "Port Code",
            "IEC/BR",
            "GSTIN/Type",
            "CB Code",
            "AD Code",
            "Challan Number",
            "Port of Loading",
            "MAWB Number",
            "HAWB Number",
            "Package (PKG)",
            "Number of Boxes",
            "Country of Origin",
            "G.WT (KGS)",
            "Net Weight",
            "Gross Weight",
            "Measurement (M'MENT)",
            "Order Number",
            "Part Number",
            "Description",
            "Quantity",
            "UOM",
            "Unit Price USD",
            "Amount USD",
            "Customer Order Reference Number",
            "HS Code",
            "Assessment Value",
            "Duty Amount",
        ],
    }
