from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile as StarletteUploadFile

from app import main
from app.models import DocumentVersion, IngestionJob
from app.services import documents as documents_service
from app.services import ingestion_runtime
from app.api.routers import documents as documents_router
from api_contract_fixtures import (
    ContractDB,
    DOCUMENT_ID,
    JOB_ID,
    JOB_ID_2,
    JOB_ID_2,
    VERSION_ID,
    contract_client,
    contract_environment,
    generated_pdf_bytes,
    job,
    metadata,
    version,
)
from test_automatic_ingestion import FakeDB, make_records


pytest_plugins = ["api_contract_fixtures"]


def set_db(db):
    main.app.dependency_overrides[main.get_db] = lambda: db


def upload_metadata():
    return {
        "id": DOCUMENT_ID,
        "filename": "report.pdf",
        "title": "Report",
        "page_count": 3,
        "size_bytes": 1234,
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "extracted_characters": 456,
        "version_id": VERSION_ID,
        "version_number": 1,
        "job_id": JOB_ID,
    }


def patch_new_upload(monkeypatch, metadata_value):
    monkeypatch.setattr(documents_service, "save_document", lambda **kwargs: metadata_value)
    monkeypatch.setattr(documents_service, "calculate_sha256", lambda content: "hash")


def raise_duplicate(**kwargs):
    raise main.DuplicateDocumentError(
        "This exact PDF has already been uploaded."
    )


def patch_duplicate(monkeypatch, existing_version):
    monkeypatch.setattr(documents_service, "calculate_sha256", lambda content: "hash")
    monkeypatch.setattr(documents_service, "find_duplicate_by_hash", lambda db, sha: existing_version)
    monkeypatch.setattr(documents_service, "save_document", raise_duplicate)
    monkeypatch.setattr(documents_service, "get_document", lambda document_id: {})


def contract_records(status="pending", stage="uploaded"):
    request_version, request_job = make_records(status=status, stage=stage)
    request_version.id = VERSION_ID
    request_version.document_id = DOCUMENT_ID
    request_job.id = JOB_ID
    request_job.version_id = VERSION_ID
    return request_version, request_job


def test_upload_missing_file_422(contract_client):
    response = contract_client.post("/api/documents/upload")

    assert response.status_code == 422
    assert response.json() == {
        "detail": [{
            "type": "missing",
            "loc": ["body", "file"],
            "msg": "Field required",
            "input": None,
        }]
    }


@pytest.mark.parametrize(
    ("content", "expected_detail"),
    [
        (b"", "The uploaded file is empty."),
        (b"x" * (main.MAX_FILE_SIZE + 1), "Maximum PDF size is 20 MB."),
        (b"not a pdf", "The uploaded file is not a valid PDF."),
    ],
)
def test_upload_validation_existing_400(
    contract_client,
    content,
    expected_detail,
):
    response = contract_client.post(
        "/api/documents/upload",
        files={"file": ("report.pdf", content, "application/pdf")},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": expected_detail}
    assert set(response.json()) == {"detail"}


def test_upload_valid_generated_pdf_success_exact_contract(
    contract_client,
    monkeypatch,
):
    value = upload_metadata()
    patch_new_upload(monkeypatch, value)
    request_version, request_job = contract_records(status="pending")
    request_db = ContractDB(
        get_results={
            ("job", JOB_ID): request_job,
            ("version", VERSION_ID): request_version,
        }
    )
    request_db.job = request_job
    request_db.version = request_version
    set_db(request_db)
    monkeypatch.setattr(
        ingestion_runtime,
        "run_ingestion_pipeline",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        ingestion_runtime,
        "SessionLocal",
        lambda: (_ for _ in ()).throw(
            RuntimeError("background session unavailable")
        ),
    )

    response = contract_client.post(
        "/api/documents/upload",
        files={
            "file": (
                "report.pdf",
                generated_pdf_bytes(),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 201
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {
        **value,
        "job_id": JOB_ID,
        "status": "processing",
        "stage": "uploaded",
        "error_message": None,
    }
    assert set(response.json()) == set(value) | {
        "job_id",
        "status",
        "stage",
        "error_message",
    }
    assert isinstance(response.json()["page_count"], int)
    assert isinstance(response.json()["size_bytes"], int)
    assert isinstance(response.json()["version_number"], int)
    assert response.json()["filename"] == "report.pdf"
    assert response.json()["version_id"] == VERSION_ID
    assert response.json()["error_message"] is None


def test_upload_completed_duplicate_exact_response_no_schedule(
    contract_client,
    monkeypatch,
):
    existing_version, existing_job = contract_records(
        status="completed",
        stage="completed",
    )
    existing_job.error_message = None
    patch_duplicate(monkeypatch, existing_version)
    db = ContractDB(
        scalar_result=existing_job,
        get_results={
            ("job", JOB_ID): existing_job,
            ("version", VERSION_ID): existing_version,
        },
    )
    db.job = existing_job
    db.version = existing_version
    set_db(db)
    monkeypatch.setattr(
        ingestion_runtime,
        "run_ingestion_pipeline",
        lambda *args, **kwargs: pytest.fail("completed duplicate scheduled"),
    )
    monkeypatch.setattr(
        ingestion_runtime,
        "SessionLocal",
        lambda: pytest.fail("completed duplicate opened background session"),
    )

    response = contract_client.post(
        "/api/documents/upload",
        files={"file": ("report.pdf", b"%PDF-test", "application/pdf")},
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": DOCUMENT_ID,
        "filename": "report.pdf",
        "title": "report.pdf",
        "page_count": 3,
        "size_bytes": 100,
        "uploaded_at": existing_version.uploaded_at.isoformat(),
        "extracted_characters": 1200,
        "version_id": VERSION_ID,
        "version_number": 1,
        "job_id": JOB_ID,
        "status": "completed",
        "stage": "completed",
        "error_message": None,
    }
    assert main._active_ingestions == set()


@pytest.mark.parametrize(
    ("request_status", "expected_status", "expected_attempt"),
    [
        ("pending", "processing", 1),
        ("failed", "processing", 2),
    ],
)
def test_upload_duplicate_pending_and_failed_schedule_retry(
    contract_client,
    monkeypatch,
    request_status,
    expected_status,
    expected_attempt,
):
    existing_version, existing_job = contract_records(status=request_status)
    existing_job.stage = "uploaded" if request_status == "pending" else "failed"
    existing_job.error_message = None if request_status == "pending" else "retry"
    patch_duplicate(monkeypatch, existing_version)
    db = ContractDB(
        scalar_result=existing_job,
        get_results={
            ("job", JOB_ID): existing_job,
            ("version", VERSION_ID): existing_version,
        },
    )
    db.job = existing_job
    db.version = existing_version
    set_db(db)
    background_version, background_job = make_records(status="processing")
    background_db = FakeDB(background_version, background_job)
    monkeypatch.setattr(ingestion_runtime, "SessionLocal", lambda: background_db)
    seen = []
    monkeypatch.setattr(
        ingestion_runtime,
        "run_ingestion_pipeline",
        lambda session, version_id, job_id: seen.append(
            (session, version_id, job_id)
        ),
    )

    response = contract_client.post(
        "/api/documents/upload",
        files={"file": ("report.pdf", b"%PDF-test", "application/pdf")},
    )

    assert response.status_code == 200
    assert response.json()["status"] == expected_status
    assert response.json()["stage"] == "uploaded"
    assert response.json()["job_id"] == JOB_ID
    assert response.json()["error_message"] is None
    assert existing_job.attempt_number == expected_attempt
    assert seen == [(background_db, VERSION_ID, JOB_ID)]
    assert background_db.closed
    assert main._active_ingestions == set()


def test_upload_save_failure_http_500_and_request_file_closed(
    contract_client,
    monkeypatch,
):
    closed = []
    original_close = StarletteUploadFile.close

    async def close(upload):
        closed.append(True)
        await original_close(upload)

    monkeypatch.setattr(StarletteUploadFile, "close", close)
    monkeypatch.setattr(
        documents_service,
        "save_document",
        lambda **kwargs: (_ for _ in ()).throw(
            RuntimeError("save failed")
        ),
    )
    set_db(ContractDB())

    response = contract_client.post(
        "/api/documents/upload",
        files={"file": ("report.pdf", b"%PDF-test", "application/pdf")},
    )

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert closed
    assert all(closed)


def test_upload_actual_save_failure_rolls_back_and_cleans_directory(
    contract_client,
    contract_environment,
    monkeypatch,
):
    data_dir, documents_dir = contract_environment
    db = ContractDB()
    set_db(db)
    monkeypatch.setattr(documents_service, "find_duplicate_by_hash", lambda *_args: None)
    monkeypatch.setattr(documents_service, "find_latest_version_by_filename", lambda *_args: None)
    monkeypatch.setattr(documents_service, "extract_metadata_candidates", lambda *_args: {})

    def fail_registration(**kwargs):
        raise RuntimeError("registration failed")

    monkeypatch.setattr(documents_service, "register_new_document", fail_registration)

    response = contract_client.post(
        "/api/documents/upload",
        files={
            "file": (
                "report.pdf",
                generated_pdf_bytes(),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert db.rollback_count == 1
    assert list(documents_dir.iterdir()) == []


def test_upload_scheduling_failure_http_500(
    contract_client,
    monkeypatch,
):
    value = upload_metadata()
    patch_new_upload(monkeypatch, value)
    request_version, request_job = contract_records(status="pending")
    db = ContractDB(
        get_results={
            ("job", JOB_ID): request_job,
            ("version", VERSION_ID): request_version,
        }
    )
    set_db(db)
    db.job = request_job
    db.version = request_version

    def fail_add_task(*args, **kwargs):
        raise RuntimeError("scheduling failed")

    monkeypatch.setattr(main.BackgroundTasks, "add_task", fail_add_task)

    response = contract_client.post(
        "/api/documents/upload",
        files={"file": ("report.pdf", b"%PDF-test", "application/pdf")},
    )

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert main._active_ingestions == set()


def test_manual_ingestion_success_exact_response_and_sync_cleanup(
    contract_client,
    monkeypatch,
):
    request_version, request_job = contract_records(status="pending")
    db = ContractDB(
        scalar_results=[request_version, request_job],
    )
    set_db(db)
    calls = []

    def pipeline(**kwargs):
        calls.append(kwargs)
        assert kwargs["db"] is db
        return {
            "version_id": VERSION_ID,
            "job_id": JOB_ID,
            "status": "completed",
            "chunking": {"chunks_indexed": 1},
        }

    monkeypatch.setattr(documents_router, "run_ingestion_pipeline", pipeline)

    response = contract_client.post(
        f"/api/documents/{DOCUMENT_ID}/ingest"
    )

    assert response.status_code == 200
    assert response.json() == {
        "version_id": VERSION_ID,
        "job_id": JOB_ID,
        "status": "completed",
        "chunking": {"chunks_indexed": 1},
    }
    assert calls == [{
        "db": db,
        "version_id": VERSION_ID,
        "job_id": JOB_ID,
    }]
    assert main._active_ingestions == set()


@pytest.mark.parametrize(
    ("scalar_results", "expected_status", "expected_detail"),
    [
        ([None], 404, "Document version not found."),
        ([version(VERSION_ID, DOCUMENT_ID), None], 404, "Ingestion job not found."),
    ],
)
def test_manual_ingestion_missing_version_or_job(
    contract_client,
    scalar_results,
    expected_status,
    expected_detail,
):
    set_db(ContractDB(scalar_results=scalar_results))
    response = contract_client.post(
        f"/api/documents/{DOCUMENT_ID}/ingest"
    )

    assert response.status_code == expected_status
    assert response.json() == {"detail": expected_detail}


def test_manual_ingestion_already_active_409(contract_client):
    request_version, request_job = contract_records(status="pending")
    set_db(ContractDB(scalar_results=[request_version, request_job]))
    main._active_ingestions.add(VERSION_ID)

    response = contract_client.post(
        f"/api/documents/{DOCUMENT_ID}/ingest"
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Ingestion is already running for this document version."
    }
    assert main._active_ingestions == {VERSION_ID}
    main._active_ingestions.clear()


@pytest.mark.parametrize(
    ("pipeline_error", "expected_status", "expected_detail"),
    [
        (ValueError("validation failed"), 400, "validation failed"),
        (
            RuntimeError("pipeline failed"),
            500,
            "Document ingestion failed. Check the backend logs and ingestion job.",
        ),
    ],
)
def test_manual_ingestion_validation_and_exception_contract(
    contract_client,
    monkeypatch,
    pipeline_error,
    expected_status,
    expected_detail,
):
    request_version, request_job = contract_records(status="pending")
    set_db(ContractDB(scalar_results=[request_version, request_job]))

    def fail(**kwargs):
        raise pipeline_error

    monkeypatch.setattr(documents_router, "run_ingestion_pipeline", fail)
    response = contract_client.post(
        f"/api/documents/{DOCUMENT_ID}/ingest"
    )

    assert response.status_code == expected_status
    assert response.json() == {"detail": expected_detail}
    assert main._active_ingestions == set()


def test_background_ingestion_success_closes_session_and_clears_lock(monkeypatch):
    background_version, background_job = make_records(status="processing")
    background_db = FakeDB(background_version, background_job)
    monkeypatch.setattr(ingestion_runtime, "SessionLocal", lambda: background_db)
    seen = []
    monkeypatch.setattr(
        ingestion_runtime,
        "run_ingestion_pipeline",
        lambda db, version_id, job_id: seen.append(
            (db, version_id, job_id)
        ),
    )
    main._active_ingestions.add(VERSION_ID)

    main._run_background_ingestion(VERSION_ID, JOB_ID)

    assert seen == [(background_db, VERSION_ID, JOB_ID)]
    assert background_db.closed
    assert main._active_ingestions == set()


def test_background_ingestion_failure_closes_session_and_clears_lock(monkeypatch):
    background_version, background_job = make_records(status="processing")
    background_db = FakeDB(background_version, background_job)
    monkeypatch.setattr(ingestion_runtime, "SessionLocal", lambda: background_db)

    def fail(*args):
        raise RuntimeError("pipeline failed")

    monkeypatch.setattr(ingestion_runtime, "run_ingestion_pipeline", fail)
    main._active_ingestions.add(VERSION_ID)

    main._run_background_ingestion(VERSION_ID, JOB_ID)

    assert background_db.closed
    assert main._active_ingestions == set()


def test_add_task_failure_releases_claim_preserves_exception_and_reschedules(
    monkeypatch,
):
    main._active_ingestions.clear()
    request_version, request_job = contract_records(status="pending")
    db = FakeDB(request_version, request_job)
    background_tasks = main.BackgroundTasks()
    other_version = "9" * 32
    main._active_ingestions.add(other_version)

    scheduling_error = RuntimeError("task scheduling failed")

    def fail_add_task(*args, **kwargs):
        raise scheduling_error

    monkeypatch.setattr(background_tasks, "add_task", fail_add_task)

    with pytest.raises(RuntimeError) as exc_info:
        main._schedule_ingestion(
            background_tasks,
            db,
            VERSION_ID,
            request_job,
        )

    assert exc_info.value is scheduling_error
    assert main._active_ingestions == {other_version}
    assert request_job.status == "processing"
    assert request_version.status == "processing"

    next_job = SimpleNamespace(
        id=JOB_ID_2,
        version_id=VERSION_ID,
        status="pending",
        stage="uploaded",
        error_message=None,
        attempt_number=1,
    )
    db.job = next_job
    next_tasks = main.BackgroundTasks()
    assert main._schedule_ingestion(
        next_tasks,
        db,
        VERSION_ID,
        next_job,
    )
    assert main._active_ingestions == {other_version, VERSION_ID}
    assert len(next_tasks.tasks) == 1
    assert next_tasks.tasks[0].args == (VERSION_ID, JOB_ID_2)
    main._active_ingestions.clear()
