"""Unit tests for JSON and Markdown report export."""

import json

from app.agent.graph import IncidentTriageWorkflow
from app.api.schemas import TicketRequest
from app.services.report_service import report_to_json, report_to_markdown


def test_report_exports_json_and_markdown(test_settings, runbook_tool, health_tool):
    workflow = IncidentTriageWorkflow(
        settings=test_settings,
        runbook_tool=runbook_tool,
        health_tool=health_tool,
    )
    response = workflow.run(
        TicketRequest(
            ticket_id="INC-200",
            title="Auth service returning 503",
            service="auth-service",
            environment="production",
            description="Users cannot sign in due to /oauth/token 503 errors.",
        )
    )

    json_str = report_to_json(response)
    parsed = json.loads(json_str)
    assert parsed["run_id"] == response.run_id
    assert parsed["report"]["classification"]["category"] == "authentication"

    md_str = report_to_markdown(response)
    assert f"# Incident Triage Report ({response.run_id})" in md_str
    assert "## Runbook Evidence" in md_str
    assert "## Recommended Actions" in md_str
    assert "## Execution Trace" in md_str
