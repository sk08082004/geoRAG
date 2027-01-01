
from app.services.metadata import (
    extract_publication_year,
)


def test_publication_year_with_explicit_label():
    text = """
    Document Information
    Publication Date: 15 March 2026
    """

    result = extract_publication_year(text)

    assert result["year"] == 2026
    assert result["status"] == "candidate"
    assert result["confidence"] == "medium"
    assert "Publication Date" in result["evidence"]


def test_publication_year_not_inferred_from_references():
    text = """
    References:
    Smith, J. (2014). Internet of Things.
    Brown, A. (2020). Smart Cities.
    """

    result = extract_publication_year(text)

    assert result["year"] is None
    assert result["status"] == "not_found"
    assert result["confidence"] == "none"


def test_publication_year_not_found_when_missing():
    text = """
    Introduction to Internet of Things

    This document discusses smart cities,
    connected devices and communication protocols.
    """

    result = extract_publication_year(text)

    assert result["year"] is None
    assert result["status"] == "not_found"
    assert result["evidence"] is None


def test_publication_year_requires_explicit_label():
    text = """
    This report discusses developments during 2026.
    The next section describes the 2025 research programme.
    """

    result = extract_publication_year(text)

    assert result["year"] is None
    assert result["status"] == "not_found"


def test_publication_year_preserves_evidence():
    text = """
    Published on: September 2025
    """

    result = extract_publication_year(text)

    assert result["year"] == 2025
    assert result["status"] == "candidate"
    assert result["evidence"] is not None
    assert "Published on" in result["evidence"]
