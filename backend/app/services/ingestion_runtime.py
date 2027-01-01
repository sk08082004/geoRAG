import logging
from datetime import datetime, timezone
from threading import Lock, Thread

from sqlalchemy import func, select, update

from app.database import SessionLocal
from app.models import DocumentVersion, IngestionJob
from app.services.ingestion_pipeline import (
    recover_stale_ingestion,
    run_ingestion_pipeline,
)


logger = logging.getLogger(__name__)
_ingestion_lock = Lock()
_active_ingestions: set[str] = set()


def _latest_ingestion_job(db, version_id: str) -> IngestionJob | None:
    job = db.scalar(
        select(IngestionJob)
        .where(IngestionJob.version_id == version_id)
        .order_by(IngestionJob.created_at.desc())
        .limit(1)
    )
    if job is not None:
        with _ingestion_lock:
            active = version_id in _active_ingestions
        if not active:
            recover_stale_ingestion(db, job)
    return job


def _claim_ingestion(db, version_id: str, job: IngestionJob) -> bool:
    with _ingestion_lock:
        if (
            version_id in _active_ingestions
            or job.status in {"processing", "completed"}
        ):
            return False

        _active_ingestions.add(version_id)
        try:
            claim = db.execute(
                update(IngestionJob)
                .where(
                    IngestionJob.id == job.id,
                    IngestionJob.status == job.status,
                )
                .values(
                    status="processing",
                    stage="uploaded",
                    error_message=None,
                    completed_at=None,
                    started_at=func.coalesce(
                        IngestionJob.started_at,
                        datetime.now(timezone.utc),
                    ),
                    attempt_number=IngestionJob.attempt_number
                    + (1 if job.status == "failed" else 0),
                )
            )
            if claim.rowcount != 1:
                db.rollback()
                db.refresh(job)
                _active_ingestions.discard(version_id)
                return False

            version = db.get(DocumentVersion, version_id)
            if version is None:
                raise RuntimeError(
                    "Document version not found while claiming ingestion."
                )
            version.status = "processing"
            db.commit()
        except Exception:
            db.rollback()
            _active_ingestions.discard(version_id)
            raise

        return True


def _schedule_ingestion(
    background_tasks,
    db,
    version_id: str,
    job: IngestionJob,
) -> bool:
    if not _claim_ingestion(db, version_id, job):
        return False

    try:
        background_tasks.add_task(
            _run_background_ingestion,
            version_id,
            job.id,
        )
    except Exception:
        with _ingestion_lock:
            _active_ingestions.discard(version_id)
        raise
    return True


def _run_background_ingestion(version_id: str, job_id: str) -> None:
    db = None
    try:
        db = SessionLocal()
        run_ingestion_pipeline(db, version_id, job_id)
    except Exception:
        logger.exception(
            "Background document ingestion failed for version_id=%s, job_id=%s",
            version_id,
            job_id,
        )
    finally:
        try:
            if db is not None:
                db.close()
        finally:
            with _ingestion_lock:
                _active_ingestions.discard(version_id)


def _reconcile_pending_ingestions() -> dict:
    db = None
    counts = {
        "inspected": 0,
        "resumed": 0,
        "skipped": 0,
        "failed": 0,
    }

    try:
        db = SessionLocal()
        jobs = db.scalars(
            select(IngestionJob)
            .where(IngestionJob.status == "pending")
            .order_by(IngestionJob.created_at)
        ).all()
        counts["inspected"] = len(jobs)

        for job in jobs:
            try:
                if _claim_ingestion(db, job.version_id, job):
                    try:
                        Thread(
                            target=_run_background_ingestion,
                            args=(job.version_id, job.id),
                            daemon=True,
                            name=f"ingestion-{job.id}",
                        ).start()
                    except Exception:
                        try:
                            db.rollback()
                            job.status = "failed"
                            job.stage = "failed"
                            job.error_message = (
                                "Ingestion task could not be scheduled."
                            )
                            job.completed_at = None
                            version = db.get(
                                DocumentVersion,
                                job.version_id,
                            )
                            if version is not None:
                                version.status = "failed"
                            db.commit()
                        except Exception:
                            db.rollback()
                            raise
                        finally:
                            with _ingestion_lock:
                                _active_ingestions.discard(job.version_id)
                        raise
                    counts["resumed"] += 1
                else:
                    counts["skipped"] += 1
            except Exception:
                counts["failed"] += 1
                logger.exception(
                    "Startup ingestion reconciliation failed "
                    "version_id=%s job_id=%s",
                    job.version_id,
                    job.id,
                )

    except Exception:
        counts["failed"] += 1
        logger.exception(
            "Startup ingestion reconciliation could not access the database."
        )
    finally:
        if db is not None:
            db.close()

    logger.info(
        "Startup ingestion reconciliation complete "
        "inspected=%d resumed=%d skipped=%d failed=%d",
        counts["inspected"],
        counts["resumed"],
        counts["skipped"],
        counts["failed"],
    )
    return counts


def _start_ingestion_reconciliation() -> None:
    try:
        Thread(
            target=_reconcile_pending_ingestions,
            daemon=True,
            name="ingestion-reconciliation",
        ).start()
    except Exception:
        logger.exception(
            "Startup ingestion reconciliation could not be scheduled."
        )
