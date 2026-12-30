"""Comparison and discrepancy endpoints."""

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Batch, Comparison, Document
from ..services import extraction_service as es
from ..services.verification.document_comparator import compare_item_rows

router = APIRouter(prefix="/comparison", tags=["comparison"])
discrepancies_router = APIRouter(prefix="/discrepancies", tags=["discrepancies"])

ISSUE_STATUSES = ("MISMATCH", "MISSING", "NEEDS_REVIEW")
FIELD_LABELS = {
    "invoice_number": "Invoice Number",
    "invoice_date": "Invoice Date",
    "invoice_value": "Invoice Value",
    "currency": "Currency",
    "assessment_value": "Assessment Value",
    "duty_amount": "Duty Amount",
    "item_name": "Item Name",
    "item_description": "Item Description",
    "item_quantity": "Item Quantity",
}


def _serialize_row(c: Comparison, batch: Batch | None = None):
    try:
        values = json.loads(c.values_json or "[]")
    except Exception:
        values = []
    try:
        documents = json.loads(c.documents_json or "[]")
    except Exception:
        documents = []
    data = {
        "id": c.id,
        "batch_id": c.batch_id,
        "country": c.country,
        "invoice_number": c.invoice_number,
        "field_name": c.field_name,
        "field_label": FIELD_LABELS.get(c.field_name, c.field_name),
        "status": c.status,
        "source_count": c.source_count,
        "values": values,
        "documents": documents,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }
    if batch:
        data["batch_name"] = batch.name
        data["batch_country"] = batch.country
        data["batch_status"] = batch.status
    return data


def _latest_batch_with_comparisons(db: Session):
    row = (
        db.query(Comparison.batch_id)
        .join(Batch, Batch.id == Comparison.batch_id)
        .filter(Comparison.batch_id.isnot(None))
        .order_by(Batch.id.desc())
        .first()
    )
    if not row:
        return None
    return db.get(Batch, row[0])


@router.get("/batches")
def comparison_batches(db: Session = Depends(get_db)):
    batches = (
        db.query(Batch)
        .join(Comparison, Comparison.batch_id == Batch.id)
        .distinct()
        .order_by(Batch.id.desc())
        .all()
    )
    result = []
    for b in batches:
        comps = db.query(Comparison).filter(Comparison.batch_id == b.id).all()
        result.append({
            "id": b.id,
            "name": b.name,
            "country": b.country,
            "status": b.status,
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "total_fields": len(comps),
            "mismatches": sum(1 for c in comps if c.status == "MISMATCH"),
            "missing": sum(1 for c in comps if c.status == "MISSING"),
            "needs_review": sum(1 for c in comps if c.status == "NEEDS_REVIEW"),
        })
    return {"batches": result}


@router.get("")
def get_comparison(
    batch_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    if batch_id is not None:
        batch = db.get(Batch, batch_id)
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found")
    else:
        batch = _latest_batch_with_comparisons(db)
        if not batch:
            return {"batch": None, "rows": [], "documents": []}

    rows = (
        db.query(Comparison)
        .filter(Comparison.batch_id == batch.id)
        .order_by(Comparison.id)
        .all()
    )
    docs = (
        db.query(Document)
        .filter(Document.batch_id == batch.id)
        .order_by(Document.id)
        .all()
    )
    item_comparisons = compare_item_rows([
        {
            "id": doc.id,
            "name": doc.original_filename,
            "role": doc.role,
            "status": doc.status,
            "items": es.record_from_doc(doc).get("items", []),
        }
        for doc in docs
    ])

    return {
        "batch": {
            "id": batch.id,
            "name": batch.name,
            "country": batch.country,
            "status": batch.status,
            "invoice_number": next((d.invoice_number for d in docs if d.invoice_number), ""),
        },
        "documents": [
            {
                "id": d.id,
                "name": d.original_filename,
                "role": d.role,
                "role_label": config.ROLE_LABELS.get(d.role, d.role),
                "document_type": d.document_type,
                "status": d.status,
            }
            for d in docs
        ],
        "rows": [_serialize_row(c) for c in rows],
        "item_comparisons": item_comparisons,
    }


@discrepancies_router.get("")
def list_discrepancies(
    batch_id: int | None = Query(None),
    status: str | None = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(Comparison).filter(Comparison.status.in_(ISSUE_STATUSES))
    if batch_id is not None:
        q = q.filter(Comparison.batch_id == batch_id)
    if status:
        q = q.filter(Comparison.status == status.upper())

    rows = q.order_by(Comparison.id.desc()).all()
    batch_cache = {}
    result = []
    for c in rows:
        if c.batch_id not in batch_cache:
            batch_cache[c.batch_id] = db.get(Batch, c.batch_id) if c.batch_id else None
        data = _serialize_row(c, batch_cache[c.batch_id])
        result.append(data)

    return {
        "issues": result,
        "total": len(result),
        "counts": {
            "mismatch": sum(1 for r in result if r["status"] == "MISMATCH"),
            "missing": sum(1 for r in result if r["status"] == "MISSING"),
            "needs_review": sum(1 for r in result if r["status"] == "NEEDS_REVIEW"),
        },
    }
