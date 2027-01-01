
from pathlib import Path
import re

from app.services.metadata import extract_metadata_candidates


documents_dir = Path("data/documents")

pdf_files = list(documents_dir.glob("*/original.pdf"))

print("PDFs found:", len(pdf_files))

for pdf_path in pdf_files:

    print("\n" + "=" * 60)
    print("FILE:", pdf_path.parent.name)
    print("=" * 60)

    metadata = extract_metadata_candidates(str(pdf_path))

    print("\nPDF METADATA:")
    print(metadata["pdf_metadata"])

    print("\nPUBLICATION YEAR CANDIDATE:")
    print(metadata["publication_year_candidate"])

    print("\nISSUING ORGANISATION:")
    print(metadata["issuing_organization_candidate"])

    print("\nDOCUMENT TITLE:")
    print(metadata["document_title_candidate"])

    print("\nAUTHOR AND AFFILIATION:")
    print(metadata["author_affiliation"])

    print("\nYEAR CONTEXT:")

    for match in re.finditer(
        r"\b(19\d{2}|20\d{2})\b",
        metadata["initial_text"]
    ):
        start = max(0, match.start() - 70)
        end = min(len(metadata["initial_text"]), match.end() + 70)

        print(
            metadata["initial_text"][start:end].replace("\n", " ")
        )

    print("\nINITIAL TEXT:")
    print(metadata["initial_text"][:2500])
