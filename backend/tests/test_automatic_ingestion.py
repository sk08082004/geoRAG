import json
import logging
import shutil
from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from app import main
from app.api.routers import research
from app.api.routers import documents as documents_router
from app.models import DocumentVersion, IngestionJob
from app.services import (
    documents as documents_service,
    ingestion_pipeline,
    ingestion_runtime,
    llm_service,
    vector_ingestion,
)


DOCUMENT_ID = "a" * 32
VERSION_ID = "b" * 32
JOB_ID = "c" * 32


class FakeDB:
    def __init__(self, version=None, job=None):
        self.version = version
        self.job = job
        self.closed = False
        self.commit_count = 0
        self.rollback_count = 0

    def get(self, model, item_id):
        if model is IngestionJob and self.job and item_id == self.job.id:
            return self.job
        if model is DocumentVersion and self.version and item_id == self.version.id:
            return self.version
        return None

    def scalar(self, statement):
        sql = str(statement)
        if "ingestion_jobs" in sql:
            return self.job
        if "document_versions" in sql:
            return self.version
        if "document_chunks.id" in sql:
            return "existing-chunk"
        return None

    def scalars(self, statement):
        sql = str(statement)
        if "FROM document_versions" in sql:
            return SimpleNamespace(
                all=lambda: [self.version] if self.version else []
            )
        if "FROM ingestion_jobs" in sql:
            return SimpleNamespace(
                all=lambda: [self.job] if self.job else []
            )
        return SimpleNamespace(all=lambda: ["existing-chunk"])

    def execute(self, statement):
        if self.job and self.job.status in {"pending", "failed"}:
            if self.job.status == "failed":
                self.job.attempt_number += 1
            self.job.status = "processing"
            self.job.stage = "uploaded"
            self.job.error_message = None
            return SimpleNamespace(rowcount=1)
        return SimpleNamespace(rowcount=0)

    def add(self, item):
        self.job = item
        item.id = JOB_ID

    def commit(self):
        self.commit_count += 1

    def rollback(self):
        self.rollback_count += 1

    def refresh(self, item):
        pass

    def close(self):
        self.closed = True


def make_records(status="pending", stage="uploaded"):
    version = SimpleNamespace(
        id=VERSION_ID,
        document_id=DOCUMENT_ID,
        original_filename="report.pdf",
        title="Report",
        version_number=1,
        page_count=3,
        file_size_bytes=100,
        extracted_characters=1200,
        uploaded_at=datetime.now(timezone.utc),
        status=status,
        storage_path=f"documents/{DOCUMENT_ID}/original.pdf",
    )
    job = SimpleNamespace(
        id=JOB_ID,
        version_id=VERSION_ID,
        status=status,
        stage=stage,
        attempt_number=1,
        error_message=None,
        processing_metadata={},
        started_at=None,
        completed_at=None,
        created_at=datetime.now(timezone.utc),
    )
    return version, job


@pytest.fixture
def api_client(monkeypatch):
    main._active_ingestions.clear()
    monkeypatch.setattr(
        main,
        "_start_ingestion_reconciliation",
        lambda: None,
    )
    request_version, request_job = make_records()
    request_db = FakeDB(request_version, request_job)
    main.app.dependency_overrides[main.get_db] = lambda: request_db
    with TestClient(main.app) as client:
        yield client, request_db
    main.app.dependency_overrides.clear()
    main._active_ingestions.clear()


def test_localhost_and_loopback_frontend_origins_are_allowed(api_client):
    client, _ = api_client

    for origin in (
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ):
        response = client.options(
            "/api/health",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
            },
        )

        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin


def test_unconfigured_frontend_origin_is_not_allowed(api_client):
    client, _ = api_client
    response = client.options(
        "/api/health",
        headers={
            "Origin": "http://example.test:3000",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 400


def test_document_list_returns_bulk_loaded_ingestion_state(api_client, monkeypatch):
    client, db = api_client
    monkeypatch.setattr(
        documents_service,
        "list_documents",
        lambda: [{"id": DOCUMENT_ID, "version_id": VERSION_ID}],
    )

    response = client.get("/api/documents")

    assert response.status_code == 200
    assert response.json()["documents"] == [
        {
            "id": DOCUMENT_ID,
            "version_id": VERSION_ID,
            "status": "pending",
            "stage": "uploaded",
            "job_id": JOB_ID,
            "error_message": None,
        }
    ]


def patch_upload(monkeypatch, metadata):
    monkeypatch.setattr(documents_service, "calculate_sha256", lambda content: "hash")
    monkeypatch.setattr(documents_service, "find_duplicate_by_hash", lambda db, sha: None)
    monkeypatch.setattr(documents_service, "save_document", lambda **kwargs: metadata)


def raise_duplicate(**kwargs):
    raise main.DuplicateDocumentError("This exact PDF has already been uploaded.")


def generated_upload_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def generated_text_upload_pdf():
    output = BytesIO()
    document = canvas.Canvas(output)
    document.setTitle("Generated Upload Title")

    for page_number in range(1, 4):
        document.drawString(
            72,
            750,
            f"Generated text for page {page_number}.",
        )
        document.showPage()

    document.save()
    return output.getvalue()


def configure_document_save(monkeypatch, documents_dir):
    content = generated_upload_pdf()
    commits = []
    rollbacks = []
    version_record = SimpleNamespace(processing_metadata={})
    registration = {
        "document_id": DOCUMENT_ID,
        "version_id": VERSION_ID,
        "version_number": 1,
        "job_id": JOB_ID,
    }
    db = SimpleNamespace(
        bind=None,
        get=lambda *_args: version_record,
        commit=lambda: commits.append(True),
        rollback=lambda: rollbacks.append(True),
    )

    monkeypatch.setattr(
        documents_service,
        "DOCUMENTS_DIR",
        documents_dir,
    )
    monkeypatch.setattr(
        documents_service,
        "uuid4",
        lambda: SimpleNamespace(hex=DOCUMENT_ID),
    )
    monkeypatch.setattr(
        documents_service,
        "find_duplicate_by_hash",
        lambda *_args: None,
    )
    monkeypatch.setattr(
        documents_service,
        "find_latest_version_by_filename",
        lambda *_args: None,
    )
    monkeypatch.setattr(
        documents_service,
        "extract_metadata_candidates",
        lambda *_args: {},
    )
    monkeypatch.setattr(
        documents_service,
        "register_new_document",
        lambda **_kwargs: registration,
    )

    return db, content, commits, rollbacks


def test_upload_pdf_reader_closes_after_extracting_pages_and_title(
    monkeypatch,
):
    content = generated_text_upload_pdf()
    fallback_title = "fallback.pdf"
    with BytesIO(content) as baseline_stream:
        with PdfReader(baseline_stream, strict=False) as baseline_reader:
            expected_pages = [
                {
                    "page": index + 1,
                    "text": documents_service.clean_extracted_text(
                        page.extract_text()
                    ),
                }
                for index, page in enumerate(baseline_reader.pages)
            ]
            expected_title = (
                str(baseline_reader.metadata.title or fallback_title)
                if baseline_reader.metadata
                else fallback_title
            )

    readers = []
    streams = []
    reader_closes = []
    original_reader = documents_service.PdfReader
    original_close = PdfReader.close

    def tracked_reader(stream, **kwargs):
        reader = original_reader(stream, **kwargs)
        readers.append(reader)
        streams.append(stream)
        assert kwargs == {"strict": False}
        return reader

    def tracked_close(reader):
        reader_closes.append(reader)
        return original_close(reader)

    monkeypatch.setattr(documents_service, "PdfReader", tracked_reader)
    monkeypatch.setattr(PdfReader, "close", tracked_close)

    pages, title = documents_service._extract_uploaded_pdf(
        content,
        fallback_title,
    )

    assert pages == expected_pages
    assert title == expected_title == "Generated Upload Title"
    assert streams[0].closed
    assert readers[0] in reader_closes
    assert readers[0].flattened_pages == []


def test_upload_pdf_reader_and_buffer_close_when_page_extraction_fails(
    monkeypatch,
):
    content = generated_upload_pdf()
    streams = []
    readers = []

    class FailingPage:
        def extract_text(self):
            raise RuntimeError("simulated page extraction failure")

    class FailingReader:
        is_encrypted = False
        metadata = None
        pages = [FailingPage()]

        def __init__(self):
            self.closed = False

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.closed = True

    def tracked_reader(stream, **kwargs):
        assert kwargs == {"strict": False}
        streams.append(stream)
        reader = FailingReader()
        readers.append(reader)
        return reader

    monkeypatch.setattr(documents_service, "PdfReader", tracked_reader)

    with pytest.raises(
        RuntimeError,
        match="simulated page extraction failure",
    ):
        documents_service._extract_uploaded_pdf(content, "fallback.pdf")

    assert streams[0].closed
    assert readers[0].closed


def test_upload_directory_collision_preserves_existing_files(
    tmp_path,
    monkeypatch,
):
    existing_folder = tmp_path / DOCUMENT_ID
    existing_folder.mkdir()
    sentinel = existing_folder / "sentinel.txt"
    sentinel.write_text("keep existing data", encoding="utf-8")
    db, content, _commits, rollbacks = configure_document_save(
        monkeypatch,
        tmp_path,
    )

    with pytest.raises(FileExistsError):
        documents_service.save_document(
            db=db,
            filename="report.pdf",
            content=content,
        )

    assert sentinel.read_text(encoding="utf-8") == "keep existing data"
    assert sorted(path.name for path in existing_folder.iterdir()) == [
        "sentinel.txt"
    ]
    assert rollbacks == [True]


def test_upload_failure_removes_only_its_created_directory(
    tmp_path,
    monkeypatch,
):
    unrelated_folder = tmp_path / "unrelated"
    unrelated_folder.mkdir()
    sentinel = unrelated_folder / "sentinel.txt"
    sentinel.write_text("keep unrelated data", encoding="utf-8")
    db, content, _commits, rollbacks = configure_document_save(
        monkeypatch,
        tmp_path,
    )
    monkeypatch.setattr(
        documents_service,
        "register_new_document",
        lambda **_kwargs: (_ for _ in ()).throw(
            RuntimeError("simulated registration failure")
        ),
    )

    with pytest.raises(
        RuntimeError,
        match="simulated registration failure",
    ):
        documents_service.save_document(
            db=db,
            filename="report.pdf",
            content=content,
        )

    assert not (tmp_path / DOCUMENT_ID).exists()
    assert sentinel.read_text(encoding="utf-8") == "keep unrelated data"
    assert rollbacks == [True]


def test_upload_cleanup_failure_is_logged_without_masking_original_error(
    tmp_path,
    monkeypatch,
    caplog,
):
    db, content, _commits, rollbacks = configure_document_save(
        monkeypatch,
        tmp_path,
    )
    monkeypatch.setattr(
        documents_service,
        "register_new_document",
        lambda **_kwargs: (_ for _ in ()).throw(
            RuntimeError("original upload failure")
        ),
    )

    def fail_cleanup(_path):
        raise PermissionError("sensitive cleanup path")

    monkeypatch.setattr(shutil, "rmtree", fail_cleanup)
    caplog.set_level(
        logging.ERROR,
        logger=documents_service.logger.name,
    )

    with pytest.raises(RuntimeError, match="original upload failure"):
        documents_service.save_document(
            db=db,
            filename="report.pdf",
            content=content,
        )

    assert "cleanup_error_type=PermissionError" in caplog.text
    assert "sensitive cleanup path" not in caplog.text
    assert (tmp_path / DOCUMENT_ID).is_dir()
    assert rollbacks == [True]


def test_upload_success_persists_files_in_owned_directory(
    tmp_path,
    monkeypatch,
):
    db, content, commits, rollbacks = configure_document_save(
        monkeypatch,
        tmp_path,
    )

    result = documents_service.save_document(
        db=db,
        filename="report.pdf",
        content=content,
    )

    upload_folder = tmp_path / DOCUMENT_ID
    assert result["id"] == DOCUMENT_ID
    assert (upload_folder / "original.pdf").read_bytes() == content
    assert json.loads(
        (upload_folder / "pages.json").read_text(encoding="utf-8")
    )[0]["page"] == 1
    assert json.loads(
        (upload_folder / "metadata.json").read_text(encoding="utf-8")
    )["id"] == DOCUMENT_ID
    assert commits == [True]
    assert rollbacks == []


def test_new_upload_schedules_pipeline_in_fresh_session(api_client, monkeypatch):
    client, request_db = api_client
    metadata = {
        "id": DOCUMENT_ID,
        "filename": "report.pdf",
        "title": "Report",
        "page_count": 3,
        "size_bytes": 100,
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "extracted_characters": 1200,
        "version_id": VERSION_ID,
        "version_number": 1,
        "job_id": JOB_ID,
    }
    patch_upload(monkeypatch, metadata)

    background_version, background_job = make_records(status="processing")
    background_db = FakeDB(background_version, background_job)
    monkeypatch.setattr(ingestion_runtime, "SessionLocal", lambda: background_db)
    seen = []

    def run_pipeline(db, version_id, job_id):
        seen.append((db, version_id, job_id))
        db.job.status = "completed"
        db.version.status = "completed"

    monkeypatch.setattr(ingestion_runtime, "run_ingestion_pipeline", run_pipeline)

    response = client.post(
        "/api/documents/upload",
        files={"file": ("report.pdf", b"%PDF-test", "application/pdf")},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["id"] == DOCUMENT_ID
    assert payload["version_id"] == VERSION_ID
    assert payload["job_id"] == JOB_ID
    assert payload["status"] == "processing"
    assert payload["stage"] == "uploaded"
    assert seen == [(background_db, VERSION_ID, JOB_ID)]
    assert background_db is not request_db
    assert background_db.closed
    assert background_version.status == "completed"
    assert background_job.status == "completed"


def test_duplicate_completed_upload_reuses_state_without_scheduling(api_client, monkeypatch):
    client, db = api_client
    db.version.status = "completed"
    db.job.status = "completed"
    monkeypatch.setattr(documents_service, "calculate_sha256", lambda content: "hash")
    monkeypatch.setattr(documents_service, "find_duplicate_by_hash", lambda session, sha: db.version)
    monkeypatch.setattr(documents_service, "save_document", raise_duplicate)
    monkeypatch.setattr(documents_service, "get_document", lambda document_id: {})
    monkeypatch.setattr(ingestion_runtime, "run_ingestion_pipeline", lambda *args: pytest.fail("scheduled duplicate"))
    monkeypatch.setattr(ingestion_runtime, "SessionLocal", lambda: pytest.fail("opened background session"))

    response = client.post(
        "/api/documents/upload",
        files={"file": ("report.pdf", b"%PDF-test", "application/pdf")},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert response.json()["version_id"] == VERSION_ID


def test_failed_duplicate_schedules_safe_retry_with_existing_job(api_client, monkeypatch):
    client, db = api_client
    db.version.status = "failed"
    db.job.status = "failed"
    db.job.stage = "failed"
    db.job.error_message = "Qdrant timeout"
    monkeypatch.setattr(documents_service, "calculate_sha256", lambda content: "hash")
    monkeypatch.setattr(documents_service, "find_duplicate_by_hash", lambda session, sha: db.version)
    monkeypatch.setattr(documents_service, "save_document", raise_duplicate)
    monkeypatch.setattr(documents_service, "get_document", lambda document_id: {})
    background_version, background_job = make_records(status="processing")
    background_db = FakeDB(background_version, background_job)
    monkeypatch.setattr(ingestion_runtime, "SessionLocal", lambda: background_db)
    ran = []
    monkeypatch.setattr(
        ingestion_runtime,
        "run_ingestion_pipeline",
        lambda session, version_id, job_id: ran.append((session, version_id, job_id)),
    )

    response = client.post(
        "/api/documents/upload",
        files={"file": ("report.pdf", b"%PDF-test", "application/pdf")},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "processing"
    assert db.job.attempt_number == 2
    assert ran == [(background_db, VERSION_ID, JOB_ID)]
    assert background_db.closed


def test_initial_claim_commit_failure_rolls_back_and_clears_active(monkeypatch):
    version, job = make_records()
    db = FakeDB(version, job)
    db.commit = lambda: (_ for _ in ()).throw(
        RuntimeError("initial commit failed")
    )
    background_tasks = main.BackgroundTasks()

    with pytest.raises(RuntimeError, match="initial commit failed"):
        main._schedule_ingestion(
            background_tasks,
            db,
            VERSION_ID,
            job,
        )

    assert main._active_ingestions == set()
    assert db.rollback_count == 1
    assert job.status == "processing"
    assert version.status == "processing"
    assert background_tasks.tasks == []


def test_reconciliation_resumes_pending_jobs_once(monkeypatch):
    version, job = make_records()
    db = FakeDB(version, job)
    started = []
    db.scalars = lambda statement: SimpleNamespace(
        all=lambda: [job] if job.status == "pending" else []
    )

    class FakeThread:
        def __init__(self, *, target, args, daemon, name):
            self.target = target
            self.args = args
            self.daemon = daemon
            self.name = name

        def start(self):
            started.append((self.target, self.args))

    monkeypatch.setattr(ingestion_runtime, "SessionLocal", lambda: db)
    monkeypatch.setattr(ingestion_runtime, "Thread", FakeThread)

    first = main._reconcile_pending_ingestions()
    second = main._reconcile_pending_ingestions()

    assert first == {
        "inspected": 1,
        "resumed": 1,
        "skipped": 0,
        "failed": 0,
    }
    assert second == {
        "inspected": 0,
        "resumed": 0,
        "skipped": 0,
        "failed": 0,
    }
    assert started == [(main._run_background_ingestion, (VERSION_ID, JOB_ID))]
    main._active_ingestions.clear()


def test_reconciliation_excludes_completed_and_processing_jobs(monkeypatch):
    completed_version, completed_job = make_records(
        status="completed",
        stage="completed",
    )
    processing_version, processing_job = make_records(
        status="processing",
        stage="vector_indexing",
    )
    db = FakeDB(completed_version, completed_job)
    queries = []

    def pending_jobs(statement):
        queries.append(statement)
        return SimpleNamespace(all=lambda: [])

    db.scalars = pending_jobs
    monkeypatch.setattr(ingestion_runtime, "SessionLocal", lambda: db)

    result = main._reconcile_pending_ingestions()

    assert result == {
        "inspected": 0,
        "resumed": 0,
        "skipped": 0,
        "failed": 0,
    }
    assert len(queries) == 1
    assert "ingestion_jobs.status" in str(queries[0])
    assert queries[0].compile().params["status_1"] == "pending"
    assert processing_job.status == "processing"
    assert processing_version.status == "processing"


def test_reconciliation_handles_database_unavailability(monkeypatch):
    def unavailable():
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(ingestion_runtime, "SessionLocal", unavailable)

    result = main._reconcile_pending_ingestions()

    assert result == {
        "inspected": 0,
        "resumed": 0,
        "skipped": 0,
        "failed": 1,
    }


def test_pipeline_marks_success_and_failure_with_existing_chunks(monkeypatch):
    version, job = make_records(status="failed", stage="failed")
    db = FakeDB(version, job)
    monkeypatch.setattr(
        ingestion_pipeline,
        "ingest_version_chunks",
        lambda **kwargs: {"chunks_indexed": 1, "chunks_verified": 1},
    )

    result = ingestion_pipeline.run_ingestion_pipeline(db, VERSION_ID, JOB_ID)

    assert result["chunking"]["existing_chunks_reused"] == 1
    assert job.status == "completed"
    assert job.attempt_number == 2
    assert version.status == "completed"

    version, job = make_records(status="processing")
    db = FakeDB(version, job)
    monkeypatch.setattr(
        ingestion_pipeline,
        "ingest_version_chunks",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("verification failed")),
    )

    with pytest.raises(RuntimeError, match="verification failed"):
        ingestion_pipeline.run_ingestion_pipeline(db, VERSION_ID, JOB_ID)

    assert job.status == "failed"
    assert version.status == "failed"


def test_initial_pipeline_commit_failure_rolls_back_without_continuing(monkeypatch):
    version, job = make_records()
    db = FakeDB(version, job)
    db.commit = lambda: (_ for _ in ()).throw(
        RuntimeError("pipeline commit failed")
    )
    monkeypatch.setattr(
        ingestion_pipeline,
        "persist_chunks_for_version",
        lambda **kwargs: pytest.fail("chunking should not start"),
    )

    with pytest.raises(RuntimeError, match="pipeline commit failed"):
        ingestion_pipeline.run_ingestion_pipeline(
            db,
            VERSION_ID,
            JOB_ID,
        )

    assert job.status == "processing"
    assert version.status == "processing"
    assert db.rollback_count == 1



def test_vector_verification_requires_every_upserted_point(monkeypatch):
    version = SimpleNamespace(id=VERSION_ID, document_id=DOCUMENT_ID)
    chunk = SimpleNamespace(
        id="d" * 32,
        content="passage",
        chunk_index=0,
        start_page=1,
        end_page=1,
        metadata_json={},
    )

    db = FakeDB(version, None)

    monkeypatch.setattr(
        db,
        "scalars",
        lambda statement: SimpleNamespace(all=lambda: [chunk]),
    )

    # First ingestion: upsert succeeds, but verification finds no points.
    # Second ingestion: upsert and verification both succeed.
    responses = iter([
        {},
        {"result": {"points": []}},
        {},
        {"result": []},
        {},
        {"result": {"points": []}},
        {},
        {"result": {"points": []}},
        {},
        {"result": [{"id": "test-point"}]},
    ])

    monkeypatch.setattr(
        vector_ingestion,
        "qdrant_request",
        lambda *args, **kwargs: next(responses),
    )

    monkeypatch.setattr(
        vector_ingestion,
        "embed_texts",
        lambda texts: [[0.1] * 384],
    )

    with pytest.raises(
        RuntimeError,
        match="Qdrant vector verification failed",
    ):
        vector_ingestion.ingest_version_chunks(db, VERSION_ID)

    result = vector_ingestion.ingest_version_chunks(db, VERSION_ID)

    assert result["chunks_indexed"] == 1
    assert result["chunks_verified"] == 1


def test_complete_upload_ingest_search_and_answer_workflow(
    api_client,
    monkeypatch,
):
    client, request_db = api_client
    metadata = {
        "id": DOCUMENT_ID,
        "filename": "report.pdf",
        "title": "Report",
        "page_count": 1,
        "size_bytes": 100,
        "uploaded_at": "2026-01-01T00:00:00+00:00",
        "extracted_characters": 120,
        "version_id": VERSION_ID,
        "version_number": 1,
        "job_id": JOB_ID,
    }
    patch_upload(monkeypatch, metadata)

    background_version, background_job = make_records(status="processing")
    background_db = FakeDB(background_version, background_job)
    monkeypatch.setattr(ingestion_runtime, "SessionLocal", lambda: background_db)

    def run_pipeline(db, version_id, job_id):
        assert (db, version_id, job_id) == (
            background_db,
            VERSION_ID,
            JOB_ID,
        )
        db.version.status = "completed"
        db.job.status = "completed"
        request_db.version.status = "completed"
        request_db.job.status = "completed"

    monkeypatch.setattr(ingestion_runtime, "run_ingestion_pipeline", run_pipeline)

    upload_response = client.post(
        "/api/documents/upload",
        files={"file": ("report.pdf", b"%PDF-test", "application/pdf")},
    )
    assert upload_response.status_code == 201

    result = {
        "reranker_rank": 1,
        "reranker_provider": "rrf_fallback",
        "reranker_score": None,
        "rrf_score": 0.02,
        "semantic_score": 0.8,
        "keyword_score": 0.5,
        "semantic_rank": 1,
        "keyword_rank": 1,
        "matched_by": ["semantic", "keyword"],
        "document_id": DOCUMENT_ID,
        "version_id": VERSION_ID,
        "chunk_id": "chunk-1",
        "chunk_index": 0,
        "start_page": 1,
        "end_page": 1,
        "text": "The report concludes that policy A increased coverage.",
        "metadata": {},
    }
    monkeypatch.setattr(research, "hybrid_search", lambda **_kwargs: [result])
    request_db.execute = lambda _statement: SimpleNamespace(
        all=lambda: [(
            "chunk-1",
            DOCUMENT_ID,
            "Report",
            VERSION_ID,
            "report.pdf",
            1,
        )]
    )

    answer_calls = []

    def generate_answer(**kwargs):
        answer_calls.append(kwargs)
        return "Coverage increased under policy A [S1]."

    monkeypatch.setattr(
        research, "generate_grounded_answer",
        generate_answer,
    )

    search_response = client.post(
        "/api/search",
        json={"query": "What was the conclusion?", "limit": 5},
    )
    assert search_response.status_code == 200
    assert search_response.json()["results"][0]["chunk_id"] == "chunk-1"

    answer_response = client.post(
        "/api/ask",
        json={"query": "What was the conclusion?", "limit": 5},
    )
    assert answer_response.status_code == 200
    payload = answer_response.json()
    assert payload["answer"] == "Coverage increased under policy A [S1]."
    assert answer_calls[0]["evidence"][0]["document_title"] == "Report"
    assert payload["sources"][0]["page_url"].endswith(
        f"/versions/{VERSION_ID}/file#page=1"
    )


def test_focused_retrieval_rejects_processing_document(api_client, monkeypatch):
    client, db = api_client
    db.version.status = "processing"
    db.job.status = "processing"
    db.job.stage = "vector_indexing"
    monkeypatch.setattr(
        research, "hybrid_search",
        lambda **kwargs: pytest.fail("retrieval should not run"),
    )

    response = client.post(
        "/api/ask",
        json={"query": "What does this report say?", "document_id": DOCUMENT_ID},
    )

    assert response.status_code == 409
    assert "still vector_indexing" in response.json()["detail"]


def test_version_belonging_to_another_document_is_rejected(api_client):
    client, db = api_client
    db.version.status = "completed"
    db.job.status = "completed"

    response = client.post(
        "/api/ask",
        json={
            "query": "What is in this document?",
            "document_id": "d" * 32,
            "version_id": VERSION_ID,
        },
    )

    assert response.status_code == 400
    assert "does not belong" in response.json()["detail"]


def test_version_id_without_document_id_is_rejected(api_client):
    client, _ = api_client

    response = client.post(
        "/api/ask",
        json={
            "query": "What is in this document?",
            "version_id": VERSION_ID,
        },
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("provider", "score"),
    [("cohere", 0.91), ("rrf_fallback", None)],
)
def test_search_serializes_reranker_metadata(api_client, monkeypatch, provider, score):
    client, db = api_client
    db.version.status = "completed"
    db.job.status = "completed"
    result = {
        "reranker_rank": 1,
        "reranker_provider": provider,
        "rrf_score": 0.03,
        "semantic_score": 0.8,
        "keyword_score": 0.4,
        "semantic_rank": 1,
        "keyword_rank": 2,
        "matched_by": ["semantic", "keyword"],
        "document_id": DOCUMENT_ID,
        "version_id": VERSION_ID,
        "chunk_id": "chunk-1",
        "chunk_index": 0,
        "start_page": 1,
        "end_page": 2,
        "text": "Retrieved passage.",
        "metadata": {},
    }
    if score is not None:
        result["reranker_score"] = score
    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: [result])

    response = client.post(
        "/api/search",
        json={
            "query": "Explain this passage",
            "limit": 5,
            "document_id": DOCUMENT_ID,
            "version_id": VERSION_ID,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["retrieval_method"] == "hybrid_rrf"
    assert payload["results"][0]["reranker_provider"] == provider
    assert payload["results"][0]["reranker_score"] == score


def test_focused_empty_retrieval_does_not_fallback_to_global(
    api_client,
    monkeypatch,
):
    client, db = api_client
    db.version.status = "completed"
    db.job.status = "completed"

    calls = []

    def focused_search(**kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(research, "hybrid_search", focused_search)
    monkeypatch.setattr(
        research, "generate_grounded_answer",
        lambda **kwargs: "No evidence was found for this document.",
    )

    response = client.post(
        "/api/ask",
        json={
            "query": "Find a conclusion",
            "limit": 5,
            "document_id": DOCUMENT_ID,
            "version_id": VERSION_ID,
        },
    )

    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0]["document_id"] == DOCUMENT_ID
    assert calls[0]["version_id"] == VERSION_ID


def test_ask_returns_verified_source_metadata_and_page_urls(
    api_client,
    monkeypatch,
):
    client, db = api_client
    db.version.status = "completed"
    db.job.status = "completed"

    results = [
        {
            "chunk_id": "chunk-1",
            "document_id": DOCUMENT_ID,
            "version_id": VERSION_ID,
            "chunk_index": 3,
            "start_page": 12,
            "end_page": 14,
            "text": "The first document supports finding one.",
            "reranker_score": 0.9,
        },
        {
            "chunk_id": "chunk-2",
            "document_id": "d" * 32,
            "version_id": "e" * 32,
            "chunk_index": 7,
            "start_page": 20,
            "end_page": 21,
            "text": "The second document supports finding two.",
            "reranker_score": 0.8,
        },
    ]

    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: results)

    def execute(_statement):
        return SimpleNamespace(
            all=lambda: [
                (
                    "chunk-1",
                    DOCUMENT_ID,
                    "First report",
                    VERSION_ID,
                    "first.pdf",
                    1,
                ),
                (
                    "chunk-2",
                    "d" * 32,
                    "Second report",
                    "e" * 32,
                    "second.pdf",
                    2,
                ),
            ]
        )

    db.execute = execute

    def answer(**kwargs):
        evidence = kwargs["evidence"]
        assert evidence == [
            {**results[0], "document_title": "First report"},
            {**results[1], "document_title": "Second report"},
        ]
        assert len(evidence) == 2
        return "Finding one [S1]. Finding two [S2]."

    monkeypatch.setattr(research, "generate_grounded_answer", answer)

    response = client.post(
        "/api/ask",
        json={"query": "Compare both findings", "limit": 5},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_sources"] == 2
    assert [source["source_id"] for source in payload["sources"]] == [
        "S1",
        "S2",
    ]
    assert payload["sources"][0]["page_url"].endswith(
        "/versions/" + VERSION_ID + "/file#page=12"
    )
    assert payload["sources"][1]["page_url"].endswith(
        "/versions/" + ("e" * 32) + "/file#page=20"
    )


def test_ask_correlates_sanitized_citation_failure_log_without_api_changes(
    api_client,
    monkeypatch,
    caplog,
):
    client, db = api_client
    db.version.status = "completed"
    db.job.status = "completed"
    passage_text = "PRIVATE_PASSAGE_SENTINEL"
    raw_answer = "PRIVATE_MODEL_OUTPUT_SENTINEL has no citation."
    query = "PRIVATE_QUERY_SENTINEL"
    result = {
        "chunk_id": "chunk-1",
        "document_id": DOCUMENT_ID,
        "version_id": VERSION_ID,
        "chunk_index": 0,
        "start_page": 2,
        "end_page": 2,
        "text": passage_text,
    }
    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: [result])
    db.execute = lambda _statement: SimpleNamespace(
        all=lambda: [
            (
                "chunk-1",
                DOCUMENT_ID,
                "Report",
                VERSION_ID,
                "report.pdf",
                1,
            )
        ]
    )
    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(
        llm_service,
        "get_gemini_client",
        lambda: object(),
    )
    monkeypatch.setattr(
        llm_service,
        "generate_with_retry",
        lambda **kwargs: raw_answer,
    )
    caplog.set_level("INFO")

    response = client.post(
        "/api/ask",
        json={"query": query, "limit": 5},
    )

    fallback = (
        "I could not produce a citation-supported answer from the retrieved "
        "evidence. Please refine the question or provide additional evidence."
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["answer"] == fallback
    assert payload["sources"][0]["source_id"] == "S1"
    assert set(payload) == {
        "query",
        "answer",
        "total_sources",
        "retrieval_method",
        "llm_model",
        "sources",
    }

    validation_record = next(
        record
        for record in caplog.records
        if record.getMessage().startswith(
            "Citation validation rejected answer "
        )
    )
    validation = json.loads(
        validation_record.getMessage().split(
            "Citation validation rejected answer ",
            1,
        )[1]
    )
    shadow_record = next(
        record
        for record in caplog.records
        if record.getMessage().startswith(
            "Evidence relevance shadow evaluation "
        )
    )
    shadow = json.loads(
        shadow_record.getMessage().split(
            "Evidence relevance shadow evaluation ",
            1,
        )[1]
    )
    answer_route_record = next(
        record
        for record in caplog.records
        if record.getMessage().startswith(
            "Grounded answer generated request_id="
        )
    )

    assert validation["rejection_reason"] == "missing_citations"
    assert validation["citation_detected"] is False
    assert validation["request_id"] == shadow["request_id"]
    assert validation["request_id"] in answer_route_record.getMessage()
    assert raw_answer not in caplog.text
    assert passage_text not in caplog.text
    assert query not in caplog.text


def test_evidence_relevance_shadow_threshold_is_configurable(monkeypatch):
    monkeypatch.setenv("EVIDENCE_RELEVANCE_SHADOW_THRESHOLD", "0.25")

    assert main.Settings(_env_file=None).evidence_relevance_shadow_threshold == 0.25


@pytest.mark.parametrize(
    ("scores", "expected_decisions"),
    [
        ([0.11, 0.10, 0.09], [True, True, False]),
        ([0.09], [False]),
    ],
)
def test_ask_logs_cohere_shadow_decisions_without_filtering_evidence(
    api_client,
    monkeypatch,
    caplog,
    scores,
    expected_decisions,
):
    caplog.set_level("INFO", logger="uvicorn.error")
    monkeypatch.setattr(
        main.settings,
        "evidence_relevance_shadow_threshold",
        0.10,
    )
    client, db = api_client
    db.version.status = "completed"
    db.job.status = "completed"
    results = [
        {
            "chunk_id": f"chunk-{index}",
            "document_id": DOCUMENT_ID,
            "version_id": VERSION_ID,
            "text": f"Passage {index}",
            "reranker_provider": "cohere",
            "reranker_rank": index,
            "reranker_score": score,
        }
        for index, score in enumerate(scores, start=1)
    ]
    citation_rows = [
        (
            result["chunk_id"],
            DOCUMENT_ID,
            "Report",
            VERSION_ID,
            "report.pdf",
            1,
        )
        for result in results
    ]
    db.execute = lambda _statement: SimpleNamespace(
        all=lambda: citation_rows
    )
    captured_evidence = []

    def answer(**kwargs):
        captured_evidence.extend(kwargs["evidence"])
        return "Answer based on the provided evidence."

    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: results)
    monkeypatch.setattr(research, "generate_grounded_answer", answer)

    response = client.post(
        "/api/ask",
        json={"query": "private query text", "limit": 5},
    )

    assert response.status_code == 200
    assert captured_evidence == [
        {**result, "document_title": "Report"}
        for result in results
    ]
    diagnostic_record = next(
        record
        for record in caplog.records
        if record.getMessage().startswith(
            "Evidence relevance shadow evaluation "
        )
    )
    assert diagnostic_record.name == "uvicorn.error"
    diagnostic = json.loads(
        diagnostic_record.getMessage().split(" ", 4)[4]
    )
    assert len(diagnostic["request_id"]) == 32
    diagnostic_message = diagnostic_record.getMessage()
    assert "private query text" not in diagnostic_message
    assert all(
        result["text"] not in diagnostic_message
        for result in results
    )
    assert diagnostic["reranker_provider"] == "cohere"
    assert diagnostic["provenance_valid_candidate_count"] == len(results)
    assert diagnostic["threshold_pass_count"] == sum(expected_decisions)
    assert [
        candidate["passes_threshold"]
        for candidate in diagnostic["candidates"]
    ] == expected_decisions


def test_ask_skips_shadow_threshold_for_rrf_fallback(
    api_client,
    monkeypatch,
    caplog,
):
    caplog.set_level("INFO", logger="uvicorn.error")
    client, db = api_client
    db.version.status = "completed"
    db.job.status = "completed"
    results = [{
        "chunk_id": "chunk-1",
        "document_id": DOCUMENT_ID,
        "version_id": VERSION_ID,
        "text": "Fallback passage",
        "rrf_score": 0.001,
        "reranker_provider": "rrf_fallback",
        "reranker_rank": 1,
    }]
    db.execute = lambda _statement: SimpleNamespace(
        all=lambda: [
            (
                "chunk-1",
                DOCUMENT_ID,
                "Report",
                VERSION_ID,
                "report.pdf",
                1,
            )
        ]
    )
    captured_evidence = []
    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: results)
    monkeypatch.setattr(
        research, "generate_grounded_answer",
        lambda **kwargs: captured_evidence.extend(kwargs["evidence"]) or "Answer",
    )

    response = client.post(
        "/api/ask",
        json={"query": "Fallback query", "limit": 5},
    )

    assert response.status_code == 200
    assert captured_evidence == [
        {**results[0], "document_title": "Report"}
    ]
    diagnostic_record = next(
        record
        for record in caplog.records
        if record.getMessage().startswith(
            "Evidence relevance shadow evaluation "
        )
    )
    diagnostic = json.loads(
        diagnostic_record.getMessage().split(" ", 4)[4]
    )
    assert diagnostic["reranker_provider"] == "rrf_fallback"
    assert diagnostic["provenance_valid_candidate_count"] == 1
    assert diagnostic["threshold_pass_count"] is None
    assert diagnostic["evaluation_status"] == "skipped"
    assert diagnostic["skip_reason"] == "cohere_scores_unavailable"
    assert diagnostic["candidates"][0]["score"] is None
    assert diagnostic["candidates"][0]["passes_threshold"] is None


def test_ask_shadow_evaluation_excludes_provenance_invalid_candidates(
    api_client,
    monkeypatch,
    caplog,
):
    caplog.set_level("INFO", logger="uvicorn.error")
    monkeypatch.setattr(
        main.settings,
        "evidence_relevance_shadow_threshold",
        0.10,
    )
    client, db = api_client
    db.version.status = "completed"
    db.job.status = "completed"
    valid_result = {
        "chunk_id": "chunk-valid",
        "document_id": DOCUMENT_ID,
        "version_id": VERSION_ID,
        "text": "Verified passage",
        "reranker_provider": "cohere",
        "reranker_rank": 2,
        "reranker_score": 0.10,
    }
    results = [
        {
            **valid_result,
            "chunk_id": "chunk-invalid",
            "document_id": "wrong-document",
            "reranker_rank": 1,
            "reranker_score": 0.99,
        },
        valid_result,
    ]
    db.execute = lambda _statement: SimpleNamespace(
        all=lambda: [
            (
                "chunk-valid",
                DOCUMENT_ID,
                "Report",
                VERSION_ID,
                "report.pdf",
                1,
            )
        ]
    )
    captured_evidence = []
    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: results)
    monkeypatch.setattr(
        research, "generate_grounded_answer",
        lambda **kwargs: captured_evidence.extend(kwargs["evidence"]) or "Answer",
    )

    response = client.post(
        "/api/ask",
        json={"query": "Provenance query", "limit": 5},
    )

    assert response.status_code == 200
    assert captured_evidence == [
        {**valid_result, "document_title": "Report"}
    ]
    diagnostic_record = next(
        record
        for record in caplog.records
        if record.getMessage().startswith(
            "Evidence relevance shadow evaluation "
        )
    )
    diagnostic = json.loads(
        diagnostic_record.getMessage().split(" ", 4)[4]
    )
    assert diagnostic["provenance_valid_candidate_count"] == 1
    assert diagnostic["threshold_pass_count"] == 1
    assert diagnostic["candidates"] == [{
        "rank": 2,
        "score": 0.10,
        "passes_threshold": True,
    }]


def test_manual_ingestion_endpoint_still_runs_pipeline(monkeypatch):
    version, job = make_records()
    db = FakeDB(version, job)
    monkeypatch.setattr(
        documents_router,
        "run_ingestion_pipeline",
        lambda **kwargs: {
            "version_id": kwargs["version_id"],
            "job_id": kwargs["job_id"],
            "status": "completed",
        },
    )

    result = main.ingest_document(DOCUMENT_ID, db)

    assert result["status"] == "completed"
    assert main._active_ingestions == set()


def test_document_file_falls_back_to_legacy_original(monkeypatch, tmp_path):
    document_id = "d" * 32
    document_dir = tmp_path / document_id
    document_dir.mkdir()
    pdf_path = document_dir / "original.pdf"
    pdf_path.write_bytes(b"%PDF-legacy")

    class LegacyDB:
        def scalar(self, statement):
            return None

    monkeypatch.setattr(main, "DOCUMENTS_DIR", tmp_path)
    monkeypatch.setattr(
        main,
        "get_document",
        lambda item_id: {
            "id": item_id,
            "filename": "legacy.pdf",
        },
    )

    response = main.document_file(document_id, LegacyDB())

    assert response.path.resolve() == pdf_path.resolve()
    assert response.filename == "legacy.pdf"


def test_ingestion_status_endpoint_exposes_failure():
    version, job = make_records(status="failed", stage="failed")
    job.error_message = "Qdrant write timed out"
    db = FakeDB(version, job)

    result = main.ingestion_status(JOB_ID, db)

    assert result["status"] == "failed"
    assert result["stage"] == "failed"
    assert result["error_message"] == "Qdrant write timed out"
