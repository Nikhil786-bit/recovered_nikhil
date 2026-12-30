"""Settings, system logs, and existing-data sync endpoints."""

import platform
import sys
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Batch, Document, Report, Setting, SystemLog
from ..services import workflow_service

router = APIRouter(tags=["system"])

EDITABLE_SETTINGS = {
    "default_country": "China",
    "ocr_dpi": str(config.OCR_DPI),
    "ocr_pipeline_version": config.OCR_PIPELINE_VERSION,
    "ocr_device": config.OCR_DEVICE,
    "auto_seed_existing": "true",
    "customer_label": config.APP_NAME,
    "company_name": config.COMPANY_NAME,
}


@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    stored = {s.key: s.value for s in db.query(Setting).all()}
    values = dict(EDITABLE_SETTINGS)
    for k in EDITABLE_SETTINGS:
        if k in stored:
            values[k] = stored[k]
    values.update({
        "ocr_dpi": str(config.OCR_DPI),
        "ocr_pipeline_version": config.OCR_PIPELINE_VERSION,
        "ocr_device": config.OCR_DEVICE,
    })
    return {
        "settings": values,
        "profile": config.STATIC_USER,
        "system": {
            "ocr_json_root": str(config.OCR_JSON_ROOT),
            "ocr_json_root_exists": config.OCR_JSON_ROOT.exists(),
            "ocr_json_root_alt": str(config.OCR_JSON_ROOT_ALT),
            "ocr_json_root_alt_exists": config.OCR_JSON_ROOT_ALT.exists(),
            "database_url": config.DATABASE_URL,
            "upload_dir": str(config.UPLOAD_DIR),
            "reports_dir": str(config.REPORTS_DIR),
            "backend_dir": str(config.BACKEND_DIR),
        },
    }


@router.put("/settings")
def update_settings(payload: dict, db: Session = Depends(get_db)):
    updated = {}
    for key, value in payload.items():
        if key not in EDITABLE_SETTINGS:
            continue
        s = db.get(Setting, key)
        if s:
            s.value = str(value)
        else:
            db.add(Setting(key=key, value=str(value)))
        updated[key] = str(value)

        # Apply live where possible
        if key == "ocr_dpi":
            try:
                config.OCR_DPI = int(value)
            except (TypeError, ValueError):
                pass
        elif key == "ocr_pipeline_version":
            config.OCR_PIPELINE_VERSION = str(value)
        elif key == "ocr_device":
            config.OCR_DEVICE = str(value)

    db.commit()
    workflow_service.add_log(
        db, "INFO", "settings_updated", f"Settings updated: {', '.join(updated) or 'none'}"
    )
    return {"updated": updated}


@router.get("/logs")
def get_logs(
    limit: int = Query(200, ge=1, le=2000),
    level: str | None = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(SystemLog)
    if level:
        q = q.filter(SystemLog.level == level.upper())
    logs = q.order_by(SystemLog.created_at.desc(), SystemLog.id.desc()).limit(limit).all()
    return {
        "logs": [
            {
                "id": l.id,
                "level": l.level,
                "event": l.event,
                "message": l.message,
                "details": l.details or "",
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ]
    }


@router.post("/sync-existing")
def sync_existing(force: bool = Query(False), db: Session = Depends(get_db)):
    status = workflow_service.get_setting(db, "legacy_sync_status", "")
    if status == "running":
        return {"status": "running", "message": "Sync already running"}
    workflow_service.start_legacy_sync(force=force)
    return {"status": "started", "force": force}


@router.get("/system/info")
def system_info(db: Session = Depends(get_db)):
    return {
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "timestamp": datetime.now().isoformat(),
        "counts": {
            "batches": db.query(Batch).count(),
            "documents": db.query(Document).count(),
            "reports": db.query(Report).count(),
        },
        "legacy_sync_status": workflow_service.get_setting(db, "legacy_sync_status", "idle"),
        "legacy_synced": workflow_service.get_setting(db, "legacy_synced", "0"),
        "ocr_json_root": str(config.OCR_JSON_ROOT),
        "ocr_json_root_exists": config.OCR_JSON_ROOT.exists(),
    }


@router.get("/health")
def health():
    return {"status": "ok", "service": f"{config.APP_TITLE} API"}
