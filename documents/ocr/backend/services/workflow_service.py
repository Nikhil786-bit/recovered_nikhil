"""Batch processing workflow + legacy data sync."""

import json
import threading
import traceback
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .. import config
from ..database import SessionLocal
from ..models import (
    Batch,
    Comparison,
    Document,
    ExtractedField,
    Report,
    Setting,
    SystemLog,
)
from . import comparison_service as cs
from . import excel_service
from . import extraction_service as es
from . import ocr_service

_sync_lock = threading.Lock()


def add_log(db, level, event, message, details=""):
    db.add(SystemLog(level=level, event=event, message=message, details=str(details or "")))
    db.commit()


def set_setting(db, key, value):
    setting = db.get(Setting, key)
    if setting:
        setting.value = str(value)
    else:
        db.add(Setting(key=key, value=str(value)))
    db.commit()


def get_setting(db, key, default=""):
    setting = db.get(Setting, key)
    return setting.value if setting else default


def _store_fields(db, doc, record):
    db.query(ExtractedField).filter(
        ExtractedField.document_id == doc.id
    ).delete(synchronize_session=False)
    db.flush()
    for item in es.record_to_fields(record):
        db.add(ExtractedField(document_id=doc.id, **item))


def process_batch(batch_id):
    """Process one uploaded batch: OCR -> extract -> compare -> Excel."""
    db = SessionLocal()
    try:
        batch = db.get(Batch, batch_id)
        if not batch:
            return

        batch.status = "processing"
        batch.error_message = ""
        db.commit()
        add_log(db, "INFO", "batch_start", f"Processing batch {batch.id}: {batch.name}")

        docs = (
            db.query(Document)
            .filter(Document.batch_id == batch.id)
            .order_by(Document.id)
            .all()
        )
        batch.total_documents = len(docs)
        db.commit()

        records_by_doc = {}

        for doc in docs:
            doc.status = "processing"
            doc.error_message = ""
            db.commit()

            try:
                default_folder = (
                    config.OCR_OUTPUT_DIR
                    / f"batch_{batch.id}"
                    / f"doc_{doc.id}_{Path(doc.original_filename or 'doc').stem}"
                )
                ocr_folder = Path(doc.ocr_folder) if doc.ocr_folder else default_folder

                has_ocr = ocr_service.existing_success_pages(ocr_folder) > 0
                has_pdf = bool(doc.stored_path) and Path(doc.stored_path).exists()

                if not has_ocr and not has_pdf:
                    raise RuntimeError("No OCR output and no uploaded PDF available")

                if not has_ocr:
                    add_log(
                        db, "INFO", "ocr_start",
                        f"OCR started for {doc.original_filename} ({doc.role})",
                    )
                    stats = ocr_service.run_ocr_pdf(
                        doc.stored_path,
                        ocr_folder,
                        doc.country or batch.country,
                        source_path_label=doc.stored_path,
                    )
                    add_log(
                        db, "INFO", "ocr_done",
                        f"OCR done for {doc.original_filename}: "
                        f"{stats['success']} ok, {stats['failed']} failed, {stats['skipped']} skipped",
                        json.dumps(stats["errors"][:3], default=str),
                    )
                    if stats["success"] == 0:
                        raise RuntimeError(
                            f"OCR failed for all pages: {stats['errors'][:1]}"
                        )

                doc.ocr_folder = str(ocr_folder)

                record = es.extract_record(
                    ocr_folder,
                    doc.country or batch.country,
                    filename=doc.original_filename,
                    role=doc.role,
                )
                if not record:
                    raise RuntimeError("OCR extraction returned no pages")

                doc.document_type = record.get("document_type", "")
                doc.invoice_number = record.get("invoice_number", "")
                doc.page_count = record.get("page_count", 0)
                doc.source_pages = record.get("source_pages", "")
                doc.status = (
                    "needs_review"
                    if "Needs Review" in (doc.document_type or "")
                    else "processed"
                )
                _store_fields(db, doc, record)
                db.commit()

                records_by_doc[doc.id] = record
                batch.processed_documents = sum(
                    1 for d in docs if d.status not in ("uploaded", "processing", "failed")
                )
                db.commit()
                add_log(
                    db, "INFO", "extraction_done",
                    f"Extracted {doc.original_filename} as {doc.document_type}",
                )

            except Exception as exc:
                doc.status = "failed"
                doc.error_message = str(exc)
                db.commit()
                add_log(
                    db, "ERROR", "doc_failed",
                    f"{doc.original_filename}: {exc}",
                    traceback.format_exc(),
                )

        docs = (
            db.query(Document)
            .filter(Document.batch_id == batch.id)
            .order_by(Document.id)
            .all()
        )
        processed_statuses = ("processed", "verified", "discrepancy", "needs_review")
        batch.processed_documents = sum(1 for d in docs if d.status in processed_statuses)

        # Cross-document comparison for docs successfully processed
        payloads = [
            es.doc_payload_for_comparison(d)
            for d in docs
            if d.status in processed_statuses
        ]
        rows = cs.compare_group(payloads) if payloads else []

        db.query(Comparison).filter(Comparison.batch_id == batch.id).delete(
            synchronize_session=False
        )
        invoice_number = next((d.invoice_number for d in docs if d.invoice_number), "")
        for row in rows:
            storage = cs.comparison_row_to_storage(row)
            db.add(
                Comparison(
                    batch_id=batch.id,
                    country=batch.country,
                    invoice_number=invoice_number,
                    **storage,
                )
            )
        db.commit()

        statuses = cs.compute_document_statuses(rows)
        for doc in docs:
            if doc.status == "processed" and doc.id in statuses:
                doc.status = statuses[doc.id]
        db.commit()

        # Excel report
        records = []
        for doc in docs:
            if doc.status == "failed":
                continue
            record = records_by_doc.get(doc.id)
            if record:
                records.append(record)
            elif doc.fields:
                records.append(es.record_from_doc(doc))

        if records:
            try:
                path = excel_service.generate_report(
                    records,
                    rows,
                    batch_id=batch.id,
                    batch_name=batch.name or invoice_number or f"Batch {batch.id}",
                )
                db.add(
                    Report(
                        batch_id=batch.id,
                        file_name=Path(path).name,
                        file_path=path,
                    )
                )
                db.commit()
                batch.excel_path = path
            except Exception as exc:
                add_log(
                    db, "ERROR", "report_failed",
                    f"Excel generation failed: {exc}", traceback.format_exc(),
                )

        any_ok = any(d.status != "failed" for d in docs)
        batch.status = "completed" if any_ok else "failed"
        batch.completed_at = datetime.now()
        db.commit()
        add_log(
            db, "INFO", "batch_done",
            f"Batch {batch.id} finished with status {batch.status}. "
            f"Excel: {batch.excel_path or 'n/a'}",
        )

    except Exception as exc:
        try:
            batch = db.get(Batch, batch_id)
            if batch:
                batch.status = "failed"
                batch.error_message = str(exc)
                db.commit()
            add_log(db, "ERROR", "batch_failed", str(exc), traceback.format_exc())
        except Exception:
            pass
    finally:
        db.close()


def start_batch_processing(batch_id):
    thread = threading.Thread(target=process_batch, args=(batch_id,), daemon=True)
    thread.start()
    return thread


def sync_existing_documents(force=False):
    """Import existing output_pagewise OCR docs into SQLite (legacy batches)."""
    if not _sync_lock.acquire(blocking=False):
        return {"status": "already_running"}

    db = SessionLocal()
    try:
        if get_setting(db, "legacy_synced", "0") == "1" and not force:
            return {"status": "skipped", "message": "Existing documents already synced"}

        set_setting(db, "legacy_sync_status", "running")

        if force:
            legacy_batches = db.query(Batch).filter(Batch.source == "legacy").all()
            for b in legacy_batches:
                db.delete(b)
            db.commit()
            set_setting(db, "legacy_synced", "0")

        root = (
            config.OCR_JSON_ROOT
            if config.OCR_JSON_ROOT.exists()
            else config.OCR_JSON_ROOT_ALT
        )
        if not root.exists():
            set_setting(db, "legacy_sync_status", "failed")
            return {"status": "failed", "message": f"OCR JSON folder not found: {root}"}

        groups = defaultdict(list)
        scanned_docs = 0
        for country in config.COUNTRIES:
            country_dir = root / country
            if not country_dir.exists():
                continue
            for folder in sorted(country_dir.iterdir()):
                if not folder.is_dir():
                    continue
                try:
                    record = es.extract_record(folder, country)
                except Exception as exc:
                    add_log(db, "ERROR", "legacy_extract_failed", f"{folder}: {exc}")
                    continue
                if not record:
                    continue
                scanned_docs += 1
                role = es.infer_role(
                    record.get("detected_document_type") or record.get("document_type"),
                    record.get("raw_text", ""),
                )
                record["role"] = role
                invoice = (record.get("invoice_number") or "").strip().upper()
                key = (country, invoice or record.get("document_name") or folder.name)
                groups[key].append((folder, record))

        created_batches = 0
        created_docs = 0
        created_reports = 0

        for (country, group_key), items in groups.items():
            batch = Batch(
                name=f"{country} - {group_key}",
                country=country,
                source="legacy",
                status="processing",
                total_documents=len(items),
                processed_documents=0,
            )
            db.add(batch)
            db.flush()

            docs = []
            records = []
            for folder, record in items:
                doc = Document(
                    batch_id=batch.id,
                    country=country,
                    role=record.get("role", config.ROLE_OTHER),
                    document_type=record.get("document_type", ""),
                    original_filename=record.get("document_name", folder.name) + ".pdf"
                    if not str(record.get("document_name", "")).lower().endswith(".pdf")
                    else record.get("document_name", folder.name),
                    stored_path="",
                    ocr_folder=str(folder),
                    status="processed",
                    page_count=record.get("page_count", 0),
                    source_pages=record.get("source_pages", ""),
                    invoice_number=record.get("invoice_number", ""),
                )
                db.add(doc)
                db.flush()
                for item in es.record_to_fields(record):
                    db.add(ExtractedField(document_id=doc.id, **item))
                docs.append(doc)
                records.append(record)
            db.commit()

            payloads = []
            for doc, record in zip(docs, records):
                payloads.append({
                    "id": doc.id,
                    "name": doc.original_filename,
                    "role": doc.role,
                    "document_type": doc.document_type,
                    "values": {
                        k: str(record.get(k, "") or "") for k in es.FIELD_KEYS
                    },
                })
            rows = cs.compare_group(payloads)

            for row in rows:
                storage = cs.comparison_row_to_storage(row)
                db.add(
                    Comparison(
                        batch_id=batch.id,
                        country=country,
                        invoice_number=group_key,
                        **storage,
                    )
                )
            db.commit()

            statuses = cs.compute_document_statuses(rows)
            for doc in docs:
                if "Needs Review" in (doc.document_type or ""):
                    doc.status = "needs_review"
                elif doc.role != config.ROLE_OTHER and doc.id in statuses:
                    doc.status = statuses[doc.id]
                else:
                    doc.status = "processed"
            db.commit()

            try:
                path = excel_service.generate_report(
                    records, rows, batch_id=batch.id, batch_name=batch.name
                )
                db.add(
                    Report(
                        batch_id=batch.id,
                        file_name=Path(path).name,
                        file_path=path,
                    )
                )
                db.commit()
                batch.excel_path = path
                created_reports += 1
            except Exception as exc:
                add_log(db, "ERROR", "report_failed", f"{batch.name}: {exc}")

            batch.status = "completed"
            batch.processed_documents = len(docs)
            batch.completed_at = datetime.now()
            db.commit()

            created_batches += 1
            created_docs += len(docs)

        set_setting(db, "legacy_synced", "1")
        set_setting(db, "legacy_sync_status", "done")
        add_log(
            db, "INFO", "legacy_sync_done",
            f"Synced {created_docs} documents into {created_batches} batches "
            f"({created_reports} Excel reports)",
        )
        return {
            "status": "done",
            "scanned_documents": scanned_docs,
            "batches": created_batches,
            "documents": created_docs,
            "reports": created_reports,
        }
    except Exception as exc:
        try:
            set_setting(db, "legacy_sync_status", "failed")
            add_log(db, "ERROR", "legacy_sync_failed", str(exc), traceback.format_exc())
        except Exception:
            pass
        return {"status": "failed", "message": str(exc)}
    finally:
        db.close()
        _sync_lock.release()


def start_legacy_sync(force=False):
    thread = threading.Thread(
        target=sync_existing_documents, kwargs={"force": force}, daemon=True
    )
    thread.start()
    return thread
