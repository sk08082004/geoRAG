import json
import shutil
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main
from app.models import Document, DocumentChunk, DocumentVersion, IngestionJob
from app.api.routers import documents as documents_router
from api_contract_fixtures import (
    ContractDB,
    DOCUMENT_ID,
    DOCUMENT_ID_2,
    DOCUMENT_ID_3,
    DOCUMENT_ID_4,
    JOB_ID,
    JOB_ID_2,
    JOB_ID_3,
    VERSION_ID,
    VERSION_ID_2,
    VERSION_ID_3,
    VERSION_ID_4,
    contract_client,
    contract_environment,
    generated_pdf_bytes,
    job,
    metadata,
    version,
    write_invalid_pages,
    write_metadata,
    write_pages,
    write_storage_pdf,
    write_legacy_pdf,
)


pytest_plugins = ["api_contract_fixtures"]


def set_db(db):
    main.app.dependency_overrides[main.get_db] = lambda: db


class DeleteDB:
    def __init__(
        self,
        document,
        versions,
        jobs=None,
        commit_error=None,
    ):
        self.document = document
        self.versions = versions
        self.jobs = jobs or []
        self.commit_error = commit_error
        self.deleted = []
        self.commits = 0
        self.rollbacks = 0

    def get(self, model, item_id):
        if model is Document and item_id == self.document.id:
            return self.document
        return None

    def scalars(self, statement):
        sql = str(statement)
        if "FROM document_versions" in sql:
            return SimpleNamespace(all=lambda: self.versions)
        if "FROM ingestion_jobs" in sql:
            return SimpleNamespace(all=lambda: self.jobs)
        return SimpleNamespace(all=lambda: [])

    def scalar(self, statement):
        if "document_chunks.id" in str(statement):
            return "chunk-1"
        return None

    def delete(self, item):
        self.deleted.append(item)

    def commit(self):
        self.commits += 1
        if self.commit_error is not None:
            raise self.commit_error

    def rollback(self):
        self.rollbacks += 1


def test_documents_empty_library(contract_client):
    set_db(ContractDB())
    response = contract_client.get("/api/documents")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"documents": []}
    assert set(response.json()) == {"documents"}


def test_delete_document_success_cleans_vectors_database_and_storage(
    contract_client,
    monkeypatch,
    tmp_path,
):
    document = SimpleNamespace(id=DOCUMENT_ID)
    versions = [SimpleNamespace(id=VERSION_ID), SimpleNamespace(id=VERSION_ID_2)]
    db = DeleteDB(document, versions)
    set_db(db)
    deleted_vectors = []
    monkeypatch.setattr(
        documents_router,
        "delete_version_vectors",
        lambda version_id: deleted_vectors.append(version_id),
    )
    monkeypatch.setattr(
        documents_router.documents_service,
        "DOCUMENTS_DIR",
        tmp_path,
    )
    storage_directory = tmp_path / DOCUMENT_ID
    storage_directory.mkdir()
    (storage_directory / "original.pdf").write_bytes(b"%PDF-test")

    response = contract_client.delete(f"/api/documents/{DOCUMENT_ID}")

    assert response.status_code == 200
    assert response.json() == {
        "document_id": DOCUMENT_ID,
        "deleted": True,
    }
    assert deleted_vectors == [VERSION_ID, VERSION_ID_2]
    assert db.deleted == [document]
    assert db.commits == 1
    assert not storage_directory.exists()


def test_delete_document_qdrant_failure_preserves_database(
    contract_client,
    monkeypatch,
):
    document = SimpleNamespace(id=DOCUMENT_ID)
    versions = [SimpleNamespace(id=VERSION_ID)]
    db = DeleteDB(document, versions)
    set_db(db)
    monkeypatch.setattr(
        documents_router,
        "delete_version_vectors",
        lambda version_id: (_ for _ in ()).throw(
            RuntimeError("Qdrant failed")
        ),
    )
    monkeypatch.setattr(
        documents_router,
        "ingest_version_chunks",
        lambda db, version_id: None,
    )

    response = contract_client.delete(f"/api/documents/{DOCUMENT_ID}")

    assert response.status_code == 502
    assert db.deleted == []
    assert db.commits == 0
    assert db.rollbacks == 1


def test_delete_document_active_ingestion_returns_conflict(
    contract_client,
):
    document = SimpleNamespace(id=DOCUMENT_ID)
    versions = [SimpleNamespace(id=VERSION_ID)]
    jobs = [SimpleNamespace(status="processing")]
    db = DeleteDB(document, versions, jobs=jobs)
    set_db(db)

    response = contract_client.delete(f"/api/documents/{DOCUMENT_ID}")

    assert response.status_code == 409
    assert db.deleted == []
    assert db.commits == 0


def test_delete_document_database_failure_recovers_vectors(
    contract_client,
    monkeypatch,
):
    document = SimpleNamespace(id=DOCUMENT_ID)
    versions = [SimpleNamespace(id=VERSION_ID)]
    db = DeleteDB(
        document,
        versions,
        commit_error=RuntimeError("DB commit failed"),
    )
    set_db(db)
    monkeypatch.setattr(
        documents_router,
        "delete_version_vectors",
        lambda version_id: None,
    )
    recovered = []
    monkeypatch.setattr(
        documents_router,
        "ingest_version_chunks",
        lambda db, version_id: recovered.append(version_id),
    )

    response = contract_client.delete(f"/api/documents/{DOCUMENT_ID}")

    assert response.status_code == 502
    assert db.deleted == [document]
    assert db.rollbacks == 1
    assert recovered == [VERSION_ID]


def test_documents_populated_exact_order_and_latest_job(contract_client, contract_environment):
    _, documents_dir = contract_environment
    newest = metadata(
        DOCUMENT_ID,
        uploaded_at="2025-04-01T00:00:00+00:00",
        version_id=VERSION_ID,
    )
    missing_version = metadata(
        DOCUMENT_ID_2,
        filename="missing-version.pdf",
        uploaded_at="2025-03-01T00:00:00+00:00",
        version_id=VERSION_ID_2,
    )
    missing_job = metadata(
        DOCUMENT_ID_3,
        filename="missing-job.pdf",
        uploaded_at="2025-02-01T00:00:00+00:00",
        version_id=VERSION_ID_3,
    )
    missing_version_no_id = metadata(
        DOCUMENT_ID_4,
        filename="no-version.pdf",
        uploaded_at="2025-01-01T00:00:00+00:00",
        version_id=None,
    )
    for item in (newest, missing_version, missing_job, missing_version_no_id):
        write_metadata(documents_dir, item["id"], item)

    old_job = job(
        JOB_ID,
        VERSION_ID,
        status="failed",
        stage="extracting",
        error_message="old error",
        created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
    )
    latest_job = job(
        JOB_ID_2,
        VERSION_ID,
        status="completed",
        stage="completed",
        error_message=None,
        created_at=datetime(2025, 2, 1, tzinfo=timezone.utc),
    )
    db = ContractDB(
        versions=[
            version(VERSION_ID, DOCUMENT_ID, status="completed"),
            version(VERSION_ID_3, DOCUMENT_ID_3, status="processing"),
        ],
        jobs=[latest_job, old_job],
    )
    set_db(db)

    response = contract_client.get("/api/documents")

    assert response.status_code == 200
    assert response.json()["documents"][0]["id"] == DOCUMENT_ID
    assert [item["id"] for item in response.json()["documents"]] == [
        DOCUMENT_ID,
        DOCUMENT_ID_2,
        DOCUMENT_ID_3,
        DOCUMENT_ID_4,
    ]
    items = {item["id"]: item for item in response.json()["documents"]}
    assert set(items[DOCUMENT_ID]) == set(newest) | {
        "status",
        "stage",
        "job_id",
        "error_message",
    }
    assert items[DOCUMENT_ID]["status"] == "completed"
    assert items[DOCUMENT_ID]["stage"] == "completed"
    assert items[DOCUMENT_ID]["job_id"] == JOB_ID_2
    assert items[DOCUMENT_ID]["error_message"] is None
    assert items[DOCUMENT_ID_2]["status"] == "failed"
    assert items[DOCUMENT_ID_2]["stage"] == "failed"
    assert items[DOCUMENT_ID_2]["job_id"] is None
    assert items[DOCUMENT_ID_2]["error_message"] is None
    assert items[DOCUMENT_ID_3]["status"] == "processing"
    assert items[DOCUMENT_ID_3]["stage"] == "processing"
    assert items[DOCUMENT_ID_3]["job_id"] is None
    assert items[DOCUMENT_ID_3]["error_message"] is None
    assert "status" not in items[DOCUMENT_ID_4]
    assert "stage" not in items[DOCUMENT_ID_4]
    assert "job_id" not in items[DOCUMENT_ID_4]
    assert "error_message" not in items[DOCUMENT_ID_4]


def test_ingestion_status_success_exact_contract(contract_client):
    db = ContractDB(
        get_results={
            ("job", JOB_ID): job(
                JOB_ID,
                VERSION_ID,
                status="completed",
                stage="completed",
                error_message=None,
            ),
            ("version", VERSION_ID): version(VERSION_ID, DOCUMENT_ID),
        }
    )
    set_db(db)

    response = contract_client.get(f"/api/ingestion/{JOB_ID}")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {
        "job_id": JOB_ID,
        "document_id": DOCUMENT_ID,
        "version_id": VERSION_ID,
        "status": "completed",
        "stage": "completed",
        "error_message": None,
    }
    assert set(response.json()) == {
        "job_id",
        "document_id",
        "version_id",
        "status",
        "stage",
        "error_message",
    }


def test_ingestion_status_null_document_and_error(contract_client):
    db = ContractDB(
        get_results={
            ("job", JOB_ID_2): job(
                JOB_ID_2,
                VERSION_ID_2,
                status="failed",
                stage="extracting",
                error_message=None,
            ),
        }
    )
    set_db(db)

    response = contract_client.get(f"/api/ingestion/{JOB_ID_2}")

    assert response.status_code == 200
    assert response.json()["document_id"] is None
    assert response.json()["error_message"] is None


def test_ingestion_status_missing_job(contract_client):
    set_db(ContractDB())
    response = contract_client.get(f"/api/ingestion/{JOB_ID_3}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Ingestion job not found."}
    assert set(response.json()) == {"detail"}


def test_document_detail_success_exact_contract(contract_client, contract_environment):
    _, documents_dir = contract_environment
    value = metadata(DOCUMENT_ID)
    write_metadata(documents_dir, DOCUMENT_ID, value)
    set_db(ContractDB())

    response = contract_client.get(f"/api/documents/{DOCUMENT_ID}")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == value
    assert set(response.json()) == set(value)
    assert isinstance(response.json()["page_count"], int)
    assert isinstance(response.json()["size_bytes"], int)
    assert isinstance(response.json()["version_number"], int)


def test_document_detail_missing(contract_client):
    set_db(ContractDB())
    response = contract_client.get(f"/api/documents/{DOCUMENT_ID}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Document not found."}


def test_document_file_latest_version_and_headers(contract_client, contract_environment):
    data_dir, documents_dir = contract_environment
    value = metadata(DOCUMENT_ID, filename="contract.pdf")
    write_metadata(documents_dir, DOCUMENT_ID, value)
    pdf = generated_pdf_bytes()
    storage_path = f"documents/{DOCUMENT_ID}/versions/{VERSION_ID}/original.pdf"
    write_storage_pdf(data_dir, storage_path, pdf)
    set_db(ContractDB(scalar_result=version(
        VERSION_ID,
        DOCUMENT_ID,
        original_filename="stored.pdf",
        storage_path=storage_path,
    )))

    response = contract_client.get(f"/api/documents/{DOCUMENT_ID}/file")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == 'inline; filename="contract.pdf"'
    assert response.content == pdf


def test_document_file_legacy_fallback(contract_client, contract_environment):
    _, documents_dir = contract_environment
    value = metadata(DOCUMENT_ID, filename="legacy.pdf")
    write_metadata(documents_dir, DOCUMENT_ID, value)
    pdf = generated_pdf_bytes()
    write_legacy_pdf(documents_dir, DOCUMENT_ID, pdf)
    set_db(ContractDB(scalar_result=None))

    response = contract_client.get(f"/api/documents/{DOCUMENT_ID}/file")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == 'inline; filename="legacy.pdf"'
    assert response.content == pdf


@pytest.mark.parametrize(
    ("path", "expected_status", "expected_detail"),
    [
        ("missing", 404, "Document not found."),
        ("missing-pdf", 404, "PDF file not found."),
        ("invalid-path", 400, "Invalid document storage path."),
    ],
)
def test_document_file_errors(
    contract_client,
    contract_environment,
    path,
    expected_status,
    expected_detail,
):
    _, documents_dir = contract_environment
    if path != "missing":
        write_metadata(documents_dir, DOCUMENT_ID, metadata(DOCUMENT_ID))
    if path == "missing-pdf":
        set_db(ContractDB(scalar_result=None))
    elif path == "invalid-path":
        set_db(ContractDB(scalar_result=version(
            VERSION_ID,
            DOCUMENT_ID,
            storage_path="../outside.pdf",
        )))
    else:
        set_db(ContractDB())

    response = contract_client.get(f"/api/documents/{DOCUMENT_ID}/file")

    assert response.status_code == expected_status
    assert response.json() == {"detail": expected_detail}


def test_document_version_file_correct_version_headers(contract_client, contract_environment):
    data_dir, documents_dir = contract_environment
    write_metadata(documents_dir, DOCUMENT_ID, metadata(DOCUMENT_ID))
    pdf = generated_pdf_bytes()
    storage_path = f"documents/{DOCUMENT_ID}/versions/{VERSION_ID}/original.pdf"
    write_storage_pdf(data_dir, storage_path, pdf)
    set_db(ContractDB(scalar_result=version(
        VERSION_ID,
        DOCUMENT_ID,
        original_filename="version.pdf",
        storage_path=storage_path,
    )))

    response = contract_client.get(
        f"/api/documents/{DOCUMENT_ID}/versions/{VERSION_ID}/file"
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == 'inline; filename="version.pdf"'
    assert response.content == pdf


@pytest.mark.parametrize(
    ("scenario", "expected_status", "expected_detail"),
    [
        ("mismatch", 404, "Document version not found."),
        ("missing-pdf", 404, "PDF file not found for this document version."),
        ("invalid-path", 400, "Invalid document storage path."),
    ],
)
def test_document_version_file_errors(
    contract_client,
    contract_environment,
    scenario,
    expected_status,
    expected_detail,
):
    data_dir, documents_dir = contract_environment
    write_metadata(documents_dir, DOCUMENT_ID, metadata(DOCUMENT_ID))
    if scenario == "mismatch":
        set_db(ContractDB(scalar_result=None))
    elif scenario == "missing-pdf":
        set_db(ContractDB(scalar_result=version(
            VERSION_ID,
            DOCUMENT_ID,
            storage_path=f"documents/{DOCUMENT_ID}/versions/{VERSION_ID}/missing.pdf",
        )))
    else:
        set_db(ContractDB(scalar_result=version(
            VERSION_ID,
            DOCUMENT_ID,
            storage_path="../outside.pdf",
        )))

    response = contract_client.get(
        f"/api/documents/{DOCUMENT_ID}/versions/{VERSION_ID}/file"
    )

    assert response.status_code == expected_status
    assert response.json() == {"detail": expected_detail}


def test_document_pages_success_exact_contract(contract_client, contract_environment):
    _, documents_dir = contract_environment
    write_metadata(documents_dir, DOCUMENT_ID, metadata(DOCUMENT_ID))
    pages = [{"page": 1, "text": "Page one"}, {"page": 2, "text": "Page two"}]
    write_pages(documents_dir, DOCUMENT_ID, pages)
    set_db(ContractDB())

    response = contract_client.get(f"/api/documents/{DOCUMENT_ID}/pages")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"document_id": DOCUMENT_ID, "pages": pages}
    assert set(response.json()) == {"document_id", "pages"}
    assert response.json()["document_id"] == DOCUMENT_ID
    assert response.json()["pages"] == pages


@pytest.mark.parametrize(
    ("scenario", "expected_status", "expected_detail"),
    [
        ("missing-document", 404, "Document not found."),
        ("missing-pages", 404, "Extracted pages not found."),
    ],
)
def test_document_pages_errors(
    contract_client,
    contract_environment,
    scenario,
    expected_status,
    expected_detail,
):
    _, documents_dir = contract_environment
    if scenario == "missing-pages":
        write_metadata(documents_dir, DOCUMENT_ID, metadata(DOCUMENT_ID))
    set_db(ContractDB())

    response = contract_client.get(f"/api/documents/{DOCUMENT_ID}/pages")

    assert response.status_code == expected_status
    assert response.json() == {"detail": expected_detail}


def test_document_pages_invalid_json_existing_500_behavior(contract_environment):
    _, documents_dir = contract_environment
    write_metadata(documents_dir, DOCUMENT_ID, metadata(DOCUMENT_ID))
    write_invalid_pages(documents_dir, DOCUMENT_ID)
    main.app.dependency_overrides[main.get_db] = lambda: ContractDB()
    with TestClient(main.app, raise_server_exceptions=False) as client:
        response = client.get(f"/api/documents/{DOCUMENT_ID}/pages")
    main.app.dependency_overrides.clear()

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
