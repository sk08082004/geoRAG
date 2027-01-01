import httpx

from app.services import retrieval_service
from app.services.retrieval_service import (
    split_comparison_query,
    build_evidence_queries,
)


# --------------------------------------------------
# COMPARISON QUERY TESTS
# --------------------------------------------------

def test_splits_two_topics_in_comparison_question():
    query = (
        "Compare the main findings of the breast cancer classification "
        "study and the multi-drone swarm transition dataset. "
        "What does each project demonstrate?"
    )

    topics = split_comparison_query(query)

    assert len(topics) == 2
    assert "breast cancer classification" in topics[0].lower()
    assert "multi-drone swarm" in topics[1].lower()


def test_preserves_single_topic_question():
    query = "How does InceptionV3 perform on the breast cancer dataset?"

    assert split_comparison_query(query) == [query]


def test_ignores_empty_comparison_fragments():
    query = "Compare breast cancer classification and"

    topics = split_comparison_query(query)

    assert len(topics) == 1
    assert "breast cancer classification" in topics[0].lower()


# --------------------------------------------------
# EVIDENCE QUERY TESTS
# --------------------------------------------------

def test_builds_generic_evidence_queries():
    queries = build_evidence_queries("breast cancer classification")

    assert len(queries) == 4
    assert queries[0] == "breast cancer classification"
    assert any("experimental results" in q for q in queries)
    assert any("key findings" in q for q in queries)
    assert any("conclusions" in q for q in queries)


def test_evidence_queries_preserve_original_topic():
    topic = "Multi-drone swarm transition dataset"

    queries = build_evidence_queries(topic)

    assert all(q.startswith(topic) for q in queries)


def test_empty_topic_returns_no_evidence_queries():
    assert build_evidence_queries("") == []
    assert build_evidence_queries("  ") == []


# --------------------------------------------------
# COHERE RERANKING TESTS
# --------------------------------------------------

def test_cohere_reranking_orders_results(monkeypatch):
    monkeypatch.setenv("COHERE_API_KEY", "test-api-key")

    results = [
        {
            "chunk_id": "chunk-1",
            "text": "Unrelated content",
            "rrf_score": 0.03,
        },
        {
            "chunk_id": "chunk-2",
            "text": "Relevant experimental results",
            "rrf_score": 0.02,
        },
    ]

    class MockResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "results": [
                    {"index": 1, "relevance_score": 0.98},
                    {"index": 0, "relevance_score": 0.15},
                ]
            }

    captured = {}

    def mock_post(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return MockResponse()

    monkeypatch.setattr(
        retrieval_service.httpx,
        "post",
        mock_post,
    )

    ranked = retrieval_service.rerank_results(
        "What are the experimental results?",
        results,
    )

    # Verify the outgoing Cohere request.
    assert captured["url"] == retrieval_service.COHERE_RERANK_URL

    request = captured["kwargs"]["json"]

    assert request["model"] == "rerank-v5.0-fast"
    assert request["top_n"] == 2
    assert len(request["documents"]) == 2

    # Verify reranking order.
    assert ranked[0]["chunk_id"] == "chunk-2"
    assert ranked[1]["chunk_id"] == "chunk-1"

    assert ranked[0]["reranker_provider"] == "cohere"
    assert ranked[0]["reranker_score"] == 0.98
    assert ranked[0]["reranker_rank"] == 1


def test_cohere_failure_uses_rrf_fallback(monkeypatch):
    monkeypatch.setenv("COHERE_API_KEY", "test-api-key")

    results = [
        {
            "chunk_id": "chunk-1",
            "rrf_score": 0.02,
            "text": "A",
        },
        {
            "chunk_id": "chunk-2",
            "rrf_score": 0.05,
            "text": "B",
        },
    ]

    def mock_post(*args, **kwargs):
        raise httpx.TimeoutException("Request timed out")

    monkeypatch.setattr(
        retrieval_service.httpx,
        "post",
        mock_post,
    )

    ranked = retrieval_service.rerank_results(
        "Test query",
        results,
    )

    assert ranked[0]["chunk_id"] == "chunk-2"
    assert ranked[1]["chunk_id"] == "chunk-1"

    assert ranked[0]["reranker_provider"] == "rrf_fallback"


def test_missing_cohere_key_uses_rrf_fallback(monkeypatch):
    monkeypatch.delenv("COHERE_API_KEY", raising=False)

    results = [
        {
            "chunk_id": "chunk-1",
            "rrf_score": 0.01,
        },
        {
            "chunk_id": "chunk-2",
            "rrf_score": 0.04,
        },
    ]

    ranked = retrieval_service.rerank_results(
        "Test query",
        results,
    )

    assert ranked[0]["chunk_id"] == "chunk-2"

    assert all(
        item["reranker_provider"] == "rrf_fallback"
        for item in ranked
    )


def test_empty_reranking_results():
    assert retrieval_service.rerank_results("Test query", []) == []