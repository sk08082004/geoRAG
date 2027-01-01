import os
from uuid import uuid4

import pytest

from app.services import qdrant_service, vector_store


@pytest.mark.integration
def test_isolated_qdrant_collection_lifecycle(monkeypatch):
    if os.getenv("RUN_QDRANT_TESTS") != "1":
        pytest.skip(
            "Set RUN_QDRANT_TESTS=1 to run Qdrant integration tests."
        )

    qdrant_url = os.getenv("QDRANT_TEST_URL")
    qdrant_api_key = os.getenv("QDRANT_TEST_API_KEY")
    if not qdrant_url or not qdrant_api_key:
        pytest.skip(
            "Set QDRANT_TEST_URL and QDRANT_TEST_API_KEY for a disposable "
            "Qdrant test service."
        )

    collection_name = f"georag_test_{uuid4().hex}"
    monkeypatch.setenv("QDRANT_URL", qdrant_url)
    monkeypatch.setenv("QDRANT_API_KEY", qdrant_api_key)
    monkeypatch.setattr(vector_store, "COLLECTION_NAME", collection_name)

    point_id = uuid4().hex
    collection_created = False
    try:
        created = vector_store.ensure_collection()
        assert created["created"] is True
        collection_created = True

        qdrant_service.qdrant_request(
            "PUT",
            f"/collections/{collection_name}/points?wait=true",
            json_body={
                "points": [{
                    "id": point_id,
                    "vector": [0.0] * 384,
                    "payload": {
                        "document_id": "test-document",
                        "version_id": "test-version",
                        "chunk_id": "test-chunk",
                        "start_page": 1,
                        "end_page": 1,
                    },
                }]
            },
        )

        response = qdrant_service.qdrant_request(
            "POST",
            f"/collections/{collection_name}/points",
            json_body={
                "ids": [point_id],
                "with_payload": True,
                "with_vector": False,
            },
        )
        points = response.get("result", [])
        assert len(points) == 1
        assert points[0]["payload"]["version_id"] == "test-version"

    finally:
        if collection_created:
            qdrant_service.qdrant_request(
                "DELETE",
                f"/collections/{collection_name}",
            )
