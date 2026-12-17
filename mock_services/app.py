"""Mock REST API exposing controlled service health endpoints."""

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.testclient import TestClient
import httpx
from pydantic import BaseModel

from app.core.config import get_settings
from mock_services.data import MOCK_SERVICE_HEALTH


class MockHealthResponse(BaseModel):
    """Response model for /mock/services/{service_id}/health."""

    service_id: str
    status: str
    checked_at: str
    latency_ms: float
    diagnostics: list[str]


def create_mock_app(
    simulated_failures: Optional[dict[str, str]] = None,
) -> FastAPI:
    """Create FastAPI instance for mock service health endpoints.

    Args:
        simulated_failures: Optional map of service_id -> failure mode ('500', '503')
            used in automated tests.
    """
    settings = get_settings()
    failure_map = dict(simulated_failures or {})

    mock_app = FastAPI(
        title="Mock Service Health API",
        version=settings.app_version,
        description="Deterministic mock service health endpoint for MVP incident triage.",
    )

    @mock_app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "mock-service-health-api",
            "allowed_services": sorted(settings.allowed_services_set),
        }

    @mock_app.get("/mock/services/{service_id}/health", response_model=MockHealthResponse)
    def get_service_health(
        service_id: str,
        simulate_error: Optional[str] = Query(default=None, description="Optional test failure mode: 500 or 503"),
    ) -> MockHealthResponse:
        normalized = service_id.strip().lower()
        if normalized not in settings.allowed_services_set or normalized not in MOCK_SERVICE_HEALTH:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown or non-allowlisted service '{service_id}'",
            )

        error_mode = simulate_error or failure_map.get(normalized)
        if error_mode in {"500", "503"}:
            raise HTTPException(
                status_code=int(error_mode),
                detail=f"Simulated upstream health endpoint failure ({error_mode}) for '{normalized}'",
            )

        record = MOCK_SERVICE_HEALTH[normalized]
        return MockHealthResponse(
            service_id=record["service_id"],
            status=record["status"],
            checked_at=datetime.now(timezone.utc).isoformat(),
            latency_ms=float(record["latency_ms"]),
            diagnostics=list(record["diagnostics"]),
        )

    return mock_app


def create_mock_sync_transport(
    simulated_failures: Optional[dict[str, str]] = None,
) -> httpx.BaseTransport:
    """Build a synchronous httpx transport backed by the in-process FastAPI mock app."""
    tc = TestClient(create_mock_app(simulated_failures=simulated_failures))

    def _handle(request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.decode("ascii") if request.url.raw_path else "/"
        resp = tc.request(
            method=request.method,
            url=path,
            headers=dict(request.headers),
            content=request.content,
        )
        return httpx.Response(
            status_code=resp.status_code,
            headers=resp.headers,
            content=resp.content,
        )

    return httpx.MockTransport(_handle)


app = create_mock_app()
