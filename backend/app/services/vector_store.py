
import os

from app.environment import load_environment
from app.services.embedding_service import EMBEDDING_DIMENSIONS
from app.services.qdrant_service import qdrant_request


load_environment()
COLLECTION_NAME = os.getenv("QDRANT_COLLECTION_NAME") or "georag_chunks"


def ensure_collection() -> dict:
    """
    Create the geoRAG vector collection if it does not exist.

    If it already exists, verify its vector dimensions
    and distance metric instead of recreating it.
    """

    response = qdrant_request(
        "GET",
        f"/collections/{COLLECTION_NAME}",
        allow_not_found=True,
    )

    collection = response.get("result") if response else None

    # Qdrant returns HTTP 404 when the collection does not exist.
    # qdrant_request raises RuntimeError for HTTP errors, so handle
    # only the collection-not-found case.
    if collection is not None:
        vector_config = collection["config"]["params"]["vectors"]

        if not isinstance(vector_config, dict) or "size" not in vector_config:
            raise RuntimeError(
                "Unexpected Qdrant vector configuration."
            )

        if vector_config["size"] != EMBEDDING_DIMENSIONS:
            raise RuntimeError(
                f"Collection dimension mismatch: "
                f"expected {EMBEDDING_DIMENSIONS}, "
                f"found {vector_config['size']}."
            )

        if vector_config["distance"].upper() != "COSINE":
            raise RuntimeError(
                "Collection distance metric is not COSINE."
            )

        return {
            "created": False,
            "collection": COLLECTION_NAME,
            "dimensions": vector_config["size"],
            "distance": vector_config["distance"].upper(),
            "message": "Existing collection configuration verified.",
        }

    qdrant_request(
        "PUT",
        f"/collections/{COLLECTION_NAME}",
        json_body={
            "vectors": {
                "size": EMBEDDING_DIMENSIONS,
                "distance": "Cosine",
            }
        },
    )

    return {
        "created": True,
        "collection": COLLECTION_NAME,
        "dimensions": EMBEDDING_DIMENSIONS,
        "distance": "COSINE",
        "message": "Collection created.",
    }
