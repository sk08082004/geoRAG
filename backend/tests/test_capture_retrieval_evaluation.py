import csv
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from scripts import capture_retrieval_evaluation as capture
from app.services import retrieval_service


@pytest.fixture(autouse=True)
def disable_real_capture_delay(monkeypatch):
    monkeypatch.setattr(capture.time, "sleep", lambda _seconds: None)


class FakeDatabase:
    def __init__(self):
        self.closed = False

    def execute(self, _statement):
        row = SimpleNamespace(
            document_id="document-1",
            document_title="Evaluation source",
            version_id="version-1",
            version_number=1,
            sha256="a" * 64,
            status="completed",
        )
        return SimpleNamespace(all=lambda: [row])

    def rollback(self):
        pass

    def close(self):
        self.closed = True


def _hybrid_result(**overrides):
    result = {
        "document_id": "document-1",
        "version_id": "version-1",
        "chunk_id": "chunk-1",
        "chunk_index": 3,
        "start_page": 4,
        "end_page": 5,
        "text": "Passage text for evaluation.",
    }
    result.update(overrides)
    return result


def _read_jsonl(path: Path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def test_capture_serializes_metadata_and_null_optional_scores(tmp_path):
    db = FakeDatabase()
    calls = []

    def retrieve(*, db, query, limit):
        calls.append((query, limit))
        return [_hybrid_result()]

    metadata = capture.capture_dataset(
        output_dir=tmp_path,
        session_factory=lambda: db,
        retrieval_function=retrieve,
    )

    rows = _read_jsonl(tmp_path / "retrieval_candidates.jsonl")
    candidate = rows[0]
    assert metadata["query_count"] == 24
    assert metadata["successful_query_count"] == 24
    assert metadata["failed_query_count"] == 0
    assert metadata["candidate_count"] == 24
    assert (
        metadata["retrieval_configuration"][
            "delay_between_queries_seconds"
        ]
        == 7.0
    )
    assert len(calls) == 24
    assert all(limit == 5 for _, limit in calls)
    assert db.closed

    assert candidate["query_id"] == "Q01"
    assert candidate["query_text"] == capture.QUERY_MANIFEST[0]["query_text"]
    assert candidate["candidate_rank"] == 1
    assert candidate["document_id"] == "document-1"
    assert candidate["version_id"] == "version-1"
    assert candidate["chunk_id"] == "chunk-1"
    assert candidate["chunk_index"] == 3
    assert candidate["start_page"] == 4
    assert candidate["end_page"] == 5
    assert candidate["passage_text"] == "Passage text for evaluation."
    for field in (
        "semantic_score",
        "semantic_rank",
        "keyword_score",
        "keyword_rank",
        "rrf_score",
        "rrf_rank",
        "reranker_score",
        "reranker_rank",
        "reranker_provider",
        "reranker_fallback_reason",
    ):
        assert candidate[field] is None
    assert candidate["relevance_label"] is None
    assert candidate["label_rationale"] is None

    manifest = json.loads(
        (tmp_path / "query_manifest.json").read_text(encoding="utf-8")
    )
    assert len(manifest["queries"]) == 24
    assert manifest["queries"][0]["query_id"] == "Q01"
    assert manifest["queries"][0]["query_group"] == "A"

    with (tmp_path / "retrieval_candidates.csv").open(
        encoding="utf-8-sig",
        newline="",
    ) as csv_file:
        csv_rows = list(csv.DictReader(csv_file))
    assert len(csv_rows) == 24
    assert csv_rows[0]["semantic_score"] == "null"
    assert csv_rows[0]["relevance_label"] == "null"


def test_capture_waits_between_queries_but_not_before_first(
    tmp_path,
    monkeypatch,
):
    events = []

    def sleep(seconds):
        events.append(("sleep", seconds))

    def retrieve(*, db, query, limit):
        events.append(("query", query))
        return []

    monkeypatch.setattr(capture.time, "sleep", sleep)
    metadata = capture.capture_dataset(
        output_dir=tmp_path,
        session_factory=FakeDatabase,
        retrieval_function=retrieve,
        delay_between_queries_seconds=2.5,
    )

    assert events[0] == ("query", capture.QUERY_MANIFEST[0]["query_text"])
    assert len([event for event in events if event[0] == "sleep"]) == 23
    assert events[1] == ("sleep", 2.5)
    assert events[2] == ("query", capture.QUERY_MANIFEST[1]["query_text"])
    assert metadata["retrieval_configuration"][
        "delay_between_queries_seconds"
    ] == 2.5


def test_negative_capture_delay_is_rejected_before_starting(tmp_path):
    with pytest.raises(ValueError, match="non-negative"):
        capture.capture_dataset(
            output_dir=tmp_path,
            session_factory=lambda: pytest.fail(
                "session should not be opened for invalid delay"
            ),
            delay_between_queries_seconds=-0.1,
        )


def test_cli_rejects_negative_delay_and_accepts_zero(capsys):
    with pytest.raises(SystemExit) as error:
        capture.main(["--delay-between-queries-seconds", "-1"])

    assert error.value.code == 2
    assert "non-negative" in capsys.readouterr().err
    assert capture._non_negative_float("0") == 0


def test_capture_uses_hybrid_pipeline_and_keeps_cohere_candidate_below_threshold(
    tmp_path,
    monkeypatch,
):
    db = FakeDatabase()
    observed_queries = []

    def semantic_search(query, limit, document_id=None, version_id=None):
        return [{
            **_hybrid_result(),
            "score": 0.7,
        }]

    def keyword_search(db, query, limit, document_id=None, version_id=None):
        return []

    def rerank_results(query, results, **_kwargs):
        observed_queries.append(query)
        return [{
            **results[0],
            "reranker_provider": "cohere",
            "reranker_score": 0.09,
            "reranker_rank": 1,
        }]

    monkeypatch.setattr(
        retrieval_service,
        "semantic_search",
        semantic_search,
    )
    monkeypatch.setattr(
        retrieval_service,
        "keyword_search",
        keyword_search,
    )
    monkeypatch.setattr(
        retrieval_service,
        "rerank_results",
        rerank_results,
    )

    metadata = capture.capture_dataset(
        output_dir=tmp_path,
        session_factory=lambda: db,
    )

    rows = _read_jsonl(tmp_path / "retrieval_candidates.jsonl")
    assert len(rows) == 24
    assert metadata["candidate_count"] == 24
    assert len(observed_queries) == 24
    assert rows[0]["reranker_provider"] == "cohere"
    assert rows[0]["reranker_score"] == 0.09
    assert rows[0]["semantic_score"] == 0.7
    assert rows[0]["rrf_score"] > 0
    assert rows[0]["relevance_label"] is None


def test_capture_records_rrf_fallback_without_cohere_scores(
    tmp_path,
):
    fallback_result = _hybrid_result(
        rrf_score=0.03,
        reranker_rank=1,
        reranker_provider="rrf_fallback",
    )

    def retrieve(*, db, query, limit):
        capture.RETRIEVAL_LOGGER.warning(
            "COHERE_API_KEY is missing. Using RRF fallback."
        )
        return [fallback_result]

    metadata = capture.capture_dataset(
        output_dir=tmp_path,
        session_factory=FakeDatabase,
        retrieval_function=retrieve,
    )

    rows = _read_jsonl(tmp_path / "retrieval_candidates.jsonl")
    assert metadata["provider_query_counts"] == {"rrf_fallback": 24}
    assert rows[0]["reranker_provider"] == "rrf_fallback"
    assert rows[0]["reranker_fallback_reason"] == "cohere_api_key_missing"
    assert rows[0]["rrf_score"] == 0.03
    assert rows[0]["rrf_rank"] == 1
    assert rows[0]["reranker_rank"] == 1
    assert rows[0]["reranker_score"] is None
    assert "COHERE_API_KEY" not in (
        tmp_path / "capture_metadata.json"
    ).read_text(encoding="utf-8")


def test_capture_records_failed_queries_and_continues(tmp_path):
    calls = 0

    def retrieve(*, db, query, limit):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("sensitive exception detail")
        return [_hybrid_result()]

    metadata = capture.capture_dataset(
        output_dir=tmp_path,
        session_factory=FakeDatabase,
        retrieval_function=retrieve,
    )

    rows = _read_jsonl(tmp_path / "retrieval_candidates.jsonl")
    persisted_metadata = json.loads(
        (tmp_path / "capture_metadata.json").read_text(encoding="utf-8")
    )
    assert calls == 24
    assert metadata["failed_query_count"] == 1
    assert metadata["failed_queries"] == [{
        "query_id": "Q01",
        "error_type": "RuntimeError",
        "failure_reason": "retrieval_failed:RuntimeError",
    }]
    assert persisted_metadata["query_results"][0]["status"] == "failed"
    assert len(rows) == 23
    assert "sensitive exception detail" not in (
        tmp_path / "capture_metadata.json"
    ).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("failure_kind", "expected_category"),
    [
        ("http", None),
        ("timeout", "timeout"),
        ("network", "network"),
    ],
)
def test_capture_propagates_safe_cohere_failure_diagnostics_to_metadata(
    tmp_path,
    monkeypatch,
    failure_kind,
    expected_category,
):
    monkeypatch.setenv("COHERE_API_KEY", "test-api-key")

    def post(*args, **kwargs):
        if failure_kind == "timeout":
            raise httpx.ReadTimeout("private timeout detail")
        if failure_kind == "network":
            raise httpx.ConnectError("private connection detail")
        return httpx.Response(
            429,
            json={
                "code": "rate_limit_exceeded",
                "message": (
                    "Authorization: Bearer hidden-key "
                    "api_key=another-hidden-key"
                ),
                "debug": "sensitive response body",
            },
            request=httpx.Request(
                "POST",
                retrieval_service.COHERE_RERANK_URL,
            ),
        )

    monkeypatch.setattr(retrieval_service.httpx, "post", post)

    def retrieve(*, db, query, limit):
        return retrieval_service.rerank_results(
            query,
            [
                _hybrid_result(
                    rrf_score=0.01,
                    text="Candidate passage",
                )
            ],
        )

    capture.capture_dataset(
        output_dir=tmp_path,
        session_factory=FakeDatabase,
        retrieval_function=retrieve,
    )

    metadata_text = (
        tmp_path / "capture_metadata.json"
    ).read_text(encoding="utf-8")
    metadata = json.loads(metadata_text)
    first_query = metadata["query_results"][0]
    first_candidate = _read_jsonl(
        tmp_path / "retrieval_candidates.jsonl"
    )[0]
    diagnostic = first_query["reranker_fallback_diagnostic"]

    assert first_query["reranker_provider"] == "rrf_fallback"
    assert first_candidate["reranker_provider"] == "rrf_fallback"
    assert first_candidate["reranker_score"] is None
    assert first_query["reranker_fallback_reason"].startswith(
        "cohere_reranking_failed:"
    )
    if failure_kind == "http":
        assert diagnostic["status_code"] == 429
        assert diagnostic["provider_code"] == "rate_limit_exceeded"
        assert "hidden-key" not in metadata_text
        assert "sensitive response body" not in metadata_text
    else:
        assert diagnostic["category"] == expected_category
        assert "status_code" not in diagnostic
        assert "provider_code" not in diagnostic
        assert "provider_message" not in diagnostic
    assert "private timeout detail" not in metadata_text
    assert "private connection detail" not in metadata_text

