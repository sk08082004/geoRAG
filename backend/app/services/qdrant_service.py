
import os
import logging

import httpx

from app.environment import load_environment

load_environment()
logger = logging.getLogger(__name__)

QDRANT_TIMEOUT_SECONDS = float(
    os.getenv("QDRANT_TIMEOUT_SECONDS", "30")
)


def qdrant_request(
    method: str,
    endpoint: str,
    json_body: dict | None = None,
    *,
    allow_not_found: bool = False,
) -> dict | None:
    """
    Send an authenticated HTTP request to Qdrant Cloud.

    Uses Qdrant's REST API instead of its Python client,
    avoiding the blocked gRPC native extension.
    """

    qdrant_url = os.getenv("QDRANT_URL")
    qdrant_api_key = os.getenv("QDRANT_API_KEY")

    if not qdrant_url:
        raise ValueError("QDRANT_URL is missing from the selected environment.")

    if not qdrant_api_key:
        raise ValueError(
            "QDRANT_API_KEY is missing from the selected environment."
        )

    url = f"{qdrant_url.rstrip('/')}{endpoint}"

    headers = {
        "api-key": qdrant_api_key,
        "Content-Type": "application/json",
    }

    try:
        response = httpx.request(
            method=method,
            url=url,
            headers=headers,
            json=json_body,
            timeout=QDRANT_TIMEOUT_SECONDS,
        )

        response.raise_for_status()
        return response.json()

    except httpx.HTTPStatusError as exc:
        if allow_not_found and exc.response.status_code == 404:
            return None
        raise RuntimeError(
            f"Qdrant HTTP error {exc.response.status_code}"
        ) from exc

    except httpx.RequestError as exc:
        logger.warning(
            "Qdrant request failed method=%s endpoint=%s error_type=%s",
            method,
            endpoint,
            type(exc).__name__,
        )
        raise RuntimeError(
            f"Could not connect to Qdrant: {exc}"
        ) from exc


def test_qdrant_connection() -> dict:
    """Test connectivity without modifying any collection."""

    response = qdrant_request(
        "GET",
        "/collections",
    )

    collections = response.get("result", {}).get("collections", [])

    return {
        "connected": True,
        "collection_count": len(collections),
        "collections": [
            collection["name"]
            for collection in collections
        ],
    }
