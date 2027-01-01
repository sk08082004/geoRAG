import httpx
import pytest

from app.services import retrieval_service


def test_http_status_error_logs_safe_provider_diagnostics(
    monkeypatch,
    caplog,
):
    monkeypatch.setenv("COHERE_API_KEY", "test-api-key")
    caplog.set_level("WARNING", logger="app.services.retrieval_service")
    results = [
        {"chunk_id": "chunk-1", "rrf_score": 0.02, "text": "A"},
        {"chunk_id": "chunk-2", "rrf_score": 0.05, "text": "B"},
    ]
    response = httpx.Response(
        429,
        json={
            "code": "rate_limit_exceeded",
            "message": (
                "Authorization: Bearer hidden-provider-secret "
                "api_key=sk-test-secret"
            ),
            "debug": "unfiltered-response-body",
        },
        request=httpx.Request(
            "POST",
            retrieval_service.COHERE_RERANK_URL,
        ),
    )
    monkeypatch.setattr(
        retrieval_service.httpx,
        "post",
        lambda *args, **kwargs: response,
    )

    ranked = retrieval_service.rerank_results("Test query", results)

    diagnostic = next(
        record.getMessage()
        for record in caplog.records
        if "Cohere reranking failed" in record.getMessage()
    )
    assert "HTTPStatusError" in diagnostic
    assert "status_code=429" in diagnostic
    assert "provider_code=rate_limit_exceeded" in diagnostic
    assert "provider_message=" in diagnostic
    assert "hidden-provider-secret" not in diagnostic
    assert "sk-test-secret" not in diagnostic
    assert "unfiltered-response-body" not in diagnostic
    assert [item["chunk_id"] for item in ranked] == ["chunk-2", "chunk-1"]
    assert all(item["reranker_provider"] == "rrf_fallback" for item in ranked)
    assert all("reranker_score" not in item for item in ranked)


@pytest.mark.parametrize(
    ("exception", "category"),
    [
        (
            httpx.TimeoutException("private timeout detail"),
            "category=timeout",
        ),
        (
            httpx.ConnectError("private connection detail"),
            "category=network",
        ),
    ],
)
def test_timeout_and_network_errors_are_separately_logged(
    monkeypatch,
    caplog,
    exception,
    category,
):
    monkeypatch.setenv("COHERE_API_KEY", "test-api-key")
    caplog.set_level("WARNING", logger="app.services.retrieval_service")

    def fail_request(*args, **kwargs):
        raise exception

    monkeypatch.setattr(retrieval_service.httpx, "post", fail_request)

    ranked = retrieval_service.rerank_results(
        "Test query",
        [{"chunk_id": "chunk-1", "rrf_score": 0.01, "text": "A"}],
    )

    diagnostic = next(
        record.getMessage()
        for record in caplog.records
        if "Cohere reranking failed" in record.getMessage()
    )
    assert category in diagnostic
    assert str(exception) not in diagnostic
    assert ranked[0]["reranker_provider"] == "rrf_fallback"
    assert "reranker_score" not in ranked[0]


def test_global_and_facet_fallbacks_share_safe_request_diagnostics(
    monkeypatch,
    caplog,
):
    monkeypatch.setenv("COHERE_API_KEY", "test-api-key")
    caplog.set_level("WARNING", logger="app.services.retrieval_service")
    query = "How does Alpha support Beta?"
    alpha_text = "Alpha private document passage"
    beta_text = "Beta private document passage"

    def semantic_search(query, **_kwargs):
        if "alpha" in query.lower():
            return [{
                "chunk_id": "alpha",
                "score": 0.9,
                "rrf_score": 0.02,
                "text": alpha_text,
            }]
        return [{
            "chunk_id": "beta",
            "score": 0.8,
            "rrf_score": 0.01,
            "text": beta_text,
        }]

    def fail_request(url, *, json, **_kwargs):
        echoed_text = " ".join(json["documents"])
        response = httpx.Response(
            429,
            json={
                "code": "rate_limit_exceeded",
                "message": (
                    f"Rejected {json['query']} {echoed_text} "
                    "Authorization: Bearer hidden-provider-secret "
                    "api_key=sk-test-secret"
                ),
                "debug": "unfiltered-response-body",
            },
            request=httpx.Request("POST", url),
        )
        return response

    monkeypatch.setattr(
        retrieval_service,
        "semantic_search",
        semantic_search,
    )
    monkeypatch.setattr(
        retrieval_service,
        "keyword_search",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr(retrieval_service.httpx, "post", fail_request)

    ranked = retrieval_service.hybrid_search(None, query, limit=2)

    diagnostics = [
        record.reranker_fallback_diagnostic
        for record in caplog.records
        if hasattr(record, "reranker_fallback_diagnostic")
    ]
    assert len(diagnostics) == 3
    assert [
        item["call_scope"] for item in diagnostics
    ].count("global") == 1
    facet_diagnostics = [
        item for item in diagnostics if item["call_scope"] == "facet"
    ]
    assert sorted(item["facet_index"] for item in facet_diagnostics) == [1, 2]
    assert all(
        item["facet_index"] is None
        for item in diagnostics
        if item["call_scope"] == "global"
    )
    assert len({item["request_id"] for item in diagnostics}) == 1
    assert all(
        item["reason"] == "cohere_reranking_failed"
        and item["exception_type"] == "HTTPStatusError"
        and item["category"] is None
        and item["status_code"] == 429
        and item["provider_code"] == "rate_limit_exceeded"
        for item in diagnostics
    )
    assert all(
        item["provider_message"] is not None
        for item in diagnostics
    )
    assert all(
        item["reranker_provider"] == "rrf_fallback"
        for item in ranked
    )
    assert query not in caplog.text
    assert alpha_text not in caplog.text
    assert beta_text not in caplog.text
    assert "hidden-provider-secret" not in caplog.text
    assert "sk-test-secret" not in caplog.text
    assert "test-api-key" not in caplog.text
    assert "unfiltered-response-body" not in caplog.text


def test_torpedo_facet_reserves_topic_specific_best_result(monkeypatch):
    query = (
        "How might technology transfer policy relate to DRDO torpedo "
        "development described in the torpedo monograph?"
    )
    original_query = query
    topics = [
        "technology transfer policy",
        "DRDO torpedo development described in the torpedo monograph",
    ]
    policy_results = [
        {
            "chunk_id": f"policy-{index}",
            "document_id": "tot-policy",
            "score": 0.9,
            "text": "Technology transfer policy evidence",
        }
        for index in range(2)
    ]
    fillers = [
        {
            "chunk_id": f"filler-{index}",
            "document_id": "other-document",
            "score": 0.7,
            "text": "Other retrieved evidence",
        }
        for index in range(4, 20)
    ]
    annual_report = {
        "chunk_id": "annual-report",
        "document_id": "annual-report",
        "score": 0.8,
        "text": "DRDO torpedo expertise, no monograph evidence",
    }
    torpedo = {
        "chunk_id": "torpedo",
        "document_id": "torpedo-monograph",
        "score": 0.75,
        "text": "Torpedo monograph title and development evidence",
    }
    global_order = [
        "policy-0",
        "policy-1",
        "annual-report",
        *[result["chunk_id"] for result in fillers],
        "torpedo",
    ]
    rerank_calls = []

    def semantic_search(query, **_kwargs):
        if "technology transfer" in query:
            return [*policy_results, *fillers]
        if "torpedo" in query:
            return [annual_report, torpedo]
        return []

    def rerank_results(query, results, **_kwargs):
        call = {
            "query": query,
            "candidate_ids": [result["chunk_id"] for result in results],
        }
        order = (
            global_order
            if query == original_query
            else ["torpedo", "annual-report"]
            if query == topics[1]
            else ["policy-0", "policy-1", *[
                result["chunk_id"] for result in fillers
            ]]
        )
        results_by_id = {result["chunk_id"]: result for result in results}
        ranked = [
            {
                **results_by_id[chunk_id],
                "reranker_rank": rank,
                "reranker_score": 0.5 - rank / 100,
                "reranker_provider": "cohere",
            }
            for rank, chunk_id in enumerate(order, 1)
            if chunk_id in results_by_id
        ]
        call["ranked_ids"] = [result["chunk_id"] for result in ranked]
        rerank_calls.append(call)
        return ranked

    monkeypatch.setattr(
        retrieval_service,
        "semantic_search",
        semantic_search,
    )
    monkeypatch.setattr(
        retrieval_service,
        "keyword_search",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr(retrieval_service, "rerank_results", rerank_results)

    results = retrieval_service.hybrid_search(None, query, limit=8)

    assert [call["query"] for call in rerank_calls] == [
        original_query,
        *topics,
    ]
    assert rerank_calls[1]["candidate_ids"] == [
        "policy-0",
        "policy-1",
        *[f"filler-{index}" for index in range(4, 20)],
    ]
    assert rerank_calls[2]["candidate_ids"] == [
        "annual-report",
        "torpedo",
    ]
    assert rerank_calls[2]["ranked_ids"][0] == "torpedo"
    assert [result["chunk_id"] for result in results] == [
        "policy-0",
        "torpedo",
        "policy-1",
        "annual-report",
        "filler-4",
        "filler-5",
        "filler-6",
        "filler-7",
    ]
    assert [result["chunk_id"] for result in results[:2]] == [
        "policy-0",
        "torpedo",
    ]
    assert results[1]["reranker_rank"] == 20
    assert results[1]["reranker_score"] == pytest.approx(0.3)
    annual_result = next(
        result
        for result in results
        if result["chunk_id"] == "annual-report"
    )
    assert annual_result["reranker_rank"] == 3
    assert annual_result["reranker_score"] > results[1]["reranker_score"]
    assert {result["document_id"] for result in results} >= {
        "tot-policy",
        "torpedo-monograph",
    }
    assert len({result["chunk_id"] for result in results}) == len(results)
    assert len(results) == 8


def test_dap_tpcr_relation_query_keeps_both_documents(monkeypatch):
    query = (
        "How do DAP 2020 procurement procedures support the indigenous "
        "technology development goals described in TPCR 2025?"
    )
    dap = {
        "chunk_id": "dap",
        "document_id": "dap-2020",
        "score": 0.9,
        "text": "DAP procurement evidence",
    }
    tpcr = {
        "chunk_id": "tpcr",
        "document_id": "tpcr-2025",
        "score": 0.8,
        "text": "TPCR technology development evidence",
    }
    monkeypatch.setattr(
        retrieval_service,
        "semantic_search",
        lambda query, **_kwargs: [dap] if "DAP 2020" in query else [tpcr],
    )
    monkeypatch.setattr(
        retrieval_service,
        "keyword_search",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr(
        retrieval_service,
        "rerank_results",
        lambda query, results, **_kwargs: list(reversed(results)),
    )

    results = retrieval_service.hybrid_search(None, query, limit=8)

    assert {result["document_id"] for result in results} == {
        "dap-2020",
        "tpcr-2025",
    }


def test_annual_report_torpedo_query_keeps_both_documents(monkeypatch):
    query = (
        "What does the Ministry of Defence Annual Report say about DRDO "
        "research and development, and how does that relate to the torpedo "
        "system design monograph?"
    )
    annual_report = {
        "chunk_id": "annual-report",
        "document_id": "annual-report",
        "score": 0.9,
        "text": "Annual Report DRDO research evidence",
    }
    torpedo = {
        "chunk_id": "torpedo",
        "document_id": "torpedo-monograph",
        "score": 0.8,
        "text": "Torpedo system design monograph evidence",
    }
    monkeypatch.setattr(
        retrieval_service,
        "semantic_search",
        lambda query, **_kwargs: (
            [annual_report] if "Annual Report" in query else [torpedo]
        ),
    )
    monkeypatch.setattr(
        retrieval_service,
        "keyword_search",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr(
        retrieval_service,
        "rerank_results",
        lambda query, results, **_kwargs: [
            {**result, "reranker_rank": rank}
            for rank, result in enumerate(
                sorted(
                    results,
                    key=lambda result: result["document_id"]
                    == "annual-report",
                ),
                1,
            )
        ],
    )

    results = retrieval_service.hybrid_search(None, query, limit=8)

    assert {result["document_id"] for result in results} == {
        "annual-report",
        "torpedo-monograph",
    }


def test_single_document_query_keeps_original_ranking(monkeypatch):
    query = "How does InceptionV3 perform on the breast cancer dataset?"
    candidates = [
        {"chunk_id": f"chunk-{index}", "score": 1.0, "text": "Evidence"}
        for index in range(3)
    ]
    calls = []
    rerank_calls = []

    def rerank(query, results, **kwargs):
        rerank_calls.append({
            "query": query,
            "candidate_ids": [
                result["chunk_id"] for result in results
            ],
            "call_scope": kwargs["call_scope"],
        })
        return list(reversed(results))

    monkeypatch.setattr(
        retrieval_service,
        "semantic_search",
        lambda query, **_kwargs: calls.append(query) or candidates,
    )
    monkeypatch.setattr(
        retrieval_service,
        "keyword_search",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr(
        retrieval_service,
        "rerank_results",
        rerank,
    )

    results = retrieval_service.hybrid_search(None, query, limit=2)

    assert calls == [query]
    assert rerank_calls == [{
        "query": query,
        "candidate_ids": ["chunk-0", "chunk-1", "chunk-2"],
        "call_scope": "global",
    }]
    assert [result["chunk_id"] for result in results] == ["chunk-2", "chunk-1"]


def test_topic_reservations_do_not_exceed_requested_limit(monkeypatch):
    query = "How does Alpha support Beta?"
    evidence = [
        {
            "chunk_id": "alpha",
            "document_id": "alpha",
            "score": 0.9,
            "text": "Alpha evidence",
        },
        {
            "chunk_id": "beta",
            "document_id": "beta",
            "score": 0.8,
            "text": "Beta evidence",
        },
    ]
    monkeypatch.setattr(
        retrieval_service,
        "semantic_search",
        lambda query, **_kwargs: [
            result
            for result in evidence
            if result["document_id"].lower() in query.lower()
        ],
    )
    monkeypatch.setattr(
        retrieval_service,
        "keyword_search",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr(
        retrieval_service,
        "rerank_results",
        lambda query, results, **_kwargs: list(results),
    )

    results = retrieval_service.hybrid_search(None, query, limit=1)

    assert len(results) == 1


def test_topic_reservations_do_not_duplicate_a_shared_chunk(monkeypatch):
    query = "How does Alpha support Beta?"
    shared = {
        "chunk_id": "shared",
        "document_id": "shared",
        "score": 0.9,
        "text": "Evidence retrieved by both facets",
    }
    alpha = {
        "chunk_id": "alpha",
        "document_id": "alpha",
        "score": 0.8,
        "text": "Alpha evidence",
    }
    beta = {
        "chunk_id": "beta",
        "document_id": "beta",
        "score": 0.7,
        "text": "Beta evidence",
    }

    monkeypatch.setattr(
        retrieval_service,
        "semantic_search",
        lambda query, **_kwargs: (
            [shared, alpha] if "Alpha" in query else [shared, beta]
        ),
    )
    monkeypatch.setattr(
        retrieval_service,
        "keyword_search",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr(
        retrieval_service,
        "rerank_results",
        lambda query, results, **_kwargs: (
            sorted(results, key=lambda result: result["chunk_id"] != "shared")
            if query != "How does Alpha support Beta?"
            else list(results)
        ),
    )

    results = retrieval_service.hybrid_search(None, query, limit=8)

    assert [result["chunk_id"] for result in results[:2]] == [
        "shared",
        "beta",
    ]
    assert len({result["chunk_id"] for result in results}) == len(results)


def test_missing_facet_evidence_does_not_add_other_documents(monkeypatch):
    query = (
        "How might technology transfer policy relate to DRDO torpedo "
        "development described in the torpedo monograph?"
    )
    policy = {
        "chunk_id": "policy",
        "document_id": "tot-policy",
        "score": 0.9,
        "text": "Technology transfer policy evidence",
    }
    monkeypatch.setattr(
        retrieval_service,
        "semantic_search",
        lambda query, **_kwargs: [policy] if "technology transfer" in query else [],
    )
    monkeypatch.setattr(
        retrieval_service,
        "keyword_search",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr(
        retrieval_service,
        "rerank_results",
        lambda query, results, **_kwargs: results,
    )

    results = retrieval_service.hybrid_search(None, query, limit=8)

    assert len(results) == 1
    assert results[0]["document_id"] == "tot-policy"
