from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from pypdf import PdfWriter
from pypdf.errors import PdfReadError

from app.services import (
    chunking,
    documents,
    embedding_service,
    ingestion_pipeline,
    llm_service,
    qdrant_service,
    retrieval_service,
    vector_ingestion,
    vector_store,
)


def _pdf_bytes(*, encrypted=False):
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    if encrypted:
        writer.encrypt("test-password")
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _empty_pdf_bytes():
    output = BytesIO()
    PdfWriter().write(output)
    return output.getvalue()


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        ("report.txt", b"%PDF-test", "Only PDF files"),
        ("report.pdf", b"", "empty"),
        ("report.pdf", b"not-a-pdf", "not a valid PDF"),
    ],
)
def test_upload_validation_fails_safely(
    monkeypatch,
    filename,
    content,
    message,
):
    monkeypatch.setattr(
        documents,
        "find_duplicate_by_hash",
        lambda *_args: None,
    )
    with pytest.raises(ValueError, match=message):
        documents.save_document(
            db=SimpleNamespace(),
            filename=filename,
            content=content,
        )


def test_oversized_upload_is_rejected_without_writing(monkeypatch, tmp_path):
    monkeypatch.setattr(documents, "DOCUMENTS_DIR", tmp_path)
    content = b"x" * (documents.MAX_FILE_SIZE + 1)

    with pytest.raises(ValueError, match="Maximum PDF size"):
        documents.save_document(
            db=SimpleNamespace(),
            filename="large.pdf",
            content=content,
        )

    assert list(tmp_path.iterdir()) == []


def test_password_protected_pdf_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(documents, "DOCUMENTS_DIR", tmp_path)
    monkeypatch.setattr(
        documents,
        "find_duplicate_by_hash",
        lambda *_args: None,
    )

    with pytest.raises(ValueError, match="Password-protected"):
        documents.save_document(
            db=SimpleNamespace(),
            filename="protected.pdf",
            content=_pdf_bytes(encrypted=True),
        )

    assert list(tmp_path.iterdir()) == []


def test_zero_page_pdf_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(documents, "DOCUMENTS_DIR", tmp_path)
    monkeypatch.setattr(
        documents,
        "find_duplicate_by_hash",
        lambda *_args: None,
    )

    with pytest.raises(ValueError, match="no readable pages"):
        documents.save_document(
            db=SimpleNamespace(),
            filename="empty.pdf",
            content=_empty_pdf_bytes(),
        )

    assert list(tmp_path.iterdir()) == []


def test_corrupted_pdf_is_reported_without_writing(monkeypatch, tmp_path):
    monkeypatch.setattr(documents, "DOCUMENTS_DIR", tmp_path)
    monkeypatch.setattr(
        documents,
        "find_duplicate_by_hash",
        lambda *_args: None,
    )

    def fail_reader(*_args, **_kwargs):
        raise PdfReadError("corrupted")

    monkeypatch.setattr(documents, "PdfReader", fail_reader)

    with pytest.raises(PdfReadError, match="corrupted"):
        documents.save_document(
            db=SimpleNamespace(),
            filename="corrupted.pdf",
            content=b"%PDF-corrupted",
        )

    assert list(tmp_path.iterdir()) == []


def test_scanned_pdf_without_text_fails_at_chunking():
    assert chunking.chunk_pages([
        {"page": 1, "text": ""},
        {"page": 2, "text": "   "},
    ]) == []


def test_chunking_preserves_page_provenance():
    chunks = chunking.chunk_pages([
        {"page": 1, "text": "First page text."},
        {"page": 2, "text": "Second page text."},
    ])

    assert chunks[0]["start_page"] == 1
    assert chunks[0]["end_page"] == 2
    assert chunks[0]["metadata"]["source_pages"] == [1, 2]


def test_nul_removal_preserves_unicode_and_character_counts():
    text = "Défense नीति — हिन्दी 🙂\x00Second line\t\n"
    cleaned = documents.clean_extracted_text(text)

    assert cleaned == "Défense नीति — हिन्दी 🙂Second line\t\n"
    assert "\x00" not in cleaned
    assert len(cleaned) == len(text) - 1

    chunks = chunking.chunk_pages([
        {"page": 1, "text": "Résumé\x00 नीति\n\nNext line"},
    ])

    assert "\x00" not in chunks[0]["content"]
    assert "Résumé नीति" in chunks[0]["content"]
    assert chunks[0]["character_count"] == len(chunks[0]["content"])


def test_placeholder_pdf_title_is_not_promoted(monkeypatch, tmp_path):
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    output = BytesIO()
    writer.write(output)
    pdf_path = tmp_path / "placeholder.pdf"
    pdf_path.write_bytes(output.getvalue())

    from app.services.metadata import extract_document_title

    result = extract_document_title(
        str(pdf_path),
        {"title": "Paper Title (use style: paper title)"},
    )

    assert result["title"] is None
    assert result["status"] != "candidate"


def test_embedding_validation_rejects_empty_text(monkeypatch):
    monkeypatch.setattr(
        embedding_service,
        "get_embedding_model",
        lambda: pytest.fail("model should not load"),
    )

    with pytest.raises(ValueError, match="empty"):
        embedding_service.embed_texts([" "])


def test_qdrant_network_failure_is_bounded_and_diagnostic(monkeypatch, caplog):
    monkeypatch.setenv("QDRANT_URL", "https://qdrant.test")
    monkeypatch.setenv("QDRANT_API_KEY", "private-key")
    caplog.set_level("WARNING", logger="app.services.qdrant_service")

    def fail_request(**_kwargs):
        raise httpx.ConnectError("private connection detail")

    monkeypatch.setattr(qdrant_service.httpx, "request", fail_request)

    with pytest.raises(RuntimeError, match="Could not connect to Qdrant"):
        qdrant_service.qdrant_request("GET", "/collections")

    assert "private connection detail" not in caplog.text
    assert "private-key" not in caplog.text


def test_qdrant_http_error_does_not_expose_response_body(monkeypatch):
    monkeypatch.setenv("QDRANT_URL", "https://qdrant.test")
    monkeypatch.setenv("QDRANT_API_KEY", "private-key")

    request = httpx.Request("GET", "https://qdrant.test/collections")
    response = httpx.Response(
        401,
        request=request,
        text="sensitive provider detail",
    )

    monkeypatch.setattr(
        qdrant_service.httpx,
        "request",
        lambda **_kwargs: response,
    )

    with pytest.raises(RuntimeError) as exc_info:
        qdrant_service.qdrant_request("GET", "/collections")

    assert "401" in str(exc_info.value)
    assert "sensitive provider detail" not in str(exc_info.value)


def test_database_failure_rolls_back_and_removes_files(monkeypatch, tmp_path):
    monkeypatch.setattr(documents, "DOCUMENTS_DIR", tmp_path)
    monkeypatch.setattr(
        documents,
        "find_duplicate_by_hash",
        lambda *_args: None,
    )
    monkeypatch.setattr(
        documents,
        "extract_metadata_candidates",
        lambda _path: {},
    )

    class FakeDB:
        def __init__(self):
            self.rollbacks = 0

        def rollback(self):
            self.rollbacks += 1

        def scalar(self, _statement):
            return None

    db = FakeDB()

    def fail_registration(**_kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(
        documents,
        "register_new_document",
        fail_registration,
    )

    with pytest.raises(RuntimeError, match="database unavailable"):
        documents.save_document(
            db=db,
            filename="database-failure.pdf",
            content=_pdf_bytes(),
        )

    assert db.rollbacks == 1
    assert list(tmp_path.iterdir()) == []


def test_postgres_upload_name_lock_is_acquired():
    statements = []

    class Dialect:
        name = "postgresql"

    class FakeDB:
        bind = SimpleNamespace(dialect=Dialect())

        def execute(self, statement):
            statements.append(statement)

    documents.acquire_document_name_lock(
        FakeDB(),
        "concurrent-report.pdf",
    )

    assert len(statements) == 1
    assert "pg_advisory_xact_lock" in str(statements[0])


def test_qdrant_collection_is_created_when_missing(monkeypatch):
    calls = []

    def request(method, endpoint, **kwargs):
        calls.append((method, endpoint, kwargs))
        return None if method == "GET" else {"result": {}}

    monkeypatch.setattr(vector_store, "qdrant_request", request)

    result = vector_store.ensure_collection()

    assert result["created"] is True
    assert calls[1][0] == "PUT"
    assert calls[1][2]["json_body"]["vectors"] == {
        "size": embedding_service.EMBEDDING_DIMENSIONS,
        "distance": "Cosine",
    }


def test_stale_ingestion_is_marked_failed_and_retryable():
    job = SimpleNamespace(
        id="job-1",
        version_id="version-1",
        status="processing",
        stage="vector_indexing",
        started_at=datetime.now(timezone.utc) - timedelta(hours=3),
        created_at=datetime.now(timezone.utc) - timedelta(hours=3),
        completed_at=None,
        error_message=None,
    )
    version = SimpleNamespace(id="version-1", status="processing")

    class FakeDB:
        def __init__(self):
            self.commits = 0

        def get(self, model, item_id):
            assert model is ingestion_pipeline.DocumentVersion
            assert item_id == "version-1"
            return version

        def commit(self):
            self.commits += 1

    db = FakeDB()

    assert ingestion_pipeline.recover_stale_ingestion(db, job) is True
    assert job.status == "failed"
    assert job.stage == "failed"
    assert version.status == "failed"
    assert "interrupted" in job.error_message
    assert db.commits == 1


def test_gemini_timeout_retries_are_bounded(monkeypatch):
    calls = []

    class TimeoutClient:
        @property
        def models(self):
            return self

        def generate_content(self, **_kwargs):
            calls.append(True)
            raise TimeoutError("private timeout")

    monkeypatch.setattr(llm_service.time, "sleep", lambda _seconds: None)

    with pytest.raises(RuntimeError, match="timed out"):
        llm_service.generate_with_retry(TimeoutClient(), "prompt")

    assert len(calls) == llm_service.MAX_RETRIES


def test_missing_gemini_model_fails_before_request(monkeypatch):
    monkeypatch.setattr(llm_service, "GEMINI_MODEL", None)
    monkeypatch.setattr(
        llm_service,
        "get_gemini_client",
        lambda: pytest.fail("client should not be created"),
    )

    with pytest.raises(ValueError, match="GEMINI_MODEL"):
        llm_service.generate_grounded_answer(
            "question",
            [{"text": "evidence"}],
        )


def test_malformed_search_queries_fail_before_external_calls(monkeypatch):
    monkeypatch.setattr(
        retrieval_service,
        "embed_text",
        lambda _query: pytest.fail("embedding should not run"),
    )

    with pytest.raises(ValueError, match="cannot be empty"):
        retrieval_service.semantic_search(" ")

    with pytest.raises(ValueError, match="positive integer"):
        retrieval_service.semantic_search("query", limit=0)


def test_vector_payload_contains_required_provenance(monkeypatch):
    version = SimpleNamespace(id="version-1", document_id="document-1")
    chunk = SimpleNamespace(
        id="chunk-1",
        content="Evidence",
        chunk_index=3,
        start_page=4,
        end_page=5,
        metadata_json={"source": "test"},
    )

    class FakeDB:
        def get(self, model, item_id):
            assert model is vector_ingestion.DocumentVersion
            assert item_id == "version-1"
            return version

        def scalars(self, _statement):
            return SimpleNamespace(all=lambda: [chunk])

    captured = {}

    def request(method, endpoint, **kwargs):
        captured.setdefault(method, []).append((endpoint, kwargs))
        if method == "POST" and endpoint.endswith("/points"):
            return {"result": [{"id": "point-1"}]}
        return {"result": {}}

    monkeypatch.setattr(vector_ingestion, "embed_texts", lambda texts: [[0.1] * 384])
    monkeypatch.setattr(vector_ingestion, "qdrant_request", request)

    vector_ingestion.ingest_version_chunks(FakeDB(), "version-1")

    payload = captured["PUT"][0][1]["json_body"]["points"][0]["payload"]
    assert payload["document_id"] == "document-1"
    assert payload["version_id"] == "version-1"
    assert payload["chunk_id"] == "chunk-1"
    assert payload["start_page"] == 4
    assert payload["end_page"] == 5


def test_semantic_search_returns_validated_payload(monkeypatch):
    monkeypatch.setattr(
        retrieval_service,
        "embed_text",
        lambda _query: [0.1] * 384,
    )
    monkeypatch.setattr(
        retrieval_service,
        "qdrant_request",
        lambda *_args, **_kwargs: {
            "result": {
                "points": [{
                    "score": 0.91,
                    "payload": {
                        "document_id": "document-1",
                        "version_id": "version-1",
                        "chunk_id": "chunk-1",
                        "chunk_index": 2,
                        "start_page": 3,
                        "end_page": 4,
                        "text": "Evidence",
                        "metadata": {"source": "test"},
                    },
                }]
            }
        },
    )

    results = retrieval_service.semantic_search("question", limit=1)

    assert results[0]["score"] == 0.91
    assert results[0]["chunk_id"] == "chunk-1"
    assert results[0]["start_page"] == 3
    assert results[0]["end_page"] == 4


def test_keyword_search_returns_postgres_results():
    row = SimpleNamespace(
        score=0.72,
        document_id="document-1",
        version_id="version-1",
        chunk_id="chunk-1",
        chunk_index=1,
        start_page=2,
        end_page=3,
        content="Keyword evidence",
        metadata_json={"source": "test"},
    )

    class FakeDB:
        def execute(self, _statement):
            return SimpleNamespace(all=lambda: [row])

    results = retrieval_service.keyword_search(
        FakeDB(),
        "keyword",
        limit=1,
    )

    assert results[0]["text"] == "Keyword evidence"
    assert results[0]["metadata"] == {"source": "test"}


def test_hybrid_search_rrf_combines_semantic_and_keyword(monkeypatch):
    semantic = [{
        "score": 0.9,
        "chunk_id": "chunk-1",
        "text": "Evidence",
    }]
    keyword = [{
        "score": 0.8,
        "chunk_id": "chunk-1",
        "text": "Evidence",
    }]
    monkeypatch.setattr(
        retrieval_service,
        "semantic_search",
        lambda **_kwargs: semantic,
    )
    monkeypatch.setattr(
        retrieval_service,
        "keyword_search",
        lambda **_kwargs: keyword,
    )
    monkeypatch.setattr(
        retrieval_service,
        "rerank_results",
        lambda query, results, **_kwargs: [
            {**result, "reranker_provider": "rrf_fallback"}
            for result in results
        ],
    )

    results = retrieval_service.hybrid_search(
        SimpleNamespace(),
        "query",
        limit=1,
    )

    assert results[0]["rrf_score"] == pytest.approx(2 / 61)
    assert results[0]["matched_by"] == ["semantic", "keyword"]
    assert results[0]["semantic_rank"] == 1
    assert results[0]["keyword_rank"] == 1


def test_concurrent_version_indexing_is_isolated(monkeypatch):
    points_by_version = {}
    lock = __import__("threading").Lock()

    def request(method, endpoint, **kwargs):
        body = kwargs.get("json_body") or {}
        if method == "PUT":
            with lock:
                for point in body["points"]:
                    points_by_version.setdefault(
                        point["payload"]["version_id"],
                        {},
                    )[point["id"]] = point
            return {"result": {}}
        if endpoint.endswith("/points"):
            ids = body["ids"]
            version_id = body["ids"][0]
            with lock:
                found = [
                    {"id": point_id}
                    for point_id in ids
                    if point_id in points_by_version.get(
                        next(
                            key
                            for key, points in points_by_version.items()
                            if point_id in points
                        ),
                        {},
                    )
                ]
            return {"result": found}
        if "/points/delete" in endpoint:
            version_id = body["filter"]["must"][0]["match"]["value"]
            with lock:
                points_by_version.setdefault(version_id, {}).clear()
            return {"result": {}}
        if endpoint.endswith("/points/scroll"):
            version_id = body["filter"]["must"][0]["match"]["value"]
            with lock:
                points = list(points_by_version.get(version_id, {}).values())
            return {"result": {"points": points}}
        raise AssertionError(endpoint)

    def db_for(version_id):
        version = SimpleNamespace(
            id=version_id,
            document_id=f"document-{version_id}",
        )
        chunk = SimpleNamespace(
            id=f"chunk-{version_id}",
            content=f"Evidence {version_id}",
            chunk_index=0,
            start_page=1,
            end_page=1,
            metadata_json={},
        )

        class FakeDB:
            def get(self, model, item_id):
                assert model is vector_ingestion.DocumentVersion
                assert item_id == version_id
                return version

            def scalars(self, _statement):
                return SimpleNamespace(all=lambda: [chunk])

        return FakeDB()

    monkeypatch.setattr(vector_ingestion, "qdrant_request", request)
    monkeypatch.setattr(
        vector_ingestion,
        "embed_texts",
        lambda texts: [[0.1] * 384 for _text in texts],
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(
            lambda version_id: vector_ingestion.ingest_version_chunks(
                db_for(version_id),
                version_id,
            ),
            ["version-a", "version-b"],
        ))

    assert [result["chunks_verified"] for result in results] == [1, 1]
    assert set(points_by_version) == {"version-a", "version-b"}
