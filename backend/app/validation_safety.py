import os
from pathlib import Path

from dotenv import dotenv_values

from app.environment import BACKEND_DIR, DEFAULT_ENV_PATH, load_environment

DEFAULT_DOCUMENTS_DIR = (
    BACKEND_DIR.parent
    / "others"
    / "backend"
    / "data"
    / "documents"
).resolve()
DEFAULT_QDRANT_COLLECTION = "georag_chunks"


def validation_mode_enabled() -> bool:
    return (
        os.getenv("GEORAG_VALIDATION_MODE", "").lower() in {"1", "true", "yes"}
        or os.getenv("APP_ENV", "").lower() == "validation"
    )


def check_validation_safety() -> dict:
    """Refuse validation startup when a known production target is selected."""
    load_environment()
    if not validation_mode_enabled():
        return {"enabled": False, "safe": True}

    failures = []
    database_url = os.getenv("DATABASE_URL")
    production_env = dotenv_values(DEFAULT_ENV_PATH)
    production_database_url = production_env.get("DATABASE_URL")
    if not database_url:
        failures.append("DATABASE_URL is not configured.")
    elif production_database_url and database_url == production_database_url:
        failures.append("DATABASE_URL matches the production .env configuration.")

    collection_name = (
        os.getenv("QDRANT_COLLECTION_NAME")
        or DEFAULT_QDRANT_COLLECTION
    )
    if collection_name == DEFAULT_QDRANT_COLLECTION:
        failures.append(
            "QDRANT_COLLECTION_NAME is the production collection "
            "georag_chunks."
        )

    documents_dir = Path(
        os.getenv("DOCUMENTS_DIR") or str(DEFAULT_DOCUMENTS_DIR)
    ).expanduser().resolve()
    if documents_dir == DEFAULT_DOCUMENTS_DIR:
        failures.append(
            "DOCUMENTS_DIR is the production document storage directory."
        )

    if failures:
        raise RuntimeError(
            "Validation safety check failed: " + " ".join(failures)
        )

    return {
        "enabled": True,
        "safe": True,
        "database_configured": True,
        "collection": collection_name,
        "documents_dir": str(documents_dir),
    }
