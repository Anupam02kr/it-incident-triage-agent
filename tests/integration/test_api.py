"""Integration tests for FastAPI backend endpoints."""

from fastapi.testclient import TestClient

from app.agent.graph import IncidentTriageWorkflow
from app.api.main import create_app


def test_api_health_triage_validation_and_run_lookup(
    test_settings, runbook_tool, health_tool
):
    workflow = IncidentTriageWorkflow(
        settings=test_settings,
        runbook_tool=runbook_tool,
        health_tool=health_tool,
    )
    app = create_app(settings=test_settings, workflow=workflow)
    client = TestClient(app)

    # Liveness
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # Invalid ticket -> 400 with field-level detail
    bad = client.post("/api/v1/incidents/triage", json={"description": "   "})
    assert bad.status_code == 400
    assert "details" in bad.json()

    # Valid triage
    ok = client.post(
        "/api/v1/incidents/triage",
        json={
            "ticket_id": "INC-900",
            "title": "Payment checkout timeouts",
            "service": "payment-gateway",
            "environment": "production",
            "priority": "P1",
            "description": "Checkout card capture timing out after 5s and DLQ rising.",
        },
    )
    assert ok.status_code == 200
    payload = ok.json()
    run_id = payload["run_id"]
    assert payload["report"]["classification"]["category"] == "payment_processing"
    assert payload["report"]["service_health"]["status"] == "down"

    # Run lookup hit & miss
    found = client.get(f"/api/v1/incidents/{run_id}")
    assert found.status_code == 200
    assert found.json()["run_id"] == run_id

    missing = client.get("/api/v1/incidents/run-does-not-exist")
    assert missing.status_code == 404
