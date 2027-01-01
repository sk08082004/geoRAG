import json
from types import SimpleNamespace

import pytest

from app import main
from app.api.routers import research
from api_contract_fixtures import (
    ContractDB,
    DOCUMENT_ID,
    JOB_ID,
    VERSION_ID,
    contract_client,
    contract_environment,
    job,
    version,
)


pytest_plugins = ["api_contract_fixtures"]


def set_db(db):
    main.app.dependency_overrides[main.get_db] = lambda: db


def ready_db():
    request_version = version(VERSION_ID, DOCUMENT_ID)
    request_job = job(JOB_ID, VERSION_ID, status="completed", stage="completed")
    return ContractDB(
        scalar_results=[request_job],
        get_results={
            ("version", VERSION_ID): request_version,
        },
    )


def search_result(
    chunk_id="chunk-1",
    *,
    rank=1,
    document_id=DOCUMENT_ID,
    version_id=VERSION_ID,
    reranker_score=0.91,
    reranker_provider="cohere",
    text="Retrieved passage.",
):
    return {
        "reranker_rank": rank,
        "reranker_score": reranker_score,
        "reranker_provider": reranker_provider,
        "rrf_score": 0.03,
        "semantic_score": 0.8,
        "keyword_score": 0.5,
        "semantic_rank": rank,
        "keyword_rank": rank + 1,
        "matched_by": ["semantic", "keyword"],
        "document_id": document_id,
        "version_id": version_id,
        "chunk_id": chunk_id,
        "chunk_index": rank - 1,
        "start_page": rank,
        "end_page": rank + 1,
        "text": text,
        "metadata": {"source": "synthetic"},
    }


def citation_row(
    chunk_id,
    *,
    document_id=DOCUMENT_ID,
    document_title="Report",
    version_id=VERSION_ID,
    filename="report.pdf",
    version_number=1,
):
    return (
        chunk_id,
        document_id,
        document_title,
        version_id,
        filename,
        version_number,
    )


@pytest.mark.parametrize(
    ("payload", "loc"),
    [
        ({}, ("body", "query")),
        ({"query": ""}, ("body", "query")),
        ({"query": "x" * 2001}, ("body", "query")),
        ({"query": "valid", "limit": 0}, ("body", "limit")),
        ({"query": "valid", "limit": 21}, ("body", "limit")),
        ({"query": "valid", "document_id": ""}, ("body", "document_id")),
        ({"query": "valid", "version_id": ""}, ("body", "version_id")),
    ],
)
def test_search_request_validation_422(contract_client, payload, loc):
    response = contract_client.post("/api/search", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == list(loc)
    assert set(response.json()) == {"detail"}


@pytest.mark.parametrize("query", ["x", "x" * 2000])
def test_search_query_valid_length_boundaries(
    contract_client,
    monkeypatch,
    query,
):
    calls = []
    monkeypatch.setattr(
        research, "hybrid_search",
        lambda **kwargs: calls.append(kwargs) or [],
    )
    set_db(ContractDB())

    response = contract_client.post(
        "/api/search",
        json={"query": query},
    )

    assert response.status_code == 200
    assert calls[0]["query"] == query
    assert calls[0]["limit"] == 5


@pytest.mark.parametrize("limit", [1, 20])
def test_search_limit_valid_boundaries(
    contract_client,
    monkeypatch,
    limit,
):
    calls = []
    monkeypatch.setattr(
        research, "hybrid_search",
        lambda **kwargs: calls.append(kwargs) or [],
    )
    set_db(ContractDB())

    response = contract_client.post(
        "/api/search",
        json={"query": "valid", "limit": limit},
    )

    assert response.status_code == 200
    assert calls[0]["limit"] == limit


def test_search_success_exact_contract_order_types_and_nulls(
    contract_client,
    monkeypatch,
):
    results = [
        search_result("chunk-2", rank=2, reranker_score=None),
        search_result("chunk-1", rank=1, reranker_score=0.91),
    ]
    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: results)
    set_db(ContractDB())

    response = contract_client.post(
        "/api/search",
        json={"query": "  Explain this  ", "limit": 5},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    payload = response.json()
    assert set(payload) == {
        "query",
        "total_results",
        "retrieval_method",
        "results",
    }
    assert payload["query"] == "Explain this"
    assert payload["total_results"] == 2
    assert payload["retrieval_method"] == "hybrid_rrf"
    assert payload["results"] == [
        {
            "rank": 2,
            "reranker_score": None,
            "reranker_provider": "cohere",
            "rrf_score": 0.03,
            "semantic_score": 0.8,
            "keyword_score": 0.5,
            "semantic_rank": 2,
            "keyword_rank": 3,
            "matched_by": ["semantic", "keyword"],
            "document_id": DOCUMENT_ID,
            "version_id": VERSION_ID,
            "chunk_id": "chunk-2",
            "chunk_index": 1,
            "start_page": 2,
            "end_page": 3,
            "text": "Retrieved passage.",
            "metadata": {"source": "synthetic"},
        },
        {
            "rank": 1,
            "reranker_score": 0.91,
            "reranker_provider": "cohere",
            "rrf_score": 0.03,
            "semantic_score": 0.8,
            "keyword_score": 0.5,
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
            "metadata": {"source": "synthetic"},
        },
    ]
    assert isinstance(payload["total_results"], int)
    assert isinstance(payload["results"][0]["rank"], int)
    assert payload["results"][0]["reranker_score"] is None
    assert isinstance(payload["results"][1]["reranker_score"], float)
    assert isinstance(payload["results"][0]["metadata"], dict)


def test_search_empty_results(contract_client, monkeypatch):
    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: [])
    set_db(ContractDB())

    response = contract_client.post(
        "/api/search",
        json={"query": "nothing"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "query": "nothing",
        "total_results": 0,
        "retrieval_method": "hybrid_rrf",
        "results": [],
    }


@pytest.mark.parametrize(
    ("payload", "status", "detail"),
    [
        (
            {"query": "valid", "version_id": VERSION_ID},
            400,
            "A version ID requires a document ID.",
        ),
        (
            {
                "query": "valid",
                "document_id": DOCUMENT_ID,
                "version_id": "f" * 32,
            },
            400,
            "The version ID does not belong to the supplied document ID.",
        ),
        (
            {"query": "valid", "document_id": "f" * 32},
            404,
            "Document version not found.",
        ),
        (
            {
                "query": "valid",
                "document_id": DOCUMENT_ID,
                "version_id": "f" * 32,
            },
            400,
            "The version ID does not belong to the supplied document ID.",
        ),
    ],
)
def test_search_invalid_context_actual_contract(
    contract_client,
    payload,
    status,
    detail,
):
    set_db(ContractDB())
    response = contract_client.post("/api/search", json=payload)

    assert response.status_code == status
    assert response.json() == {"detail": detail}


def test_search_processing_document_409(contract_client):
    request_version = version(VERSION_ID, DOCUMENT_ID, status="processing")
    request_job = job(
        JOB_ID,
        VERSION_ID,
        status="processing",
        stage="vector_indexing",
    )
    set_db(ContractDB(
        scalar_results=[request_job],
        get_results={("version", VERSION_ID): request_version},
    ))
    main._active_ingestions.add(VERSION_ID)

    response = contract_client.post(
        "/api/search",
        json={
            "query": "valid",
            "document_id": DOCUMENT_ID,
            "version_id": VERSION_ID,
        },
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": (
            "Document indexing is still vector_indexing. "
            "Try focused research again when indexing is complete."
        )
    }


def test_search_retrieval_exception_500(contract_client, monkeypatch):
    monkeypatch.setattr(
        research, "hybrid_search",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("retrieval failed")),
    )
    set_db(ContractDB())

    response = contract_client.post(
        "/api/search",
        json={"query": "valid"},
    )

    assert response.status_code == 500
    assert response.json() == {
        "detail": "Search failed. Check the backend logs for details."
    }


@pytest.mark.parametrize(
    ("payload", "loc"),
    [
        ({}, ("body", "query")),
        ({"query": ""}, ("body", "query")),
        ({"query": "x" * 2001}, ("body", "query")),
        ({"query": "valid", "limit": 0}, ("body", "limit")),
        ({"query": "valid", "limit": 21}, ("body", "limit")),
        ({"query": "valid", "document_id": ""}, ("body", "document_id")),
        ({"query": "valid", "version_id": ""}, ("body", "version_id")),
        ({"query": "valid", "version_id": VERSION_ID}, ("body",)),
    ],
)
def test_ask_request_validation_422(contract_client, payload, loc):
    response = contract_client.post("/api/ask", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == list(loc)
    assert set(response.json()) == {"detail"}


@pytest.mark.parametrize("query", ["x", "x" * 2000])
@pytest.mark.parametrize("limit", [1, 20])
def test_ask_query_and_limit_valid_boundaries(
    contract_client,
    monkeypatch,
    query,
    limit,
):
    calls = []
    monkeypatch.setattr(
        research, "hybrid_search",
        lambda **kwargs: calls.append(kwargs) or [],
    )
    monkeypatch.setattr(
        research, "generate_grounded_answer",
        lambda **kwargs: "No evidence.",
    )
    set_db(ContractDB())

    response = contract_client.post(
        "/api/ask",
        json={"query": query, "limit": limit},
    )

    assert response.status_code == 200
    assert calls[0]["query"] == query
    assert calls[0]["limit"] == limit


def test_ask_valid_document_version_context_and_default_limit(
    contract_client,
    monkeypatch,
):
    calls = []
    monkeypatch.setattr(
        research, "hybrid_search",
        lambda **kwargs: calls.append(kwargs) or [],
    )
    monkeypatch.setattr(
        research, "generate_grounded_answer",
        lambda **kwargs: "No evidence.",
    )
    set_db(ready_db())

    response = contract_client.post(
        "/api/ask",
        json={
            "query": "valid",
            "document_id": DOCUMENT_ID,
            "version_id": VERSION_ID,
        },
    )

    assert response.status_code == 200
    assert calls[0]["document_id"] == DOCUMENT_ID
    assert calls[0]["version_id"] == VERSION_ID
    assert calls[0]["limit"] == 5


def test_ask_success_exact_contract_sources_urls_and_types(
    contract_client,
    monkeypatch,
):
    results = [
        {
            **search_result("chunk-1", rank=1, reranker_score=0.91),
            "chunk_index": 3,
            "start_page": 12,
            "end_page": 14,
        },
        {
            **search_result(
                "chunk-2",
                rank=2,
                document_id="d" * 32,
                version_id="f" * 32,
                reranker_score=None,
                reranker_provider="rrf_fallback",
                text="Second passage.",
            ),
            "chunk_index": 7,
            "start_page": 20,
            "end_page": 21,
        },
    ]
    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: results)
    db = ContractDB()
    db.execute = lambda statement: SimpleNamespace(
        all=lambda: [
            citation_row(
                "chunk-1",
                document_title="First report",
                filename="first.pdf",
                version_number=1,
            ),
            citation_row(
                "chunk-2",
                document_id="d" * 32,
                document_title="Second report",
                version_id="f" * 32,
                filename="second.pdf",
                version_number=2,
            ),
        ]
    )
    set_db(db)
    monkeypatch.setattr(
        research, "generate_grounded_answer",
        lambda **kwargs: "Finding one [S1]. Finding two [S2].",
    )
    monkeypatch.setenv("GEMINI_MODEL", "test-model")

    response = contract_client.post(
        "/api/ask",
        json={"query": "  Compare both findings  ", "limit": 5},
    )

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {
        "query",
        "answer",
        "total_sources",
        "retrieval_method",
        "llm_model",
        "sources",
    }
    assert payload["query"] == "Compare both findings"
    assert payload["answer"] == "Finding one [S1]. Finding two [S2]."
    assert payload["total_sources"] == 2
    assert payload["retrieval_method"] == "hybrid_rrf"
    assert payload["llm_model"] == "test-model"
    assert [source["source_id"] for source in payload["sources"]] == ["S1", "S2"]
    assert set(payload["sources"][0]) == {
        "source_id",
        "document_id",
        "document_title",
        "version_id",
        "version_number",
        "original_filename",
        "chunk_id",
        "chunk_index",
        "start_page",
        "end_page",
        "reranker_score",
        "text",
        "pdf_url",
        "page_url",
    }
    assert payload["sources"][0]["document_id"] == DOCUMENT_ID
    assert payload["sources"][0]["version_id"] == VERSION_ID
    assert payload["sources"][0]["chunk_id"] == "chunk-1"
    assert payload["sources"][0]["chunk_index"] == 3
    assert payload["sources"][0]["start_page"] == 12
    assert payload["sources"][0]["end_page"] == 14
    assert payload["sources"][0]["pdf_url"] == (
        f"/api/documents/{DOCUMENT_ID}/versions/{VERSION_ID}/file"
    )
    assert payload["sources"][0]["page_url"] == (
        f"/api/documents/{DOCUMENT_ID}/versions/{VERSION_ID}/file#page=12"
    )
    assert payload["sources"][1]["reranker_score"] is None
    assert isinstance(payload["sources"][0]["chunk_index"], int)
    assert isinstance(payload["sources"][0]["version_number"], int)


def test_ask_provenance_exclusions_sequential_ids_and_evidence_order(
    contract_client,
    monkeypatch,
):
    valid1 = {
        **search_result("chunk-valid-1", rank=1),
        "start_page": 3,
        "end_page": 4,
    }
    invalid_doc = {
        **search_result(
            "chunk-invalid-doc",
            rank=2,
            document_id="d" * 32,
        ),
        "text": "Invalid document passage.",
    }
    invalid_version = {
        **search_result(
            "chunk-invalid-version",
            rank=3,
            version_id="f" * 32,
        ),
        "text": "Invalid version passage.",
    }
    missing_chunk = {
        **search_result("chunk-missing", rank=4),
        "text": "Missing citation passage.",
    }
    missing_text = {
        **search_result("chunk-missing-text", rank=5),
        "text": "",
    }
    valid2 = {
        **search_result("chunk-valid-2", rank=6),
        "start_page": None,
        "end_page": None,
    }
    results = [
        valid1,
        invalid_doc,
        invalid_version,
        missing_chunk,
        missing_text,
        valid2,
    ]
    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: results)
    db = ContractDB()
    db.execute = lambda statement: SimpleNamespace(
        all=lambda: [
            citation_row("chunk-valid-1", document_title="First"),
            citation_row(
                "chunk-invalid-doc",
                document_id=DOCUMENT_ID,
                document_title="Wrong result document",
            ),
            citation_row(
                "chunk-invalid-version",
                version_id=VERSION_ID,
                document_title="Wrong result version",
            ),
            citation_row("chunk-missing-text", document_title="Empty text"),
            citation_row("chunk-valid-2", document_title="Second"),
        ]
    )
    set_db(db)
    captured = []

    def answer(**kwargs):
        captured.extend(kwargs["evidence"])
        return "Answer [S1] [S2]."

    monkeypatch.setattr(research, "generate_grounded_answer", answer)

    response = contract_client.post(
        "/api/ask",
        json={"query": "provenance query"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert captured == [
        {**valid1, "document_title": "First"},
        {**valid2, "document_title": "Second"},
    ]
    assert [source["source_id"] for source in payload["sources"]] == ["S1", "S2"]
    assert [source["chunk_id"] for source in payload["sources"]] == [
        "chunk-valid-1",
        "chunk-valid-2",
    ]
    assert payload["sources"][0]["page_url"].endswith("#page=3")
    assert payload["sources"][1]["pdf_url"].endswith(
        f"/versions/{VERSION_ID}/file"
    )
    assert payload["sources"][1]["page_url"] is None


def test_ask_empty_retrieval_no_source_behavior(
    contract_client,
    monkeypatch,
):
    monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: [])
    calls = []
    monkeypatch.setattr(
        research, "generate_grounded_answer",
        lambda **kwargs: calls.append(kwargs) or "No evidence.",
    )
    set_db(ContractDB())
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    response = contract_client.post(
        "/api/ask",
        json={"query": "nothing"},
    )

    assert response.status_code == 200
    assert calls[0]["evidence"] == []
    assert response.json()["total_sources"] == 0
    assert response.json()["sources"] == []
    assert response.json()["llm_model"] == "not_configured"
    assert response.json()["answer"] == "No evidence."


@pytest.mark.parametrize(
    ("payload", "status", "detail"),
    [
        (
            {"query": "valid", "version_id": VERSION_ID},
            422,
            "version_id requires document_id.",
        ),
        (
            {
                "query": "valid",
                "document_id": DOCUMENT_ID,
                "version_id": "f" * 32,
            },
            400,
            "The version ID does not belong to the supplied document ID.",
        ),
        (
            {"query": "valid", "document_id": "f" * 32},
            404,
            "Document version not found.",
        ),
    ],
)
def test_ask_invalid_context_actual_contract(
    contract_client,
    payload,
    status,
    detail,
):
    set_db(ContractDB())
    response = contract_client.post("/api/ask", json=payload)

    assert response.status_code == status
    if status == 422:
        assert response.json()["detail"][0]["msg"] == (
            "Value error, " + detail
        )
    else:
        assert response.json() == {"detail": detail}


def test_ask_processing_document_409(contract_client):
    request_version = version(VERSION_ID, DOCUMENT_ID, status="processing")
    request_job = job(
        JOB_ID,
        VERSION_ID,
        status="processing",
        stage="vector_indexing",
    )
    set_db(ContractDB(
        scalar_results=[request_job],
        get_results={("version", VERSION_ID): request_version},
    ))
    main._active_ingestions.add(VERSION_ID)

    response = contract_client.post(
        "/api/ask",
        json={
            "query": "valid",
            "document_id": DOCUMENT_ID,
            "version_id": VERSION_ID,
        },
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": (
            "Document indexing is still vector_indexing. "
            "Try focused research again when indexing is complete."
        )
    }


@pytest.mark.parametrize(
    ("symbol", "exception"),
    [
        ("hybrid_search", RuntimeError("retrieval failed")),
        ("generate_grounded_answer", RuntimeError("answer failed")),
    ],
)
def test_ask_retrieval_or_answer_failure_502(
    contract_client,
    monkeypatch,
    symbol,
    exception,
):
    if symbol == "hybrid_search":
        monkeypatch.setattr(
            research,
            symbol,
            lambda **kwargs: (_ for _ in ()).throw(exception),
        )
    else:
        monkeypatch.setattr(research, "hybrid_search", lambda **kwargs: [])
        monkeypatch.setattr(
            research,
            symbol,
            lambda **kwargs: (_ for _ in ()).throw(exception),
        )
    set_db(ContractDB())

    response = contract_client.post(
        "/api/ask",
        json={"query": "valid"},
    )

    assert response.status_code == 502
    assert response.json() == {
        "detail": "Question answering failed. Check the backend logs."
    }


def parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        event_name = None
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: "):]
            elif line.startswith("data: "):
                data_lines.append(line[len("data: "):])
        events.append({
            "event": event_name,
            "data": json.loads("\n".join(data_lines)),
        })
    return events


class FakeAnswerStream:
    def __init__(self, chunks, failure=None):
        self.chunks = chunks
        self.failure = failure
        self._answer = ""
        self._complete = False

    @property
    def answer(self):
        return self._answer

    @property
    def complete(self):
        return self._complete

    def __iter__(self):
        for chunk in self.chunks:
            self._answer += chunk
            yield chunk
        if self.failure is not None:
            raise self.failure
        self._complete = True


def configure_stream_request(monkeypatch, stream):
    monkeypatch.setattr(
        research,
        "hybrid_search",
        lambda **kwargs: [search_result()],
    )
    monkeypatch.setattr(
        research,
        "stream_grounded_answer",
        lambda **kwargs: stream,
    )
    db = ready_db()
    db.execute = lambda statement: SimpleNamespace(
        all=lambda: [citation_row("chunk-1")]
    )
    set_db(db)


def test_stream_endpoint_sources_before_deltas_and_success(
    contract_client,
    monkeypatch,
):
    stream = FakeAnswerStream(["Finding one ", "[S1]."])
    configure_stream_request(monkeypatch, stream)

    response = contract_client.post(
        "/api/ask/stream",
        json={"query": "What happened?", "limit": 5},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    events = parse_sse(response.text)
    assert [event["event"] for event in events] == [
        "sources",
        "answer_delta",
        "answer_delta",
        "done",
    ]
    assert events[0]["data"]["sources"][0]["source_id"] == "S1"
    assert "".join(
        event["data"]["delta"]
        for event in events
        if event["event"] == "answer_delta"
    ) == "Finding one [S1]."
    assert events[-1]["data"]["answer"] == "Finding one [S1]."
    assert events[-1]["data"]["sources"][0]["source_id"] == "S1"


@pytest.mark.parametrize(
    "raw_answer",
    [
        "No citation here.",
        "Unknown citation [S99].",
    ],
)
def test_stream_endpoint_invalid_citation_replaces_answer(
    contract_client,
    monkeypatch,
    raw_answer,
):
    stream = FakeAnswerStream([raw_answer])
    configure_stream_request(monkeypatch, stream)

    response = contract_client.post(
        "/api/ask/stream",
        json={"query": "What happened?", "limit": 5},
    )

    events = parse_sse(response.text)
    assert [event["event"] for event in events] == [
        "sources",
        "answer_delta",
        "answer_replace",
        "done",
    ]
    fallback = (
        "I could not produce a citation-supported answer from the retrieved "
        "evidence. Please refine the question or provide additional evidence."
    )
    assert events[-2]["data"]["answer"] == fallback
    assert events[-1]["data"]["answer"] == fallback


def test_stream_endpoint_error_event_after_partial_output(
    contract_client,
    monkeypatch,
):
    stream = FakeAnswerStream(
        ["Partial"],
        failure=RuntimeError("stream failed"),
    )
    configure_stream_request(monkeypatch, stream)

    response = contract_client.post(
        "/api/ask/stream",
        json={"query": "What happened?", "limit": 5},
    )

    events = parse_sse(response.text)
    assert [event["event"] for event in events] == [
        "sources",
        "answer_delta",
        "error",
    ]
    assert events[-1]["data"]["code"] == "question_answering_failed"
    assert events[-1]["data"]["detail"].startswith(
        "Question answering failed."
    )
    assert events[-1]["data"]["request_id"]
