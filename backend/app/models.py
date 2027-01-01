
from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


# ============================================================
# 1. DOCUMENTS
# One logical publication, independent of its editions.
# ============================================================

class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=lambda: uuid4().hex,
    )

    title: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        index=True,
    )

    country: Mapped[str | None] = mapped_column(String(100))
    issuing_organization: Mapped[str | None] = mapped_column(String(255))
    document_type: Mapped[str | None] = mapped_column(String(100))
    subject: Mapped[str | None] = mapped_column(String(255))

    language: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="English",
        server_default=text("'English'"),
    )

    source_url: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )

    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DocumentVersion.version_number",
    )


# ============================================================
# 2. DOCUMENT VERSIONS
# Each uploaded edition has its own identity and checksum.
# ============================================================

class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=lambda: uuid4().hex,
    )

    document_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "documents.id",
            ondelete="CASCADE",
            name="fk_document_versions_document_id_documents",
        ),
        nullable=False,
        index=True,
    )

    version_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    original_filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    sha256: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
    )

    storage_path: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    file_size_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    page_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    extracted_characters: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    publication_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )

    processing_metadata: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )

    document: Mapped["Document"] = relationship(
        back_populates="versions",
    )

    pages: Mapped[list["DocumentPage"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    ingestion_jobs: Mapped[list["IngestionJob"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "version_number",
            name="uq_document_version_number",
        ),
        CheckConstraint(
            "version_number > 0",
            name="ck_version_number_positive",
        ),
        CheckConstraint(
            "file_size_bytes > 0",
            name="ck_file_size_positive",
        ),
        CheckConstraint(
            "page_count >= 0",
            name="ck_page_count_nonnegative",
        ),
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="ck_document_version_status",
        ),
        Index(
            "ix_document_versions_publication_date",
            "publication_date",
        ),
        Index(
            "ix_document_versions_status",
            "status",
        ),
    )


# ============================================================
# 3. DOCUMENT PAGES
# Extracted text with exact version and page provenance.
# ============================================================

class DocumentPage(Base):
    __tablename__ = "document_pages"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=lambda: uuid4().hex,
    )

    version_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "document_versions.id",
            ondelete="CASCADE",
            name="fk_document_pages_version_id_document_versions",
        ),
        nullable=False,
        index=True,
    )

    page_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    )

    character_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    version: Mapped["DocumentVersion"] = relationship(
        back_populates="pages",
    )

    __table_args__ = (
        UniqueConstraint(
            "version_id",
            "page_number",
            name="uq_version_page",
        ),
        CheckConstraint(
            "page_number > 0",
            name="ck_page_number_positive",
        ),
        CheckConstraint(
            "character_count >= 0",
            name="ck_page_character_count_nonnegative",
        ),
    )


# ============================================================
# 4. DOCUMENT CHUNKS
# Searchable passages linked to their original PDF pages.
# ============================================================

class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=lambda: uuid4().hex,
    )

    version_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "document_versions.id",
            ondelete="CASCADE",
            name="fk_document_chunks_version_id_document_versions",
        ),
        nullable=False,
        index=True,
    )

    chunk_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    start_page: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    end_page: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    character_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    metadata_json: Mapped[dict] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )

    version: Mapped["DocumentVersion"] = relationship(
        back_populates="chunks",
    )

    __table_args__ = (
        UniqueConstraint(
            "version_id",
            "chunk_index",
            name="uq_version_chunk",
        ),
        CheckConstraint(
            "chunk_index >= 0",
            name="ck_chunk_index_nonnegative",
        ),
        CheckConstraint(
            "start_page > 0 AND end_page >= start_page",
            name="ck_chunk_page_range",
        ),
        CheckConstraint(
            "character_count >= 0",
            name="ck_chunk_character_count_nonnegative",
        ),
        Index(
            "ix_document_chunks_page_range",
            "version_id",
            "start_page",
            "end_page",
        ),
    )


# ============================================================
# 5. INGESTION JOBS
# Tracks processing attempts and failures.
# ============================================================

class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"

    id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=lambda: uuid4().hex,
    )

    version_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "document_versions.id",
            ondelete="CASCADE",
            name="fk_ingestion_jobs_version_id_document_versions",
        ),
        nullable=False,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )

    stage: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="queued",
        server_default=text("'queued'"),
    )

    attempt_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )

    error_message: Mapped[str | None] = mapped_column(Text)

    processing_metadata: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )

    version: Mapped["DocumentVersion"] = relationship(
        back_populates="ingestion_jobs",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="ck_ingestion_job_status",
        ),
        CheckConstraint(
            "attempt_number > 0",
            name="ck_ingestion_attempt_positive",
        ),
        Index(
            "ix_ingestion_jobs_status_created",
            "status",
            "created_at",
        ),
    )
