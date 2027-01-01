
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DocumentChunk, DocumentVersion, IngestionJob
from app.services.documents import persist_chunks_for_version
from app.services.vector_ingestion import ingest_version_chunks

logger = logging.getLogger(__name__)

INGESTION_STALE_AFTER = timedelta(hours=2)


def recover_stale_ingestion(
    db: Session,
    job: IngestionJob,
    *,
    stale_after: timedelta = INGESTION_STALE_AFTER,
) -> bool:
    """Mark an ingestion abandoned by a terminated process as retryable."""
    if job.status != "processing":
        return False

    reference_time = job.started_at or job.created_at
    if reference_time is None:
        return False

    if reference_time.tzinfo is None:
        reference_time = reference_time.replace(tzinfo=timezone.utc)

    if datetime.now(timezone.utc) - reference_time < stale_after:
        return False

    version = db.get(DocumentVersion, job.version_id)
    job.status = "failed"
    job.stage = "failed"
    job.error_message = (
        "Ingestion was interrupted or abandoned by the application process."
    )
    job.completed_at = None
    if version is not None:
        version.status = "failed"

    db.commit()
    logger.warning(
        "Recovered stale ingestion job_id=%s version_id=%s "
        "last_activity=%s",
        job.id,
        job.version_id,
        reference_time.isoformat(),
    )
    return True


def run_ingestion_pipeline(
    db: Session,
    version_id: str,
    job_id: str,
) -> dict:
    """
    Coordinate PostgreSQL chunk persistence and Qdrant indexing.

    Existing chunks are reused during retries.
    Qdrant indexing uses deterministic point IDs.
    """

    # 1. Validate the document version.
    version = db.get(DocumentVersion, version_id)

    if version is None:
        raise ValueError("Document version not found.")

    # 2. Validate the ingestion job.
    job = db.get(IngestionJob, job_id)

    if job is None:
        raise ValueError("Ingestion job not found.")

    if job.version_id != version_id:
        raise ValueError(
            "Ingestion job does not belong to this document version."
        )

    # 3. Update retry information.
    try:
        if job.status == "failed":
            job.attempt_number += 1

        job.status = "processing"
        job.stage = "chunking"
        job.error_message = None
        job.completed_at = None

        if job.started_at is None:
            job.started_at = datetime.now(timezone.utc)

        version.status = "processing"

        db.commit()
    except Exception:
        db.rollback()
        logger.exception(
            "Initial ingestion status commit failed "
            "version_id=%s job_id=%s",
            version_id,
            job_id,
        )
        raise

    logger.info(
        "Ingestion started version_id=%s job_id=%s attempt=%d",
        version_id,
        job_id,
        job.attempt_number,
    )

    try:
        # 4. Check whether chunks already exist.
        existing_chunk_id = db.scalar(
            select(DocumentChunk.id)
            .where(DocumentChunk.version_id == version_id)
            .limit(1)
        )

        if existing_chunk_id is None:
            # Generate and persist chunks if necessary.
            chunk_result = persist_chunks_for_version(
                db=db,
                version_id=version_id,
                job_id=job_id,
            )
        else:
            # Reuse existing PostgreSQL chunks.
            chunk_count = len(
                db.scalars(
                    select(DocumentChunk.id).where(
                        DocumentChunk.version_id == version_id
                    )
                ).all()
            )

            chunk_result = {
                "version_id": version_id,
                "chunks_created": 0,
                "existing_chunks_reused": chunk_count,
                "stage": "chunks_saved",
            }

        # 5. Mark the vector-indexing stage.
        job = db.get(IngestionJob, job_id)
        version = db.get(DocumentVersion, version_id)

        job.status = "processing"
        job.stage = "vector_indexing"

        db.commit()

        # 6. Generate embeddings and upload vectors.
        vector_result = ingest_version_chunks(
            db=db,
            version_id=version_id,
        )

        # 7. Mark the complete pipeline as successful.
        job = db.get(IngestionJob, job_id)
        version = db.get(DocumentVersion, version_id)

        job.status = "completed"
        job.stage = "completed"
        job.error_message = None
        job.completed_at = datetime.now(timezone.utc)

        job.processing_metadata = {
            **(job.processing_metadata or {}),
            "vector_indexing": vector_result,
        }

        version.status = "completed"

        db.commit()

        logger.info(
            "Ingestion completed version_id=%s job_id=%s chunks=%d vectors=%d",
            version_id,
            job_id,
            chunk_result.get("chunks_created", 0)
            + chunk_result.get("existing_chunks_reused", 0),
            vector_result["chunks_verified"],
        )
        return {
            "document_id": version.document_id,
            "version_id": version_id,
            "job_id": job_id,
            "chunking": chunk_result,
            "vector_indexing": vector_result,
            "status": "completed",
        }

    except Exception as exc:
        # 8. Record failure while preserving PostgreSQL chunks.
        db.rollback()

        job = db.get(IngestionJob, job_id)
        version = db.get(DocumentVersion, version_id)

        if job is not None:
            job.status = "failed"
            job.stage = "failed"
            job.error_message = str(exc)[:4000]
            job.completed_at = None

        if version is not None:
            version.status = "failed"

        try:
            db.commit()
        except Exception:
            db.rollback()

        logger.exception(
            "Ingestion failed version_id=%s job_id=%s",
            version_id,
            job_id,
        )
        raise
