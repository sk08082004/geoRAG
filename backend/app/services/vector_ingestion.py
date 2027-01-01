
import logging
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DocumentChunk, DocumentVersion
from app.services.embedding_service import (
    EMBEDDING_BATCH_SIZE,
    embed_texts,
)
from app.services.qdrant_service import qdrant_request
from app.services.vector_store import COLLECTION_NAME

logger = logging.getLogger(__name__)


def generate_point_id(chunk_id: str) -> str:
    """
    Generate a deterministic UUID for a PostgreSQL chunk.

    The same chunk ID always produces the same Qdrant point ID.
    This makes repeated indexing operations safe.
    """

    return str(
        uuid5(
            NAMESPACE_URL,
            f"georag:chunk:{chunk_id}",
        )
    )


def delete_version_vectors(version_id: str) -> None:
    """Delete every vector for a version and verify that deletion completed."""
    qdrant_request(
        "POST",
        f"/collections/{COLLECTION_NAME}/points/delete?wait=true",
        json_body={
            "filter": {
                "must": [
                    {
                        "key": "version_id",
                        "match": {"value": version_id},
                    }
                ]
            }
        },
    )

    response = qdrant_request(
        "POST",
        f"/collections/{COLLECTION_NAME}/points/scroll",
        json_body={
            "filter": {
                "must": [
                    {
                        "key": "version_id",
                        "match": {"value": version_id},
                    }
                ]
            },
            "limit": 1,
            "with_payload": False,
            "with_vector": False,
        },
    )
    points = response.get("result", {}).get("points", [])
    if points:
        raise RuntimeError(
            "Qdrant cleanup failed: vectors remain for "
            f"version_id={version_id}."
        )


def ingest_version_chunks(
    db: Session,
    version_id: str,
) -> dict:
    """
    Generate embeddings for PostgreSQL chunks and upsert
    them into Qdrant with their document provenance.

    PostgreSQL remains the source of truth.
    This function does not modify ingestion job status.
    """

    version = db.get(DocumentVersion, version_id)

    if version is None:
        raise ValueError("Document version not found.")

    chunk_statement = (
        select(DocumentChunk)
        .where(DocumentChunk.version_id == version_id)
        .order_by(DocumentChunk.chunk_index)
    )

    chunks = db.scalars(chunk_statement).all()

    if not chunks:
        raise ValueError(
            "No chunks found for this document version. "
            "Run chunk generation first."
        )

    logger.info(
        "Vector indexing started version_id=%s chunk_count=%d",
        version_id,
        len(chunks),
    )
    delete_version_vectors(version_id)

    total_upserted = 0
    upsert_started = False

    try:
        for batch_start in range(
            0,
            len(chunks),
            EMBEDDING_BATCH_SIZE,
        ):
            batch = chunks[
                batch_start:batch_start + EMBEDDING_BATCH_SIZE
            ]

            texts = [chunk.content for chunk in batch]
            vectors = embed_texts(texts)

            points = [
                {
                    "id": generate_point_id(chunk.id),
                    "vector": vector,
                    "payload": {
                        "document_id": version.document_id,
                        "version_id": version.id,
                        "chunk_id": chunk.id,
                        "chunk_index": chunk.chunk_index,
                        "start_page": chunk.start_page,
                        "end_page": chunk.end_page,
                        "text": chunk.content,
                        "metadata": chunk.metadata_json or {},
                    },
                }
                for chunk, vector in zip(batch, vectors)
            ]

            upsert_started = True
            qdrant_request(
                "PUT",
                f"/collections/{COLLECTION_NAME}/points?wait=true",
                json_body={"points": points},
            )

            verified_response = qdrant_request(
                "POST",
                f"/collections/{COLLECTION_NAME}/points",
                json_body={
                    "ids": [point["id"] for point in points],
                    "with_payload": False,
                    "with_vector": False,
                },
            )

            verified_points = verified_response.get("result", [])
            if len(verified_points) != len(points):
                raise RuntimeError(
                    "Qdrant vector verification failed: "
                    f"expected {len(points)} points, "
                    f"found {len(verified_points)}."
                )

            total_upserted += len(points)

    except Exception as exc:
        if upsert_started:
            try:
                delete_version_vectors(version_id)
            except Exception as cleanup_exc:
                logger.exception(
                    "Qdrant cleanup failed after indexing error "
                    "version_id=%s",
                    version_id,
                )
                raise RuntimeError(
                    "Qdrant indexing failed and cleanup did not complete "
                    f"for version_id={version_id}: {exc}"
                ) from cleanup_exc
        raise

    logger.info(
        "Vector indexing completed version_id=%s chunks_verified=%d",
        version_id,
        total_upserted,
    )
    return {
        "version_id": version_id,
        "collection": COLLECTION_NAME,
        "chunks_indexed": total_upserted,
        "chunks_verified": total_upserted,
        "status": "indexed",
    }
