"""Dashboard summary endpoint."""

import json
from collections import Counter

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Batch, Comparison, Document, SystemLog

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

PROCESSED_STATUSES = ("processed", "verified", "discrepancy", "needs_review")


def _mismatched_document_ids(db: Session):
    doc_ids = set()
    rows = db.query(Comparison).filter(Comparison.status == "MISMATCH").all()
    for row in rows:
        try:
            entries = json.loads(row.documents_json or "[]")
        except Exception:
            entries = []
        for entry in entries:
            if entry.get("status") in ("FOUND", "MISSING") and entry.get("document_id"):
                doc_ids.add(entry["document_id"])
    return doc_ids


@router.get("")
def dashboard(db: Session = Depends(get_db)):
    docs = db.query(Document).all()
    status_counter = Counter(d.status for d in docs)

    total_documents = len(docs)
    processed_documents = sum(1 for d in docs if d.status in PROCESSED_STATUSES)
    verified_documents = status_counter.get("verified", 0)
    pending_documents = status_counter.get("uploaded", 0) + status_counter.get("processing", 0)

    comparisons = db.query(Comparison).all()
    comp_counter = Counter(c.status for c in comparisons)
    mismatched_docs = _mismatched_document_ids(db)

    recent_batches = (
        db.query(Batch)
        .order_by(Batch.created_at.desc(), Batch.id.desc())
        .limit(6)
        .all()
    )
    recent_logs = (
        db.query(SystemLog)
        .order_by(SystemLog.created_at.desc(), SystemLog.id.desc())
        .limit(10)
        .all()
    )

    by_country = Counter(d.country or "Unknown" for d in docs)

    return {
        "cards": {
            "total_documents": total_documents,
            "processed_documents": processed_documents,
            "verified_documents": verified_documents,
            "pending_documents": pending_documents,
            "mismatched_documents": len(mismatched_docs),
            "missing_fields": comp_counter.get("MISSING", 0),
        },
        "comparisons": {
            "total": len(comparisons),
            "matches": comp_counter.get("MATCH", 0),
            "mismatches": comp_counter.get("MISMATCH", 0),
            "missing": comp_counter.get("MISSING", 0),
            "needs_review": comp_counter.get("NEEDS_REVIEW", 0),
            "not_applicable": comp_counter.get("NOT_APPLICABLE", 0),
        },
        "document_status_breakdown": dict(status_counter),
        "country_breakdown": [
            {"country": k, "count": v} for k, v in by_country.most_common()
        ],
        "recent_batches": [
            {
                "id": b.id,
                "name": b.name,
                "country": b.country,
                "status": b.status,
                "total_documents": b.total_documents,
                "processed_documents": b.processed_documents,
                "created_at": b.created_at.isoformat() if b.created_at else None,
                "completed_at": b.completed_at.isoformat() if b.completed_at else None,
            }
            for b in recent_batches
        ],
        "recent_activity": [
            {
                "id": log.id,
                "level": log.level,
                "event": log.event,
                "message": log.message,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in recent_logs
        ],
        "profile": config.STATIC_USER,
    }
