
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Document,
    DocumentVersion,
    DocumentPage,
    DocumentChunk,
    IngestionJob,
)

from app.services.chunking import chunk_pages
from app.services.metadata import extract_metadata_candidates

import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from pypdf import PdfReader

from app.environment import load_environment

load_environment()

DATA_DIR = (
    Path(__file__).resolve().parents[3]
    / "others"
    / "backend"
    / "data"
)
DOCUMENTS_DIR = Path(
    os.getenv("DOCUMENTS_DIR") or str(DATA_DIR / "documents")
).expanduser()
MAX_FILE_SIZE = 20 * 1024 * 1024  # 20 MB
logger = logging.getLogger(__name__)


def clean_extracted_text(text: str | None) -> str:
    """Remove PostgreSQL-incompatible NUL characters only."""
    return (text or "").replace("\x00", "")


class DuplicateDocumentError(Exception):
    """Raised when an identical PDF already exists."""


def calculate_sha256(content: bytes) -> str:
    """
    Calculate a unique fingerprint for the uploaded file.

    SHA-256 produces a 64-character hexadecimal string.
    Identical files produce the same fingerprint.
    """
    return hashlib.sha256(content).hexdigest()


def _extract_uploaded_pdf(
    content: bytes,
    fallback_title: str,
) -> tuple[list[dict], str]:
    with BytesIO(content) as pdf_stream:
        with PdfReader(pdf_stream, strict=False) as reader:
            if reader.is_encrypted:
                raise ValueError(
                    "Password-protected PDFs are not supported yet."
                )

            pages = [
                {
                    "page": index + 1,
                    "text": clean_extracted_text(page.extract_text()),
                }
                for index, page in enumerate(reader.pages)
            ]

            if not pages:
                raise ValueError("The PDF contains no readable pages.")

            title = (
                str(reader.metadata.title or fallback_title)
                if reader.metadata
                else fallback_title
            )

    return pages, title


def find_duplicate_by_hash(
    db: Session,
    sha256: str,
) -> DocumentVersion | None:
    """
    Find an existing document version using its SHA-256 hash.

    Returns:
        DocumentVersion if a matching file exists.
        None if no matching file exists.
    """
    statement = select(DocumentVersion).where(
        DocumentVersion.sha256 == sha256
    )

    return db.scalar(statement)


def find_latest_version_by_filename(
    db: Session,
    filename: str,
) -> DocumentVersion | None:
    """Find the latest version of a document identified by its upload name."""
    statement = (
        select(DocumentVersion)
        .where(DocumentVersion.original_filename == filename)
        .order_by(DocumentVersion.version_number.desc())
        .limit(1)
    )
    return db.scalar(statement)


def acquire_document_name_lock(db: Session, filename: str) -> None:
    """Serialize same-name uploads across application processes."""
    bind = getattr(db, "bind", None)
    dialect = getattr(bind, "dialect", None)
    if dialect is None or dialect.name != "postgresql":
        return

    db.execute(
        select(
            func.pg_advisory_xact_lock(
                func.hashtext(filename)
            )
        )
    )


def register_new_document(
    db: Session,
    document_id: str,
    filename: str,
    title: str,
    sha256: str,
    storage_path: str,
    file_size_bytes: int,
    pages: list[dict],
    issuing_organization: str | None = None,
) -> dict:
    """
    Register a logical document, its first version,
    extracted pages, and an ingestion job.

    The caller controls the transaction.
    """

    # 1. Create the logical document.
    document = Document(
        id=document_id,
        title=title,
        issuing_organization=issuing_organization,
    )

    db.add(document)
    db.flush()

    # 2. Create its first version.
    version = DocumentVersion(
        document_id=document.id,
        version_number=1,
        original_filename=filename,
        sha256=sha256,
        storage_path=storage_path,
        file_size_bytes=file_size_bytes,
        page_count=len(pages),
        extracted_characters=sum(
            len(page["text"]) for page in pages
        ),
        status="pending",
    )

    db.add(version)
    db.flush()

    # 3. Save extracted page text.
    page_records = [
        DocumentPage(
            version_id=version.id,
            page_number=page["page"],
            content=page["text"],
            character_count=len(page["text"]),
        )
        for page in pages
    ]

    db.add_all(page_records)

    # 4. Create an ingestion job.
    job = IngestionJob(
        version_id=version.id,
        status="pending",
        stage="uploaded",
        attempt_number=1,
    )

    db.add(job)
    db.flush()

    return {
        "document_id": document.id,
        "version_id": version.id,
        "version_number": version.version_number,
        "page_count": len(pages),
        "job_id": job.id,
    }


def register_document_version(
    db: Session,
    existing_version: DocumentVersion,
    version_id: str,
    filename: str,
    sha256: str,
    storage_path: str,
    file_size_bytes: int,
    pages: list[dict],
) -> dict:
    """Register a changed upload as a new version of an existing document."""
    version = DocumentVersion(
        id=version_id,
        document_id=existing_version.document_id,
        version_number=existing_version.version_number + 1,
        original_filename=filename,
        sha256=sha256,
        storage_path=storage_path,
        file_size_bytes=file_size_bytes,
        page_count=len(pages),
        extracted_characters=sum(len(page["text"]) for page in pages),
        status="pending",
    )
    db.add(version)
    db.flush()

    db.add_all([
        DocumentPage(
            version_id=version.id,
            page_number=page["page"],
            content=page["text"],
            character_count=len(page["text"]),
        )
        for page in pages
    ])

    job = IngestionJob(
        version_id=version.id,
        status="pending",
        stage="uploaded",
        attempt_number=1,
    )
    db.add(job)
    db.flush()

    return {
        "document_id": version.document_id,
        "version_id": version.id,
        "version_number": version.version_number,
        "page_count": len(pages),
        "job_id": job.id,
    }


def save_document(
    db: Session,
    filename: str,
    content: bytes,
) -> dict:

    logger.info(
        "Document upload started filename=%s size_bytes=%d",
        filename,
        len(content),
    )

    # 1. Validate the upload.
    if not filename.lower().endswith(".pdf"):
        raise ValueError("Only PDF files are supported.")

    if not content:
        raise ValueError("The uploaded file is empty.")

    if len(content) > MAX_FILE_SIZE:
        raise ValueError("Maximum PDF size is 20 MB.")

    if not content.startswith(b"%PDF-"):
        raise ValueError("The uploaded file is not a valid PDF.")

    # 2. Calculate the file fingerprint.
    sha256 = calculate_sha256(content)

    # 3. Check PostgreSQL before saving the PDF.
    existing = find_duplicate_by_hash(db, sha256)

    if existing is not None:
        raise DuplicateDocumentError(
            "This exact PDF has already been uploaded."
        )

    # 4. Sanitize the filename.
    safe_name = re.sub(
        r"[^a-zA-Z0-9._-]",
        "_",
        Path(filename.replace("\\", "/")).name,
    )

    safe_name = safe_name[:120] or "document.pdf"
    acquire_document_name_lock(db, safe_name)

    # 5. Extract PDF text directly from memory.
    pages, title = _extract_uploaded_pdf(content, safe_name)

    # 6. Identify whether this is a new document or changed version.
    existing_version = find_latest_version_by_filename(db, safe_name)
    document_id = (
        existing_version.document_id
        if existing_version is not None
        else uuid4().hex
    )

    folder = None
    folder_created = False
    try:
        if existing_version is None:
            folder = DOCUMENTS_DIR / document_id
            pdf_path = folder / "original.pdf"
            storage_path = f"documents/{document_id}/original.pdf"
            folder.mkdir(parents=True, exist_ok=False)
        else:
            version_id = uuid4().hex
            folder = DOCUMENTS_DIR / document_id / "versions" / version_id
            pdf_path = folder / "original.pdf"
            storage_path = (
                f"documents/{document_id}/versions/{version_id}/original.pdf"
            )
            folder.mkdir(parents=True, exist_ok=False)

        folder_created = True

        # 7. Save the original PDF.
        pdf_path.write_bytes(content)

        # 8. Extract metadata candidates from the saved PDF.
        # Metadata extraction is best-effort: a metadata failure must not
        # discard an otherwise readable PDF upload.
        try:
            extracted_metadata = extract_metadata_candidates(
                str(pdf_path)
            )
            metadata_extraction_error = None

        except Exception as exc:
            extracted_metadata = {}

            metadata_extraction_error = {
                "status": "failed",
                "error_type": type(exc).__name__,
                "message": str(exc),
            }
            logger.warning(
                "PDF metadata extraction failed document_id=%s "
                "error_type=%s",
                document_id,
                type(exc).__name__,
            )

        # 9. Evaluate the extracted title.
        title_result = extracted_metadata.get(
            "document_title_candidate",
            {},
        )

        extracted_title = title_result.get("title")
        title_status = title_result.get("status")

        # Only use a title explicitly returned as a candidate
        # or extracted from embedded PDF metadata.
        if extracted_title and title_status == "candidate":
            title = extracted_title

        # 10. Evaluate the issuing organisation.
        issuer_result = extracted_metadata.get(
            "issuing_organization_candidate",
            {},
        )

        issuer_status = issuer_result.get("status")

        issuing_organization = (
            issuer_result.get("issuing_organization")
            if issuer_status == "candidate"
            else None
        )

        # 11. Prepare metadata provenance for PostgreSQL.
        # Exclude the large opening-text sample from JSONB.
        metadata_to_persist = {
            key: value
            for key, value in extracted_metadata.items()
            if key != "initial_text"
        }

        if metadata_extraction_error:
            metadata_to_persist["metadata_extraction_error"] = (
                metadata_extraction_error
            )

        # 12. Register the document, version, pages and job.
        if existing_version is None:
            registration = register_new_document(
                db=db,
                document_id=document_id,
                filename=safe_name,
                title=title,
                sha256=sha256,
                storage_path=storage_path,
                file_size_bytes=len(content),
                issuing_organization=issuing_organization,
                pages=pages,
            )
        else:
            registration = register_document_version(
                db=db,
                existing_version=existing_version,
                version_id=version_id,
                filename=safe_name,
                sha256=sha256,
                storage_path=storage_path,
                file_size_bytes=len(content),
                pages=pages,
            )

        # 13. Persist extraction provenance against this exact version.
        version_record = db.get(
            DocumentVersion,
            registration["version_id"],
        )

        if version_record is None:
            raise RuntimeError(
                "Registered document version could not be reloaded."
            )

        version_record.processing_metadata = {
            **(version_record.processing_metadata or {}),
            "metadata_extraction": metadata_to_persist,
            "metadata_extraction_status": (
                "completed"
                if extracted_metadata
                else "failed"
                if metadata_extraction_error
                else "empty"
            ),
        }

        # 14. Prepare the existing frontend-compatible metadata.
        metadata = {
            "id": document_id,
            "filename": safe_name,
            "title": title,
            "issuing_organization": issuing_organization,
            "page_count": len(pages),
            "size_bytes": len(content),
            "uploaded_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "extracted_characters": sum(
                len(page["text"]) for page in pages
            ),
            "version_id": registration["version_id"],
            "version_number": registration["version_number"],
            "job_id": registration["job_id"],
            "sha256": sha256,
        }

        # 15. Save local JSON files for existing frontend endpoints.
        (folder / "pages.json").write_text(
            json.dumps(
                pages,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        (folder / "metadata.json").write_text(
            json.dumps(
                metadata,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        # 16. Commit all PostgreSQL records together.
        db.commit()

        logger.info(
            "Document upload completed document_id=%s version_id=%s "
            "version_number=%d sha256=%s",
            document_id,
            registration["version_id"],
            registration["version_number"],
            sha256,
        )
        return metadata

    except Exception:
        logger.exception(
            "Document upload failed filename=%s sha256=%s",
            filename,
            sha256,
        )
        # Undo database changes if anything fails.
        db.rollback()

        # Remove only the directory created by this upload.
        import shutil

        if folder_created and folder is not None:
            try:
                shutil.rmtree(folder)
            except FileNotFoundError:
                pass
            except OSError as cleanup_error:
                logger.error(
                    "Document upload cleanup failed document_id=%s "
                    "cleanup_error_type=%s",
                    document_id,
                    type(cleanup_error).__name__,
                )

        raise


def list_documents() -> list[dict]:
    if not DOCUMENTS_DIR.exists():
        return []

    documents = []

    for metadata_path in DOCUMENTS_DIR.glob("*/metadata.json"):
        try:
            documents.append(
                json.loads(
                    metadata_path.read_text(encoding="utf-8")
                )
            )

        except (OSError, ValueError):
            continue

    return sorted(
        documents,
        key=lambda item: item["uploaded_at"],
        reverse=True,
    )


def get_document(document_id: str) -> dict | None:
    if not re.fullmatch(r"[a-f0-9]{32}", document_id):
        return None

    metadata_path = (
        DOCUMENTS_DIR / document_id / "metadata.json"
    )

    if not metadata_path.is_file():
        return None

    return json.loads(
        metadata_path.read_text(encoding="utf-8")
    )


def persist_chunks_for_version(
    db: Session,
    version_id: str,
    job_id: str,
) -> dict:
    """
    Generate and persist searchable chunks for one document version.

    Pages are retrieved from PostgreSQL.
    Chunks retain their original page references and metadata.
    """

    try:
        # 1. Verify that the document version exists.
        version = db.scalar(
            select(DocumentVersion).where(
                DocumentVersion.id == version_id
            )
        )

        if version is None:
            raise ValueError("Document version not found.")

        # 2. Verify that the ingestion job belongs to this version.
        job = db.scalar(
            select(IngestionJob).where(
                IngestionJob.id == job_id
            )
        )

        if job is None:
            raise ValueError("Ingestion job not found.")

        if job.version_id != version_id:
            raise ValueError(
                "Ingestion job does not belong to this document version."
            )

        # 3. Prevent accidental duplicate chunk insertion.
        existing_chunk_id = db.scalar(
            select(DocumentChunk.id)
            .where(
                DocumentChunk.version_id == version_id
            )
            .limit(1)
        )

        if existing_chunk_id is not None:
            raise ValueError(
                "Chunks already exist for this version. "
                "Skipping to prevent duplicate insertion."
            )

        # 4. Retrieve extracted pages in their original order.
        page_statement = (
            select(DocumentPage)
            .where(
                DocumentPage.version_id == version_id
            )
            .order_by(DocumentPage.page_number)
        )

        page_records = db.scalars(page_statement).all()

        if not page_records:
            raise ValueError(
                "No extracted pages found for this document version."
            )

        # 5. Convert database records into the input format
        # expected by chunk_pages().
        pages = [
            {
                "page": page.page_number,
                "text": page.content,
            }
            for page in page_records
        ]

        # 6. Update processing status.
        now = datetime.now(timezone.utc)

        job.status = "processing"
        job.stage = "chunking"

        if job.started_at is None:
            job.started_at = now

        version.status = "processing"

        db.flush()

        # 7. Generate chunks.
        chunks = chunk_pages(pages)

        if not chunks:
            raise ValueError(
                "Chunking produced no content. "
                "Check whether the PDF contains extractable text."
            )
        # 8. Convert generated chunks into database records.
        chunk_records = []

        for chunk in chunks:
            chunk_records.append(
                DocumentChunk(
                    version_id=version_id,
                    chunk_index=chunk["chunk_index"],
                    content=chunk["content"],
                    start_page=chunk["start_page"],
                    end_page=chunk["end_page"],
                    character_count=chunk["character_count"],
                    metadata_json=chunk["metadata"],
                )
            )

        # 9. Insert chunks in smaller batches to avoid database timeouts.
        BATCH_SIZE = 50

        for batch_start in range(0, len(chunk_records), BATCH_SIZE):
            batch = chunk_records[
                batch_start:batch_start + BATCH_SIZE
            ]

            db.add_all(batch)
            db.flush()

        # 10. Mark chunk persistence as completed.
        # Overall ingestion remains in progress until Qdrant indexing succeeds.
        job.status = "processing"
        job.stage = "chunks_saved"
        job.completed_at = None

        version.status = "processing"

        # 11. Commit all database changes together.
        db.commit()

        return {
            "version_id": version_id,
            "job_id": job_id,
            "pages_processed": len(page_records),
            "chunks_created": len(chunk_records),
            "status": job.status,
            "stage": job.stage,
        }

    except Exception:
        logger.exception(
            "Chunk persistence failed version_id=%s job_id=%s",
            version_id,
            job_id,
        )
        db.rollback()
        raise
