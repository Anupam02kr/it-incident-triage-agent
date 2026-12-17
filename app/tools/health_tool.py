"""Controlled read-only service-health check tool calling only the allowlisted mock REST API."""

import re
from typing import Optional

import httpx

from app.api.schemas import ServiceHealthResult
from app.core.config import Settings, get_settings
from app.core.constants import SERVICE_ALIASES, ServiceHealthStatus
from app.core.logging import get_logger

logger = get_logger(__name__)

SAFE_SERVICE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9\-_]{1,63}$")

STATUS_MAP: dict[str, ServiceHealthStatus] = {
    "healthy": ServiceHealthStatus.HEALTHY,
    "ok": ServiceHealthStatus.HEALTHY,
    "degraded": ServiceHealthStatus.DEGRADED,
    "down": ServiceHealthStatus.DOWN,
    "unhealthy": ServiceHealthStatus.DOWN,
    "unknown": ServiceHealthStatus.UNKNOWN,
}


def resolve_allowlisted_service(
    raw_service: Optional[str],
    allowed_services: set[str],
) -> tuple[Optional[str], bool]:
    """Normalize a raw service name and verify it belongs to the server allowlist."""
    if not raw_service:
        return None, False
    cleaned = raw_service.strip().lower()
    if not cleaned:
        return None, False
    canonical = SERVICE_ALIASES.get(cleaned, cleaned)
    if not SAFE_SERVICE_ID_PATTERN.match(canonical):
        return canonical, False
    if canonical in allowed_services:
        return canonical, True
    return canonical, False


class ServiceHealthTool:
    """Read-only tool that queries only the configured mock service health API."""

    name = "check_service_health"

    def __init__(
        self,
        settings: Optional[Settings] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.transport = transport

    def run(self, service_id: Optional[str]) -> ServiceHealthResult:
        """Check service health for an allowlisted service identifier."""
        canonical, is_allowed = resolve_allowlisted_service(
            service_id, self.settings.allowed_services_set
        )
        if not canonical:
            return ServiceHealthResult(
                service=None,
                status=ServiceHealthStatus.SKIPPED,
                skipped_reason="No service identifier was provided or inferred from the ticket.",
            )

        if not is_allowed:
            return ServiceHealthResult(
                service=canonical,
                status=ServiceHealthStatus.UNKNOWN,
                error=f"Service '{canonical}' is not in the configured service allowlist.",
            )

        base_url = self.settings.mock_api_base_url.rstrip("/")
        url = f"{base_url}/mock/services/{canonical}/health"

        try:
            client_kwargs: dict[str, object] = {
                "timeout": self.settings.request_timeout_seconds,
                "follow_redirects": False,
            }
            if self.transport is not None:
                client_kwargs["transport"] = self.transport

            with httpx.Client(**client_kwargs) as client:
                response = client.get(url)

            if len(response.content) > self.settings.max_response_bytes:
                return ServiceHealthResult(
                    service=canonical,
                    status=ServiceHealthStatus.ERROR,
                    error="Mock health API response exceeded maximum allowed payload size.",
                )

            if response.status_code == 404:
                return ServiceHealthResult(
                    service=canonical,
                    status=ServiceHealthStatus.UNKNOWN,
                    error=f"Service '{canonical}' returned 404 (unknown service in mock API).",
                )

            if response.status_code >= 500:
                return ServiceHealthResult(
                    service=canonical,
                    status=ServiceHealthStatus.ERROR,
                    error=f"Mock health API returned server error HTTP {response.status_code}.",
                )

            if response.status_code != 200:
                return ServiceHealthResult(
                    service=canonical,
                    status=ServiceHealthStatus.ERROR,
                    error=f"Unexpected HTTP {response.status_code} from mock health API.",
                )

            payload = response.json()
            raw_status = str(payload.get("status", "unknown")).strip().lower()
            normalized_status = STATUS_MAP.get(raw_status, ServiceHealthStatus.UNKNOWN)
            diagnostics = payload.get("diagnostics") or []
            if not isinstance(diagnostics, list):
                diagnostics = [str(diagnostics)]

            return ServiceHealthResult(
                service=str(payload.get("service_id", canonical)),
                status=normalized_status,
                checked_at=str(payload.get("checked_at")) if payload.get("checked_at") else None,
                latency_ms=float(payload["latency_ms"]) if payload.get("latency_ms") is not None else None,
                diagnostics=[str(d) for d in diagnostics[:10]],
            )

        except httpx.TimeoutException:
            logger.warning("Mock health API timed out for service '%s'", canonical)
            return ServiceHealthResult(
                service=canonical,
                status=ServiceHealthStatus.ERROR,
                error="Mock service health API request timed out.",
            )
        except Exception as exc:
            logger.warning("Mock health API call failed (%s) for '%s'", type(exc).__name__, canonical)
            return ServiceHealthResult(
                service=canonical,
                status=ServiceHealthStatus.ERROR,
                error=f"Mock service health API unreachable: {type(exc).__name__}",
            )
