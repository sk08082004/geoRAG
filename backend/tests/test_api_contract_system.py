import pytest

from app import main
from api_contract_fixtures import ContractDB, contract_client, contract_environment


pytest_plugins = ["api_contract_fixtures"]


def test_root_exact_contract(contract_client):
    response = contract_client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {
        "name": "geoRAG",
        "message": "API is running",
    }
    assert set(response.json()) == {"name", "message"}


def test_health_exact_contract(contract_client):
    response = contract_client.get("/api/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {
        "status": "ok",
        "service": "geoRAG-api",
        "environment": main.settings.app_env,
    }
    assert set(response.json()) == {"status", "service", "environment"}


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
)
def test_cors_allowed_origin_preflight(contract_client, origin):
    response = contract_client.options(
        "/api/health",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-methods"] == "DELETE, GET, HEAD, OPTIONS, PATCH, POST, PUT"
    assert response.headers["vary"] == "Origin"


def test_cors_unsupported_origin_preflight(contract_client):
    response = contract_client.options(
        "/api/health",
        headers={
            "Origin": "https://unsupported.example",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 400
    assert response.text == "Disallowed CORS origin"
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert "access-control-allow-origin" not in response.headers
