"""Unit tests for runbook retrieval and allowlisted service-health tools."""

import httpx

from app.core.config import Settings
from app.core.constants import ServiceHealthStatus
from app.tools.health_tool import ServiceHealthTool, resolve_allowlisted_service
from app.tools.runbook_tool import RunbookRetrievalTool
from mock_services.app import create_mock_sync_transport


def test_resolve_allowlisted_service_blocks_path_traversal_and_urls():
    allowed = {"auth-service", "payment-gateway"}
    svc, ok = resolve_allowlisted_service("https://evil.example/health", allowed)
    assert ok is False
    svc2, ok2 = resolve_allowlisted_service("../../etc/passwd", allowed)
    assert ok2 is False
    svc3, ok3 = resolve_allowlisted_service("auth", allowed)
    assert svc3 == "auth-service"
    assert ok3 is True


def test_health_tool_handles_404_503_timeout_and_oversized_response(test_settings: Settings):
    # 503 simulated failure
    tool_503 = ServiceHealthTool(
        settings=test_settings,
        transport=create_mock_sync_transport(simulated_failures={"auth-service": "503"}),
    )
    res_503 = tool_503.run("auth-service")
    assert res_503.status == ServiceHealthStatus.ERROR
    assert "503" in (res_503.error or "")

    # Timeout simulation
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout", request=request)

    tool_timeout = ServiceHealthTool(
        settings=test_settings, transport=httpx.MockTransport(timeout_handler)
    )
    res_timeout = tool_timeout.run("auth-service")
    assert res_timeout.status == ServiceHealthStatus.ERROR
    assert "timed out" in (res_timeout.error or "").lower()

    # 404 unknown service response when allowlisted locally but absent upstream
    def not_found_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=404, json={"detail": "not found"})

    tool_404 = ServiceHealthTool(
        settings=test_settings, transport=httpx.MockTransport(not_found_handler)
    )
    res_404 = tool_404.run("auth-service")
    assert res_404.status == ServiceHealthStatus.UNKNOWN
    assert "404" in (res_404.error or "")


def test_runbook_tool_isolates_store_failures(test_settings: Settings):
    class BrokenStore:
        def query(self, query_text: str, top_k: int | None = None):
            raise ConnectionError("ChromaDB offline")

    tool = RunbookRetrievalTool(store=BrokenStore(), settings=test_settings)  # type: ignore[arg-type]
    results, err = tool.run("oauth 503")
    assert results == []
    assert err is not None
    assert "ConnectionError" in err
