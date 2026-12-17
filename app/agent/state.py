"""Typed shared state definition for the LangGraph incident triage workflow."""

from typing import Optional, TypedDict

from app.api.schemas import (
    ClassificationResult,
    IncidentFacts,
    RunbookEvidenceItem,
    ServiceHealthResult,
    TicketRequest,
    ToolTraceEvent,
    TriageReport,
    TriageResponse,
)


class TriageGraphState(TypedDict, total=False):
    """Shared state passed across LangGraph nodes."""

    run_id: str
    created_at: str
    started_perf: float
    ticket: TicketRequest
    incident_facts: IncidentFacts
    classification: ClassificationResult
    runbook_results: list[RunbookEvidenceItem]
    health_result: ServiceHealthResult
    tool_events: list[ToolTraceEvent]
    iteration_count: int
    tool_call_count: int
    follow_up_attempted: bool
    follow_up_query: Optional[str]
    next_action: str
    limitations: list[str]
    report: Optional[TriageReport]
    final_response: Optional[TriageResponse]
    errors: list[str]
