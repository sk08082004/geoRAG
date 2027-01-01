import logging
import os
import re
import uuid
from typing import Literal

import httpx

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import DocumentChunk, DocumentVersion
from app.services.embedding_service import embed_text
from app.services.qdrant_service import qdrant_request
from app.services.vector_store import COLLECTION_NAME

from app.environment import load_environment

# 1. COHERE RERANKING 

load_environment()

COHERE_RERANK_MODEL = "rerank-v5.0-fast"
COHERE_RERANK_URL = "https://api.cohere.com/v2/rerank"
COHERE_TIMEOUT = 20.0 

logger = logging.getLogger(__name__)


def _sanitize_provider_message(
    value: object,
    sensitive_values: tuple[str, ...] = (),
) -> str | None:
    if not isinstance(value, str):
        return None

    message = " ".join(value.split())
    message = re.sub(
        r"(?i)\bBearer\s+\S+",
        "Bearer [redacted]",
        message,
    )
    message = re.sub(
        r"(?i)\b(authorization|api[\s_-]?key|access[\s_-]?token|token|password|secret)"
        r"\b\s*[:=]\s*[^,\s;]+",
        r"\1=[redacted]",
        message,
    )
    message = re.sub(
        r"(?i)\b(api[\s_-]?key|access[\s_-]?token|token|secret|password)"
        r"\b(?:\s+is)?\s+[A-Za-z0-9._~+/-]{8,}",
        r"\1 [redacted]",
        message,
    )
    message = re.sub(
        r"\b[A-Za-z0-9_-]{24,}\b",
        "[redacted]",
        message,
    )
    message = re.sub(r"https?://\S+", "[url]", message)
    message = "".join(
        character
        for character in message
        if character.isprintable()
    )
    for sensitive_value in sensitive_values:
        normalized_value = " ".join(sensitive_value.split())
        if normalized_value:
            pattern = re.escape(normalized_value)
            if len(normalized_value) < 4:
                pattern = rf"(?<!\w){pattern}(?!\w)"
            message = re.sub(
                pattern,
                "[redacted]",
                message,
                flags=re.IGNORECASE,
            )
    return message[:160] or None


def _cohere_error_details(
    response: httpx.Response,
    sensitive_values: tuple[str, ...] = (),
) -> tuple[str | None, str | None]:
    try:
        body = response.json()
    except (ValueError, UnicodeDecodeError):
        return None, None

    if not isinstance(body, dict):
        return None, None

    error = body.get("error")
    nested_error = error if isinstance(error, dict) else {}
    code = body.get("code") or nested_error.get("code")
    message = body.get("message") or nested_error.get("message")
    if message is None and isinstance(error, str):
        message = error

    if (
        not isinstance(code, str)
        or not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", code)
        or re.fullmatch(r"[A-Za-z0-9]{24,}", code)
    ):
        code = None

    return code, _sanitize_provider_message(message, sensitive_values)


def _log_rerank_fallback(
    message: str,
    reason: str,
    *message_args,
    exception_type: str | None = None,
    category: str | None = None,
    status_code: int | None = None,
    provider_code: str | None = None,
    provider_message: str | None = None,
    request_id: str,
    call_scope: Literal["global", "facet"],
    facet_index: int | None = None,
) -> None:
    diagnostic = {
        "reason": reason,
        "request_id": request_id,
        "call_scope": call_scope,
        "facet_index": facet_index if call_scope == "facet" else None,
        "exception_type": exception_type,
        "category": category,
        "status_code": status_code,
        "provider_code": provider_code,
        "provider_message": provider_message,
    }
    logger.warning(
        message,
        *message_args,
        extra={"reranker_fallback_diagnostic": diagnostic},
    )


def rrf_fallback(results: list[dict]) -> list[dict]:
    """Return candidates sorted by descending RRF score."""

    fallback_results = sorted(
        results,
        key=lambda item: float(item.get("rrf_score") or 0.0),
        reverse=True,
    )

    ranked_results = []

    for rank, result in enumerate(fallback_results, start=1):
        ranked_result = result.copy()
        ranked_result["reranker_provider"] = "rrf_fallback"
        ranked_result["reranker_rank"] = rank
        ranked_results.append(ranked_result)

    return ranked_results

    

def rerank_results(
    query: str,
    results: list[dict],
    *,
    request_id: str | None = None,
    call_scope: Literal["global", "facet"] = "global",
    facet_index: int | None = None,
) -> list[dict]:
    """
    Rerank retrieved passages using Cohere Rerank 5.0 Fast.

    Falls back to the original RRF ordering if the API
    key is missing or the Cohere request fails.
    """

    if not results:
        return []

    request_id = request_id or uuid.uuid4().hex
    fallback_context = {
        "request_id": request_id,
        "call_scope": call_scope,
        "facet_index": facet_index,
    }
    api_key = os.getenv("COHERE_API_KEY")

    if not api_key:
        _log_rerank_fallback(
            "COHERE_API_KEY is missing. Using RRF fallback.",
            "cohere_api_key_missing",
            **fallback_context,
        )
        return rrf_fallback(results)

    documents = [
        str(result.get("text") or "")
        for result in results
    ]
    sensitive_values = tuple(
        ([query] if isinstance(query, str) else []) + documents
    )

    if not any(document.strip() for document in documents):
        _log_rerank_fallback(
            "No usable document text for reranking. Using RRF fallback.",
            "no_usable_document_text",
            **fallback_context,
        )
        return rrf_fallback(results)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": COHERE_RERANK_MODEL,
        "query": query,
        "documents": documents,
        "top_n": len(results),
    }

    try:
        response = httpx.post(
            COHERE_RERANK_URL,
            headers=headers,
            json=payload,
            timeout=COHERE_TIMEOUT,
        )

        response.raise_for_status()

        rerank_data = response.json()
        ranked_items = rerank_data["results"]

        ranked_results = []

        for rank, item in enumerate(ranked_items, start=1):
            index = item["index"]

            if not isinstance(index, int) or not 0 <= index < len(results):
                raise ValueError("Invalid index in Cohere response.")

            ranked_result = results[index].copy()

            ranked_result["reranker_score"] = float(
                item["relevance_score"]
            )
            ranked_result["reranker_rank"] = rank
            ranked_result["reranker_provider"] = "cohere"

            ranked_results.append(ranked_result)

        if len(ranked_results) != len(results):
            raise ValueError(
                "Cohere returned an incomplete ranking."
            )

        return ranked_results

    except httpx.HTTPStatusError as exc:
        provider_code, provider_message = _cohere_error_details(
            exc.response,
            sensitive_values,
        )
        _log_rerank_fallback(
            "Cohere reranking failed (HTTPStatusError, status_code=%d, "
            "provider_code=%s, provider_message=%s). Using RRF fallback.",
            "cohere_reranking_failed",
            exc.response.status_code,
            provider_code or "unavailable",
            provider_message or "unavailable",
            exception_type=type(exc).__name__,
            status_code=exc.response.status_code,
            provider_code=provider_code,
            provider_message=provider_message,
            **fallback_context,
        )
        return rrf_fallback(results)

    except httpx.TimeoutException as exc:
        _log_rerank_fallback(
            "Cohere reranking failed (%s, category=timeout). "
            "Using RRF fallback.",
            "cohere_reranking_failed",
            type(exc).__name__,
            exception_type=type(exc).__name__,
            category="timeout",
            **fallback_context,
        )
        return rrf_fallback(results)

    except httpx.NetworkError as exc:
        _log_rerank_fallback(
            "Cohere reranking failed (%s, category=network). "
            "Using RRF fallback.",
            "cohere_reranking_failed",
            type(exc).__name__,
            exception_type=type(exc).__name__,
            category="network",
            **fallback_context,
        )
        return rrf_fallback(results)

    except httpx.RequestError as exc:
        _log_rerank_fallback(
            "Cohere reranking failed (%s, category=request). "
            "Using RRF fallback.",
            "cohere_reranking_failed",
            type(exc).__name__,
            exception_type=type(exc).__name__,
            category="request",
            **fallback_context,
        )
        return rrf_fallback(results)

    except Exception as exc:
        _log_rerank_fallback(
            "Cohere reranking failed (%s). Using RRF fallback.",
            "cohere_reranking_failed",
            type(exc).__name__,
            exception_type=type(exc).__name__,
            **fallback_context,
        )

        return rrf_fallback(results)

def split_comparison_query(query: str) -> list[str]:
    """Split a comparison question into independent search topics."""

    if not isinstance(query, str) or not query.strip():
        return []

    original = query.strip()

    if re.match(r"^(compare|contrast)\b", original, re.IGNORECASE):
        body = re.sub(
            r"^(?:compare|contrast)\s+"
            r"(?:(?:the\s+)?(?:main\s+)?(?:findings|results)\s+of\s+)?",
            "",
            original,
            flags=re.IGNORECASE,
        )

        body = re.split(
            r"\bwhat\s+does\s+each\b|[?.!]",
            body,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]

        parts = re.split(
            r"\s+\b(?:and|versus|vs\.?)\b\s+",
            body,
            maxsplit=1,
            flags=re.IGNORECASE,
        )
    else:
        relation = re.match(
            r"^(?:how\s+(?:might|does|do|can|could|would)\s+)?"
            r"(.+?)\s+\b(?:relate(?:s|d)? to|support(?:s|ed)?|"
            r"enable(?:s|d)?)\b\s+(.+?)[?.!]*$",
            original,
            re.IGNORECASE,
        )

        if not relation:
            return [original]

        parts = relation.groups()

    topics = []

    for part in parts:
        topic = part.strip(" \t\r\n.,;:-")

        topic = re.sub(
            r"^(?:the|a|an)\s+",
            "",
            topic,
            flags=re.IGNORECASE,
        ).strip()

        if topic:
            topics.append(topic)

    return topics or [original]


def build_evidence_queries(topic: str) -> list[str]:
    """
    Generate focused semantic queries to retrieve evidence
    supporting a topic's findings, results, and conclusions.
    """

    if not isinstance(topic, str) or not topic.strip():
        return []

    topic = topic.strip()

    evidence_suffixes = [
        "experimental results and performance metrics",
        "evaluation and key findings",
        "conclusions and demonstrated contributions",
    ]

    return [
        topic,
        *[
            f"{topic} {suffix}"
            for suffix in evidence_suffixes
        ],
    ]

# 2. SEMANTIC SEARCH — QDRANT REST API


def semantic_search(
    query: str,
    limit: int = 5,
    document_id: str | None = None,
    version_id: str | None = None,
) -> list[dict]:
    """
    Find passages with meanings similar to the user's query.
    Uses Qdrant REST API instead of the Python client.
    """

    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query cannot be empty.")

    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("Search limit must be a positive integer.")

    if document_id is not None and (
        not isinstance(document_id, str) or not document_id.strip()
    ):
        raise ValueError("Document ID must be a non-empty string.")

    if version_id is not None and (
        not isinstance(version_id, str) or not version_id.strip()
    ):
        raise ValueError("Version ID must be a non-empty string.")

    query_vector = embed_text(query.strip())

    conditions = []

    if document_id is not None:
        conditions.append({
            "key": "document_id",
            "match": {"value": document_id.strip()},
        })

    if version_id is not None:
        conditions.append({
            "key": "version_id",
            "match": {"value": version_id.strip()},
        })

    request_body = {
        "query": query_vector,
        "limit": limit,
        "with_payload": True,
        "with_vector": False,
    }

    if conditions:
        request_body["filter"] = {
            "must": conditions,
        }

    response = qdrant_request(
        "POST",
        f"/collections/{COLLECTION_NAME}/points/query",
        json_body=request_body,
    )

    points = response.get("result", {}).get("points", [])
    logger.info(
        "Semantic retrieval completed result_count=%d document_filter=%s "
        "version_filter=%s",
        len(points),
        document_id is not None,
        version_id is not None,
    )

    results = []

    for point in points:
        payload = point.get("payload") or {}

        results.append({
            "score": float(point["score"]),
            "document_id": payload.get("document_id"),
            "version_id": payload.get("version_id"),
            "chunk_id": payload.get("chunk_id"),
            "chunk_index": payload.get("chunk_index"),
            "start_page": payload.get("start_page"),
            "end_page": payload.get("end_page"),
            "text": payload.get("text"),
            "metadata": payload.get("metadata") or {},
        })

    return results


# 3. KEYWORD SEARCH — POSTGRESQL


def keyword_search(
    db: Session,
    query: str,
    limit: int = 5,
    document_id: str | None = None,
    version_id: str | None = None,
) -> list[dict]:
    """
    Find passages containing matching words and phrases.
    Uses PostgreSQL full-text search.
    """

    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query cannot be empty.")

    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("Search limit must be a positive integer.")

    if document_id is not None and (
        not isinstance(document_id, str) or not document_id.strip()
    ):
        raise ValueError("Document ID must be a non-empty string.")

    if version_id is not None and (
        not isinstance(version_id, str) or not version_id.strip()
    ):
        raise ValueError("Version ID must be a non-empty string.")

    search_query = func.websearch_to_tsquery(
        "english",
        query.strip(),
    )

    search_vector = func.to_tsvector(
        "english",
        DocumentChunk.content,
    )

    rank = func.ts_rank_cd(
        search_vector,
        search_query,
    ).label("score")

    statement = (
        select(
            DocumentVersion.document_id,
            DocumentVersion.id.label("version_id"),
            DocumentChunk.id.label("chunk_id"),
            DocumentChunk.chunk_index,
            DocumentChunk.start_page,
            DocumentChunk.end_page,
            DocumentChunk.content,
            DocumentChunk.metadata_json,
            rank,
        )
        .join(
            DocumentVersion,
            DocumentChunk.version_id == DocumentVersion.id,
        )
        .where(search_vector.op("@@")(search_query))
    )

    if document_id is not None:
        statement = statement.where(
            DocumentVersion.document_id == document_id.strip()
        )

    if version_id is not None:
        statement = statement.where(
            DocumentChunk.version_id == version_id.strip()
        )

    statement = statement.order_by(rank.desc()).limit(limit)

    rows = db.execute(statement).all()
    logger.info(
        "Keyword retrieval completed result_count=%d document_filter=%s "
        "version_filter=%s",
        len(rows),
        document_id is not None,
        version_id is not None,
    )

    return [
        {
            "score": float(row.score),
            "document_id": row.document_id,
            "version_id": row.version_id,
            "chunk_id": row.chunk_id,
            "chunk_index": row.chunk_index,
            "start_page": row.start_page,
            "end_page": row.end_page,
            "text": row.content,
            "metadata": row.metadata_json or {},
        }
        for row in rows
    ]


# 4. HYBRID SEARCH — RECIPROCAL RANK FUSION


def hybrid_search(
    db: Session,
    query: str,
    limit: int = 5,
    document_id: str | None = None,
    version_id: str | None = None,
    rrf_k: int = 60,
) -> list[dict]:
    """
    Combine semantic and keyword retrieval using RRF.

    Comparison questions are split into independent topics.
    Results are merged, deduplicated, reranked, and selected
    while preserving topic coverage.
    """

    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query cannot be empty.")

    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("Search limit must be a positive integer.")

    if not isinstance(rrf_k, int) or isinstance(rrf_k, bool) or rrf_k < 1:
        raise ValueError("RRF constant must be a positive integer.")

    if document_id is not None and (
        not isinstance(document_id, str) or not document_id.strip()
    ):
        raise ValueError("Document ID must be a non-empty string.")

    if version_id is not None and (
        not isinstance(version_id, str) or not version_id.strip()
    ):
        raise ValueError("Version ID must be a non-empty string.")

    request_id = uuid.uuid4().hex
    candidate_limit = max(limit * 3, 10)

    # Split comparison questions into independent topics.
    topics = split_comparison_query(query.strip())

    fused_results = {}

    def add_results(
        results: list[dict],
        source: str,
        topic: str,
    ) -> None:

        for rank, result in enumerate(results, start=1):
            chunk_id = result.get("chunk_id")

            if not chunk_id:
                continue

            if chunk_id not in fused_results:
                fused_results[chunk_id] = {
                    **result,
                    "rrf_score": 0.0,
                    "semantic_score": None,
                    "keyword_score": None,
                    "semantic_rank": None,
                    "keyword_rank": None,
                    "matched_by": [],
                    "matched_topics": [],
                }

            item = fused_results[chunk_id]

            # Reciprocal Rank Fusion.
            item["rrf_score"] += 1.0 / (rrf_k + rank)

            score_key = f"{source}_score"
            rank_key = f"{source}_rank"

            if (
                item[score_key] is None
                or result["score"] > item[score_key]
            ):
                item[score_key] = result["score"]

            if (
                item[rank_key] is None
                or rank < item[rank_key]
            ):
                item[rank_key] = rank

            if source not in item["matched_by"]:
                item["matched_by"].append(source)

            if topic not in item["matched_topics"]:
                item["matched_topics"].append(topic)

    # Retrieve results independently for every topic.
    for topic in topics:
        semantic_results = semantic_search(
            query=topic,
            limit=candidate_limit,
            document_id=document_id,
            version_id=version_id,
        )

        keyword_results = keyword_search(
            db=db,
            query=topic,
            limit=candidate_limit,
            document_id=document_id,
            version_id=version_id,
        )

        add_results(semantic_results, "semantic", topic)
        add_results(keyword_results, "keyword", topic)

    # Sort candidates by their combined RRF scores.
    candidates = sorted(
        fused_results.values(),
        key=lambda item: item["rrf_score"],
        reverse=True,
    )

    # Rerank using the original user question.
    reranked_results = rerank_results(
        query=query.strip(),
        results=candidates,
        request_id=request_id,
        call_scope="global",
    )

    selected = []
    selected_ids = set()

    if len(topics) > 1:
        topic_candidates = {topic: [] for topic in topics}
        for result in candidates:
            for topic in result.get("matched_topics", []):
                if topic in topic_candidates:
                    topic_candidates[topic].append(result)

        reranked_by_chunk_id = {
            result["chunk_id"]: result
            for result in reranked_results
        }

        # Reserve the best facet-specific result for each comparison topic.
        for facet_index, topic in enumerate(topics, start=1):
            topic_reranked_results = rerank_results(
                query=topic,
                results=topic_candidates[topic],
                request_id=request_id,
                call_scope="facet",
                facet_index=facet_index,
            )

            for result in topic_reranked_results:
                chunk_id = result["chunk_id"]

                if chunk_id not in selected_ids:
                    selected.append(reranked_by_chunk_id[chunk_id])
                    selected_ids.add(chunk_id)
                    break

    # Fill remaining positions with the highest-ranked results.
    for result in reranked_results:
        chunk_id = result.get("chunk_id")

        if chunk_id not in selected_ids:
            selected.append(result)
            selected_ids.add(chunk_id)

        if len(selected) >= limit:
            break

    logger.info(
        "Hybrid retrieval completed topic_count=%d candidate_count=%d "
        "selected_count=%d document_filter=%s version_filter=%s",
        len(topics),
        len(candidates),
        min(len(selected), limit),
        document_id is not None,
        version_id is not None,
    )
    return selected[:limit]
