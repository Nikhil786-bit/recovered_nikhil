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
from .verification.complete_content import (
    extract_document_content,
    read_document_content,
    write_document_content,
)
from .verification.document_comparator import compare_item_rows
from .verification.image_content_extractor import write_image_manifest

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
        page_progress_by_doc = {}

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
                has_pdf = bool(doc.stored_path) and Path(doc.stored_path).exists()
                page_progress = ocr_service.inspect_ocr_progress(
                    doc.stored_path if has_pdf else None,
                    ocr_folder,
                    expected_page_count=doc.page_count,
                )
                if page_progress["total_pages"] == 0 and not has_pdf:
                    raise RuntimeError("No OCR output and no uploaded PDF available")

                if has_pdf and (
                    page_progress["pending_pages"] or page_progress["failed_pages"]
                ):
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
                        json.dumps(
                            {
                                "errors": stats["errors"][:3],
                                "timings": stats.get("timings", {}),
                                "gpu_memory_before_mib": stats.get("gpu_memory_before_mib"),
                                "gpu_memory_after_mib": stats.get("gpu_memory_after_mib"),
                            },
                            default=str,
                        ),
                    )
                    page_progress = ocr_service.inspect_ocr_progress(
                        doc.stored_path,
                        ocr_folder,
                        expected_page_count=stats["page_count"],
                    )

                doc.ocr_folder = str(ocr_folder)
                doc.page_count = page_progress["total_pages"]
                page_progress_by_doc[doc.id] = page_progress

                content = read_document_content(ocr_folder)
                if content is None:
                    content = extract_document_content(
                        ocr_folder,
                        pdf_path=doc.stored_path if has_pdf else None,
                        expected_page_count=page_progress["total_pages"],
                    )
                if has_pdf:
                    write_document_content(ocr_folder, content)
                    if not (Path(ocr_folder) / "image_manifest.json").is_file():
                        write_image_manifest(ocr_folder, content["pages"])

                record = es.extract_record(
                    ocr_folder,
                    doc.country or batch.country,
                    filename=doc.original_filename,
                    role=doc.role,
                )
                if not record and content["successful_pages"] == 0:
                    raise RuntimeError("OCR extraction returned no pages")
                if record:
                    record["page_count"] = page_progress["total_pages"]
                    record["pages"] = content["pages"]
                    record["tables"] = content["tables"]
                    record["items"] = content["items"]
                    record["image_refs"] = content["image_refs"]
                    record["ocr_model"] = page_progress["ocr_model"]
                    record["processing_time_seconds"] = page_progress["processing_time_seconds"]
                    record["status"] = "failed" if (
                        page_progress["failed_pages"] or page_progress["pending_pages"]
                    ) else "extraction_completed"
                    doc.document_type = record.get("document_type", "")
                    doc.invoice_number = record.get("invoice_number", "")
                    doc.source_pages = record.get("source_pages", "")
                    _store_fields(db, doc, record)
                    records_by_doc[doc.id] = record

                if page_progress["failed_pages"] or page_progress["pending_pages"]:
                    failure_details = [
                        f"page {entry['page']}: {entry['error']}"
                        for entry in page_progress["failed_page_details"]
                    ]
                    if page_progress["pending_pages"]:
                        failure_details.append(
                            f"pending pages {page_progress['pending_pages']}"
                        )
                    doc.status = "failed"
                    doc.error_message = (
                        f"OCR incomplete ({page_progress['successful_pages']}/"
                        f"{page_progress['total_pages']} successful pages): "
                        + "; ".join(failure_details)
                    )
                    db.commit()
                    add_log(
                        db, "ERROR", "doc_pages_incomplete",
                        f"{doc.original_filename}: {doc.error_message}",
                    )
                    continue

                if not record:
                    raise RuntimeError("OCR extraction returned no pages")
                doc.status = (
                    "needs_review"
                    if "Needs Review" in (doc.document_type or "")
                    else "processed"
                )
                doc.error_message = ""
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

        # Build a report record for every uploaded document, including failures.
        records = []
        for doc in docs:
            record = records_by_doc.get(doc.id)
            if record:
                report_record = dict(record)
                report_record["document_id"] = doc.id
                report_record["status"] = doc.status
                report_record["error_message"] = doc.error_message or ""
                records.append(report_record)
            elif doc.fields:
                report_record = es.record_from_doc(doc)
                report_record.update({
                    "role": doc.role,
                    "status": doc.status,
                    "error_message": doc.error_message or "",
                })
                records.append(report_record)
            else:
                progress = page_progress_by_doc.get(doc.id, {})
                fallback_folder = Path(doc.ocr_folder) if doc.ocr_folder else (
                    config.OCR_OUTPUT_DIR
                    / f"batch_{batch.id}"
                    / f"doc_{doc.id}_{Path(doc.original_filename or 'doc').stem}"
                )
                content = read_document_content(fallback_folder)
                if content is None and fallback_folder.is_dir():
                    content = extract_document_content(
                        fallback_folder,
                        pdf_path=(
                            doc.stored_path
                            if doc.stored_path and Path(doc.stored_path).is_file()
                            else None
                        ),
                        expected_page_count=progress.get("total_pages", doc.page_count),
                    )
                content = content or {}
                records.append({
                    "document_id": doc.id,
                    "country": doc.country or batch.country,
                    "document_name": doc.original_filename,
                    "document_type": doc.document_type,
                    "role": doc.role,
                    "status": doc.status,
                    "error_message": doc.error_message or "",
                    "invoice_number": "",
                    "invoice_date": "",
                    "invoice_value": "",
                    "currency": "",
                    "assessment_value": "",
                    "duty_amount": "",
                    "item_name": "",
                    "item_description": "",
                    "item_quantity": "",
                    "source_pages": "",
                    "page_count": progress.get("total_pages", doc.page_count or content.get("page_count", 0)),
                    "pages": content.get("pages", []),
                    "items": content.get("items", []),
                    "raw_text": content.get("complete_text", ""),
                    "ocr_model": progress.get(
                        "ocr_model",
                        f"PaddleOCR-VL {str(config.OCR_PIPELINE_VERSION).removeprefix('v')}",
                    ),
                })

        completed_docs = [d for d in docs if d.status in processed_statuses]
        item_comparisons = compare_item_rows([
            {
                "id": record.get("document_id", record.get("document_name", "")),
                "name": record.get("document_name", ""),
                "role": record.get("role", ""),
                "status": record.get("status", ""),
                "items": record.get("items", []),
            }
            for record in records
        ])
        missing_fields = sum(
            1 for doc in docs for field in doc.fields if field.status == "MISSING"
        )
        missing_fields += sum(
            len(item.get("missing_fields", []))
            for record in records
            for item in record.get("items", [])
            if item.get("row_type") == "item"
        )
        all_progress = []
        for doc in docs:
            progress = page_progress_by_doc.get(doc.id)
            if progress is None:
                folder = Path(doc.ocr_folder) if doc.ocr_folder else (
                    config.OCR_OUTPUT_DIR
                    / f"batch_{batch.id}"
                    / f"doc_{doc.id}_{Path(doc.original_filename or 'doc').stem}"
                )
                progress = ocr_service.inspect_ocr_progress(
                    doc.stored_path
                    if doc.stored_path and Path(doc.stored_path).is_file()
                    else None,
                    folder,
                    expected_page_count=doc.page_count,
                )
            all_progress.append(progress)
        all_pages_complete = all(
            progress["total_pages"] > 0
            and progress["failed_pages"] == 0
            and not progress["pending_pages"]
            for progress in all_progress
        )
        item_statuses = {
            row["status"] for row in item_comparisons["comparisons"]
        }
        scalar_statuses = {row["status"] for row in rows}
        summary = {
            "shipment_id": batch.name or invoice_number or f"Batch {batch.id}",
            "processing_status": (
                "Verification Completed"
                if docs and all_pages_complete and len(completed_docs) == len(docs)
                else "Failed"
            ),
            "verification_status": (
                "MISMATCH" if "MISMATCH" in scalar_statuses | item_statuses
                else "MANUAL REVIEW" if any(
                    status in {"MISSING", "NEEDS_REVIEW", "MANUAL_REVIEW", "NOT_AVAILABLE"}
                    for status in scalar_statuses | item_statuses
                )
                else "MATCH" if rows or item_comparisons["comparisons"] else "NOT AVAILABLE"
            ),
            "total_pages": sum(progress["total_pages"] for progress in all_progress),
            "successful_pages": sum(progress["successful_pages"] for progress in all_progress),
            "failed_pages": sum(progress["failed_pages"] for progress in all_progress),
            "processing_time_seconds": round(
                sum(progress["processing_time_seconds"] for progress in all_progress), 2
            ),
            "total_mismatches": (
                sum(row["status"] == "MISMATCH" for row in rows)
                + sum(row["status"] == "MISMATCH" for row in item_comparisons["comparisons"])
            ),
            "missing_fields": missing_fields,
        }

        report_error = ""
        report_path = ""
        try:
            report_path = excel_service.generate_report(
                records,
                rows,
                batch_id=batch.id,
                batch_name=batch.name or invoice_number or f"Batch {batch.id}",
                item_comparisons=item_comparisons,
                summary=summary,
            )
            db.add(
                Report(
                    batch_id=batch.id,
                    file_name=Path(report_path).name,
                    file_path=report_path,
                )
            )
            batch.excel_path = report_path
            db.commit()
        except Exception as exc:
            report_error = f"Excel report generation failed: {exc}"
            add_log(
                db, "ERROR", "report_failed",
                report_error, traceback.format_exc(),
            )

        failures = [
            f"{doc.original_filename}: {doc.error_message or 'processing failed'}"
            for doc in docs if doc.status == "failed"
        ]
        if report_error:
            failures.append(report_error)
        report_exists = bool(report_path and Path(report_path).is_file())
        batch.status = (
            "completed"
            if docs and not failures and all_pages_complete and report_exists
            else "failed"
        )
        batch.error_message = "; ".join(failures)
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
