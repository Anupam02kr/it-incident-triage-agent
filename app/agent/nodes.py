"""LangGraph workflow node implementations."""

from datetime import datetime, timezone
import time
from typing import Any
import uuid

from app.agent.state import TriageGraphState
from app.api.schemas import (
    ClassificationResult,
    IncidentFacts,
    ServiceHealthResult,
    ToolTraceEvent,
    TriageResponse,
)
from app.core.config import Settings
from app.core.constants import (
    EnvironmentType,
    IncidentCategory,
    IncidentSeverity,
    ServiceHealthStatus,
    ToolExecutionStatus,
    TriageRunStatus,
)
from app.core.logging import get_logger
from app.services.llm_adapter import LLMAdapter, LLMAdapterError
from app.tools.health_tool import ServiceHealthTool, resolve_allowlisted_service
from app.tools.runbook_tool import RunbookRetrievalTool

logger = get_logger(__name__)


def _build_initial_query(state: TriageGraphState) -> str:
    """Build bounded retrieval query from normalized facts and ticket context."""
    ticket = state["ticket"]
    facts = state.get("incident_facts")
    classification = state.get("classification")

    parts: list[str] = []
    if facts and facts.service_candidate:
        parts.append(facts.service_candidate)
    if classification and classification.category != IncidentCategory.UNKNOWN:
        parts.append(classification.category.value)
    if ticket.title:
        parts.append(ticket.title)
    if facts and facts.symptoms:
        parts.extend(facts.symptoms[:4])
    parts.append(ticket.description[:400])
    return " ".join(part for part in parts if part).strip()


class TriageWorkflowNodes:
    """Encapsulates all LangGraph node handlers with injected dependencies."""

    def __init__(
        self,
        settings: Settings,
        llm_adapter: LLMAdapter,
        runbook_tool: RunbookRetrievalTool,
        health_tool: ServiceHealthTool,
    ) -> None:
        self.settings = settings
        self.llm = llm_adapter
        self.runbook_tool = runbook_tool
        self.health_tool = health_tool

    def validate_ticket(self, state: TriageGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        run_id = state.get("run_id") or f"run-{uuid.uuid4().hex[:12]}"
        created_at = state.get("created_at") or datetime.now(timezone.utc).isoformat()
        ticket = state["ticket"]

        events = list(state.get("tool_events") or [])
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        events.append(
            ToolTraceEvent(
                step="validate_ticket",
                tool_name="schema_validator",
                status=ToolExecutionStatus.SUCCESS,
                duration_ms=duration_ms,
                summary=f"Validated ticket (service={ticket.service or 'unspecified'})",
            )
        )
        return {
            "run_id": run_id,
            "created_at": created_at,
            "started_perf": state.get("started_perf") or t0,
            "iteration_count": (state.get("iteration_count") or 0) + 1,
            "tool_call_count": state.get("tool_call_count") or 0,
            "follow_up_attempted": False,
            "runbook_results": [],
            "limitations": [],
            "errors": list(state.get("errors") or []),
            "tool_events": events,
        }

    def understand_incident(self, state: TriageGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        ticket = state["ticket"]
        events = list(state.get("tool_events") or [])
        errors = list(state.get("errors") or [])
        limitations = list(state.get("limitations") or [])

        try:
            facts = self.llm.understand_incident(ticket)
            status = ToolExecutionStatus.SUCCESS
            summary = (
                f"Extracted {len(facts.symptoms)} symptom(s); "
                f"service={facts.service_candidate or 'unknown'} "
                f"(allowlisted={facts.service_allowlisted})"
            )
        except LLMAdapterError as exc:
            logger.warning("understand_incident LLM error: %s", exc)
            errors.append(f"Incident understanding fallback used: {exc}")
            limitations.append(
                "LLM incident extraction failed; deterministic fallback extraction was used."
            )
            facts = self.llm._deterministic_understand(ticket)
            status = ToolExecutionStatus.FAILED
            summary = f"LLM extraction failed; fell back to deterministic facts ({exc})"

        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        events.append(
            ToolTraceEvent(
                step="understand_incident",
                tool_name="llm_understand",
                status=status,
                duration_ms=duration_ms,
                summary=summary,
            )
        )
        return {
            "incident_facts": facts,
            "iteration_count": (state.get("iteration_count") or 0) + 1,
            "tool_events": events,
            "errors": errors,
            "limitations": limitations,
        }

    def classify_incident(self, state: TriageGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        ticket = state["ticket"]
        facts = state["incident_facts"]
        events = list(state.get("tool_events") or [])
        errors = list(state.get("errors") or [])
        limitations = list(state.get("limitations") or [])

        try:
            classification = self.llm.classify_incident(ticket, facts)
            status = ToolExecutionStatus.SUCCESS
            summary = (
                f"Classified category={classification.category.value}, "
                f"severity={classification.severity.value}"
            )
        except LLMAdapterError as exc:
            logger.warning("classify_incident LLM error: %s", exc)
            errors.append(f"Incident classification fallback used: {exc}")
            limitations.append(
                "LLM classification failed; deterministic classification was used."
            )
            classification = self.llm._deterministic_classify(ticket, facts)
            status = ToolExecutionStatus.FAILED
            summary = f"LLM classification failed; deterministic fallback used ({exc})"

        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        events.append(
            ToolTraceEvent(
                step="classify_incident",
                tool_name="llm_classify",
                status=status,
                duration_ms=duration_ms,
                summary=summary,
            )
        )
        return {
            "classification": classification,
            "iteration_count": (state.get("iteration_count") or 0) + 1,
            "tool_events": events,
            "errors": errors,
            "limitations": limitations,
        }

    def retrieve_runbook(self, state: TriageGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        events = list(state.get("tool_events") or [])
        errors = list(state.get("errors") or [])
        limitations = list(state.get("limitations") or [])
        tool_calls = state.get("tool_call_count") or 0

        if tool_calls >= self.settings.max_tool_calls:
            limitations.append(
                f"Tool call limit ({self.settings.max_tool_calls}) reached before runbook retrieval."
            )
            events.append(
                ToolTraceEvent(
                    step="retrieve_runbook",
                    tool_name=self.runbook_tool.name,
                    status=ToolExecutionStatus.SKIPPED,
                    duration_ms=0.0,
                    summary="Skipped due to configured max_tool_calls limit.",
                )
            )
            return {
                "iteration_count": (state.get("iteration_count") or 0) + 1,
                "tool_events": events,
                "limitations": limitations,
            }

        query_text = state.get("follow_up_query") or _build_initial_query(state)
        is_follow_up = bool(state.get("follow_up_query"))
        results, err = self.runbook_tool.run(query_text=query_text)
        tool_calls += 1

        if err:
            errors.append(err)
            limitations.append("Runbook retrieval failed; no vector evidence available.")
            status = ToolExecutionStatus.FAILED
            summary = err
        elif not results:
            status = ToolExecutionStatus.SUCCESS
            summary = "Query succeeded with 0 matching runbook chunks."
            if is_follow_up:
                limitations.append("No matching runbook passages were found in ChromaDB.")
        else:
            status = ToolExecutionStatus.SUCCESS
            sources = ", ".join(sorted({r.source_id for r in results}))
            summary = f"Retrieved {len(results)} chunk(s) from [{sources}]"

        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        events.append(
            ToolTraceEvent(
                step="retrieve_runbook",
                tool_name=self.runbook_tool.name,
                status=status,
                duration_ms=duration_ms,
                summary=summary,
            )
        )
        return {
            "runbook_results": results,
            "tool_call_count": tool_calls,
            "follow_up_query": None,
            "follow_up_attempted": state.get("follow_up_attempted", False) or is_follow_up,
            "iteration_count": (state.get("iteration_count") or 0) + 1,
            "tool_events": events,
            "errors": errors,
            "limitations": limitations,
        }

    def check_service_health(self, state: TriageGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        facts = state.get("incident_facts")
        events = list(state.get("tool_events") or [])
        errors = list(state.get("errors") or [])
        limitations = list(state.get("limitations") or [])
        tool_calls = state.get("tool_call_count") or 0

        raw_candidate = facts.service_candidate if facts else state["ticket"].service
        canonical, allowlisted = resolve_allowlisted_service(
            raw_candidate, self.settings.allowed_services_set
        )

        if not canonical:
            health_result = ServiceHealthResult(
                service=None,
                status=ServiceHealthStatus.SKIPPED,
                skipped_reason="No service identifier could be determined from ticket.",
            )
            events.append(
                ToolTraceEvent(
                    step="check_service_health",
                    tool_name=self.health_tool.name,
                    status=ToolExecutionStatus.SKIPPED,
                    duration_ms=0.0,
                    summary=health_result.skipped_reason or "Skipped: no service.",
                )
            )
            return {
                "health_result": health_result,
                "iteration_count": (state.get("iteration_count") or 0) + 1,
                "tool_events": events,
            }

        if not allowlisted:
            health_result = ServiceHealthResult(
                service=canonical,
                status=ServiceHealthStatus.SKIPPED,
                skipped_reason=(
                    f"Service '{canonical}' is not in the allowlisted services; "
                    "health check skipped."
                ),
            )
            limitations.append(health_result.skipped_reason or "Service not allowlisted.")
            events.append(
                ToolTraceEvent(
                    step="check_service_health",
                    tool_name=self.health_tool.name,
                    status=ToolExecutionStatus.SKIPPED,
                    duration_ms=0.0,
                    summary=health_result.skipped_reason or "Skipped: non-allowlisted service.",
                )
            )
            return {
                "health_result": health_result,
                "iteration_count": (state.get("iteration_count") or 0) + 1,
                "tool_events": events,
                "limitations": limitations,
            }

        if tool_calls >= self.settings.max_tool_calls:
            health_result = ServiceHealthResult(
                service=canonical,
                status=ServiceHealthStatus.SKIPPED,
                skipped_reason=(
                    f"Skipped health check because max_tool_calls ({self.settings.max_tool_calls}) was reached."
                ),
            )
            limitations.append(health_result.skipped_reason or "Tool call limit reached.")
            events.append(
                ToolTraceEvent(
                    step="check_service_health",
                    tool_name=self.health_tool.name,
                    status=ToolExecutionStatus.SKIPPED,
                    duration_ms=0.0,
                    summary=health_result.skipped_reason or "Skipped: tool limit.",
                )
            )
            return {
                "health_result": health_result,
                "iteration_count": (state.get("iteration_count") or 0) + 1,
                "tool_events": events,
                "limitations": limitations,
            }

        health_result = self.health_tool.run(canonical)
        tool_calls += 1
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)

        if health_result.error:
            errors.append(health_result.error)
            limitations.append(f"Service health check could not confirm state: {health_result.error}")
            status = ToolExecutionStatus.FAILED
            summary = health_result.error
        else:
            status = ToolExecutionStatus.SUCCESS
            summary = (
                f"Service '{health_result.service}' status={health_result.status.value}, "
                f"latency={health_result.latency_ms}ms"
            )

        events.append(
            ToolTraceEvent(
                step="check_service_health",
                tool_name=self.health_tool.name,
                status=status,
                duration_ms=duration_ms,
                summary=summary,
            )
        )
        return {
            "health_result": health_result,
            "tool_call_count": tool_calls,
            "iteration_count": (state.get("iteration_count") or 0) + 1,
            "tool_events": events,
            "errors": errors,
            "limitations": limitations,
        }

    def decide_next_step(self, state: TriageGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        events = list(state.get("tool_events") or [])
        limitations = list(state.get("limitations") or [])
        runbook_results = state.get("runbook_results") or []
        health_result = state.get("health_result")
        iteration_count = (state.get("iteration_count") or 0) + 1
        tool_call_count = state.get("tool_call_count") or 0
        follow_up_attempted = bool(state.get("follow_up_attempted"))

        # Ensure health_result always exists even when health node was bypassed by router
        if health_result is None:
            facts = state.get("incident_facts")
            if facts and facts.service_candidate and not facts.service_allowlisted:
                reason = (
                    f"Service '{facts.service_candidate}' is not in the allowlisted services; "
                    "please confirm service identifier."
                )
            else:
                reason = "No valid allowlisted service identifier was found in the ticket."
            health_result = ServiceHealthResult(
                service=facts.service_candidate if facts else None,
                status=ServiceHealthStatus.SKIPPED,
                skipped_reason=reason,
            )
            events.append(
                ToolTraceEvent(
                    step="check_service_health",
                    tool_name=self.health_tool.name,
                    status=ToolExecutionStatus.SKIPPED,
                    duration_ms=0.0,
                    summary=reason,
                )
            )

        next_action = "generate_report"
        follow_up_query: str | None = None

        # Bounded follow-up retrieval if initial search returned nothing and retrieval did not error
        retrieval_failed = any(
            e.step == "retrieve_runbook" and e.status == ToolExecutionStatus.FAILED
            for e in events
        )
        if (
            not runbook_results
            and not retrieval_failed
            and not follow_up_attempted
        ):
            if (
                tool_call_count < self.settings.max_tool_calls
                and iteration_count < self.settings.max_graph_iterations - 3
            ):
                facts = state.get("incident_facts")
                fallback_terms = []
                if facts and facts.symptoms:
                    fallback_terms.extend(facts.symptoms)
                if state["ticket"].title:
                    fallback_terms.append(state["ticket"].title)
                if fallback_terms:
                    next_action = "retry_retrieval"
                    follow_up_query = " ".join(fallback_terms)
            else:
                limitations.append(
                    "Workflow iteration or tool-call limit reached before follow-up retrieval."
                )

        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        events.append(
            ToolTraceEvent(
                step="decide_next_step",
                tool_name="workflow_router",
                status=ToolExecutionStatus.SUCCESS,
                duration_ms=duration_ms,
                summary=f"Selected next_action={next_action} (tool_calls={tool_call_count})",
            )
        )
        return {
            "health_result": health_result,
            "next_action": next_action,
            "follow_up_query": follow_up_query,
            "iteration_count": iteration_count,
            "tool_events": events,
            "limitations": limitations,
        }

    def generate_report(self, state: TriageGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        ticket = state["ticket"]
        facts = state.get("incident_facts") or IncidentFacts(
            original_description=ticket.description,
            environment=ticket.environment or EnvironmentType.UNKNOWN,
        )
        classification = state.get("classification") or ClassificationResult(
            category=IncidentCategory.UNKNOWN,
            severity=IncidentSeverity.UNKNOWN,
            rationale="Classification unavailable.",
            uncertainty="Classification step did not complete.",
        )
        runbook_results = state.get("runbook_results") or []
        health_result = state.get("health_result") or ServiceHealthResult(
            status=ServiceHealthStatus.SKIPPED,
            skipped_reason="Health check was not executed.",
        )
        limitations = list(state.get("limitations") or [])
        errors = list(state.get("errors") or [])
        events = list(state.get("tool_events") or [])

        if not runbook_results:
            note = "No matching runbook chunks were retrieved; citations are omitted."
            if note not in limitations:
                limitations.append(note)

        try:
            report = self.llm.generate_report_body(
                ticket=ticket,
                facts=facts,
                classification=classification,
                runbook_evidence=runbook_results,
                health_result=health_result,
                limitations=limitations,
            )
            status = ToolExecutionStatus.SUCCESS
            summary = "Generated schema-validated triage report."
        except LLMAdapterError as exc:
            logger.warning("generate_report LLM error: %s", exc)
            errors.append(f"Report synthesis LLM error: {exc}")
            limitations.append(
                f"LLM report generation failed ({exc}); generated deterministic partial report from collected evidence."
            )
            report = self.llm._deterministic_report(
                ticket=ticket,
                facts=facts,
                classification=classification,
                runbook_evidence=runbook_results,
                health_result=health_result,
                limitations=limitations,
            )
            status = ToolExecutionStatus.FAILED
            summary = f"LLM report generation failed; emitted deterministic partial report ({exc})"

        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        events.append(
            ToolTraceEvent(
                step="generate_report",
                tool_name="report_synthesizer",
                status=status,
                duration_ms=duration_ms,
                summary=summary,
            )
        )
        return {
            "report": report,
            "iteration_count": (state.get("iteration_count") or 0) + 1,
            "tool_events": events,
            "errors": errors,
            "limitations": limitations,
        }

    def finalize(self, state: TriageGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        events = list(state.get("tool_events") or [])
        errors = list(state.get("errors") or [])
        report = state["report"]
        assert report is not None

        started_perf = state.get("started_perf") or t0
        total_duration_ms = round((time.perf_counter() - started_perf) * 1000, 2)

        events.append(
            ToolTraceEvent(
                step="finalize",
                tool_name="output_finalizer",
                status=ToolExecutionStatus.SUCCESS,
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                summary=f"Finalized triage report in {total_duration_ms:.1f} ms.",
            )
        )

        has_failures = bool(errors) or any(
            e.status == ToolExecutionStatus.FAILED for e in events
        )
        has_skipped = any(e.status == ToolExecutionStatus.SKIPPED for e in events)
        if has_failures or has_skipped:
            run_status = TriageRunStatus.PARTIAL
        else:
            run_status = TriageRunStatus.COMPLETED

        response = TriageResponse(
            run_id=state["run_id"],
            ticket_id=state["ticket"].ticket_id,
            status=run_status,
            created_at=state["created_at"],
            processing_duration_ms=total_duration_ms,
            report=report,
            tool_trace=events,
            errors=errors,
        )
        return {
            "final_response": response,
            "tool_events": events,
        }
