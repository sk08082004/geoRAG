import re
from datetime import datetime

from pypdf import PdfReader


def _extract_page_text(
    reader: PdfReader,
    page_index: int,
    page_text_cache: dict[int, str] | None,
) -> str:
    if page_text_cache is None:
        return reader.pages[page_index].extract_text() or ""

    if page_index not in page_text_cache:
        page_text_cache[page_index] = (
            reader.pages[page_index].extract_text() or ""
        )

    return page_text_cache[page_index]


def extract_pdf_metadata(
    pdf_path: str,
    *,
    reader: PdfReader | None = None,
) -> dict:
    """Read embedded PDF properties without treating them as verified facts."""
    if reader is None:
        with PdfReader(pdf_path) as opened_reader:
            return _extract_pdf_metadata(opened_reader)

    return _extract_pdf_metadata(reader)


def _extract_pdf_metadata(reader: PdfReader) -> dict:
    metadata = reader.metadata

    if metadata is None:
        return {}

    try:
        creation_date = metadata.creation_date
        date_status = "parsed"
    except (ValueError, TypeError):
        creation_date = metadata.get("/CreationDate")
        date_status = "raw_unparsed"

    if isinstance(creation_date, datetime):
        creation_date = creation_date.isoformat()
    elif creation_date is not None:
        creation_date = str(creation_date)

    return {
        "title": metadata.title,
        "author": metadata.author,
        "subject": metadata.subject,
        "creator": metadata.creator,
        "producer": metadata.producer,
        "creation_date": creation_date,
        "creation_date_status": date_status,
    }


def extract_initial_text(
    pdf_path: str,
    max_pages: int = 3,
    *,
    reader: PdfReader | None = None,
    page_text_cache: dict[int, str] | None = None,
) -> str:
    """Extract text from the first few pages for lightweight metadata analysis."""
    if reader is None:
        with PdfReader(pdf_path) as opened_reader:
            return _extract_initial_text(
                opened_reader,
                max_pages,
                page_text_cache,
            )

    return _extract_initial_text(reader, max_pages, page_text_cache)


def _extract_initial_text(
    reader: PdfReader,
    max_pages: int,
    page_text_cache: dict[int, str] | None,
) -> str:
    return "\n".join(
        text
        for page_index, _page in enumerate(reader.pages[:max_pages])
        if (text := _extract_page_text(
            reader,
            page_index,
            page_text_cache,
        )).strip()
    )


def extract_publication_year(text: str) -> dict:
    """Find a year only when it is associated with an explicit publication label."""
    patterns = [
        r"(?:publication\s+date|date\s+of\s+publication)",
        r"(?:published\s+on|published)",
        r"(?:date\s+issued|issued\s+on|issue\s+date)",
        r"(?:release\s+date|released\s+on)",
    ]

    for label in patterns:
        match = re.search(
            label + r"\s*[:\-]?\s*([^\n]{0,50}?\b(?:19|20)\d{2}\b)",
            text,
            re.IGNORECASE,
        )

        if match:
            year = re.search(r"\b(?:19|20)\d{2}\b", match.group(1))
            if year:
                return {
                    "year": int(year.group()),
                    "status": "candidate",
                    "confidence": "medium",
                    "evidence": match.group(0).strip(),
                    "source": "opening_page_text",
                    "method": "explicit_publication_label",
                }

    return {
        "year": None,
        "status": "not_found",
        "confidence": "none",
        "evidence": None,
        "source": None,
        "method": "explicit_publication_label",
    }


def extract_document_title(
    pdf_path: str,
    pdf_metadata: dict,
    max_pages: int = 5,
    *,
    reader: PdfReader | None = None,
    page_text_cache: dict[int, str] | None = None,
) -> dict:
    """Rank plausible title lines from the opening pages; never force a guess."""
    embedded_title = pdf_metadata.get("title")

    if isinstance(embedded_title, str) and embedded_title.strip():
        title = re.sub(r"\s+", " ", embedded_title).strip()
        placeholder = (
            title.casefold() in {
                "untitled",
                "paper title",
                "document title",
                "title",
            }
            or "use style: paper title" in title.casefold()
        )
        if not placeholder:
            return {
                "title": title,
                "status": "extracted_unverified",
                "confidence": "medium",
                "evidence": title,
                "source": "pdf_metadata",
                "page": None,
                "candidates": [],
            }

    if reader is None:
        with PdfReader(pdf_path) as opened_reader:
            return _extract_document_title(
                opened_reader,
                max_pages,
                page_text_cache,
            )

    return _extract_document_title(reader, max_pages, page_text_cache)


def _extract_document_title(
    reader: PdfReader,
    max_pages: int,
    page_text_cache: dict[int, str] | None,
) -> dict:
    candidates = []

    excluded = [
        r"^(dr|prof|mr|mrs|ms)\.?\s+",
        r"^(associate|assistant|full)\s+professor\b",
        r"^(department|school|faculty|college)\s+of\b",
        r"^(email|website|phone|contact)\s*:",
        r"^https?://",
        r"^[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}$",
        r"^iit\s+",
        r"^university\s+of\b",
        r"^nptel$",
        r"^cse\d+\s*$",
        r"^unit\s+[\w-]+\s*$",
    ]

    code_patterns = [
        r"^\s*(from|import|return|def|class|print)\s+",
        r"^\s*(if|else|elif|for|while)\b",
        r"^\s*[\w.]+\s*=\s*",
        r"""^\s*["']?\w+["']?\s*:\s*""",
        r"^\s*[\{\}\[\]]",
        r"^\s*(SELECT|INSERT|UPDATE|DELETE)\s+",
    ]

    bullet_pattern = r"^[\s•●▪◦✓✔➢➤\uf0fc\uf0a7\-*]+"

    for page_number, _page in enumerate(reader.pages[:max_pages], 1):
        page_text = _extract_page_text(
            reader,
            page_number - 1,
            page_text_cache,
        )

        if not page_text.strip():
            continue

        lines = page_text.splitlines()

        # Avoid guessing titles from code-heavy opening pages.
        if page_number == 1:
            nonempty = [line.strip() for line in lines if line.strip()]

            code_lines = [
                line for line in nonempty
                if any(re.search(pattern, line, re.I) for pattern in code_patterns)
            ]

            if (
                nonempty
                and len(code_lines) >= 5
                and len(code_lines) / len(nonempty) >= 0.25
            ):
                return {
                    "title": None,
                    "status": "needs_review",
                    "confidence": "low",
                    "evidence": code_lines[:5],
                    "source": "code_heavy_opening_page",
                    "page": 1,
                    "candidates": [],
                }

        for line_number, line in enumerate(lines):
            original = line.strip()
            title = re.sub(r"^#+\s*", "", original)
            title = re.sub(r"\s+", " ", title).strip()

            if not title or not 5 <= len(title) <= 120:
                continue

            if not re.search(r"[a-zA-Z]", title):
                continue

            if re.fullmatch(r"[\d\s.\-]+", title):
                continue

            if re.match(bullet_pattern, original):
                continue

            if any(re.search(pattern, title, re.I) for pattern in code_patterns + excluded):
                continue

            if any(term in title.lower() for term in (
                "table of contents",
                "references",
                "acknowledgement",
                "acknowledgements",
                "index",
            )):
                continue

            score = 0
            score += 8 if page_number == 1 else 3 if page_number == 2 else 1
            score += 3 if line_number <= 5 else 1 if line_number <= 10 else 0
            score += 2 if 15 <= len(title) <= 90 else -2 if len(title) > 100 else 0
            score += 2 if original.startswith("#") else 0
            score += 1 if title.isupper() and len(title) > 5 else 0
            score += 1 if title.istitle() else 0
            score -= 2 if title.endswith((".", ";", "{", "}")) else 0
            score -= 3 if "=" in title else 0

            candidates.append({
                "title": title,
                "score": score,
                "source": "opening_page_text",
                "page": page_number,
                "line_number": line_number,
                "evidence": original,
            })

    if not candidates:
        return {
            "title": None,
            "status": "not_found",
            "confidence": "none",
            "evidence": None,
            "source": None,
            "page": None,
            "candidates": [],
        }

    unique = {}

    for item in candidates:
        key = item["title"].casefold()

        if key not in unique or item["score"] > unique[key]["score"]:
            unique[key] = item

    candidates = list(unique.values())

    first_page = min(item["page"] for item in candidates)

    first_page_candidates = [
        item for item in candidates if item["page"] == first_page
    ]

    combined = []

    for main in first_page_candidates:
        for subtitle in first_page_candidates:
            if subtitle["line_number"] != main["line_number"] + 1:
                continue

            if main["score"] < 8 or subtitle["score"] < 8:
                continue

            if len(main["title"]) + len(subtitle["title"]) > 160:
                continue

            combined.append({
                "title": f"{main['title']}: {subtitle['title']}",
                "score": main["score"] + subtitle["score"] + 2,
                "source": "opening_page_text_title_and_subtitle",
                "page": main["page"],
                "evidence": main["evidence"] + " | " + subtitle["evidence"],
            })

    ranked = sorted(
        candidates + combined,
        key=lambda item: item["score"],
        reverse=True,
    )

    best = ranked[0]
    second_score = ranked[1]["score"] if len(ranked) > 1 else None

    reliable = (
        best["score"] >= 12
        and (second_score is None or best["score"] - second_score >= 2)
    )

    return {
        "title": best["title"],
        "status": "candidate" if reliable else "needs_review",
        "confidence": "medium" if reliable else "low",
        "evidence": best["evidence"],
        "source": best["source"],
        "page": best["page"],
        "candidates": ranked[:5],
    }


def extract_issuing_organization(
    pdf_path: str,
    max_pages: int = 5,
    *,
    reader: PdfReader | None = None,
    page_text_cache: dict[int, str] | None = None,
) -> dict:
    """Find explicitly labelled issuer candidates, separately from mentions."""
    if reader is None:
        with PdfReader(pdf_path) as opened_reader:
            return _extract_issuing_organization(
                opened_reader,
                max_pages,
                page_text_cache,
            )

    return _extract_issuing_organization(
        reader,
        max_pages,
        page_text_cache,
    )


def _extract_issuing_organization(
    reader: PdfReader,
    max_pages: int,
    page_text_cache: dict[int, str] | None,
) -> dict:

    issuer_patterns = [
        r"issued\s+by",
        r"published\s+by",
        r"publisher",
        r"issuing\s+authority",
        r"issuing\s+organization",
        r"issuing\s+organisation",
    ]

    # These are mention detectors, not proof that an organisation issued the PDF.
    organization_patterns = [
        r"\bNPTEL\b",
        r"\bIIT\s+[A-Z][A-Za-z&.\- ]{1,40}",
    ]

    issuer_candidates = []
    organization_mentions = []
    seen_mentions = set()

    for page_number, _page in enumerate(reader.pages[:max_pages], 1):
        page_text = _extract_page_text(
            reader,
            page_number - 1,
            page_text_cache,
        )
        lines = page_text.splitlines()

        for line_number, line in enumerate(lines):
            original = line.strip()

            if not original:
                continue

            for pattern in issuer_patterns:
                match = re.search(pattern, original, re.IGNORECASE)

                if not match:
                    continue

                candidate = original[match.end():].strip(" :-–—\t")
                evidence = original

                if not candidate and line_number + 1 < len(lines):
                    candidate = lines[line_number + 1].strip()
                    evidence = original + " | " + candidate

                if 3 <= len(candidate) <= 150:
                    issuer_candidates.append({
                        "name": candidate,
                        "evidence": evidence,
                        "page": page_number,
                        "label": match.group(),
                    })

                break

            for pattern in organization_patterns:
                for match in re.finditer(pattern, original, re.IGNORECASE):
                    name = re.sub(r"\s+", " ", match.group()).strip()
                    key = name.casefold()

                    if key not in seen_mentions:
                        seen_mentions.add(key)

                        organization_mentions.append({
                            "name": name,
                            "evidence": original,
                            "page": page_number,
                            "role": "unconfirmed",
                        })

    unique_issuers = {}

    for candidate in issuer_candidates:
        key = candidate["name"].casefold()

        if key not in unique_issuers:
            unique_issuers[key] = candidate

    issuer_candidates = list(unique_issuers.values())

    if len(issuer_candidates) == 1:
        best = issuer_candidates[0]

        return {
            "issuing_organization": best["name"],
            "status": "candidate",
            "confidence": "medium",
            "evidence": best["evidence"],
            "source": "opening_page_text",
            "page": best["page"],
            "method": "explicit_issuer_label",
            "candidates": issuer_candidates,
            "organization_mentions": organization_mentions,
        }

    if len(issuer_candidates) > 1:
        return {
            "issuing_organization": None,
            "status": "needs_review",
            "confidence": "low",
            "evidence": [
                item["evidence"] for item in issuer_candidates
            ],
            "source": "opening_page_text",
            "page": None,
            "method": "multiple_explicit_issuer_labels",
            "candidates": issuer_candidates,
            "organization_mentions": organization_mentions,
        }

    return {
        "issuing_organization": None,
        "status": "needs_review" if organization_mentions else "not_found",
        "confidence": "low" if organization_mentions else "none",
        "evidence": None,
        "source": "opening_page_text" if organization_mentions else None,
        "page": None,
        "method": "unconfirmed_organization_mentions",
        "candidates": [],
        "organization_mentions": organization_mentions,
    }


def extract_author_affiliation(
    pdf_path: str,
    pdf_metadata: dict,
    max_pages: int = 5,
    *,
    reader: PdfReader | None = None,
    page_text_cache: dict[int, str] | None = None,
) -> dict:
    """
    Extract author and nearby affiliation candidates from the opening page.

    Designations, departments and affiliations are only associated with an
    author when they appear close to that author's name on page 1. This helps
    prevent words in later lecture content or examination questions from
    being mistaken for document-author metadata.
    """
    if reader is None:
        with PdfReader(pdf_path) as opened_reader:
            return _extract_author_affiliation(
                opened_reader,
                pdf_metadata,
                max_pages,
                page_text_cache,
            )

    return _extract_author_affiliation(
        reader,
        pdf_metadata,
        max_pages,
        page_text_cache,
    )


def _extract_author_affiliation(
    reader: PdfReader,
    pdf_metadata: dict,
    max_pages: int,
    page_text_cache: dict[int, str] | None,
) -> dict:
    author_candidates = []
    designation_candidates = []
    department_candidates = []
    affiliation_candidates = []

    author_pattern = re.compile(
        r"^(?:(?:Dr|Prof|Professor|Mr|Mrs|Ms)\.?\s+)"
        r"[A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){0,4}$",
        re.IGNORECASE,
    )

    designation_pattern = re.compile(
        r"^(?:(?:assistant|associate|adjunct|visiting|full)\s+)?"
        r"(?:professor|lecturer|researcher|scientist|director|dean|"
        r"chairperson|officer)\b",
        re.IGNORECASE,
    )

    department_pattern = re.compile(
        r"^(?:department|school|faculty|college|division|centre|center)\s+of\b",
        re.IGNORECASE,
    )

    affiliation_patterns = [
        r"\bIIT\s+[A-Z][A-Za-z&.\- ]{1,40}",
        r"\b[A-Z][A-Za-z&.\- ]{1,50}\s+University\b",
        r"\bUniversity\s+of\s+[A-Z][A-Za-z&.\- ]{1,50}",
        r"\b[A-Z][A-Za-z&.\- ]{1,50}\s+Institute\b",
        r"\bInstitute\s+of\s+[A-Z][A-Za-z&.\- ]{1,50}",
        r"\b[A-Z][A-Za-z&.\- ]{1,50}\s+College\b",
        r"\bMinistry\s+of\s+[A-Z][A-Za-z&.\- ]{1,50}",
        r"\b[A-Z][A-Za-z&.\- ]{1,50}\s+Laboratory\b",
    ]

    def add_candidate(collection, value, evidence, page, source):
        value = re.sub(r"\s+", " ", value).strip(" ,;:-")

        if not value:
            return

        key = value.casefold()

        if not any(item["value"].casefold() == key for item in collection):
            collection.append({
                "value": value,
                "evidence": evidence,
                "page": page,
                "source": source,
            })

    # Author identity and nearby credentials are read from page 1 only.
    if reader.pages:
        first_page_text = _extract_page_text(
            reader,
            0,
            page_text_cache,
        )
        lines = first_page_text.splitlines()

        cleaned_lines = [
            re.sub(r"\s+", " ", line).strip()
            for line in lines
        ]

        author_line_indexes = []

        for line_number, cleaned in enumerate(cleaned_lines):
            if author_pattern.fullmatch(cleaned):
                author_line_indexes.append(line_number)

                add_candidate(
                    author_candidates,
                    cleaned,
                    lines[line_number].strip(),
                    1,
                    "opening_page_text",
                )

        # Only accept credentials and affiliation details close to a detected
        # author. Do not classify an isolated "Professor" in later content.
        for author_line_number in author_line_indexes:
            window_start = author_line_number + 1
            window_end = min(author_line_number + 9, len(cleaned_lines))

            for line_number in range(window_start, window_end):
                cleaned = cleaned_lines[line_number]
                original = lines[line_number].strip()

                if not cleaned:
                    continue

                if designation_pattern.match(cleaned):
                    add_candidate(
                        designation_candidates,
                        cleaned,
                        original,
                        1,
                        "opening_page_text_near_author",
                    )

                if department_pattern.match(cleaned):
                    add_candidate(
                        department_candidates,
                        cleaned,
                        original,
                        1,
                        "opening_page_text_near_author",
                    )

                for pattern in affiliation_patterns:
                    for match in re.finditer(pattern, cleaned, re.IGNORECASE):
                        add_candidate(
                            affiliation_candidates,
                            match.group(),
                            original,
                            1,
                            "opening_page_text_near_author",
                        )

    # Embedded PDF author is a fallback only. It does not establish affiliation.
    embedded_author = pdf_metadata.get("author")

    if not author_candidates and isinstance(embedded_author, str):
        embedded_author = embedded_author.strip()

        if embedded_author:
            add_candidate(
                author_candidates,
                embedded_author,
                embedded_author,
                None,
                "pdf_metadata",
            )

    def single_value(collection):
        return collection[0]["value"] if len(collection) == 1 else None

    def status(collection):
        if len(collection) == 1:
            return "candidate"

        if len(collection) > 1:
            return "needs_review"

        return "not_found"

    return {
        "author": single_value(author_candidates),
        "author_status": status(author_candidates),
        "author_candidates": author_candidates,

        "designation": single_value(designation_candidates),
        "designation_status": status(designation_candidates),
        "designation_candidates": designation_candidates,

        "department": single_value(department_candidates),
        "department_status": status(department_candidates),
        "department_candidates": department_candidates,

        "affiliation": single_value(affiliation_candidates),
        "affiliation_status": status(affiliation_candidates),
        "affiliation_candidates": affiliation_candidates,
    }


def extract_metadata_candidates(pdf_path: str) -> dict:
    """Run the current lightweight metadata candidate extraction pipeline."""
    with PdfReader(pdf_path) as reader:
        page_text_cache = {}
        pdf_metadata = extract_pdf_metadata(
            pdf_path,
            reader=reader,
        )
        initial_text = extract_initial_text(
            pdf_path,
            reader=reader,
            page_text_cache=page_text_cache,
        )
        publication_year_candidate = extract_publication_year(initial_text)
        document_title_candidate = extract_document_title(
            pdf_path,
            pdf_metadata,
            max_pages=5,
            reader=reader,
            page_text_cache=page_text_cache,
        )
        issuing_organization_candidate = extract_issuing_organization(
            pdf_path,
            max_pages=5,
            reader=reader,
            page_text_cache=page_text_cache,
        )
        author_affiliation = extract_author_affiliation(
            pdf_path,
            pdf_metadata,
            max_pages=5,
            reader=reader,
            page_text_cache=page_text_cache,
        )

        return {
            "pdf_metadata": pdf_metadata,
            "initial_text": initial_text,

            "publication_year_candidate": publication_year_candidate,
            "document_title_candidate": document_title_candidate,
            "issuing_organization_candidate": issuing_organization_candidate,
            "author_affiliation": author_affiliation,

            "extraction_method": "pdf_metadata_and_initial_text",
            "extracted_at": datetime.now().isoformat(),
        }