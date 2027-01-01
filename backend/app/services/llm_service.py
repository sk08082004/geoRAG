
import json
import logging
import os
import re
import time
import uuid

import httpx
from functools import lru_cache

from google import genai
from google.genai import errors, types

from app.environment import load_environment

load_environment()
logger = logging.getLogger(__name__)

GEMINI_MODEL = os.getenv("GEMINI_MODEL")
GEMINI_TIMEOUT_MS = int(os.getenv("GEMINI_TIMEOUT_MS", "60000"))

MAX_RETRIES = 3
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


@lru_cache(maxsize=1)
def get_gemini_client() -> genai.Client:
    """Create and reuse the Gemini API client."""

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise ValueError(
            "GEMINI_API_KEY is missing from the selected environment."
        )

    return genai.Client(api_key=api_key)


def generate_with_retry(
    client: genai.Client,
    prompt: str,
) -> str:
    """Generate content and retry temporary Gemini API failures."""

    for attempt in range(MAX_RETRIES):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.2,
                    http_options=types.HttpOptions(
                        timeout=GEMINI_TIMEOUT_MS
                    ),
                ),
            )

            return response.text or ""

        except (TimeoutError, httpx.TimeoutException) as exc:
            logger.warning(
                "Gemini request timed out attempt=%d/%d",
                attempt + 1,
                MAX_RETRIES,
            )
            if attempt == MAX_RETRIES - 1:
                raise RuntimeError(
                    "Gemini generation timed out after all retry attempts."
                ) from exc
            time.sleep(2 ** (attempt + 1))

        except errors.APIError as exc:
            status_code = getattr(exc, "code", None)

            if (
                status_code not in RETRYABLE_STATUS_CODES
                or attempt == MAX_RETRIES - 1
            ):
                raise

            wait_seconds = 2 ** (attempt + 1)

            logger.warning(
                "Gemini API returned HTTP %s; retrying in %d seconds "
                "attempt=%d/%d",
                status_code,
                wait_seconds,
                attempt + 2,
                MAX_RETRIES,
            )

            time.sleep(wait_seconds)

    raise RuntimeError("Gemini generation failed after all retry attempts.")


class GeminiAnswerStream:
    """Iterate Gemini text deltas while accumulating the complete answer."""

    def __init__(
        self,
        client: genai.Client,
        prompt: str,
    ):
        self._client = client
        self._prompt = prompt
        self._answer_parts: list[str] = []
        self._started = False
        self._complete = False

    @property
    def answer(self) -> str:
        return "".join(self._answer_parts)

    @property
    def complete(self) -> bool:
        return self._complete

    def __iter__(self):
        if self._started:
            raise RuntimeError("Gemini answer stream cannot be iterated twice.")
        self._started = True

        for attempt in range(MAX_RETRIES):
            try:
                response_stream = (
                    self._client.models.generate_content_stream(
                        model=GEMINI_MODEL,
                        contents=self._prompt,
                        config=types.GenerateContentConfig(
                            temperature=0.2,
                            http_options=types.HttpOptions(
                                timeout=GEMINI_TIMEOUT_MS
                            ),
                        ),
                    )
                )
                emitted_chunk = False

                for chunk in response_stream:
                    text = chunk.text or ""
                    if not text:
                        continue
                    emitted_chunk = True
                    self._answer_parts.append(text)
                    yield text

                if not emitted_chunk:
                    raise RuntimeError(
                        "Gemini returned an empty answer."
                    )

                self._complete = True
                return

            except (TimeoutError, httpx.TimeoutException) as exc:
                if self._answer_parts:
                    raise

                logger.warning(
                    "Gemini stream timed out attempt=%d/%d",
                    attempt + 1,
                    MAX_RETRIES,
                )
                if attempt == MAX_RETRIES - 1:
                    raise RuntimeError(
                        "Gemini generation timed out after all retry attempts."
                    ) from exc
                time.sleep(2 ** (attempt + 1))

            except errors.APIError as exc:
                if self._answer_parts:
                    raise

                status_code = getattr(exc, "code", None)

                if (
                    status_code not in RETRYABLE_STATUS_CODES
                    or attempt == MAX_RETRIES - 1
                ):
                    raise

                wait_seconds = 2 ** (attempt + 1)

                logger.warning(
                    "Gemini stream returned HTTP %s; retrying in %d seconds "
                    "attempt=%d/%d",
                    status_code,
                    wait_seconds,
                    attempt + 2,
                    MAX_RETRIES,
                )

                time.sleep(wait_seconds)

        raise RuntimeError(
            "Gemini streaming generation failed after all retry attempts."
        )


def stream_generate_with_retry(
    client: genai.Client,
    prompt: str,
) -> GeminiAnswerStream:
    """Create a retry-aware Gemini answer stream."""

    return GeminiAnswerStream(client=client, prompt=prompt)


def stream_grounded_answer(
    question: str,
    evidence: list[dict],
    request_id: str | None = None,
) -> GeminiAnswerStream:
    """Build the existing grounded prompt and stream Gemini answer text."""

    if not isinstance(question, str) or not question.strip():
        raise ValueError("Question cannot be empty.")

    request_id = request_id or uuid.uuid4().hex

    if not evidence:
        raise ValueError(
            "Streaming grounded answer requires retrieved evidence."
        )

    if not GEMINI_MODEL:
        raise ValueError(
            "GEMINI_MODEL is missing from the selected environment."
        )

    evidence_sections = []

    for index, passage in enumerate(evidence, start=1):
        source_id = f"S{index}"

        evidence_sections.append(
            f"""
[{source_id}]
Document title: {passage["document_title"]}
Document ID: {passage.get("document_id")}
Version ID: {passage.get("version_id")}
Chunk ID: {passage.get("chunk_id")}
Pages: {passage.get("start_page")} - {passage.get("end_page")}

Passage:
{passage.get("text", "")}
""".strip()
        )

    evidence_text = "\n\n".join(evidence_sections)

    prompt = f"""
You are geoRAG, a defence policy and strategic research assistant.

Answer the user's question using ONLY the evidence passages
provided below.

STRICT RULES:

1. Do not use outside knowledge to fill gaps in the evidence.
2. Do not invent facts, dates, quotations, statistics, organisations,
events, or document details.
3. If the evidence does not answer the question, clearly say so.
4. Distinguish facts explicitly stated in the evidence from reasonable
interpretations.
5. Cite supporting passages using their exact source labels, such as [S1].
6. Never create a source label that does not exist in the evidence.
7. If sources disagree, explain the disagreement and cite both sources.
8. Use clear, structured language appropriate for policy research.
9. Do not claim that a document says something unless its passage supports it.
10. Cite every substantive factual claim near the claim it supports.
11. For comparisons, include evidence for both sides and distinguish
document-specific findings.
12. Do not combine separate sources into a single unsupported conclusion.
13. When asked for common priorities, shared themes, or similarities,
identify intersections explicitly when passages from multiple documents
independently support them. Cite evidence from each relevant document for
each shared theme where available. Distinguish explicit overlap from
reasonable interpretation. Do not infer causation, implementation,
agreement, or relationships that the passages do not establish.

USER QUESTION:
{question.strip()}

RETRIEVED EVIDENCE:
{evidence_text}

Write the answer now.
"""

    client = get_gemini_client()

    return stream_generate_with_retry(
        client=client,
        prompt=prompt,
    )


def generate_grounded_answer(
    question: str,
    evidence: list[dict],
    request_id: str | None = None,
) -> str:
    """
    Generate an answer using only retrieved evidence passages.

    Each evidence passage receives a source label such as [S1].
    The model must use these labels when supporting claims.
    """

    if not isinstance(question, str) or not question.strip():
        raise ValueError("Question cannot be empty.")

    request_id = request_id or uuid.uuid4().hex

    if not evidence:
        return (
            "I could not find relevant evidence in the indexed documents "
            "to answer this question."
        )

    if not GEMINI_MODEL:
        raise ValueError(
            "GEMINI_MODEL is missing from the selected environment."
        )

    evidence_sections = []

    for index, passage in enumerate(evidence, start=1):
        source_id = f"S{index}"

        evidence_sections.append(
            f"""
[{source_id}]
Document title: {passage["document_title"]}
Document ID: {passage.get("document_id")}
Version ID: {passage.get("version_id")}
Chunk ID: {passage.get("chunk_id")}
Pages: {passage.get("start_page")} - {passage.get("end_page")}

Passage:
{passage.get("text", "")}
""".strip()
        )

    evidence_text = "\n\n".join(evidence_sections)

    prompt = f"""
You are geoRAG, a defence policy and strategic research assistant.

Answer the user's question using ONLY the evidence passages
provided below.

STRICT RULES:

1. Do not use outside knowledge to fill gaps in the evidence.
2. Do not invent facts, dates, quotations, statistics, organisations,
events, or document details.
3. If the evidence does not answer the question, clearly say so.
4. Distinguish facts explicitly stated in the evidence from reasonable
interpretations.
5. Cite supporting passages using their exact source labels, such as [S1].
6. Never create a source label that does not exist in the evidence.
7. If sources disagree, explain the disagreement and cite both sources.
8. Use clear, structured language appropriate for policy research.
9. Do not claim that a document says something unless its passage supports it.
10. Cite every substantive factual claim near the claim it supports.
11. For comparisons, include evidence for both sides and distinguish
document-specific findings.
12. Do not combine separate sources into a single unsupported conclusion.
13. When asked for common priorities, shared themes, or similarities,
identify intersections explicitly when passages from multiple documents
independently support them. Cite evidence from each relevant document for
each shared theme where available. Distinguish explicit overlap from
reasonable interpretation. Do not infer causation, implementation,
agreement, or relationships that the passages do not establish.

USER QUESTION:
{question.strip()}

RETRIEVED EVIDENCE:
{evidence_text}

Write the answer now.
"""

    client = get_gemini_client()

    answer = generate_with_retry(
        client=client,
        prompt=prompt,
    )

    if not answer or not answer.strip():
        raise RuntimeError("Gemini returned an empty answer.")

    answer = answer.strip()
    valid_sources = {
        str(index)
        for index in range(1, len(evidence_sections) + 1)
    }
    cited_sources = set(re.findall(r"\[S(\d+)\]", answer))

    if not cited_sources or not cited_sources.issubset(valid_sources):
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
                "model_name": GEMINI_MODEL,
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
        return (
            "I could not produce a citation-supported answer from the retrieved "
            "evidence. Please refine the question or provide additional evidence."
        )

    return answer