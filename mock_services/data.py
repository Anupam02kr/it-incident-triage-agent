"""Deterministic service health fixtures for the mock REST API."""

from typing import Any

MOCK_SERVICE_HEALTH: dict[str, dict[str, Any]] = {
    "auth-service": {
        "service_id": "auth-service",
        "status": "degraded",
        "latency_ms": 842.5,
        "diagnostics": [
            "Elevated HTTP 401/503 responses on /oauth/token endpoint",
            "Redis session cache hit rate dropped to 61%",
            "2 of 6 pods reporting readiness probe delays",
        ],
    },
    "payment-gateway": {
        "service_id": "payment-gateway",
        "status": "down",
        "latency_ms": 5020.0,
        "diagnostics": [
            "Upstream processor webhook timeout exceeding 5000ms threshold",
            "Circuit breaker OPEN for card-capture downstream",
            "Dead-letter queue backlog growing (+340 messages/min)",
        ],
    },
    "postgres-primary": {
        "service_id": "postgres-primary",
        "status": "degraded",
        "latency_ms": 415.2,
        "diagnostics": [
            "Active connection pool utilization at 94% (max_connections=200)",
            "Replication lag on standby-02 at 18.4 seconds",
            "Long-running lock waits detected on orders_ledger table",
        ],
    },
    "api-gateway": {
        "service_id": "api-gateway",
        "status": "degraded",
        "latency_ms": 310.8,
        "diagnostics": [
            "502 Bad Gateway spike from upstream route /v2/checkout",
            "TLS handshake queue depth above warning threshold",
        ],
    },
    "notification-worker": {
        "service_id": "notification-worker",
        "status": "healthy",
        "latency_ms": 42.1,
        "diagnostics": [
            "Queue consumer lag within nominal bounds (<10 messages)",
            "SMTP relay response time normal",
        ],
    },
}
