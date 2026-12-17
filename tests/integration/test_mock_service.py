"""Integration tests for Mock Service Health REST API."""

from fastapi.testclient import TestClient

from mock_services.app import create_mock_app


def test_mock_service_returns_deterministic_health_and_404_for_unknown():
    client = TestClient(create_mock_app())

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert "auth-service" in health_resp.json()["allowed_services"]

    auth_resp = client.get("/mock/services/auth-service/health")
    assert auth_resp.status_code == 200
    body = auth_resp.json()
    assert body["service_id"] == "auth-service"
    assert body["status"] == "degraded"
    assert body["latency_ms"] > 0

    unknown_resp = client.get("/mock/services/unknown-svc/health")
    assert unknown_resp.status_code == 404

    sim_err = client.get("/mock/services/auth-service/health?simulate_error=503")
    assert sim_err.status_code == 503
