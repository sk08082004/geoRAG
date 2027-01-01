import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.environment import BACKEND_DIR, resolve_env_path
from app.services import llm_service


def _run_fresh_python(
    tmp_path,
    source,
    *,
    env_file=None,
    process_env=None,
    fallback_contents="",
):
    fallback_file = tmp_path / "fallback.env"
    fallback_file.write_text(fallback_contents, encoding="utf-8")

    child_env = os.environ.copy()
    for name in (
        "ENV_FILE",
        "DATABASE_URL",
        "QDRANT_URL",
        "QDRANT_API_KEY",
        "QDRANT_COLLECTION_NAME",
        "GEMINI_API_KEY",
        "GEMINI_MODEL",
        "GEMINI_TIMEOUT_MS",
        "COHERE_API_KEY",
        "DOCUMENTS_DIR",
        "APP_ENV",
        "FRONTEND_ORIGIN",
        "PYTHON_DOTENV_DISABLED",
    ):
        child_env.pop(name, None)

    child_env["PYTHONPATH"] = str(BACKEND_DIR)
    child_env["TEST_FALLBACK_ENV_FILE"] = str(fallback_file)
    child_env["TEST_BACKEND_DIR"] = str(BACKEND_DIR)
    if env_file is not None:
        child_env["ENV_FILE"] = str(env_file)
    child_env.update(process_env or {})

    result = subprocess.run(
        [sys.executable, "-c", source],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_environment_path_resolution_defaults_and_supports_relative_paths(
    monkeypatch,
    tmp_path,
):
    monkeypatch.delenv("ENV_FILE", raising=False)
    assert resolve_env_path(os.getenv("ENV_FILE")) == (
        BACKEND_DIR / ".env"
    ).resolve()

    relative_path = Path(os.path.relpath(tmp_path / "selected.env", BACKEND_DIR))
    monkeypatch.setenv("ENV_FILE", str(relative_path))
    assert resolve_env_path(os.getenv("ENV_FILE")) == (
        BACKEND_DIR / relative_path
    ).resolve()

    absolute_path = tmp_path / "absolute.env"
    monkeypatch.setenv("ENV_FILE", str(absolute_path))
    assert resolve_env_path(os.getenv("ENV_FILE")) == absolute_path.resolve()


def test_default_environment_selection_uses_backend_dotenv_path(tmp_path):
    source = """
import json
import dotenv

loaded_paths = []
def capture_load_dotenv(*args, **kwargs):
    path = kwargs.get("dotenv_path", args[0] if args else None)
    loaded_paths.append(str(path))
    return False

dotenv.load_dotenv = capture_load_dotenv
import app.environment as environment
environment.load_environment()
print(json.dumps({
    "selected": str(environment.ENV_PATH),
    "loaded": loaded_paths,
}))
"""

    result = _run_fresh_python(tmp_path, source)
    default_path = str((BACKEND_DIR / ".env").resolve())

    assert result == {"selected": default_path, "loaded": [default_path]}


def test_missing_database_configuration_fails_without_fallback(tmp_path):
    selected_file = tmp_path / "missing-database.env"
    selected_file.write_text("", encoding="utf-8")
    source = """
import json
try:
    import app.database
except ValueError as error:
    print(json.dumps({"error": str(error)}))
else:
    raise AssertionError("DATABASE_URL should be required")
"""
    result = _run_fresh_python(
        tmp_path,
        source,
        env_file=selected_file,
        fallback_contents=(
            "DATABASE_URL=postgresql+psycopg://fallback:secret@localhost/db\n"
        ),
    )

    assert "DATABASE_URL is missing" in result["error"]
    assert "fallback" not in result["error"]


@pytest.mark.parametrize("path_style", ["absolute", "relative"])
def test_selected_environment_isolated_and_process_values_win(
    tmp_path,
    path_style,
):
    selected_file = tmp_path / "selected.env"
    selected_file.write_text(
        "SELECTED_SENTINEL=selected-file\n"
        "SHARED_SENTINEL=selected-file\n"
        "ENV_FILE=should-not-reselect.env\n"
        "DATABASE_URL=postgresql+psycopg://test:test@localhost/test\n"
        "APP_ENV=selected-environment\n"
        "FRONTEND_ORIGIN=http://localhost:3001\n"
        f"DOCUMENTS_DIR={tmp_path / 'selected-documents'}\n"
        "QDRANT_COLLECTION_NAME=selected_collection\n"
        "GEMINI_MODEL=file-model\n"
        "QDRANT_URL=https://qdrant.invalid\n",
        encoding="utf-8",
    )
    env_file = selected_file
    if path_style == "relative":
        env_file = Path(os.path.relpath(selected_file, BACKEND_DIR))

    source = """
import json
import os
from dotenv import main as dotenv_main

dotenv_main.find_dotenv = lambda *args, **kwargs: os.environ[
    "TEST_FALLBACK_ENV_FILE"
]

import app.environment as environment
from app.services.llm_service import (
    GEMINI_MODEL,
    generate_grounded_answer,
)
from app.services.qdrant_service import qdrant_request
from app.services.retrieval_service import rerank_results
from app.services.documents import DOCUMENTS_DIR
from app.services.vector_store import COLLECTION_NAME
import app.main as main

try:
    generate_grounded_answer(
        "question",
        [{"document_title": "doc", "text": "evidence"}],
    )
except ValueError as error:
    gemini_error = str(error)
else:
    gemini_error = None

try:
    qdrant_request("GET", "/collections")
except ValueError as error:
    qdrant_error = str(error)
else:
    qdrant_error = None

ranked = rerank_results(
    "question",
    [{"text": "passage", "rrf_score": 1.0}],
)
print(json.dumps({
    "selected_path": str(environment.ENV_PATH),
    "selected_value": os.getenv("SELECTED_SENTINEL"),
    "fallback_value_absent": os.getenv("FALLBACK_ONLY_SENTINEL") is None,
    "shared_value": os.getenv("SHARED_SENTINEL"),
    "gemini_model": GEMINI_MODEL,
    "gemini_error": gemini_error,
    "qdrant_error": qdrant_error,
    "cohere_provider": ranked[0]["reranker_provider"],
    "documents_dir": str(DOCUMENTS_DIR),
    "collection": COLLECTION_NAME,
    "app_env": main.settings.app_env,
    "frontend_origin": main.settings.frontend_origin,
}))
"""
    fallback_contents = (
        "FALLBACK_ONLY_SENTINEL=fallback-only\n"
        "SHARED_SENTINEL=fallback-file\n"
        "APP_ENV=fallback-environment\n"
        "FRONTEND_ORIGIN=http://localhost:3999\n"
        "DOCUMENTS_DIR=C:\\\\fallback-documents\n"
        "QDRANT_COLLECTION_NAME=fallback_collection\n"
        "GEMINI_API_KEY=fallback-gemini-key-sentinel\n"
        "QDRANT_API_KEY=fallback-qdrant-key-sentinel\n"
        "COHERE_API_KEY=fallback-cohere-key-sentinel\n"
    )
    result = _run_fresh_python(
        tmp_path,
        source,
        env_file=env_file,
        process_env={
            "GEMINI_MODEL": "process-model",
            "SHARED_SENTINEL": "process-environment",
        },
        fallback_contents=fallback_contents,
    )

    assert result["selected_path"] == str(selected_file.resolve())
    assert result["selected_value"] == "selected-file"
    assert result["fallback_value_absent"] is True
    assert result["shared_value"] == "process-environment"
    assert result["gemini_model"] == "process-model"
    assert "GEMINI_API_KEY is missing" in result["gemini_error"]
    assert "QDRANT_API_KEY is missing" in result["qdrant_error"]
    assert result["cohere_provider"] == "rrf_fallback"
    assert result["documents_dir"] == str(tmp_path / "selected-documents")
    assert result["collection"] == "selected_collection"
    assert result["app_env"] == "selected-environment"
    assert result["frontend_origin"] == "http://localhost:3001"


def test_fresh_process_imports_do_not_keep_previous_environment(tmp_path):
    source = """
import json
from app.services.llm_service import GEMINI_MODEL
print(json.dumps({"model": GEMINI_MODEL}))
"""
    models = []
    for model_name in ("first-process-model", "second-process-model"):
        env_file = tmp_path / f"{model_name}.env"
        env_file.write_text(
            f"GEMINI_MODEL={model_name}\n",
            encoding="utf-8",
        )
        result = _run_fresh_python(
            tmp_path,
            source,
            env_file=env_file,
        )
        models.append(result["model"])

    assert models == ["first-process-model", "second-process-model"]


def test_alembic_reads_database_url_from_selected_environment(tmp_path):
    database_url = "postgresql+psycopg://selected:sentinel@localhost/selected"
    env_file = tmp_path / "alembic.env"
    env_file.write_text(f"DATABASE_URL={database_url}\n", encoding="utf-8")
    source = """
import io
import json
import os
from dotenv import main as dotenv_main

dotenv_main.find_dotenv = lambda *args, **kwargs: os.environ[
    "TEST_FALLBACK_ENV_FILE"
]

from alembic import context
from alembic.config import Config
from alembic.runtime.environment import EnvironmentContext
from alembic.script import ScriptDirectory

captured = {}
configure = context.configure
def capture_configure(*args, **kwargs):
    captured["url"] = kwargs.get("url")
    return configure(*args, **kwargs)
context.configure = capture_configure

config = Config(
    os.path.join(os.environ["TEST_BACKEND_DIR"], "alembic.ini"),
    stdout=io.StringIO(),
)
script = ScriptDirectory.from_config(config)
with EnvironmentContext(
    config,
    script,
    fn=lambda revision, migration_context: [],
    as_sql=True,
):
    script.run_env()

print(json.dumps({"url": captured.get("url")}))
"""
    fallback_contents = (
        "DATABASE_URL=postgresql+psycopg://fallback:sentinel@localhost/fallback\n"
    )

    result = _run_fresh_python(
        tmp_path,
        source,
        env_file=env_file,
        fallback_contents=fallback_contents,
    )

    assert result["url"] == database_url


def evidence(
    chunk_id="chunk-1",
    document_id="document-1",
    version_id="version-1",
    document_title="Policy A",
):
    return [{
        "document_id": document_id,
        "document_title": document_title,
        "version_id": version_id,
        "chunk_id": chunk_id,
        "start_page": 4,
        "end_page": 5,
        "text": "The passage states that policy A increased coverage.",
    }]


def test_empty_evidence_returns_insufficient_answer_without_gemini(monkeypatch):
    def unexpected_client():
        raise AssertionError("Gemini must not be called")

    monkeypatch.setattr(llm_service, "get_gemini_client", unexpected_client)

    answer = llm_service.generate_grounded_answer(
        "What are the findings?",
        [],
    )

    assert "could not find relevant evidence" in answer.lower()


def test_valid_citation_answer_is_returned(monkeypatch):
    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(llm_service, "get_gemini_client", lambda: object())
    monkeypatch.setattr(
        llm_service,
        "generate_with_retry",
        lambda **kwargs: "Coverage increased under policy A [S1].",
    )

    answer = llm_service.generate_grounded_answer(
        "What happened?",
        evidence(),
    )

    assert "[S1]" in answer


def test_answer_with_nonexistent_source_is_replaced_and_logged(
    monkeypatch,
    caplog,
):
    request_id = "unknown-citation-test"
    passage_text = "PRIVATE_PASSAGE_SENTINEL"
    raw_answer = "PRIVATE_MODEL_OUTPUT_SENTINEL [S99]."
    test_evidence = evidence()
    test_evidence[0]["text"] = passage_text

    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(llm_service, "get_gemini_client", lambda: object())
    monkeypatch.setattr(
        llm_service,
        "generate_with_retry",
        lambda **kwargs: raw_answer,
    )
    caplog.set_level("WARNING", logger=llm_service.__name__)

    answer = llm_service.generate_grounded_answer(
        "What happened?",
        test_evidence,
        request_id=request_id,
    )

    assert "citation-supported answer" in answer
    assert "[S99]" not in answer
    diagnostic_record = next(
        record
        for record in caplog.records
        if record.getMessage().startswith(
            "Citation validation rejected answer "
        )
    )
    diagnostic = json.loads(
        diagnostic_record.getMessage().split(
            "Citation validation rejected answer ",
            1,
        )[1]
    )
    assert diagnostic == {
        "citation_detected": True,
        "detected_citation_ids": ["S99"],
        "model_name": "test-model",
        "rejection_reason": "unknown_citation_ids",
        "request_id": request_id,
        "unknown_citation_ids": ["S99"],
    }
    assert raw_answer not in caplog.text
    assert passage_text not in caplog.text


def test_answer_without_citation_is_replaced_and_logged(
    monkeypatch,
    caplog,
):
    request_id = "missing-citation-test"
    passage_text = "PRIVATE_PASSAGE_SENTINEL"
    raw_answer = "PRIVATE_MODEL_OUTPUT_SENTINEL without a citation."
    test_evidence = evidence()
    test_evidence[0]["text"] = passage_text

    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(llm_service, "get_gemini_client", lambda: object())
    monkeypatch.setattr(
        llm_service,
        "generate_with_retry",
        lambda **kwargs: raw_answer,
    )
    caplog.set_level("WARNING", logger=llm_service.__name__)

    answer = llm_service.generate_grounded_answer(
        "What happened?",
        test_evidence,
        request_id=request_id,
    )

    assert "citation-supported answer" in answer
    diagnostic_record = next(
        record
        for record in caplog.records
        if record.getMessage().startswith(
            "Citation validation rejected answer "
        )
    )
    diagnostic = json.loads(
        diagnostic_record.getMessage().split(
            "Citation validation rejected answer ",
            1,
        )[1]
    )
    assert diagnostic == {
        "citation_detected": False,
        "detected_citation_ids": [],
        "model_name": "test-model",
        "rejection_reason": "missing_citations",
        "request_id": request_id,
        "unknown_citation_ids": [],
    }
    assert raw_answer not in caplog.text
    assert passage_text not in caplog.text


def test_markdown_wrapped_valid_citation_is_returned(monkeypatch):
    raw_answer = "**Coverage increased under policy A [S1].**"
    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(llm_service, "get_gemini_client", lambda: object())
    monkeypatch.setattr(
        llm_service,
        "generate_with_retry",
        lambda **kwargs: raw_answer,
    )

    answer = llm_service.generate_grounded_answer(
        "What happened?",
        evidence(),
    )

    assert answer == raw_answer


def test_prompt_uses_sequential_source_ids(monkeypatch):
    captured = {}
    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(llm_service, "get_gemini_client", lambda: object())

    def generate(**kwargs):
        captured["prompt"] = kwargs["prompt"]
        return "First source [S1] and second source [S2]."

    monkeypatch.setattr(llm_service, "generate_with_retry", generate)

    multiple = evidence() + [{
        "document_id": "document-2",
        "document_title": "Policy B",
        "version_id": "version-2",
        "chunk_id": "chunk-2",
        "start_page": 8,
        "end_page": 9,
        "text": "The second passage states a different conclusion.",
    }]

    answer = llm_service.generate_grounded_answer(
        "Compare the conclusions",
        multiple,
    )

    assert "[S1]" in captured["prompt"]
    assert "[S2]" in captured["prompt"]
    assert "[S1]" in answer
    assert "[S2]" in answer


class StreamFakeModels:
    def __init__(self, responses):
        self.responses = responses
        self.calls = 0

    def generate_content_stream(self, **kwargs):
        self.calls += 1
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class StreamFakeClient:
    def __init__(self, responses):
        self.models = StreamFakeModels(responses)


def test_stream_generate_with_retry_accumulates_chunks(monkeypatch):
    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    client = StreamFakeClient([
        iter([
            SimpleNamespace(text="First "),
            SimpleNamespace(text="second"),
            SimpleNamespace(text=None),
        ])
    ])

    stream = llm_service.stream_generate_with_retry(
        client=client,
        prompt="prompt",
    )

    assert list(stream) == ["First ", "second"]
    assert stream.answer == "First second"
    assert stream.complete is True


def test_stream_generate_with_retry_empty_stream(monkeypatch):
    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    client = StreamFakeClient([
        iter([
            SimpleNamespace(text=""),
            SimpleNamespace(text=None),
        ])
    ])
    stream = llm_service.stream_generate_with_retry(
        client=client,
        prompt="prompt",
    )

    with pytest.raises(RuntimeError, match="empty answer"):
        list(stream)


def test_stream_generate_with_retry_retries_before_first_chunk(monkeypatch):
    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(llm_service.time, "sleep", lambda seconds: None)
    client = StreamFakeClient([
        httpx.TimeoutException("timeout"),
        iter([SimpleNamespace(text="Recovered")]),
    ])
    stream = llm_service.stream_generate_with_retry(
        client=client,
        prompt="prompt",
    )

    assert list(stream) == ["Recovered"]
    assert stream.answer == "Recovered"
    assert client.models.calls == 2


def test_stream_generate_with_retry_does_not_retry_after_partial(monkeypatch):
    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(llm_service.time, "sleep", lambda seconds: None)

    def partial_stream():
        yield SimpleNamespace(text="Partial")
        raise httpx.TimeoutException("timeout")

    client = StreamFakeClient([partial_stream()])
    stream = llm_service.stream_generate_with_retry(
        client=client,
        prompt="prompt",
    )

    with pytest.raises(httpx.TimeoutException):
        list(stream)

    assert stream.answer == "Partial"
    assert stream.complete is False
    assert client.models.calls == 1


def test_cross_document_prompt_and_answer_cover_supported_shared_priorities(
    monkeypatch,
):
    captured = {}
    answer_text = (
        "Both documents prioritize self-reliance and indigenization [S1][S3]. "
        "Both support domestic industry participation and technology "
        "development [S2][S3]. Both address long-term capability planning "
        "[S2][S3]. This shows alignment, but does not establish that DAP "
        "caused TPCR or implements every TPCR technology [S1][S3]."
    )
    monkeypatch.setattr(llm_service, "GEMINI_MODEL", "test-model")
    monkeypatch.setattr(llm_service, "get_gemini_client", lambda: object())

    def generate(**kwargs):
        captured["prompt"] = kwargs["prompt"]
        return answer_text

    monkeypatch.setattr(llm_service, "generate_with_retry", generate)
    reference_evidence = [
        {
            "document_title": "Defence Acquisition Procedure 2020",
            "document_id": "dap-document",
            "version_id": "dap-version",
            "chunk_id": "dap-self-reliance",
            "start_page": 12,
            "end_page": 12,
            "text": (
                "Self-reliance in defence equipment production and acquisition "
                "will be steadfastly pursued."
            ),
        },
        {
            "document_title": "Defence Acquisition Procedure 2020",
            "document_id": "dap-document",
            "version_id": "dap-version",
            "chunk_id": "dap-capability-planning",
            "start_page": 17,
            "end_page": 18,
            "text": (
                "The 10-year ICDP is prepared with TPCR. Industry and R&D "
                "establishments are given time and resources for technology "
                "development, testing, trials, and production."
            ),
        },
        {
            "document_title": (
                "Technology Perspective and Capability Roadmap 2025"
            ),
            "document_id": "tpcr-document",
            "version_id": "tpcr-version",
            "chunk_id": "tpcr-shared-priorities",
            "start_page": 2,
            "end_page": 4,
            "text": (
                "TPCR emphasizes self-reliance, indigenization, private "
                "industry R&D and production capacity, and Armed Forces' "
                "future capability requirements."
            ),
        },
    ]

    answer = llm_service.generate_grounded_answer(
        "What common priorities appear across the Defence Acquisition "
        "Procedure 2020 and the Technology Perspective and Capability "
        "Roadmap?",
        reference_evidence,
    )
    prompt = captured["prompt"]

    assert (
        "[S1]\nDocument title: Defence Acquisition Procedure 2020"
        in prompt
    )
    assert "Chunk ID: dap-self-reliance\nPages: 12 - 12" in prompt
    assert (
        "[S2]\nDocument title: Defence Acquisition Procedure 2020"
        in prompt
    )
    assert "Chunk ID: dap-capability-planning\nPages: 17 - 18" in prompt
    assert (
        "[S3]\nDocument title: Technology Perspective and Capability "
        "Roadmap 2025"
        in prompt
    )
    assert "Chunk ID: tpcr-shared-priorities\nPages: 2 - 4" in prompt
    assert "identify intersections explicitly" in prompt
    assert "Distinguish explicit overlap from" in prompt
    assert "Do not infer causation, implementation," in prompt

    assert "self-reliance and indigenization [S1][S3]" in answer
    assert "domestic industry participation and technology development [S2][S3]" in answer
    assert "long-term capability planning [S2][S3]" in answer
    assert "does not establish that DAP caused TPCR" in answer
