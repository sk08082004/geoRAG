import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main
from app.models import DocumentVersion, IngestionJob
from app.services import documents as documents_service
from test_automatic_ingestion import FakeDB, generated_upload_pdf


DOCUMENT_ID = "a" * 32
DOCUMENT_ID_2 = "b" * 32
DOCUMENT_ID_3 = "c" * 32
DOCUMENT_ID_4 = "d" * 32
VERSION_ID = "e" * 32
VERSION_ID_2 = "f" * 32
VERSION_ID_3 = "1" * 32
VERSION_ID_4 = "2" * 32
JOB_ID = "3" * 32
JOB_ID_2 = "4" * 32
JOB_ID_3 = "5" * 32


class ContractDB(FakeDB):
    def __init__(
        self,
        *,
        versions=None,
        jobs=None,
        scalar_result=None,
        scalar_results=None,
        get_results=None,
    ):
        super().__init__()
        self.versions = versions or []
        self.jobs = jobs or []
        self.scalar_result = scalar_result
        self.scalar_results = list(scalar_results or [])
        self.get_results = get_results or {}

    def get(self, model, item_id):
        if model is IngestionJob:
            return self.get_results.get(("job", item_id))
        if model is DocumentVersion:
            return self.get_results.get(("version", item_id))
        return None

    def scalar(self, statement):
        if self.scalar_results:
            return self.scalar_results.pop(0)
        return self.scalar_result

    def scalars(self, statement):
        sql = str(statement)
        if "FROM document_versions" in sql:
            return SimpleNamespace(all=lambda: self.versions)
        if "FROM ingestion_jobs" in sql:
            return SimpleNamespace(all=lambda: self.jobs)
        return SimpleNamespace(all=lambda: [])


def generated_pdf_bytes():
    return generated_upload_pdf()


def metadata(
    document_id,
    *,
    filename="report.pdf",
    title="Report",
    uploaded_at="2025-01-01T00:00:00+00:00",
    version_id=VERSION_ID,
    version_number=1,
):
    return {
        "id": document_id,
        "filename": filename,
        "title": title,
        "page_count": 3,
        "size_bytes": 1234,
        "uploaded_at": uploaded_at,
        "extracted_characters": 456,
        "version_id": version_id,
        "version_number": version_number,
        "sha256": "0" * 64,
    }


def version(
    version_id,
    document_id,
    *,
    original_filename="report.pdf",
    version_number=1,
    status="completed",
    storage_path=None,
):
    return SimpleNamespace(
        id=version_id,
        document_id=document_id,
        original_filename=original_filename,
        version_number=version_number,
        status=status,
        storage_path=storage_path
        or f"documents/{document_id}/versions/{version_id}/original.pdf",
    )


def job(
    job_id,
    version_id,
    *,
    status="completed",
    stage="completed",
    error_message=None,
    created_at=None,
):
    return SimpleNamespace(
        id=job_id,
        version_id=version_id,
        status=status,
        stage=stage,
        error_message=error_message,
        created_at=created_at,
    )


def write_metadata(documents_dir, document_id, value):
    folder = documents_dir / document_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "metadata.json").write_text(
        json.dumps(value),
        encoding="utf-8",
    )


def write_pages(documents_dir, document_id, value):
    folder = documents_dir / document_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "pages.json").write_text(
        json.dumps(value),
        encoding="utf-8",
    )


def write_invalid_pages(documents_dir, document_id):
    folder = documents_dir / document_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "pages.json").write_text("{invalid", encoding="utf-8")


def write_storage_pdf(data_dir, storage_path, content):
    path = data_dir / storage_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def write_legacy_pdf(documents_dir, document_id, content):
    folder = documents_dir / document_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "original.pdf"
    path.write_bytes(content)
    return path


@pytest.fixture
def contract_environment(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    documents_dir = data_dir / "documents"
    documents_dir.mkdir(parents=True)
    monkeypatch.setattr(main, "DOCUMENTS_DIR", documents_dir)
    monkeypatch.setattr(documents_service, "DOCUMENTS_DIR", documents_dir)
    monkeypatch.setattr(
        main,
        "_start_ingestion_reconciliation",
        lambda: None,
    )
    main._active_ingestions.clear()
    yield data_dir, documents_dir
    main._active_ingestions.clear()


@pytest.fixture
def contract_client(contract_environment):
    main.app.dependency_overrides[main.get_db] = lambda: ContractDB()
    with TestClient(main.app, raise_server_exceptions=False) as client:
        yield client
    main.app.dependency_overrides.clear()
