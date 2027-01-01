import importlib
import os


def test_qdrant_collection_name_configuration(monkeypatch):
    monkeypatch.setenv("QDRANT_COLLECTION_NAME", "georag_validation_test")
    module = importlib.import_module("app.services.vector_store")
    module = importlib.reload(module)

    assert module.COLLECTION_NAME == "georag_validation_test"

    monkeypatch.delenv("QDRANT_COLLECTION_NAME")
    importlib.reload(module)
    assert module.COLLECTION_NAME == "georag_chunks"


def test_document_directory_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUMENTS_DIR", str(tmp_path))
    module = importlib.import_module("app.services.documents")
    module = importlib.reload(module)

    assert module.DOCUMENTS_DIR == tmp_path

    monkeypatch.delenv("DOCUMENTS_DIR")
    importlib.reload(module)


def test_validation_safety_rejects_production_targets(monkeypatch, tmp_path):
    safety = importlib.import_module("app.validation_safety")
    production_env = tmp_path / "production.env"
    production_env.write_text(
        "DATABASE_URL=postgresql+psycopg://production:sentinel@localhost/production\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(safety, "DEFAULT_ENV_PATH", production_env)
    monkeypatch.setattr(safety, "load_environment", lambda: production_env)
    monkeypatch.setenv("GEORAG_VALIDATION_MODE", "true")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://production:sentinel@localhost/production",
    )
    monkeypatch.setenv("QDRANT_COLLECTION_NAME", "georag_chunks")
    monkeypatch.setenv("DOCUMENTS_DIR", str(safety.DEFAULT_DOCUMENTS_DIR))

    try:
        safety.check_validation_safety()
    except RuntimeError as exc:
        message = str(exc)
        assert "DATABASE_URL matches" in message
        assert "production collection" in message
        assert "production document storage" in message
    else:
        raise AssertionError("Production validation targets were accepted.")


def test_validation_safety_accepts_distinct_targets(monkeypatch, tmp_path):
    safety = importlib.import_module("app.validation_safety")
    production_env = tmp_path / "production.env"
    production_env.write_text(
        "DATABASE_URL=postgresql+psycopg://production:sentinel@localhost/production\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(safety, "DEFAULT_ENV_PATH", production_env)
    monkeypatch.setattr(safety, "load_environment", lambda: production_env)
    monkeypatch.setenv("GEORAG_VALIDATION_MODE", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://validation:secret@localhost/validation")
    monkeypatch.setenv("QDRANT_COLLECTION_NAME", "georag_validation_test")
    monkeypatch.setenv("DOCUMENTS_DIR", str(tmp_path))

    result = safety.check_validation_safety()

    assert result["safe"] is True
    assert result["collection"] == "georag_validation_test"
    assert (
        "postgresql+psycopg://production:sentinel@localhost/production"
        != os.environ["DATABASE_URL"]
    )
