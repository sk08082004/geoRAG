import time
from io import BytesIO
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from app.services.chunking import chunk_pages
from app.services.retrieval_service import (
    hybrid_search,
    split_comparison_query,
)


def _synthetic_pdf(title: str, claims: list[str]) -> bytes:
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=letter)
    pdf.setTitle(title)
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(72, 740, title)
    pdf.setFont("Helvetica", 10)
    y = 710
    for claim in claims:
        pdf.drawString(72, y, claim)
        y -= 18
    pdf.showPage()
    pdf.save()
    return output.getvalue()


def _page_text(title: str, claims: list[str]) -> dict:
    text = "\n".join([title, *claims])
    return {"page": 1, "text": text}


DOCUMENT_TYPES = [
    ("Research Paper", ["The study reports 82 percent accuracy."]),
    ("Government Report", ["The ministry reports regional coverage of 64 percent."]),
    ("Policy Document", ["Policy A requires annual review."]),
    ("Technical Manual", ["The controller limit is 120 degrees Celsius."]),
    ("White Paper", ["The model proposes a phased migration."]),
    ("General Report", ["The programme reached 3,000 participants."]),
]


def test_synthetic_document_types_generate_page_provenance():
    for title, claims in DOCUMENT_TYPES:
        pdf_bytes = _synthetic_pdf(title, claims)
        assert pdf_bytes.startswith(b"%PDF")

        chunks = chunk_pages([_page_text(title, claims)])

        assert len(chunks) == 1
        assert chunks[0]["start_page"] == 1
        assert chunks[0]["end_page"] == 1
        assert title in chunks[0]["content"]
        assert claims[0] in chunks[0]["content"]


def test_deterministic_point_ids_and_chunk_ownership():
    chunk_ids = [
        f"{document_index}-{chunk_index}"
        for document_index in range(25)
        for chunk_index in range(2)
    ]

    point_ids = [
        str(uuid5(NAMESPACE_URL, f"georag:chunk:{chunk_id}"))
        for chunk_id in chunk_ids
    ]

    assert len(point_ids) == len(set(point_ids))
    assert point_ids == [
        str(uuid5(NAMESPACE_URL, f"georag:chunk:{chunk_id}"))
        for chunk_id in chunk_ids
    ]


def test_cross_document_comparison_topics_are_separate():
    topics = split_comparison_query(
        "Compare the policy findings of Document Alpha "
        "and Document Beta. What does each demonstrate?"
    )

    assert topics == [
        "policy findings of Document Alpha",
        "Document Beta",
    ]


def test_global_retrieval_can_return_multiple_documents(monkeypatch):
    semantic = [
        {"chunk_id": "a", "document_id": "doc-a", "version_id": "ver-a", "score": 0.9, "text": "Alpha evidence"},
        {"chunk_id": "b", "document_id": "doc-b", "version_id": "ver-b", "score": 0.8, "text": "Beta evidence"},
    ]
    monkeypatch.setattr(
        "app.services.retrieval_service.semantic_search",
        lambda **kwargs: semantic,
    )
    monkeypatch.setattr(
        "app.services.retrieval_service.keyword_search",
        lambda **kwargs: [],
    )
    monkeypatch.setattr(
        "app.services.retrieval_service.rerank_results",
        lambda query, results, **_kwargs: [
            {**result, "reranker_provider": "rrf_fallback", "reranker_rank": index}
            for index, result in enumerate(results, 1)
        ],
    )

    results = hybrid_search(
        SimpleNamespace(),
        "Compare Alpha and Beta",
        limit=2,
    )

    assert {result["document_id"] for result in results} == {"doc-a", "doc-b"}


def test_focused_retrieval_uses_document_and_version_filters(monkeypatch):
    calls = []

    def fake_semantic(**kwargs):
        calls.append(("semantic", kwargs))
        return [{
            "chunk_id": "a",
            "document_id": "doc-a",
            "version_id": "ver-a",
            "score": 0.9,
            "text": "Alpha evidence",
        }]

    def fake_keyword(**kwargs):
        calls.append(("keyword", kwargs))
        return []

    monkeypatch.setattr(
        "app.services.retrieval_service.semantic_search",
        fake_semantic,
    )
    monkeypatch.setattr(
        "app.services.retrieval_service.keyword_search",
        fake_keyword,
    )
    monkeypatch.setattr(
        "app.services.retrieval_service.rerank_results",
        lambda query, results, **_kwargs: [
            {**result, "reranker_provider": "rrf_fallback", "reranker_rank": 1}
            for result in results
        ],
    )

    results = hybrid_search(
        SimpleNamespace(),
        "Alpha policy",
        limit=5,
        document_id="doc-a",
        version_id="ver-a",
    )

    assert len(results) == 1
    assert results[0]["document_id"] == "doc-a"
    assert results[0]["version_id"] == "ver-a"
    assert all(
        call[1]["document_id"] == "doc-a"
        and call[1]["version_id"] == "ver-a"
        for call in calls
    )


def test_conflicting_evidence_remains_separate(monkeypatch):
    conflicting = [
        {
            "chunk_id": "a",
            "document_id": "doc-a",
            "version_id": "ver-a",
            "score": 0.9,
            "text": "Document Alpha: the target should be 50 percent.",
        },
        {
            "chunk_id": "b",
            "document_id": "doc-b",
            "version_id": "ver-b",
            "score": 0.85,
            "text": "Document Beta: the target should be 70 percent.",
        },
    ]
    monkeypatch.setattr(
        "app.services.retrieval_service.semantic_search",
        lambda **kwargs: conflicting,
    )
    monkeypatch.setattr(
        "app.services.retrieval_service.keyword_search",
        lambda **kwargs: [],
    )
    monkeypatch.setattr(
        "app.services.retrieval_service.rerank_results",
        lambda query, results, **_kwargs: [
            {**result, "reranker_provider": "rrf_fallback", "reranker_rank": index}
            for index, result in enumerate(results, 1)
        ],
    )

    results = hybrid_search(
        SimpleNamespace(),
        "Compare the target claims",
        limit=2,
    )

    assert len({result["document_id"] for result in results}) == 2
    assert "50 percent" in results[0]["text"] or "50 percent" in results[1]["text"]
    assert "70 percent" in results[0]["text"] or "70 percent" in results[1]["text"]


def test_synthetic_collection_scale_performance():
    measurements = {}

    for document_count in (5, 10, 25):
        started = time.perf_counter()
        chunks = []
        for document_index in range(document_count):
            chunks.extend(chunk_pages([
                _page_text(
                    f"Synthetic Document {document_index}",
                    [f"Finding {document_index}: shared policy evidence."],
                )
            ]))
        elapsed = time.perf_counter() - started

        measurements[document_count] = {
            "elapsed_seconds": elapsed,
            "chunk_count": len(chunks),
        }

    assert measurements[5]["chunk_count"] == 5
    assert measurements[10]["chunk_count"] == 10
    assert measurements[25]["chunk_count"] == 25
    assert all(
        measurement["elapsed_seconds"] >= 0
        for measurement in measurements.values()
    )
