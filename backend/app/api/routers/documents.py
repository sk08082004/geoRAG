import json
import logging
import re
import shutil
from pathlib import Path

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Document,
    DocumentChunk,
    DocumentVersion,
    IngestionJob,
)
from app.services import documents as documents_service
from app.services.ingestion_pipeline import run_ingestion_pipeline
from app.services import ingestion_runtime
from app.services.vector_ingestion import (
    delete_version_vectors,
    ingest_version_chunks,
)


router = APIRouter(tags=["documents"])
logger = logging.getLogger(__name__)


def _document_upload_metadata(db, version):
    metadata = documents_service.get_document(version.document_id) or {}
    document = db.get(Document, version.document_id)
    metadata.update({
        "id": version.document_id,
        "filename": version.original_filename,
        "title": document.title if document else version.original_filename,
        "page_count": version.page_count,
        "size_bytes": version.file_size_bytes,
        "uploaded_at": version.uploaded_at.isoformat(),
        "extracted_characters": version.extracted_characters,
        "version_id": version.id,
        "version_number": version.version_number,
    })
    return metadata


def _upload_response(metadata, job, scheduled):
    return {
        **metadata,
        "job_id": job.id,
        "status": (
            "processing"
            if scheduled or job.status == "processing"
            else job.status
        ),
        "stage": "uploaded" if scheduled else job.stage,
        "error_message": job.error_message,
    }


@router.get("/api/documents")
def documents(db: Session = Depends(get_db)):
    items = documents_service.list_documents()
    version_ids = [
        item["version_id"]
        for item in items
        if item.get("version_id")
    ]
    versions_by_id = {}
    latest_jobs = {}

    if version_ids:
        versions = db.scalars(
            select(DocumentVersion).where(
                DocumentVersion.id.in_(version_ids)
            )
        ).all()
        versions_by_id = {
            version.id: version
            for version in versions
        }

        jobs = db.scalars(
            select(IngestionJob)
            .where(IngestionJob.version_id.in_(version_ids))
            .order_by(IngestionJob.created_at.desc())
        ).all()
        for job in jobs:
            latest_jobs.setdefault(job.version_id, job)

    for item in items:
        version_id = item.get("version_id")
        if not version_id:
            continue
        job = latest_jobs.get(version_id)
        version = versions_by_id.get(version_id)
        item["status"] = version.status if version else "failed"
        item["stage"] = job.stage if job else item["status"]
        item["job_id"] = job.id if job else None
        item["error_message"] = job.error_message if job else None

    return {
        "documents": items,
    }


@router.post("/api/documents/upload", status_code=201)
async def upload_document(
    background_tasks: BackgroundTasks,
    response: Response,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    try:
        content = await file.read(documents_service.MAX_FILE_SIZE + 1)

        try:
            metadata = documents_service.save_document(
                db=db,
                filename=file.filename or "document.pdf",
                content=content,
            )
        except (
            documents_service.DuplicateDocumentError,
            IntegrityError,
        ):
            db.rollback()
            existing = documents_service.find_duplicate_by_hash(
                db,
                documents_service.calculate_sha256(content),
            )
            if existing is None:
                raise

            response.status_code = 200
            metadata = _document_upload_metadata(db, existing)
            job = ingestion_runtime._latest_ingestion_job(
                db,
                existing.id,
            )
            if job is None:
                raise RuntimeError(
                    "Duplicate document has no ingestion job."
                )
            scheduled = ingestion_runtime._schedule_ingestion(
                background_tasks,
                db,
                existing.id,
                job,
            )
            return _upload_response(metadata, job, scheduled)

        job = db.get(IngestionJob, metadata["job_id"])
        if job is None:
            raise RuntimeError("Uploaded document has no ingestion job.")

        scheduled = ingestion_runtime._schedule_ingestion(
            background_tasks,
            db,
            metadata["version_id"],
            job,
        )
        return _upload_response(metadata, job, scheduled)

    except documents_service.DuplicateDocumentError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception as exc:
        import logging

        logging.getLogger(__name__).exception(
            "Document upload failed filename=%s",
            file.filename or "unknown",
        )
        from pypdf.errors import PdfReadError

        if isinstance(exc, PdfReadError):
            raise HTTPException(
                status_code=400,
                detail="PDF could not be read.",
            )

        raise

    finally:
        await file.close()


@router.get("/api/ingestion/{job_id}", tags=["ingestion"])
def ingestion_status(
    job_id: str,
    db: Session = Depends(get_db),
):
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise HTTPException(
            status_code=404,
            detail="Ingestion job not found.",
        )

    version = db.get(DocumentVersion, job.version_id)
    return {
        "job_id": job.id,
        "document_id": version.document_id if version else None,
        "version_id": job.version_id,
        "status": job.status,
        "stage": job.stage,
        "error_message": job.error_message,
    }


@router.get("/api/documents/{document_id}")
def document_detail(document_id: str):
    document = documents_service.get_document(document_id)

    if document is None:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    return document


@router.delete("/api/documents/{document_id}")
def delete_document(
    document_id: str,
    db: Session = Depends(get_db),
):
    if not re.fullmatch(r"[a-f0-9]{32}", document_id):
        raise HTTPException(
            status_code=400,
            detail="Invalid document ID.",
        )

    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    versions = db.scalars(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document_id
        )
    ).all()
    version_ids = [version.id for version in versions]

    active_jobs = []
    if version_ids:
        active_jobs = db.scalars(
            select(IngestionJob).where(
                IngestionJob.version_id.in_(version_ids),
                IngestionJob.status.in_(("pending", "processing")),
            )
        ).all()

    with ingestion_runtime._ingestion_lock:
        active_ingestion = any(
            version_id in ingestion_runtime._active_ingestions
            for version_id in version_ids
        )

    if active_jobs or active_ingestion:
        raise HTTPException(
            status_code=409,
            detail=(
                "Document deletion is unavailable while ingestion "
                "is pending or running."
            ),
        )

    attempted_version_ids = []
    try:
        for version_id in version_ids:
            attempted_version_ids.append(version_id)
            delete_version_vectors(version_id)
    except Exception as exc:
        logger.exception(
            "Qdrant deletion failed document_id=%s attempted_version_ids=%s",
            document_id,
            attempted_version_ids,
        )
        db.rollback()
        recovery_errors = []
        for version_id in attempted_version_ids:
            try:
                chunk_exists = db.scalar(
                    select(DocumentChunk.id)
                    .where(DocumentChunk.version_id == version_id)
                    .limit(1)
                )
                if chunk_exists is not None:
                    ingest_version_chunks(db, version_id)
            except Exception:
                logger.exception(
                    "Qdrant recovery failed document_id=%s version_id=%s",
                    document_id,
                    version_id,
                )
                recovery_errors.append(version_id)

        detail = "Document deletion failed. Check backend logs."
        if recovery_errors:
            detail = (
                "Document deletion failed and vector recovery was incomplete. "
                "Check backend logs."
            )
        raise HTTPException(
            status_code=502,
            detail=detail,
        ) from exc

    try:
        db.delete(document)
        db.commit()
    except Exception as exc:
        logger.exception(
            "PostgreSQL deletion failed document_id=%s",
            document_id,
        )
        db.rollback()
        recovery_errors = []
        for version_id in version_ids:
            try:
                chunk_exists = db.scalar(
                    select(DocumentChunk.id)
                    .where(DocumentChunk.version_id == version_id)
                    .limit(1)
                )
                if chunk_exists is not None:
                    ingest_version_chunks(db, version_id)
            except Exception:
                logger.exception(
                    "Qdrant recovery failed document_id=%s version_id=%s",
                    document_id,
                    version_id,
                )
                recovery_errors.append(version_id)

        detail = "Document deletion failed. Check backend logs."
        if recovery_errors:
            detail = (
                "Document deletion failed and vector recovery was incomplete. "
                "Check backend logs."
            )
        raise HTTPException(
            status_code=502,
            detail=detail,
        ) from exc

    document_directory = (
        documents_service.DOCUMENTS_DIR / document_id
    )
    try:
        if document_directory.exists():
            shutil.rmtree(document_directory)
    except OSError:
        logger.exception(
            "Document storage cleanup failed document_id=%s",
            document_id,
        )

    return {
        "document_id": document_id,
        "deleted": True,
    }


def _document_file(
    document_id: str,
    db: Session,
    *,
    documents_dir,
    document_lookup,
):
    document = document_lookup(document_id)

    if document is None:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    version = db.scalar(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.version_number.desc())
        .limit(1)
    )

    data_directory = Path(documents_dir).parent.resolve()
    if version is not None:
        pdf_path = (data_directory / version.storage_path).resolve()
    else:
        pdf_path = (
            Path(documents_dir) / document_id / "original.pdf"
        ).resolve()

    try:
        pdf_path.relative_to(Path(documents_dir).resolve())
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid document storage path.",
        )

    if not pdf_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="PDF file not found.",
        )

    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        content_disposition_type="inline",
        filename=document["filename"],
    )


@router.get("/api/documents/{document_id}/file")
def document_file(
    document_id: str,
    db: Session = Depends(get_db),
):
    return _document_file(
        document_id,
        db,
        documents_dir=documents_service.DOCUMENTS_DIR,
        document_lookup=documents_service.get_document,
    )


@router.get(
    "/api/documents/{document_id}/versions/{version_id}/file"
)
def document_version_file(
    document_id: str,
    version_id: str,
    db: Session = Depends(get_db),
):
    version = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == document_id,
        )
    )

    if version is None:
        raise HTTPException(
            status_code=404,
            detail="Document version not found.",
        )

    data_directory = Path(
        documents_service.DOCUMENTS_DIR
    ).parent.resolve()
    pdf_path = (data_directory / version.storage_path).resolve()

    try:
        pdf_path.relative_to(
            Path(documents_service.DOCUMENTS_DIR).resolve()
        )
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid document storage path.",
        )

    if not pdf_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="PDF file not found for this document version.",
        )

    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        content_disposition_type="inline",
        filename=version.original_filename,
    )


@router.get("/api/documents/{document_id}/pages")
def document_pages(document_id: str):
    document = documents_service.get_document(document_id)

    if document is None:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    pages_path = (
        documents_service.DOCUMENTS_DIR
        / document_id
        / "pages.json"
    )

    if not pages_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Extracted pages not found.",
        )

    return {
        "document_id": document_id,
        "pages": json.loads(
            pages_path.read_text(encoding="utf-8")
        ),
    }


@router.post(
    "/api/documents/{document_id}/ingest",
    tags=["ingestion"],
)
def ingest_document(
    document_id: str,
    db: Session = Depends(get_db),
):
    version = db.scalar(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.version_number.desc())
        .limit(1)
    )

    if version is None:
        raise HTTPException(
            status_code=404,
            detail="Document version not found.",
        )

    job = db.scalar(
        select(IngestionJob)
        .where(IngestionJob.version_id == version.id)
        .order_by(IngestionJob.created_at.desc())
        .limit(1)
    )

    if job is None:
        raise HTTPException(
            status_code=404,
            detail="Ingestion job not found.",
        )

    with ingestion_runtime._ingestion_lock:
        if version.id in ingestion_runtime._active_ingestions:
            raise HTTPException(
                status_code=409,
                detail="Ingestion is already running for this document version.",
            )
        ingestion_runtime._active_ingestions.add(version.id)

    try:
        return run_ingestion_pipeline(
            db=db,
            version_id=version.id,
            job_id=job.id,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception as exc:
        import logging

        logging.getLogger(__name__).exception(
            "Document ingestion failed for document_id=%s, version_id=%s",
            document_id,
            version.id,
        )

        raise HTTPException(
            status_code=500,
            detail="Document ingestion failed. Check the backend logs and ingestion job.",
        ) from exc

    finally:
        with ingestion_runtime._ingestion_lock:
            ingestion_runtime._active_ingestions.discard(version.id)
