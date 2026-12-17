"""Workflow tests covering normal, skipped, failure, and bounded-loop paths."""

import httpx

from app.agent.graph import IncidentTriageWorkflow
from app.api.schemas import TicketRequest
from app.core.config import Settings
from app.core.constants import (
    IncidentCategory,
    IncidentSeverity,
    ServiceHealthStatus,
    ToolExecutionStatus,
    TriageRunStatus,
)
from app.services.llm_adapter import LLMAdapter
from app.tools.health_tool import ServiceHealthTool
from app.tools.runbook_tool import RunbookRetrievalTool
from mock_services.app import create_mock_sync_transport


def test_workflow_normal_path(test_settings: Settings, runbook_tool, health_tool):
    wf = IncidentTriageWorkflow(
        settings=test_settings,
        runbook_tool=runbook_tool,
        health_tool=health_tool,
    )
    res = wf.run(
        TicketRequest(
            title="Auth 503 outage",
            service="auth-service",
            environment="production",
            description="Users cannot log in via /oauth/token due to 503 errors.",
        )
    )
    assert res.status == TriageRunStatus.COMPLETED
    assert res.report.classification.category == IncidentCategory.AUTHENTICATION
    assert res.report.service_health.status == ServiceHealthStatus.DEGRADED
    assert len(res.report.runbook_evidence) > 0
    assert any(e.step == "check_service_health" and e.status == ToolExecutionStatus.SUCCESS for e in res.tool_trace)


def test_workflow_skips_health_check_when_no_service(test_settings: Settings, runbook_tool, health_tool):
    wf = IncidentTriageWorkflow(
        settings=test_settings,
        runbook_tool=runbook_tool,
        health_tool=health_tool,
    )
    res = wf.run(
        TicketRequest(description="Something seems unusual on the portal today.")
    )
    assert res.status == TriageRunStatus.PARTIAL
    assert res.report.service_health.status == ServiceHealthStatus.SKIPPED
    assert res.report.service_health.skipped_reason is not None
    assert res.report.classification.category == IncidentCategory.UNKNOWN
    assert res.report.classification.severity == IncidentSeverity.UNKNOWN
    assert any(e.step == "check_service_health" and e.status == ToolExecutionStatus.SKIPPED for e in res.tool_trace)


def test_workflow_handles_empty_retrieval_with_bounded_retry(
    test_settings: Settings, health_tool
):
    class EmptyStore:
        def __init__(self):
            self.calls = 0

        def query(self, query_text: str, top_k: int | None = None):
            self.calls += 1
            return []

    empty_store = EmptyStore()
    empty_tool = RunbookRetrievalTool(store=empty_store, settings=test_settings)  # type: ignore[arg-type]
    wf = IncidentTriageWorkflow(
        settings=test_settings,
        runbook_tool=empty_tool,
        health_tool=health_tool,
    )
    res = wf.run(
        TicketRequest(
            service="auth-service",
            description="Login token latency increased.",
        )
    )
    # Initial + 1 bounded retry = 2 calls
    assert empty_store.calls == 2
    assert res.report.runbook_evidence == []
    assert any("No matching runbook" in w for w in res.report.limitations_and_warnings)


def test_workflow_handles_chromadb_failure_gracefully(test_settings: Settings, health_tool):
    class FailingStore:
        def query(self, query_text: str, top_k: int | None = None):
            raise RuntimeError("Chroma connection refused")

    broken_tool = RunbookRetrievalTool(store=FailingStore(), settings=test_settings)  # type: ignore[arg-type]
    wf = IncidentTriageWorkflow(
        settings=test_settings,
        runbook_tool=broken_tool,
        health_tool=health_tool,
    )
    res = wf.run(
        TicketRequest(
            service="payment-gateway",
            description="Checkout failing with 500s.",
        )
    )
    assert res.status == TriageRunStatus.PARTIAL
    assert res.report.service_health.status == ServiceHealthStatus.DOWN
    assert any("Runbook retrieval unavailable" in err for err in res.errors)


def test_workflow_handles_mock_api_503_without_inferring_health(
    test_settings: Settings, runbook_tool
):
    failing_health_tool = ServiceHealthTool(
        settings=test_settings,
        transport=create_mock_sync_transport(simulated_failures={"auth-service": "503"}),
    )
    wf = IncidentTriageWorkflow(
        settings=test_settings,
        runbook_tool=runbook_tool,
        health_tool=failing_health_tool,
    )
    res = wf.run(
        TicketRequest(
            service="auth-service",
            description="OAuth token endpoint returning 503.",
        )
    )
    assert res.status == TriageRunStatus.PARTIAL
    assert res.report.service_health.status == ServiceHealthStatus.ERROR
    assert "503" in (res.report.service_health.error or "")


def test_workflow_handles_llm_failure_with_safe_fallback(
    temp_chroma_dir, project_root, runbook_tool, health_tool
):
    def broken_llm(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=500, json={"error": "upstream outage"})

    cfg = Settings(
        chroma_persist_dir=str(temp_chroma_dir),
        runbook_source_dir=str(project_root / "data" / "runbooks"),
        llm_provider="openai_compatible",
        llm_api_key="test-key",
        llm_max_retries=0,
    )
    adapter = LLMAdapter(settings=cfg, transport=httpx.MockTransport(broken_llm))
    wf = IncidentTriageWorkflow(
        settings=cfg,
        llm_adapter=adapter,
        runbook_tool=runbook_tool,
        health_tool=health_tool,
    )
    res = wf.run(
        TicketRequest(
            service="auth-service",
            description="OAuth login 503 errors in production.",
        )
    )
    assert res.status == TriageRunStatus.PARTIAL
    assert len(res.errors) >= 1
    assert len(res.report.runbook_evidence) > 0
    assert res.report.service_health.status == ServiceHealthStatus.DEGRADED


def test_workflow_enforces_max_tool_calls_limit(
    temp_chroma_dir, project_root, runbook_tool, health_tool
):
    cfg = Settings(
        chroma_persist_dir=str(temp_chroma_dir),
        runbook_source_dir=str(project_root / "data" / "runbooks"),
        max_tool_calls=1,
    )
    wf = IncidentTriageWorkflow(
        settings=cfg,
        runbook_tool=runbook_tool,
        health_tool=health_tool,
    )
    res = wf.run(
        TicketRequest(
            service="auth-service",
            description="OAuth login 503 errors in production.",
        )
    )
    # 1st tool call was retrieve_runbook; check_service_health must be skipped due to limit=1
    assert res.report.service_health.status == ServiceHealthStatus.SKIPPED
    assert "max_tool_calls" in (res.report.service_health.skipped_reason or "")
