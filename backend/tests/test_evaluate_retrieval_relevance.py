import json

import httpx
import pytest

from scripts import evaluate_retrieval_relevance as evaluation


def candidate(query_id="Q01", chunk_id="chunk-1", score=0.1, **overrides):
    row = {
        "query_id": query_id,
        "query_text": "What does this passage explain?",
        "candidate_rank": 1,
        "document_id": "doc-1",
        "version_id": "version-1",
        "chunk_id": chunk_id,
        "chunk_index": 1,
        "start_page": 1,
        "end_page": 2,
        "passage_text": "The passage states that attention uses weighted vectors.",
        "reranker_provider": "cohere",
        "reranker_score": score,
    }
    row.update(overrides)
    return row


def test_structured_response_is_validated_and_quote_must_be_passage_text():
    response = json.dumps({
        "suggested_label": "relevant",
        "rationale": "It directly explains the mechanism.",
        "supporting_quote": "attention uses weighted vectors",
    })

    result = evaluation.validate_judge_response(
        response,
        "The passage states that attention uses weighted vectors.",
    )

    assert result["suggested_label"] == "relevant"
    assert result["supporting_quote"] == "attention uses weighted vectors"

    with pytest.raises(evaluation.AnnotationValidationError, match="not present"):
        evaluation.validate_judge_response(
            response.replace("attention uses weighted vectors", "fabricated claim"),
            "The passage states that attention uses weighted vectors.",
        )


def test_invalid_labels_are_rejected():
    with pytest.raises(evaluation.AnnotationValidationError, match="invalid"):
        evaluation.validate_judge_response(
            json.dumps({
                "suggested_label": "mostly_relevant",
                "rationale": "Somewhat supports the query.",
                "supporting_quote": None,
            }),
            "Passage text.",
        )


def test_missing_supporting_quote_field_is_invalid_but_null_is_explicit():
    with pytest.raises(evaluation.AnnotationValidationError, match="required JSON"):
        evaluation.validate_judge_response(
            json.dumps({
                "suggested_label": "irrelevant",
                "rationale": "It provides no evidence for the query.",
            }),
            "Passage text.",
        )

    result = evaluation.validate_judge_response(
        json.dumps({
            "suggested_label": "irrelevant",
            "rationale": "It provides no evidence for the query.",
            "supporting_quote": None,
        }),
        "Passage text.",
    )
    assert result["supporting_quote"] is None

    with pytest.raises(evaluation.AnnotationValidationError, match="Use null"):
        evaluation.validate_judge_response(
            json.dumps({
                "suggested_label": "irrelevant",
                "rationale": "It provides no evidence for the query.",
                "supporting_quote": "",
            }),
            "Passage text.",
        )


def test_prompt_contains_only_query_and_passage_not_rank_or_cohere_score():
    prompt = evaluation.build_judge_prompt(
        "What does the passage say?",
        "Relevant passage content.",
    )

    assert "What does the passage say?" in prompt
    assert "Relevant passage content." in prompt
    assert "candidate_rank" not in prompt
    assert "reranker_score" not in prompt
    assert "Cohere" not in prompt


def test_api_failure_is_recorded_without_assigning_a_label(tmp_path):
    class FailedModels:
        def generate_content(self, **_kwargs):
            raise httpx.ConnectError("connection detail should not be stored")

    class FailedClient:
        models = FailedModels()

    result = evaluation.annotate_candidates(
        [candidate()],
        tmp_path / "annotations.jsonl",
        "test-model",
        client_factory=FailedClient,
    )[0]

    assert result["annotation_status"] == "failed"
    assert result["review_status"] == "annotation_failed"
    assert result["suggested_label"] is None
    assert result["error_type"] == "ConnectError"
    assert result["failure_category"] == "transport_failure"
    saved = (tmp_path / "annotations.jsonl").read_text(encoding="utf-8")
    assert "connection detail" not in saved


def test_missing_annotations_are_excluded_not_counted_as_irrelevant():
    candidates = [candidate(score=0.2), candidate(chunk_id="chunk-2", score=0.3)]

    metrics = evaluation.calculate_threshold_metrics(
        candidates,
        {},
        threshold=0.1,
    )

    assert metrics["labeled_candidate_count"] == 0
    assert metrics["unlabeled_candidate_count"] == 2
    assert metrics["candidate_precision"] == {
        "value": None,
        "numerator": 0,
        "denominator": 0,
    }
    assert metrics["irrelevant_passage_acceptance"]["denominator"] == 0


def test_annotation_coverage_counts_pending_reviews_and_successes():
    candidates = [
        candidate(chunk_id="annotated"),
        candidate(chunk_id="failed"),
    ]
    annotations = [{
        "query_id": "Q01",
        "chunk_id": "annotated",
        "suggested_label": "relevant",
        "annotation_status": "succeeded",
    }, {
        "query_id": "Q01",
        "chunk_id": "failed",
        "suggested_label": None,
        "annotation_status": "failed",
        "failure_category": "invalid_response",
    }]
    reviews = {
        ("Q01", "annotated"): {
            "review_status": "pending_human_review",
            "human_verified_label": None,
        },
        ("Q01", "failed"): {
            "review_status": "pending_human_review",
            "human_verified_label": None,
        },
    }

    counts = evaluation.annotation_counts(candidates, annotations, reviews)

    assert counts["llm_annotation_coverage"] == {
        "numerator": 1,
        "denominator": 2,
        "value": 0.5,
    }
    assert counts["human_review_pending_candidate_count"] == 2
    assert counts["human_verified_coverage"]["value"] == 0


def test_verified_human_label_is_used_in_final_metrics_and_preserved(tmp_path):
    row = candidate()
    workbook_path = tmp_path / evaluation.OUTPUT_FILES["workbook"]
    evaluation.create_review_workbook(
        tmp_path,
        [row],
        [{
            "query_id": "Q01",
            "chunk_id": "chunk-1",
            "suggested_label": "irrelevant",
            "rationale": "The suggestion does not fit.",
            "supporting_quote": None,
            "judge_model": "test-model",
            "annotation_method": evaluation.ANNOTATION_METHOD,
            "review_status": "pending_human_review",
        }],
    )
    from openpyxl import load_workbook

    workbook = load_workbook(workbook_path)
    sheet = workbook["Review"]
    label_column = evaluation.WORKBOOK_COLUMNS.index("human_verified_label") + 1
    status_column = evaluation.WORKBOOK_COLUMNS.index("review_status") + 1
    sheet.cell(row=2, column=label_column).value = "relevant"
    sheet.cell(row=2, column=status_column).value = "human_verified"
    workbook.save(workbook_path)

    evaluation.create_review_workbook(
        tmp_path,
        [row],
        [{
            "query_id": "Q01",
            "chunk_id": "chunk-1",
            "suggested_label": "irrelevant",
            "rationale": "The automated suggestion remains separate.",
            "supporting_quote": None,
            "judge_model": "test-model",
            "annotation_method": evaluation.ANNOTATION_METHOD,
            "review_status": "pending_human_review",
        }],
    )
    reviews = evaluation.read_human_reviews(workbook_path)
    final_labels = evaluation._final_labels(reviews)

    assert final_labels[("Q01", "chunk-1")] == "relevant"
    assert reviews[("Q01", "chunk-1")]["human_verified_label"] == "relevant"


def test_threshold_boundary_is_inclusive():
    candidates = [
        candidate(chunk_id="equal", score=0.1),
        candidate(chunk_id="below", score=0.0999),
    ]
    labels = {
        ("Q01", "equal"): "relevant",
        ("Q01", "below"): "irrelevant",
    }

    metrics = evaluation.calculate_threshold_metrics(
        candidates,
        labels,
        threshold=0.1,
    )

    assert metrics["accepted_labeled_candidate_count"] == 1
    assert metrics["candidate_precision"]["value"] == 1
    assert metrics["candidate_recall"]["value"] == 1


def test_partial_relevance_sensitivity_is_reported():
    candidates = [
        candidate(chunk_id="partial", score=0.4),
        candidate(chunk_id="full", score=0.02),
        candidate(chunk_id="negative", score=0.3),
    ]
    labels = {
        ("Q01", "partial"): "partially_relevant",
        ("Q01", "full"): "relevant",
        ("Q01", "negative"): "irrelevant",
    }

    primary = evaluation.calculate_threshold_metrics(
        candidates,
        labels,
        threshold=0.1,
        partial_as_relevant=True,
    )
    strict = evaluation.calculate_threshold_metrics(
        candidates,
        labels,
        threshold=0.1,
        partial_as_relevant=False,
    )

    assert primary["candidate_precision"]["value"] == 0.5
    assert primary["candidate_recall"]["value"] == 0.5
    assert strict["candidate_precision"]["value"] == 0
    assert strict["candidate_recall"]["value"] == 0
    assert primary["relevant_passage_retention"]["value"] == 0
    assert strict["relevant_passage_retention"]["value"] == 0


def test_query_coverage_and_answerability_require_fully_labeled_queries():
    candidates = [
        candidate("answerable", "full-low", 0.01),
        candidate("answerable", "partial-high", 0.8),
        candidate("unanswerable", "partial", 0.9),
        candidate("unanswerable", "irrelevant", 0.7),
        candidate("incomplete", "known-partial", 0.9),
        candidate("incomplete", "missing", 0.9),
    ]
    labels = {
        ("answerable", "full-low"): "relevant",
        ("answerable", "partial-high"): "partially_relevant",
        ("unanswerable", "partial"): "partially_relevant",
        ("unanswerable", "irrelevant"): "irrelevant",
        ("incomplete", "known-partial"): "partially_relevant",
    }

    metrics = evaluation.calculate_threshold_metrics(
        candidates,
        labels,
        threshold=0.1,
    )

    assert metrics["fully_annotated_query_count"] == 2
    assert metrics["answerable_query_count"] == 1
    assert metrics["query_level_evidence_coverage"] == {
        "value": 1,
        "numerator": 1,
        "denominator": 1,
    }
    assert metrics[
        "answerable_queries_with_no_retained_fully_relevant_passage"
    ] == {"count": 1, "denominator": 1}
    assert metrics[
        "unanswerable_queries_with_accepted_irrelevant_passage"
    ] == {"count": 1, "denominator": 1}


def test_rrf_fallback_is_excluded_from_cohere_thresholds():
    fallback = candidate(
        score=0.99,
        reranker_provider="rrf_fallback",
        reranker_score=0.99,
        rrf_score=0.99,
    )

    metrics = evaluation.calculate_threshold_metrics(
        [fallback],
        {("Q01", "chunk-1"): "relevant"},
        threshold=0.1,
    )

    assert metrics["scored_candidate_count"] == 0
    assert metrics["accepted_labeled_candidate_count"] == 0
    assert metrics["average_candidates_retained_per_query"]["value"] == 0


def test_metric_calculations_are_reproducible():
    candidates = [
        candidate(chunk_id="relevant", score=0.8),
        candidate(chunk_id="partial", score=0.1),
        candidate(chunk_id="irrelevant", score=0.03),
    ]
    labels = {
        ("Q01", "relevant"): "relevant",
        ("Q01", "partial"): "partially_relevant",
        ("Q01", "irrelevant"): "irrelevant",
    }

    first = evaluation.calculate_threshold_metrics(
        candidates,
        labels,
        threshold=0.1,
        partial_as_relevant=True,
    )
    second = evaluation.calculate_threshold_metrics(
        candidates,
        labels,
        threshold=0.1,
        partial_as_relevant=True,
    )

    assert first == second
