import json
import logging
import os
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from starlette.concurrency import iterate_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import AskRequest, SearchRequest
from app.api.settings import settings
from app.database import get_db
from app.models import Document, DocumentChunk, DocumentVersion, IngestionJob
from app.services import ingestion_runtime
from app.services import llm_service
from app.services.llm_service import (
    generate_grounded_answer,
    stream_grounded_answer,
)
from app.services.retrieval_service import hybrid_search


router = APIRouter(tags=["retrieval"])
logger = logging.getLogger(__name__)

NO_EVIDENCE_ANSWER = (
    "I could not find relevant evidence in the indexed documents "
    "to answer this question."
)
CITATION_FALLBACK_ANSWER = (
    "I could not produce a citation-supported answer from the retrieved "
    "evidence. Please refine the question or provide additional evidence."
)


def _sse_event(event: str, data: dict) -> str:
    return (
        f"event: {event}\n"
        f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
    )


def _validate_stream_citation_answer(
    answer: str,
    source_count: int,
    request_id: str,
) -> tuple[str, bool]:
    valid_sources = {
        str(index)
        for index in range(1, source_count + 1)
    }
    cited_sources = set(re.findall(r"\[S(\d+)\]", answer))

    if cited_sources and cited_sources.issubset(valid_sources):
        return answer, False

    unknown_sources = cited_sources - valid_sources
    rejection_reason = (
        "missing_citations"
        if not cited_sources
        else "unknown_citation_ids"
    )
    logger.warning(
        "Citation validation rejected answer %s",
        json.dumps({
            "request_id": request_id,
            "model_name": llm_service.GEMINI_MODEL,
            "citation_detected": bool(cited_sources),
            "detected_citation_ids": [
                f"S{source_id}"
                for source_id in sorted(
                    cited_sources,
                    key=int,
                )
            ],
            "unknown_citation_ids": [
                f"S{source_id}"
                for source_id in sorted(
                    unknown_sources,
                    key=int,
                )
            ],
            "rejection_reason": rejection_reason,
        }, sort_keys=True),
    )
    return CITATION_FALLBACK_ANSWER, True


def _require_document_ready(
    db: Session,
    document_id: str | None,
    version_id: str | None,
) -> None:
    if version_id is not None and document_id is None:
        raise HTTPException(
            status_code=400,
            detail="A version ID requires a document ID.",
        )

    if document_id is None and version_id is None:
        return

    if version_id is not None:
        version = db.get(DocumentVersion, version_id)
        if (
            version is None
            or version.document_id != document_id
        ):
            raise HTTPException(
                status_code=400,
                detail="The version ID does not belong to the supplied document ID.",
            )
    else:
        statement = (
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_number.desc())
            .limit(1)
        )
        version = db.scalar(statement)

    if version is None:
        raise HTTPException(
            status_code=404,
            detail="Document version not found.",
        )

    job = ingestion_runtime._latest_ingestion_job(db, version.id)
    if version.status == "completed" and job is not None and job.status == "completed":
        return

    status = job.status if job is not None else version.status
    if status == "failed":
        message = (
            job.error_message
            if job and job.error_message
            else "Ingestion failed."
        )
        detail = (
            f"Document indexing failed: {message} "
            "Retry ingestion before focused research."
        )
    else:
        stage = job.stage if job is not None else status
        detail = (
            f"Document indexing is still {stage}. "
            "Try focused research again when indexing is complete."
        )

    raise HTTPException(status_code=409, detail=detail)


@router.post("/api/search", tags=["retrieval"])
def search_documents(
    request: SearchRequest,
    db: Session = Depends(get_db),
):
    _require_document_ready(
        db,
        request.document_id,
        request.version_id,
    )

    try:
        results = hybrid_search(
            db=db,
            query=request.query.strip(),
            limit=request.limit,
            document_id=request.document_id,
            version_id=request.version_id,
        )

        return {
            "query": request.query.strip(),
            "total_results": len(results),
            "retrieval_method": "hybrid_rrf",
            "results": [
                {
                    "rank": result["reranker_rank"],
                    "reranker_score": result.get("reranker_score"),
                    "reranker_provider": result["reranker_provider"],
                    "rrf_score": result["rrf_score"],
                    "semantic_score": result["semantic_score"],
                    "keyword_score": result["keyword_score"],
                    "semantic_rank": result["semantic_rank"],
                    "keyword_rank": result["keyword_rank"],
                    "matched_by": result["matched_by"],
                    "document_id": result["document_id"],
                    "version_id": result["version_id"],
                    "chunk_id": result["chunk_id"],
                    "chunk_index": result["chunk_index"],
                    "start_page": result["start_page"],
                    "end_page": result["end_page"],
                    "text": result["text"],
                    "metadata": result["metadata"],
                }
                for result in results
            ],
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception:
        logger.exception(
            "Document search failed document_id=%s version_id=%s",
            request.document_id,
            request.version_id,
        )
        raise HTTPException(
            status_code=500,
            detail="Search failed. Check the backend logs for details.",
        )


@router.post("/api/ask/stream", tags=["question answering"])
def ask_documents_stream(
    request: AskRequest,
    db: Session = Depends(get_db),
):
    request_id = uuid.uuid4().hex
    _require_document_ready(
        db,
        request.document_id,
        request.version_id,
    )

    try:
        results = hybrid_search(
            db=db,
            query=request.query.strip(),
            limit=request.limit,
            document_id=request.document_id,
            version_id=request.version_id,
        )

        chunk_ids = list({
            result["chunk_id"]
            for result in results
            if result.get("chunk_id")
        })

        citation_lookup = {}

        if chunk_ids:
            citation_rows = db.execute(
                select(
                    DocumentChunk.id,
                    Document.id,
                    Document.title,
                    DocumentVersion.id,
                    DocumentVersion.original_filename,
                    DocumentVersion.version_number,
                )
                .join(
                    DocumentVersion,
                    DocumentChunk.version_id == DocumentVersion.id,
                )
                .join(
                    Document,
                    DocumentVersion.document_id == Document.id,
                )
                .where(DocumentChunk.id.in_(chunk_ids))
            ).all()

            for row in citation_rows:
                (
                    chunk_id,
                    document_id,
                    document_title,
                    version_id,
                    original_filename,
                    version_number,
                ) = row

                citation_lookup[chunk_id] = {
                    "document_id": document_id,
                    "document_title": document_title,
                    "version_id": version_id,
                    "original_filename": original_filename,
                    "version_number": version_number,
                }

        usable_results = []

        for result in results:
            chunk_id = result.get("chunk_id")
            citation = citation_lookup.get(chunk_id)
            if (
                not result.get("text")
                or not chunk_id
                or citation is None
                or citation["document_id"] != result.get("document_id")
                or citation["version_id"] != result.get("version_id")
            ):
                continue
            usable_results.append({
                **result,
                "document_title": citation["document_title"],
            })

        reranker_provider = (
            results[0].get("reranker_provider", "unknown")
            if results
            else "unknown"
        )
        shadow_threshold = settings.evidence_relevance_shadow_threshold
        shadow_evaluations = []

        if reranker_provider == "cohere":
            for result in usable_results:
                score = result.get("reranker_score")
                passes_threshold = (
                    score is not None
                    and float(score) >= shadow_threshold
                )
                shadow_evaluations.append({
                    "rank": result.get("reranker_rank"),
                    "score": score,
                    "passes_threshold": passes_threshold,
                })

            threshold_pass_count = sum(
                item["passes_threshold"]
                for item in shadow_evaluations
            )
            evaluation_status = "evaluated"
            skip_reason = None
        else:
            shadow_evaluations = [
                {
                    "rank": result.get("reranker_rank"),
                    "score": None,
                    "passes_threshold": None,
                }
                for result in usable_results
            ]
            threshold_pass_count = None
            evaluation_status = "skipped"
            skip_reason = "cohere_scores_unavailable"

        logging.getLogger("uvicorn.error").info(
            "Evidence relevance shadow evaluation %s",
            json.dumps({
                "request_id": request_id,
                "reranker_provider": reranker_provider,
                "provenance_valid_candidate_count": len(usable_results),
                "threshold": shadow_threshold,
                "threshold_pass_count": threshold_pass_count,
                "evaluation_status": evaluation_status,
                "skip_reason": skip_reason,
                "candidates": shadow_evaluations,
            }, sort_keys=True),
        )

        sources = []

        for index, result in enumerate(usable_results, start=1):
            chunk_id = result.get("chunk_id")
            citation = citation_lookup.get(chunk_id, {})

            document_id = (
                citation.get("document_id")
                or result.get("document_id")
            )

            version_id = (
                citation.get("version_id")
                or result.get("version_id")
            )

            start_page = result.get("start_page")
            end_page = result.get("end_page")

            pdf_url = None
            page_url = None

            if document_id and version_id:
                pdf_url = (
                    f"/api/documents/{document_id}"
                    f"/versions/{version_id}/file"
                )

                if start_page is not None:
                    page_url = f"{pdf_url}#page={start_page}"

            sources.append({
                "source_id": f"S{index}",
                "document_id": document_id,
                "document_title": citation.get("document_title"),
                "version_id": version_id,
                "version_number": citation.get("version_number"),
                "original_filename": citation.get("original_filename"),
                "chunk_id": chunk_id,
                "chunk_index": result.get("chunk_index"),
                "start_page": start_page,
                "end_page": end_page,
                "reranker_score": result.get("reranker_score"),
                "text": result.get("text"),
                "pdf_url": pdf_url,
                "page_url": page_url,
            })

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception as exc:
        logger.exception(
            "Question answering failed request_id=%s",
            request_id,
        )
        raise HTTPException(
            status_code=502,
            detail="Question answering failed. Check the backend logs.",
        ) from exc

    async def event_generator():
        yield _sse_event("sources", {"sources": sources})

        if not usable_results:
            yield _sse_event(
                "answer_delta",
                {"delta": NO_EVIDENCE_ANSWER},
            )
            yield _sse_event(
                "done",
                {
                    "answer": NO_EVIDENCE_ANSWER,
                    "sources": sources,
                },
            )
            return

        try:
            answer_stream = stream_grounded_answer(
                question=request.query.strip(),
                evidence=usable_results,
                request_id=request_id,
            )

            async for delta in iterate_in_threadpool(answer_stream):
                yield _sse_event(
                    "answer_delta",
                    {"delta": delta},
                )

            if not answer_stream.complete:
                raise RuntimeError(
                    "Gemini answer stream ended without completion."
                )

            raw_answer = answer_stream.answer
            answer = raw_answer.strip()

            if not answer:
                raise RuntimeError("Gemini returned an empty answer.")

            final_answer, replaced = _validate_stream_citation_answer(
                answer=answer,
                source_count=len(usable_results),
                request_id=request_id,
            )

            if replaced:
                yield _sse_event(
                    "answer_replace",
                    {"answer": final_answer},
                )

            yield _sse_event(
                "done",
                {
                    "answer": final_answer,
                    "sources": sources,
                },
            )

        except Exception:
            logger.exception(
                "Streaming question answering failed request_id=%s",
                request_id,
            )
            yield _sse_event(
                "error",
                {
                    "code": "question_answering_failed",
                    "detail": (
                        "Question answering failed. "
                        "Check the backend logs."
                    ),
                    "request_id": request_id,
                },
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/ask", tags=["question answering"])
def ask_documents(
    request: AskRequest,
    db: Session = Depends(get_db),
):
    request_id = uuid.uuid4().hex
    _require_document_ready(
        db,
        request.document_id,
        request.version_id,
    )

    try:
        results = hybrid_search(
            db=db,
            query=request.query.strip(),
            limit=request.limit,
            document_id=request.document_id,
            version_id=request.version_id,
        )

        chunk_ids = list({
            result["chunk_id"]
            for result in results
            if result.get("chunk_id")
        })

        citation_lookup = {}

        if chunk_ids:
            citation_rows = db.execute(
                select(
                    DocumentChunk.id,
                    Document.id,
                    Document.title,
                    DocumentVersion.id,
                    DocumentVersion.original_filename,
                    DocumentVersion.version_number,
                )
                .join(
                    DocumentVersion,
                    DocumentChunk.version_id == DocumentVersion.id,
                )
                .join(
                    Document,
                    DocumentVersion.document_id == Document.id,
                )
                .where(DocumentChunk.id.in_(chunk_ids))
            ).all()

            for row in citation_rows:
                (
                    chunk_id,
                    document_id,
                    document_title,
                    version_id,
                    original_filename,
                    version_number,
                ) = row

                citation_lookup[chunk_id] = {
                    "document_id": document_id,
                    "document_title": document_title,
                    "version_id": version_id,
                    "original_filename": original_filename,
                    "version_number": version_number,
                }

        usable_results = []

        for result in results:
            chunk_id = result.get("chunk_id")
            citation = citation_lookup.get(chunk_id)
            if (
                not result.get("text")
                or not chunk_id
                or citation is None
                or citation["document_id"] != result.get("document_id")
                or citation["version_id"] != result.get("version_id")
            ):
                continue
            usable_results.append({
                **result,
                "document_title": citation["document_title"],
            })

        reranker_provider = (
            results[0].get("reranker_provider", "unknown")
            if results
            else "unknown"
        )
        shadow_threshold = settings.evidence_relevance_shadow_threshold
        shadow_evaluations = []

        if reranker_provider == "cohere":
            for result in usable_results:
                score = result.get("reranker_score")
                passes_threshold = (
                    score is not None
                    and float(score) >= shadow_threshold
                )
                shadow_evaluations.append({
                    "rank": result.get("reranker_rank"),
                    "score": score,
                    "passes_threshold": passes_threshold,
                })

            threshold_pass_count = sum(
                item["passes_threshold"]
                for item in shadow_evaluations
            )
            evaluation_status = "evaluated"
            skip_reason = None
        else:
            shadow_evaluations = [
                {
                    "rank": result.get("reranker_rank"),
                    "score": None,
                    "passes_threshold": None,
                }
                for result in usable_results
            ]
            threshold_pass_count = None
            evaluation_status = "skipped"
            skip_reason = "cohere_scores_unavailable"

        logging.getLogger("uvicorn.error").info(
            "Evidence relevance shadow evaluation %s",
            json.dumps({
                "request_id": request_id,
                "reranker_provider": reranker_provider,
                "provenance_valid_candidate_count": len(usable_results),
                "threshold": shadow_threshold,
                "threshold_pass_count": threshold_pass_count,
                "evaluation_status": evaluation_status,
                "skip_reason": skip_reason,
                "candidates": shadow_evaluations,
            }, sort_keys=True),
        )

        answer = generate_grounded_answer(
            question=request.query.strip(),
            evidence=usable_results,
            request_id=request_id,
        )
        logger.info(
            "Grounded answer generated request_id=%s source_count=%d "
            "document_filter=%s version_filter=%s",
            request_id,
            len(usable_results),
            request.document_id is not None,
            request.version_id is not None,
        )

        sources = []

        for index, result in enumerate(usable_results, start=1):
            chunk_id = result.get("chunk_id")
            citation = citation_lookup.get(chunk_id, {})

            document_id = (
                citation.get("document_id")
                or result.get("document_id")
            )

            version_id = (
                citation.get("version_id")
                or result.get("version_id")
            )

            start_page = result.get("start_page")
            end_page = result.get("end_page")

            pdf_url = None
            page_url = None

            if document_id and version_id:
                pdf_url = (
                    f"/api/documents/{document_id}"
                    f"/versions/{version_id}/file"
                )

                if start_page is not None:
                    page_url = f"{pdf_url}#page={start_page}"

            sources.append({
                "source_id": f"S{index}",
                "document_id": document_id,
                "document_title": citation.get("document_title"),
                "version_id": version_id,
                "version_number": citation.get("version_number"),
                "original_filename": citation.get("original_filename"),
                "chunk_id": chunk_id,
                "chunk_index": result.get("chunk_index"),
                "start_page": start_page,
                "end_page": end_page,
                "reranker_score": result.get("reranker_score"),
                "text": result.get("text"),
                "pdf_url": pdf_url,
                "page_url": page_url,
            })

        return {
            "query": request.query.strip(),
            "answer": answer,
            "total_sources": len(sources),
            "retrieval_method": "hybrid_rrf",
            "llm_model": os.getenv(
                "GEMINI_MODEL",
                "not_configured",
            ),
            "sources": sources,
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception as exc:
        logger.exception(
            "Question answering failed request_id=%s",
            request_id,
        )
        raise HTTPException(
            status_code=502,
            detail="Question answering failed. Check the backend logs.",
        ) from exc
