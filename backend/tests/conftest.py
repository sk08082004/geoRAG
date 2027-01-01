import pytest


def pytest_collection_modifyitems(items):
    for item in items:
        node = item.nodeid.lower()
        name = item.name.lower()

        if "test_metadata_persistence.py" in node:
            item.add_marker(pytest.mark.database)
            item.add_marker(pytest.mark.integration)

        if "test_automatic_ingestion.py" in node:
            item.add_marker(pytest.mark.api)
            item.add_marker(pytest.mark.ingestion)

        if "test_complete_upload_ingest_search_and_answer_workflow" in name:
            item.add_marker(pytest.mark.e2e)

        if "test_reliability_failures.py" in node:
            if "concurrent" in name:
                item.add_marker(pytest.mark.concurrency)
            elif "stale" in name:
                item.add_marker(pytest.mark.recovery)
            elif any(
                token in name
                for token in (
                    "search",
                    "keyword",
                    "hybrid",
                    "rerank",
                    "semantic",
                )
            ):
                item.add_marker(pytest.mark.retrieval)
            elif any(
                token in name
                for token in (
                    "vector",
                    "chunk",
                    "embedding",
                    "upload",
                    "pdf",
                    "database",
                )
            ):
                item.add_marker(pytest.mark.ingestion)
            else:
                item.add_marker(pytest.mark.failure)

        if any(
            token in node
            for token in (
                "test_retrieval.py",
                "test_cohere_reranking_diagnostics.py",
                "test_llm_grounding.py",
            )
        ):
            item.add_marker(pytest.mark.retrieval)

        if any(
            token in node
            for token in (
                "test_metadata.py",
                "test_metadata_regression.py",
                "test_capture_retrieval_evaluation.py",
                "test_evaluate_retrieval_relevance.py",
            )
        ):
            item.add_marker(pytest.mark.unit)
