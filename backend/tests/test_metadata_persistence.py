
import hashlib
import os
from io import BytesIO

import pytest
from pypdf import PdfWriter
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import Document, DocumentVersion
from app.services import documents as documents_service
from app.services.documents import (
    DuplicateDocumentError,
    save_document,
)


@pytest.fixture
def db_session():
    """
    Run each test inside an outer PostgreSQL transaction.

    save_document() commits its own transaction, but SQLAlchemy's
    create_savepoint mode keeps those changes inside this outer
    transaction. The outer transaction is rolled back after the test.
    """

    if os.getenv("RUN_DATABASE_TESTS") != "1":
        pytest.skip(
            "Set RUN_DATABASE_TESTS=1 to run PostgreSQL integration tests."
        )

    database_test_url = os.getenv("DATABASE_TEST_URL")
    if not database_test_url:
        pytest.skip(
            "Set DATABASE_TEST_URL to a dedicated disposable PostgreSQL "
            "test database."
        )

    engine = create_engine(
        database_test_url,
        pool_pre_ping=True,
    )
    connection = engine.connect()
    outer_transaction = connection.begin()

    db = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    try:
        yield db

    finally:
        db.close()

        if outer_transaction.is_active:
            outer_transaction.rollback()

        connection.close()


@pytest.fixture
def temporary_documents_dir(tmp_path, monkeypatch):
    """Keep uploaded test PDFs outside the real documents directory."""

    monkeypatch.setattr(
        documents_service,
        "DOCUMENTS_DIR",
        tmp_path,
    )

    return tmp_path


def create_test_pdf() -> bytes:
    """Create a small valid PDF in memory for upload tests."""

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)

    output = BytesIO()
    writer.write(output)

    return output.getvalue()


def fake_metadata_candidates(
    title_status="candidate",
    issuer_status="candidate",
):
    """
    Return predictable metadata candidates.

    This isolates database persistence tests from the extraction
    algorithm, which is tested separately.
    """

    return {
        "pdf_metadata": {
            "title": None,
            "author": None,
            "creator": "Regression test",
            "subject": None,
            "producer": "pypdf",
            "creation_date": None,
            "creation_date_status": "parsed",
        },

        "publication_year_candidate": {
            "year": 2026,
            "status": "candidate",
            "confidence": "medium",
            "evidence": "Published in 2026",
            "source": "opening_page_text",
            "method": "explicit_publication_label",
        },

        "document_title_candidate": {
            "title": "Example Defence Policy",
            "status": title_status,
            "confidence": (
                "medium" if title_status == "candidate" else "low"
            ),
            "evidence": "Example Defence Policy",
            "source": "opening_page_text",
            "page": 1,
            "candidates": [],
        },

        "issuing_organization_candidate": {
            "issuing_organization": (
                "Example Defence Ministry"
                if issuer_status == "candidate"
                else None
            ),
            "status": issuer_status,
            "confidence": (
                "medium" if issuer_status == "candidate" else "low"
            ),
            "evidence": (
                "Issued by Example Defence Ministry"
                if issuer_status == "candidate"
                else None
            ),
            "source": "opening_page_text",
            "page": 1,
            "method": "explicit_issuer_label",
            "candidates": [],
            "organization_mentions": [],
        },

        "author_affiliation": {
            "author": "Dr. Example Author",
            "author_status": "candidate",
            "author_candidates": [],
            "designation": None,
            "designation_status": "not_found",
            "designation_candidates": [],
            "department": None,
            "department_status": "not_found",
            "department_candidates": [],
            "affiliation": None,
            "affiliation_status": "not_found",
            "affiliation_candidates": [],
        },

        "extraction_method": "regression_test",
        "extracted_at": "2026-11-01T00:00:00",
    }


def test_upload_persists_metadata_and_provenance(
    db_session,
    temporary_documents_dir,
    monkeypatch,
):
    """A successful upload should save metadata and evidence."""

    monkeypatch.setattr(
        documents_service,
        "extract_metadata_candidates",
        lambda pdf_path: fake_metadata_candidates(),
    )

    content = create_test_pdf()

    result = save_document(
        db=db_session,
        filename="test_policy.pdf",
        content=content,
    )

    document = db_session.get(Document, result["id"])

    assert document is not None
    assert document.title == "Example Defence Policy"
    assert (
        document.issuing_organization
        == "Example Defence Ministry"
    )

    version = db_session.get(
        DocumentVersion,
        result["version_id"],
    )

    assert version is not None
    assert version.publication_date is None

    processing = version.processing_metadata

    assert processing["metadata_extraction_status"] == "completed"

    metadata = processing["metadata_extraction"]

    assert metadata["extraction_method"] == "regression_test"

    assert (
        metadata["publication_year_candidate"]["year"]
        == 2026
    )

    assert (
        metadata["document_title_candidate"]["status"]
        == "candidate"
    )

    assert (
        metadata["author_affiliation"]["author"]
        == "Dr. Example Author"
    )


def test_uncertain_metadata_is_not_promoted(
    db_session,
    temporary_documents_dir,
    monkeypatch,
):
    """Needs-review metadata must not become accepted document metadata."""

    monkeypatch.setattr(
        documents_service,
        "extract_metadata_candidates",
        lambda pdf_path: fake_metadata_candidates(
            title_status="needs_review",
            issuer_status="needs_review",
        ),
    )

    content = create_test_pdf()

    result = save_document(
        db=db_session,
        filename="review_required.pdf",
        content=content,
    )

    document = db_session.get(Document, result["id"])

    assert document is not None

    # The original filename fallback is retained.
    assert document.title == "review_required.pdf"

    # An uncertain issuer is not accepted.
    assert document.issuing_organization is None

    version = db_session.get(
        DocumentVersion,
        result["version_id"],
    )

    metadata = version.processing_metadata["metadata_extraction"]

    # The uncertain candidate and its status are still preserved.
    assert (
        metadata["document_title_candidate"]["status"]
        == "needs_review"
    )

    assert (
        metadata["issuing_organization_candidate"]["status"]
        == "needs_review"
    )


def test_unverified_metadata_is_not_promoted(
    db_session,
    temporary_documents_dir,
    monkeypatch,
):
    monkeypatch.setattr(
        documents_service,
        "extract_metadata_candidates",
        lambda pdf_path: fake_metadata_candidates(
            title_status="extracted_unverified",
        ),
    )

    result = save_document(
        db=db_session,
        filename="unverified_title.pdf",
        content=create_test_pdf(),
    )

    document = db_session.get(Document, result["id"])

    assert document is not None
    assert document.title == "unverified_title.pdf"
def test_duplicate_pdf_is_rejected(
    db_session,
    temporary_documents_dir,
    monkeypatch,
):
    """Uploading identical bytes twice must not create a second record."""

    monkeypatch.setattr(
        documents_service,
        "extract_metadata_candidates",
        lambda pdf_path: fake_metadata_candidates(),
    )

    content = create_test_pdf()
    expected_hash = hashlib.sha256(content).hexdigest()

    first_result = save_document(
        db=db_session,
        filename="first_upload.pdf",
        content=content,
    )

    with pytest.raises(DuplicateDocumentError):
        save_document(
            db=db_session,
            filename="duplicate_upload.pdf",
            content=content,
        )

    matching_versions = db_session.scalars(
        select(DocumentVersion).where(
            DocumentVersion.sha256 == expected_hash
        )
    ).all()

    assert len(matching_versions) == 1
    assert matching_versions[0].id == first_result["version_id"]


def test_failed_upload_rolls_back_database_and_files(
    db_session,
    temporary_documents_dir,
    monkeypatch,
):
    """
    A failure while writing local JSON must roll back database
    changes and remove the newly created document directory.
    """

    monkeypatch.setattr(
        documents_service,
        "extract_metadata_candidates",
        lambda pdf_path: fake_metadata_candidates(),
    )

    content = create_test_pdf()
    expected_hash = hashlib.sha256(content).hexdigest()

    def failing_json_dumps(*args, **kwargs):
        raise RuntimeError("Simulated JSON writing failure")

    monkeypatch.setattr(
        documents_service.json,
        "dumps",
        failing_json_dumps,
    )

    with pytest.raises(
        RuntimeError,
        match="Simulated JSON writing failure",
    ):
        save_document(
            db=db_session,
            filename="failed_upload.pdf",
            content=content,
        )

    matching_version = db_session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.sha256 == expected_hash
        )
    )

    assert matching_version is None

    remaining_files = list(
        temporary_documents_dir.iterdir()
    )

    assert remaining_files == []


def test_changed_upload_creates_new_version_for_existing_document(
    db_session,
    temporary_documents_dir,
    monkeypatch,
):
    monkeypatch.setattr(
        documents_service,
        "extract_metadata_candidates",
        lambda pdf_path: fake_metadata_candidates(),
    )

    first = save_document(
        db=db_session,
        filename="versioned_policy.pdf",
        content=create_test_pdf(),
    )

    changed_pdf = PdfWriter()
    changed_pdf.add_blank_page(width=612, height=792)
    changed_pdf.add_blank_page(width=612, height=792)
    changed_output = BytesIO()
    changed_pdf.write(changed_output)

    second = save_document(
        db=db_session,
        filename="versioned_policy.pdf",
        content=changed_output.getvalue(),
    )

    assert second["id"] == first["id"]
    assert second["version_number"] == 2
    assert second["version_id"] != first["version_id"]

    versions = db_session.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == first["id"])
        .order_by(DocumentVersion.version_number)
    ).all()

    assert [version.version_number for version in versions] == [1, 2]
    assert [version.document_id for version in versions] == [
        first["id"],
        first["id"],
    ]
    assert len({version.sha256 for version in versions}) == 2
