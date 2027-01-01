import re


# GEO RAG - PAGE-AWARE CHUNKING ENGINE

# Configuration
TARGET_CHUNK_SIZE = 1200
MAX_CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200


# 1. FIND A NATURAL CHUNK BOUNDARY

def _find_boundary(
    text: str,
    start: int,
    target_end: int,
    hard_end: int,
) -> int:

    minimum_end = start + int(
        (target_end - start) * 0.6
    )

    # Prefer paragraph boundaries.
    position = text.rfind(
        "\n\n", minimum_end, target_end
    )

    if position != -1:
        return position + 2

    # Look for the next paragraph boundary.
    position = text.find(
        "\n\n", target_end, hard_end
    )

    if position != -1:
        return position + 2

    # Look for sentence boundaries.
    for marker in (". ", "! ", "? "):
        position = text.rfind(
            marker, minimum_end, target_end
        )

        if position != -1:
            return position + len(marker)

    # Fall back to whitespace.
    position = text.rfind(
        " ", minimum_end, target_end
    )

    if position != -1:
        return position + 1

    # No natural boundary found.
    return hard_end


# 2. MAIN CHUNKING FUNCTION

def chunk_pages(
    pages: list[dict],
    target_size: int = TARGET_CHUNK_SIZE,
    max_size: int = MAX_CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
) -> list[dict]:

    """
    Convert extracted PDF pages into overlapping chunks.

    Each chunk retains its original PDF page references.
    """

    # Validate configuration.
    if target_size <= 0 or max_size < target_size:
        raise ValueError("Invalid chunk size configuration.")

    if overlap < 0 or overlap >= max_size:
        raise ValueError("Invalid overlap configuration.")

    # STEP 1: COMBINE ALL NON-EMPTY PAGES

    full_text_parts = []
    page_ranges = []
    current_position = 0

    for page in pages:

        page_number = page["page"]
        page_text = (page["text"] or "").replace("\x00", "").strip()

        if not page_text:
            continue

        # Separate pages with two newlines.
        if full_text_parts:
            separator = "\n\n"
            full_text_parts.append(separator)
            current_position += len(separator)

        page_start = current_position

        full_text_parts.append(page_text)
        current_position += len(page_text)

        # Remember the original page positions.
        page_ranges.append({
            "page": page_number,
            "start": page_start,
            "end": current_position,
        })

    # IMPORTANT: This is outside the page loop.
    full_text = "".join(full_text_parts)

    if not full_text:
        return []

    # STEP 2: GENERATE CHUNKS

    chunks = []
    start = 0
    chunk_index = 0

    while start < len(full_text):

        remaining = len(full_text) - start

        # Determine the chunk ending position.
        if remaining <= max_size:
            end = len(full_text)

        else:
            target_end = min(
                start + target_size,
                len(full_text),
            )

            hard_end = min(
                start + max_size,
                len(full_text),
            )

            end = _find_boundary(
                full_text,
                start,
                target_end,
                hard_end,
            )

        # Safety check: enforce forward progress.
        if end <= start:
            end = min(
                start + max_size,
                len(full_text),
            )

        # STEP 3: EXTRACT CHUNK TEXT

        chunk_text = full_text[start:end].strip()

        if chunk_text:

            # Find original PDF pages contributing to this chunk.
            source_pages = [
                item["page"]
                for item in page_ranges
                if item["start"] < end
                and item["end"] > start
            ]

            chunks.append({
                "chunk_index": chunk_index,
                "content": chunk_text,
                "start_page": min(source_pages),
                "end_page": max(source_pages),
                "character_count": len(chunk_text),
                "metadata": {
                    "source_pages": source_pages,
                    "char_start": start,
                    "char_end": end,
                    "chunking_strategy": "page_aware_v1",
                },
            })

            chunk_index += 1

        # STEP 4: CHECK IF DOCUMENT IS FINISHED

        if end >= len(full_text):
            break

        # Calculate the next starting position.
        next_start = max(
            start + 1,
            end - overlap,
        )

        # Skip whitespace.
        while (
            next_start < end
            and full_text[next_start].isspace()
        ):
            next_start += 1

        # Final progress guarantee.
        if next_start <= start:
            raise RuntimeError(
                "Chunking algorithm failed to advance."
            )

        start = next_start

    return chunks
