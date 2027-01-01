
import json

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Document, DocumentVersion


def inspect_metadata():
    db = SessionLocal()

    try:
        statement = (
            select(Document, DocumentVersion)
            .join(
                DocumentVersion,
                DocumentVersion.document_id == Document.id,
            )
            .order_by(DocumentVersion.uploaded_at.desc())
            .limit(10)
        )

        records = db.execute(statement).all()

        print("\n========== METADATA PERSISTENCE CHECK ==========\n")

        if not records:
            print("No document records found.")
            return

        for document, version in records:
            processing = version.processing_metadata or {}

            print(f"Document ID: {document.id}")
            print(f"Title: {document.title}")
            print(
                f"Issuing organisation: "
                f"{document.issuing_organization}"
            )
            print(f"Version ID: {version.id}")
            print(f"Filename: {version.original_filename}")
            print(
                "Metadata extraction status:",
                processing.get("metadata_extraction_status", "not_available"),
            )

            metadata = processing.get("metadata_extraction")

            if metadata:
                print("\nSaved extraction provenance:")
                print(
                    json.dumps(
                        metadata,
                        indent=2,
                        ensure_ascii=False,
                    )
                )
            else:
                print("\nNo extraction provenance saved for this version.")

            print("\n" + "-" * 55 + "\n")

    finally:
        db.close()


if __name__ == "__main__":
    inspect_metadata()
