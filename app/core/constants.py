"""Domain taxonomies, allowlists, and version constants."""

from enum import Enum


class IncidentCategory(str, Enum):
    """Supported incident triage categories."""

    AUTHENTICATION = "authentication"
    PAYMENT_PROCESSING = "payment_processing"
    DATABASE = "database"
    NETWORK_GATEWAY = "network_gateway"
    MESSAGING_NOTIFICATIONS = "messaging_notifications"
    INFRASTRUCTURE = "infrastructure"
    UNKNOWN = "unknown"


class IncidentSeverity(str, Enum):
    """Supported severity/priority levels."""

    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"
    UNKNOWN = "unknown"


class EnvironmentType(str, Enum):
    """Supported deployment environments."""

    PRODUCTION = "production"
    STAGING = "staging"
    DEVELOPMENT = "development"
    QA = "qa"
    UNKNOWN = "unknown"


class ServiceHealthStatus(str, Enum):
    """Normalized health states returned by the service-health tool."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DOWN = "down"
    UNKNOWN = "unknown"
    SKIPPED = "skipped"
    ERROR = "error"


class ToolExecutionStatus(str, Enum):
    """Status values recorded in the per-run execution trace."""

    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


class TriageRunStatus(str, Enum):
    """Overall triage workflow execution outcomes."""

    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


DEFAULT_ALLOWED_SERVICES: tuple[str, ...] = (
    "auth-service",
    "payment-gateway",
    "postgres-primary",
    "api-gateway",
    "notification-worker",
)

SERVICE_ALIASES: dict[str, str] = {
    "auth": "auth-service",
    "auth-service": "auth-service",
    "authentication": "auth-service",
    "sso": "auth-service",
    "login": "auth-service",
    "oauth": "auth-service",
    "payment": "payment-gateway",
    "payments": "payment-gateway",
    "payment-gateway": "payment-gateway",
    "billing": "payment-gateway",
    "checkout": "payment-gateway",
    "stripe": "payment-gateway",
    "postgres": "postgres-primary",
    "postgresql": "postgres-primary",
    "postgres-primary": "postgres-primary",
    "db": "postgres-primary",
    "database": "postgres-primary",
    "primary-db": "postgres-primary",
    "gateway": "api-gateway",
    "api-gateway": "api-gateway",
    "ingress": "api-gateway",
    "edge-proxy": "api-gateway",
    "notification": "notification-worker",
    "notifications": "notification-worker",
    "notification-worker": "notification-worker",
    "email-worker": "notification-worker",
    "mailer": "notification-worker",
}

PROMPT_VERSION = "v1.0.0"
