import re
from io import BytesIO
from types import SimpleNamespace

import pytest
from pypdf._page import PageObject
from pypdf.errors import PdfReadError
from reportlab.pdfgen import canvas

from app.services import documents as documents_service, metadata
from app.services.chunking import chunk_pages


def _write_text_pdf(path, embedded_title=None):
    output = BytesIO()
    document = canvas.Canvas(output)

    if embedded_title is not None:
        document.setTitle(embedded_title)

    document.setAuthor("Embedded Author")

    for page_number in range(1, 6):
        if page_number == 1:
            lines = [
                "Defence Research Annual Report",
                "Publication Date: 2026",
                "Issued by Example Defence Ministry",
                "Dr Ada Example",
                "Associate Professor",
                "Department of Defence Studies",
                "Example University",
                f"PAGE_MARKER_{page_number}",
            ]
        else:
            lines = [
                f"Additional research material for page {page_number}.",
                f"PAGE_MARKER_{page_number}",
            ]

        for line_number, line in enumerate(lines):
            document.drawString(
                72,
                750 - (line_number * 16),
                line,
            )

        document.showPage()

    document.save()
    path.write_bytes(output.getvalue())


def _write_scanned_pdf(path):
    output = BytesIO()
    document = canvas.Canvas(output)
    document.showPage()
    document.showPage()
    document.save()
    path.write_bytes(output.getvalue())


def _extract_with_separate_readers(pdf_path):
    pdf_metadata = metadata.extract_pdf_metadata(str(pdf_path))
    initial_text = metadata.extract_initial_text(str(pdf_path))
    publication_year_candidate = metadata.extract_publication_year(
        initial_text
    )
    document_title_candidate = metadata.extract_document_title(
        str(pdf_path),
        pdf_metadata,
        max_pages=5,
    )
    issuing_organization_candidate = (
        metadata.extract_issuing_organization(
            str(pdf_path),
            max_pages=5,
        )
    )
    author_affiliation = metadata.extract_author_affiliation(
        str(pdf_path),
        pdf_metadata,
        max_pages=5,
    )

    return {
        "pdf_metadata": pdf_metadata,
        "initial_text": initial_text,
        "publication_year_candidate": publication_year_candidate,
        "document_title_candidate": document_title_candidate,
        "issuing_organization_candidate": issuing_organization_candidate,
        "author_affiliation": author_affiliation,
        "extraction_method": "pdf_metadata_and_initial_text",
    }


def _track_pdf_processing(monkeypatch):
    reader_constructions = []
    extracted_page_numbers = []
    original_reader = metadata.PdfReader
    original_extract_text = PageObject.extract_text

    def tracked_reader(stream, *args, **kwargs):
        reader_constructions.append((stream, kwargs.copy()))
        return original_reader(stream, *args, **kwargs)

    def tracked_extract_text(page, *args, **kwargs):
        text = original_extract_text(page, *args, **kwargs)
        match = re.search(r"PAGE_MARKER_(\d)", text or "")
        extracted_page_numbers.append(
            int(match.group(1)) if match else None
        )
        return text

    monkeypatch.setattr(metadata, "PdfReader", tracked_reader)
    monkeypatch.setattr(PageObject, "extract_text", tracked_extract_text)
    return reader_constructions, extracted_page_numbers


@pytest.mark.parametrize(
    ("embedded_title", "expected_reader_count", "expected_text_calls"),
    [
        (
            "Embedded Defence Review",
            4,
            [1, 2, 3, 1, 2, 3, 4, 5, 1],
        ),
        (
            None,
            5,
            [
                1, 2, 3,
                1, 2, 3, 4, 5,
                1, 2, 3, 4, 5,
                1,
            ],
        ),
        (
            "Paper Title",
            5,
            [
                1, 2, 3,
                1, 2, 3, 4, 5,
                1, 2, 3, 4, 5,
                1,
            ],
        ),
    ],
)
def test_metadata_reader_and_page_text_reuse_preserves_results(
    tmp_path,
    monkeypatch,
    embedded_title,
    expected_reader_count,
    expected_text_calls,
):
    pdf_path = tmp_path / "generated-report.pdf"
    _write_text_pdf(pdf_path, embedded_title)
    reader_constructions, extracted_page_numbers = _track_pdf_processing(
        monkeypatch
    )

    previous_result = _extract_with_separate_readers(pdf_path)

    assert len(reader_constructions) == expected_reader_count
    assert extracted_page_numbers == expected_text_calls

    reader_constructions.clear()
    extracted_page_numbers.clear()

    optimized_result = metadata.extract_metadata_candidates(str(pdf_path))

    assert len(reader_constructions) == 1
    assert reader_constructions[0] == (str(pdf_path), {})
    assert extracted_page_numbers == [1, 2, 3, 4, 5]
    assert {
        key: value
        for key, value in optimized_result.items()
        if key != "extracted_at"
    } == previous_result

    assert optimized_result["publication_year_candidate"]["year"] == 2026
    assert (
        optimized_result["issuing_organization_candidate"][
            "issuing_organization"
        ]
        == "Example Defence Ministry"
    )
    assert (
        optimized_result["author_affiliation"]["author"]
        == "Dr Ada Example"
    )
    assert (
        optimized_result["author_affiliation"]["department"]
        == "Department of Defence Studies"
    )
    if embedded_title == "Embedded Defence Review":
        assert (
            optimized_result["document_title_candidate"]["title"]
            == embedded_title
        )
    else:
        assert (
            optimized_result["document_title_candidate"]["source"].startswith(
                "opening_page_text"
            )
        )


def test_scanned_pdf_metadata_and_empty_chunking_are_unchanged(
    tmp_path,
    monkeypatch,
):
    pdf_path = tmp_path / "generated-scanned.pdf"
    _write_scanned_pdf(pdf_path)
    reader_constructions, extracted_page_numbers = _track_pdf_processing(
        monkeypatch
    )

    previous_result = _extract_with_separate_readers(pdf_path)
    assert len(reader_constructions) == 5
    assert extracted_page_numbers == [None] * 7

    reader_constructions.clear()
    extracted_page_numbers.clear()

    optimized_result = metadata.extract_metadata_candidates(str(pdf_path))

    assert len(reader_constructions) == 1
    assert extracted_page_numbers == [None, None]
    assert {
        key: value
        for key, value in optimized_result.items()
        if key != "extracted_at"
    } == previous_result
    assert optimized_result["initial_text"] == ""
    assert chunk_pages([
        {"page": 1, "text": ""},
        {"page": 2, "text": ""},
    ]) == []


def test_metadata_reader_is_closed_when_extraction_fails(
    tmp_path,
    monkeypatch,
):
    pdf_path = tmp_path / "generated-report.pdf"
    _write_text_pdf(pdf_path)
    readers = []
    original_reader = metadata.PdfReader

    def tracked_reader(*args, **kwargs):
        reader = original_reader(*args, **kwargs)
        readers.append(reader)
        return reader

    def fail_initial_text(*_args, **_kwargs):
        raise RuntimeError("simulated metadata extraction failure")

    monkeypatch.setattr(metadata, "PdfReader", tracked_reader)
    monkeypatch.setattr(metadata, "extract_initial_text", fail_initial_text)

    with pytest.raises(
        RuntimeError,
        match="simulated metadata extraction failure",
    ):
        metadata.extract_metadata_candidates(str(pdf_path))

    assert len(readers) == 1
    assert readers[0].stream.closed


def test_upload_reader_remains_non_strict(
    tmp_path,
    monkeypatch,
):
    pdf_path = tmp_path / "generated-upload.pdf"
    _write_text_pdf(pdf_path)
    content = pdf_path.read_bytes()
    reader_constructions = []
    reader_instances = []

    class FakePage:
        def extract_text(self):
            return "Generated upload text"

    class FakeReader:
        is_encrypted = False
        metadata = None
        pages = [FakePage()]

        def __init__(self):
            self.closed = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            self.closed = True
            return False

    def tracked_reader(stream, **kwargs):
        reader_constructions.append((stream.getvalue(), kwargs))
        reader = FakeReader()
        reader_instances.append(reader)
        return reader

    registration = {
        "document_id": "generated-document",
        "version_id": "generated-version",
        "version_number": 1,
        "job_id": "generated-job",
    }
    version_record = SimpleNamespace(processing_metadata={})
    db = SimpleNamespace(
        bind=None,
        get=lambda *_args: version_record,
        commit=lambda: None,
        rollback=lambda: None,
    )

    monkeypatch.setattr(documents_service, "DOCUMENTS_DIR", tmp_path / "docs")
    monkeypatch.setattr(documents_service, "PdfReader", tracked_reader)
    monkeypatch.setattr(
        documents_service,
        "find_duplicate_by_hash",
        lambda *_args: None,
    )
    monkeypatch.setattr(
        documents_service,
        "find_latest_version_by_filename",
        lambda *_args: None,
    )
    monkeypatch.setattr(
        documents_service,
        "extract_metadata_candidates",
        lambda *_args: {},
    )
    monkeypatch.setattr(
        documents_service,
        "register_new_document",
        lambda **_kwargs: registration,
    )

    documents_service.save_document(
        db=db,
        filename="generated-upload.pdf",
        content=content,
    )

    assert len(reader_constructions) == 1
    assert reader_constructions[0][0] == content
    assert reader_constructions[0][1] == {"strict": False}
    assert reader_instances[0].closed


def test_corrupted_pdf_metadata_read_still_raises(tmp_path):
    pdf_path = tmp_path / "generated-corrupted.pdf"
    pdf_path.write_bytes(b"%PDF-corrupted")

    with pytest.raises(PdfReadError):
        metadata.extract_metadata_candidates(str(pdf_path))
