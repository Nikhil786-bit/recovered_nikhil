"""Excel report listing and download endpoints."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Batch, Report

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("")
def list_reports(db: Session = Depends(get_db)):
    reports = db.query(Report).order_by(Report.created_at.desc(), Report.id.desc()).all()
    result = []
    for r in reports:
        path = Path(r.file_path)
        batch = db.get(Batch, r.batch_id) if r.batch_id else None
        result.append({
            "id": r.id,
            "batch_id": r.batch_id,
            "batch_name": batch.name if batch else "",
            "country": batch.country if batch else "",
            "file_name": r.file_name,
            "file_path": r.file_path,
            "exists": path.exists(),
            "size_kb": round(path.stat().st_size / 1024, 1) if path.exists() else 0,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "download_url": f"/api/reports/{r.id}/download",
        })
    return {"reports": result}


@router.get("/{report_id}/download")
def download_report(report_id: int, db: Session = Depends(get_db)):
    report = db.get(Report, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    path = Path(report.file_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Report file not found on disk")
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=report.file_name or path.name,
    )
