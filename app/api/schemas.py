"""Pydantic schemas for ticket submission, workflow state outputs, and triage reports."""

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.core.constants import (
    EnvironmentType,
    IncidentCategory,
    IncidentSeverity,
    ServiceHealthStatus,
    ToolExecutionStatus,
    TriageRunStatus,
)


PRIORITY_ALIAS_MAP: dict[str, IncidentSeverity] = {
    "p1": IncidentSeverity.P1,
    "critical": IncidentSeverity.P1,
    "sev1": IncidentSeverity.P1,
    "p2": IncidentSeverity.P2,
    "high": IncidentSeverity.P2,
    "sev2": IncidentSeverity.P2,
    "p3": IncidentSeverity.P3,
    "medium": IncidentSeverity.P3,
    "sev3": IncidentSeverity.P3,
    "p4": IncidentSeverity.P4,
    "low": IncidentSeverity.P4,
    "sev4": IncidentSeverity.P4,
    "unknown": IncidentSeverity.UNKNOWN,
}

ENV_ALIAS_MAP: dict[str, EnvironmentType] = {
    "prod": EnvironmentType.PRODUCTION,
    "production": EnvironmentType.PRODUCTION,
    "stage": EnvironmentType.STAGING,
    "staging": EnvironmentType.STAGING,
    "dev": EnvironmentType.DEVELOPMENT,
    "development": EnvironmentType.DEVELOPMENT,
    "qa": EnvironmentType.QA,
    "test": EnvironmentType.QA,
    "unknown": EnvironmentType.UNKNOWN,
}


class TicketRequest(BaseModel):
    """Incoming incident ticket payload."""

    description: str = Field(..., min_length=1, max_length=8000)
    ticket_id: Optional[str] = Field(default=None, max_length=100)
    title: Optional[str] = Field(default=None, max_length=300)
    service: Optional[str] = Field(default=None, max_length=100)
    environment: Optional[EnvironmentType] = Field(default=None)
    priority: Optional[IncidentSeverity] = Field(default=None)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("description must not be empty or whitespace")
        return cleaned

    @field_validator("ticket_id", "title", "service", mode="before")
    @classmethod
    def strip_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("field must be a string")
        cleaned = value.strip()
        return cleaned or None

    @field_validator("environment", mode="before")
    @classmethod
    def normalize_environment(cls, value: object) -> Optional[EnvironmentType]:
        if value is None or value == "":
            return None
        if isinstance(value, EnvironmentType):
            return value
        if not isinstance(value, str):
            raise ValueError("environment must be a string")
        key = value.strip().lower()
        if key not in ENV_ALIAS_MAP:
            allowed = ", ".join(sorted({e.value for e in EnvironmentType}))
            raise ValueError(f"unsupported environment '{value}'; expected one of: {allowed}")
        return ENV_ALIAS_MAP[key]

    @field_validator("priority", mode="before")
    @classmethod
    def normalize_priority(cls, value: object) -> Optional[IncidentSeverity]:
        if value is None or value == "":
            return None
        if isinstance(value, IncidentSeverity):
            return value
        if not isinstance(value, str):
            raise ValueError("priority must be a string")
        key = value.strip().lower()
        if key not in PRIORITY_ALIAS_MAP:
            raise ValueError(
                f"unsupported priority '{value}'; expected P1/P2/P3/P4 or critical/high/medium/low/unknown"
            )
        return PRIORITY_ALIAS_MAP[key]


class IncidentFacts(BaseModel):
    """Normalized facts extracted from the incident ticket."""

    symptoms: list[str] = Field(default_factory=list)
    service_candidate: Optional[str] = None
    service_allowlisted: bool = False
    environment: EnvironmentType = EnvironmentType.UNKNOWN
    urgency_indicators: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    original_description: str = ""


class ClassificationResult(BaseModel):
    """Incident category and severity classification with explicit uncertainty."""

    category: IncidentCategory = IncidentCategory.UNKNOWN
    severity: IncidentSeverity = IncidentSeverity.UNKNOWN
    rationale: str = ""
    uncertainty: str = ""


class RunbookEvidenceItem(BaseModel):
    """Retrieved runbook chunk with source attribution."""

    source_id: str
    title: str
    section: str = "General"
    chunk_index: int = 0
    excerpt: str
    score: Optional[float] = None


class ServiceHealthResult(BaseModel):
    """Normalized service-health tool output."""

    service: Optional[str] = None
    status: ServiceHealthStatus = ServiceHealthStatus.UNKNOWN
    checked_at: Optional[str] = None
    latency_ms: Optional[float] = None
    diagnostics: list[str] = Field(default_factory=list)
    error: Optional[str] = None
    skipped_reason: Optional[str] = None


class PotentialCause(BaseModel):
    """Explicitly labeled root-cause hypothesis backed by evidence references."""

    hypothesis: str
    confidence: Literal["low", "medium", "high"] = "low"
    supporting_evidence: list[str] = Field(default_factory=list)


class RecommendedAction(BaseModel):
    """Ordered diagnostic or remediation recommendation requiring human review."""

    step_order: int = Field(..., ge=1)
    action: str
    rationale: str
    risk: str
    human_approval_required: bool = True


class ToolTraceEvent(BaseModel):
    """Concise per-step execution trace entry."""

    step: str
    tool_name: str
    status: ToolExecutionStatus
    duration_ms: float = Field(default=0.0, ge=0.0)
    summary: str


class TriageReport(BaseModel):
    """Structured triage report returned by the workflow."""

    incident_summary: str
    extracted_facts: IncidentFacts
    classification: ClassificationResult
    service_health: ServiceHealthResult
    runbook_evidence: list[RunbookEvidenceItem] = Field(default_factory=list)
    potential_causes: list[PotentialCause] = Field(default_factory=list)
    recommended_actions: list[RecommendedAction] = Field(default_factory=list)
    risk_and_impact_notes: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    escalation_recommendation: str = "Human on-call verification required before taking remediation actions."
    limitations_and_warnings: list[str] = Field(default_factory=list)


class TriageResponse(BaseModel):
    """API response envelope for a triage execution."""

    run_id: str
    ticket_id: Optional[str] = None
    status: TriageRunStatus
    created_at: str
    processing_duration_ms: float = Field(default=0.0, ge=0.0)
    report: TriageReport
    tool_trace: list[ToolTraceEvent] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class HealthResponse(BaseModel):
    """Backend liveness response."""

    status: str
    service: str
    version: str
