"""Capture top-five results from geoRAG's existing hybrid retrieval pipeline."""

import argparse
import csv
from datetime import datetime, timezone
import inspect
import json
import logging
import math
import os
from pathlib import Path
import re
import sys
import time

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
LOCAL_BACKEND_DIR = REPO_ROOT / "others" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select

from app.database import SessionLocal
from app.main import settings
from app.models import Document, DocumentVersion
from app.services import retrieval_service
from app.services.embedding_service import EMBEDDING_MODEL
from app.services.vector_store import COLLECTION_NAME


LIMIT = 5
DEFAULT_OUTPUT_DIR = (
    LOCAL_BACKEND_DIR
    / "evaluation"
    / "retrieval_benchmark"
)

QUERIES = [
    ("A", "What is multi-head attention?"),
    ("A", "Explain how self-attention works."),
    ("A", "What is multicollinearity?"),
    ("A", "How does Lasso regression help with multicollinearity?"),
    ("A", "Explain multiclass classification."),
    ("A", "How does face detection using CNN-based methods work?"),
    ("A", "What is a convolutional neural network?"),
    ("A", "Explain the role of attention mechanisms in neural networks."),
    ("B", "What is multiheading?"),
    ("B", "What is the difference between multi-head attention and multiheading?"),
    ("B", "Is multiclass classification the same as multicollinearity?"),
    ("B", "How is face detection different from image classification?"),
    ("B", "What is the difference between attention and self-attention?"),
    ("B", "Explain the difference between CNN and RNN."),
    ("C", "Explain multi-head attention and why multiple attention heads are used."),
    ("C", "Explain self-attention and how query, key and value vectors interact."),
    ("C", "Explain multicollinearity, its effect on regression and how it can be addressed."),
    ("C", "Explain CNN-based face detection and the role of bounding boxes."),
    ("D", "MHA"),
    ("D", "Attention"),
    ("D", "CNN"),
    ("D", "Multiple heads"),
    ("E", "Explain blockchain consensus mechanisms."),
    ("E", "What evidence does this document provide about quantum computing?"),
]

QUERY_MANIFEST = [
    {
        "query_id": f"Q{index:02d}",
        "query_group": category,
        "query_text": query,
    }
    for index, (category, query) in enumerate(QUERIES, start=1)
]

CANDIDATE_FIELDS = [
    "query_id",
    "query_text",
    "candidate_rank",
    "document_id",
    "version_id",
    "chunk_id",
    "chunk_index",
    "start_page",
    "end_page",
    "passage_text",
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
    "relevance_label",
    "label_rationale",
]

RETRIEVAL_LOGGER = logging.getLogger(retrieval_service.__name__)


class _FallbackReasonHandler(logging.Handler):
    """Capture structured, safe fallback diagnostics for one query."""

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.reasons = []
        self.diagnostic = None

    def emit(self, record):
        diagnostic = getattr(record, "reranker_fallback_diagnostic", None)
        if isinstance(diagnostic, dict):
            reason = diagnostic.get("reason")
            if reason not in {
                "cohere_api_key_missing",
                "no_usable_document_text",
                "cohere_reranking_failed",
            }:
                return

            self.diagnostic = {"reason": reason}
            exception_type = diagnostic.get("exception_type")
            if isinstance(exception_type, str) and re.fullmatch(
                r"[A-Za-z0-9_]{1,64}",
                exception_type,
            ):
                self.diagnostic["exception_type"] = exception_type

            category = diagnostic.get("category")
            if category in {"timeout", "network", "request"}:
                self.diagnostic["category"] = category

            status_code = diagnostic.get("status_code")
            if (
                isinstance(status_code, int)
                and not isinstance(status_code, bool)
                and 100 <= status_code <= 599
            ):
                self.diagnostic["status_code"] = status_code

            provider_code = diagnostic.get("provider_code")
            if (
                isinstance(provider_code, str)
                and re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", provider_code)
                and not re.fullmatch(r"[A-Za-z0-9]{24,}", provider_code)
            ):
                self.diagnostic["provider_code"] = provider_code

            provider_message = retrieval_service._sanitize_provider_message(
                diagnostic.get("provider_message")
            )
            if provider_message:
                self.diagnostic["provider_message"] = provider_message

            self.reasons.append(self.reason)
            return

        message = record.getMessage()
        if "COHERE_API_KEY is missing" in message:
            self.diagnostic = {"reason": "cohere_api_key_missing"}
            self.reasons.append("cohere_api_key_missing")
        elif "No usable document text" in message:
            self.diagnostic = {"reason": "no_usable_document_text"}
            self.reasons.append("no_usable_document_text")
        else:
            match = re.search(
                r"Cohere reranking failed \(([A-Za-z0-9_]+)",
                message,
            )
            if match:
                self.diagnostic = {
                    "reason": "cohere_reranking_failed",
                    "exception_type": match.group(1),
                }
                status_match = re.search(
                    r"status_code=(\d{3})",
                    message,
                )
                if status_match:
                    self.diagnostic["status_code"] = int(
                        status_match.group(1)
                    )
                self.reasons.append(self.reason)

    @property
    def reason(self):
        if self.diagnostic is None:
            return None

        diagnostic = self.diagnostic
        reason = diagnostic["reason"]
        if reason != "cohere_reranking_failed":
            return reason

        category = diagnostic.get("category")
        exception_type = diagnostic.get("exception_type")
        detail = category or exception_type
        if detail:
            reason += f":{detail}"
        status_code = diagnostic.get("status_code")
        if status_code is not None:
            reason += f";status_code={status_code}"
        provider_code = diagnostic.get("provider_code")
        if provider_code:
            reason += f";provider_code={provider_code}"
        provider_message = diagnostic.get("provider_message")
        if provider_message:
            reason += f";provider_message={provider_message}"
        return reason


def _serialize_candidate(
    query: dict,
    candidate_rank: int,
    result: dict,
    fallback_reason: str | None,
) -> dict:
    """Map the existing hybrid-search result to the labeling dataset schema."""
    provider = result.get("reranker_provider")
    rrf_rank = result.get("rrf_rank")
    if rrf_rank is None and provider == "rrf_fallback":
        rrf_rank = result.get("reranker_rank")

    return {
        "query_id": query["query_id"],
        "query_text": query["query_text"],
        "candidate_rank": candidate_rank,
        "document_id": result.get("document_id"),
        "version_id": result.get("version_id"),
        "chunk_id": result.get("chunk_id"),
        "chunk_index": result.get("chunk_index"),
        "start_page": result.get("start_page"),
        "end_page": result.get("end_page"),
        "passage_text": result.get("text"),
        "semantic_score": result.get("semantic_score"),
        "semantic_rank": result.get("semantic_rank"),
        "keyword_score": result.get("keyword_score"),
        "keyword_rank": result.get("keyword_rank"),
        "rrf_score": result.get("rrf_score"),
        "rrf_rank": rrf_rank,
        "reranker_score": result.get("reranker_score"),
        "reranker_rank": result.get("reranker_rank"),
        "reranker_provider": result.get("reranker_provider"),
        "reranker_fallback_reason": fallback_reason,
        "relevance_label": None,
        "label_rationale": None,
    }


def _load_corpus_versions(db) -> list[dict]:
    statement = (
        select(
            Document.id.label("document_id"),
            Document.title.label("document_title"),
            DocumentVersion.id.label("version_id"),
            DocumentVersion.version_number,
            DocumentVersion.sha256,
            DocumentVersion.status,
        )
        .join(
            Document,
            DocumentVersion.document_id == Document.id,
        )
        .order_by(
            Document.id,
            DocumentVersion.version_number,
        )
    )
    rows = db.execute(statement).all()
    return [
        {
            "document_id": row.document_id,
            "document_title": row.document_title,
            "version_id": row.version_id,
            "version_number": row.version_number,
            "sha256": row.sha256,
            "status": row.status,
        }
        for row in rows
    ]


def _rrf_default() -> int | None:
    parameter = inspect.signature(
        retrieval_service.hybrid_search
    ).parameters.get("rrf_k")
    if parameter is None or parameter.default is parameter.empty:
        return None
    return parameter.default


def _validate_delay(value: float) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(
            "Delay between queries must be a non-negative finite number."
        )
    return float(value)


def _non_negative_float(value: str) -> float:
    try:
        delay = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "must be a non-negative number"
        ) from exc

    try:
        return _validate_delay(delay)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _write_outputs(
    output_dir: Path,
    candidates: list[dict],
    manifest: list[dict],
    metadata: dict,
):
    output_dir.mkdir(parents=True, exist_ok=True)

    jsonl_path = output_dir / "retrieval_candidates.jsonl"
    with jsonl_path.open("w", encoding="utf-8", newline="\n") as output:
        for candidate in candidates:
            output.write(
                json.dumps(candidate, ensure_ascii=False) + "\n"
            )

    csv_path = output_dir / "retrieval_candidates.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(
            output,
            fieldnames=CANDIDATE_FIELDS,
            extrasaction="raise",
        )
        writer.writeheader()
        for candidate in candidates:
            writer.writerow({
                key: "null" if value is None else value
                for key, value in candidate.items()
            })

    (output_dir / "query_manifest.json").write_text(
        json.dumps({"queries": manifest}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    (output_dir / "capture_metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def capture_dataset(
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    session_factory=None,
    retrieval_function=None,
    delay_between_queries_seconds: float = 7,
) -> dict:
    """Run all queries and persist candidates plus per-query outcomes."""
    delay_between_queries_seconds = _validate_delay(
        delay_between_queries_seconds
    )
    session_factory = session_factory or SessionLocal
    retrieval_function = retrieval_function or retrieval_service.hybrid_search
    output_dir = Path(output_dir)
    candidates = []
    query_results = []
    failures = []
    corpus_versions = []
    corpus_snapshot_error = None
    db = None

    try:
        db = session_factory()
        try:
            corpus_versions = _load_corpus_versions(db)
        except Exception as exc:
            corpus_snapshot_error = type(exc).__name__
            if hasattr(db, "rollback"):
                db.rollback()

        for query_index, query in enumerate(QUERY_MANIFEST):
            fallback_handler = _FallbackReasonHandler()
            RETRIEVAL_LOGGER.addHandler(fallback_handler)
            try:
                if query_index > 0 and delay_between_queries_seconds > 0:
                    time.sleep(delay_between_queries_seconds)

                results = retrieval_function(
                    db=db,
                    query=query["query_text"],
                    limit=LIMIT,
                )
                selected_results = results[:LIMIT]
                providers = {
                    result.get("reranker_provider")
                    for result in selected_results
                    if result.get("reranker_provider") is not None
                }
                provider = (
                    next(iter(providers))
                    if len(providers) == 1
                    else "mixed" if providers else None
                )
                fallback_reason = (
                    fallback_handler.reason
                    if provider == "rrf_fallback"
                    else None
                )
                fallback_diagnostic = (
                    fallback_handler.diagnostic
                    if provider == "rrf_fallback"
                    else None
                )

                for rank, result in enumerate(selected_results, start=1):
                    candidates.append(_serialize_candidate(
                        query,
                        rank,
                        result,
                        fallback_reason
                        if result.get("reranker_provider") == "rrf_fallback"
                        else None,
                    ))

                query_results.append({
                    "query_id": query["query_id"],
                    "status": "succeeded",
                    "candidate_count": len(selected_results),
                    "reranker_provider": provider,
                    "reranker_fallback_reason": fallback_reason,
                    "reranker_fallback_diagnostic": fallback_diagnostic,
                    "error_type": None,
                })
            except Exception as exc:
                if db is not None and hasattr(db, "rollback"):
                    db.rollback()
                failure = {
                    "query_id": query["query_id"],
                    "error_type": type(exc).__name__,
                    "failure_reason": (
                        f"retrieval_failed:{type(exc).__name__}"
                    ),
                }
                failures.append(failure)
                query_results.append({
                    **failure,
                    "status": "failed",
                    "candidate_count": 0,
                    "reranker_provider": None,
                    "reranker_fallback_reason": None,
                    "reranker_fallback_diagnostic": None,
                })
            finally:
                RETRIEVAL_LOGGER.removeHandler(fallback_handler)
    except Exception as exc:
        failure_type = type(exc).__name__
        for query in QUERY_MANIFEST[len(query_results):]:
            failure = {
                "query_id": query["query_id"],
                "error_type": failure_type,
                "failure_reason": f"session_initialization_failed:{failure_type}",
            }
            failures.append(failure)
            query_results.append({
                **failure,
                "status": "failed",
                "candidate_count": 0,
                "reranker_provider": None,
                "reranker_fallback_reason": None,
                "reranker_fallback_diagnostic": None,
            })
    finally:
        if db is not None:
            db.close()

    provider_counts = {}
    for query_result in query_results:
        provider = query_result["reranker_provider"]
        if provider is not None:
            provider_counts[provider] = provider_counts.get(provider, 0) + 1

    metadata = {
        "capture_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "query_count": len(QUERY_MANIFEST),
        "successful_query_count": sum(
            item["status"] == "succeeded" for item in query_results
        ),
        "failed_query_count": len(failures),
        "candidate_count": len(candidates),
        "expected_candidate_count": len(QUERY_MANIFEST) * LIMIT,
        "provider_query_counts": provider_counts,
        "failed_queries": failures,
        "query_results": query_results,
        "corpus_versions": corpus_versions,
        "corpus_snapshot_error_type": corpus_snapshot_error,
        "retrieval_configuration": {
            "entry_point": "app.services.retrieval_service.hybrid_search",
            "limit": LIMIT,
            "delay_between_queries_seconds": (
                delay_between_queries_seconds
            ),
            "rrf_k": _rrf_default(),
            "candidate_limit_per_search": max(LIMIT * 3, 10),
            "qdrant_collection": COLLECTION_NAME,
            "embedding_model": EMBEDDING_MODEL,
            "keyword_search_config": {
                "language": "english",
                "query_parser": "websearch_to_tsquery",
            },
            "cohere_model": retrieval_service.COHERE_RERANK_MODEL,
            "cohere_api_key_configured": bool(os.getenv("COHERE_API_KEY")),
            "database_url_configured": bool(os.getenv("DATABASE_URL")),
            "qdrant_url_configured": bool(os.getenv("QDRANT_URL")),
            "qdrant_api_key_configured": bool(os.getenv("QDRANT_API_KEY")),
            "evidence_relevance_shadow_threshold": (
                settings.evidence_relevance_shadow_threshold
            ),
            "threshold_mode": "recorded_only_not_applied",
            "rrf_fallback": (
                "Uses the existing descending-RRF fallback. No Cohere "
                "threshold is applied."
            ),
        },
    }
    _write_outputs(
        output_dir,
        candidates,
        QUERY_MANIFEST,
        metadata,
    )
    return metadata


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Capture geoRAG's top-five hybrid retrieval results for "
            "manual relevance labeling."
        )
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Output directory (default: others/backend/evaluation/retrieval_benchmark).",
    )
    parser.add_argument(
        "--delay-between-queries-seconds",
        type=_non_negative_float,
        default=7,
        help="Seconds to wait between queries (default: 7).",
    )
    args = parser.parse_args(argv)

    metadata = capture_dataset(
        output_dir=args.output_dir,
        delay_between_queries_seconds=(
            args.delay_between_queries_seconds
        ),
    )
    print(
        "Retrieval evaluation capture complete: "
        f"{metadata['successful_query_count']}/"
        f"{metadata['query_count']} queries succeeded, "
        f"{metadata['candidate_count']} candidates captured, "
        f"{metadata['failed_query_count']} failed."
    )
    print(f"Output directory: {args.output_dir.resolve()}")
    return 1 if metadata["failed_query_count"] else 0


if __name__ == "__main__":
    sys.exit(main())
