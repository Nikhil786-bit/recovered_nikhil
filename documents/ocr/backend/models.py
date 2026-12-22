"""SQLAlchemy ORM models for Toyota Tsusho – AI-Based Document Verification."""

from datetime import datetime

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .database import Base


def _now():
    return datetime.now()


class Batch(Base):
    """One upload/processing group (e.g. Commercial Invoice + Bill of Export + Customs Doc)."""

    __tablename__ = "batches"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), default="")
    country = Column(String(100), default="")
    source = Column(String(50), default="upload")  # upload | legacy
    status = Column(String(30), default="uploaded")  # uploaded|processing|completed|failed
    total_documents = Column(Integer, default=0)
    processed_documents = Column(Integer, default=0)
    error_message = Column(Text, default="")
    excel_path = Column(String(500), default="")
    created_at = Column(DateTime, default=_now)
    completed_at = Column(DateTime, nullable=True)

    documents = relationship(
        "Document", back_populates="batch", cascade="all, delete-orphan"
    )
    comparisons = relationship(
        "Comparison", back_populates="batch", cascade="all, delete-orphan"
    )
    reports = relationship(
        "Report", back_populates="batch", cascade="all, delete-orphan"
    )


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=True, index=True)
    country = Column(String(100), default="")
    role = Column(String(50), default="other")  # commercial_invoice|bill_of_export|customs_document|other
    document_type = Column(String(100), default="")
    original_filename = Column(String(500), default="")
    stored_path = Column(String(1000), default="")
    ocr_folder = Column(String(1000), default="")
    status = Column(String(30), default="uploaded")  # uploaded|processing|processed|verified|discrepancy|failed
    page_count = Column(Integer, default=0)
    source_pages = Column(String(500), default="")
    invoice_number = Column(String(255), default="")
    error_message = Column(Text, default="")
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)

    batch = relationship("Batch", back_populates="documents")
    fields = relationship(
        "ExtractedField", back_populates="document", cascade="all, delete-orphan"
    )


class ExtractedField(Base):
    __tablename__ = "extracted_fields"
    __table_args__ = (
        UniqueConstraint("document_id", "field_name", name="uq_doc_field"),
    )

    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("documents.id"), index=True)
    field_name = Column(String(100), index=True)
    field_value = Column(Text, default="")
    status = Column(String(20), default="MISSING")  # FOUND | MISSING
    created_at = Column(DateTime, default=_now)

    document = relationship("Document", back_populates="fields")


class Comparison(Base):
    __tablename__ = "comparisons"

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), index=True)
    country = Column(String(100), default="")
    invoice_number = Column(String(255), default="")
    field_name = Column(String(100), index=True)
    status = Column(String(30), default="NOT_APPLICABLE")
    source_count = Column(Integer, default=0)
    values_json = Column(Text, default="[]")
    documents_json = Column(Text, default="[]")
    created_at = Column(DateTime, default=_now)

    batch = relationship("Batch", back_populates="comparisons")


class Report(Base):
    __tablename__ = "reports"

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=True, index=True)
    file_name = Column(String(500), default="")
    file_path = Column(String(1000), default="")
    created_at = Column(DateTime, default=_now)

    batch = relationship("Batch", back_populates="reports")


class SystemLog(Base):
    __tablename__ = "system_logs"

    id = Column(Integer, primary_key=True, index=True)
    level = Column(String(20), default="INFO")
    event = Column(String(100), default="")
    message = Column(Text, default="")
    details = Column(Text, default="")
    created_at = Column(DateTime, default=_now, index=True)


class Setting(Base):
    __tablename__ = "settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, default="")
    updated_at = Column(DateTime, default=_now, onupdate=_now)
