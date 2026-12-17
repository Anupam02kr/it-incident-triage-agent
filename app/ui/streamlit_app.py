"""Streamlit user interface for submitting tickets and reviewing triage reports."""

import os
from typing import Any, Optional

import httpx
import streamlit as st

from app.api.schemas import TriageResponse
from app.core.constants import DEFAULT_ALLOWED_SERVICES, EnvironmentType, IncidentSeverity
from app.services.report_service import report_to_json, report_to_markdown

BACKEND_API_URL = os.getenv("BACKEND_API_URL", "http://localhost:8000").rstrip("/")
REQUEST_TIMEOUT_SECONDS = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "15.0"))

SAMPLE_TICKETS: dict[str, dict[str, str]] = {
    "Auth Service 503 / OAuth Failures": {
        "ticket_id": "INC-1042",
        "title": "Users unable to log in via SSO / OAuth token 503 errors",
        "service": "auth-service",
        "environment": "production",
        "priority": "P1",
        "description": (
            "Multiple production users report HTTP 503 and 401 failures when hitting /oauth/token "
            "since 14:15 UTC. Redis session cache hit rate appears degraded and login latency spiked."
        ),
    },
    "Payment Gateway Checkout Timeout": {
        "ticket_id": "INC-1088",
        "title": "Checkout failing with payment processor webhook timeouts",
        "service": "payment-gateway",
        "environment": "production",
        "priority": "P1",
        "description": (
            "Card capture requests in production checkout are timing out after 5 seconds and "
            "dead-letter queue messages are rising rapidly."
        ),
    },
    "Ambiguous Slowness (Missing Service)": {
        "ticket_id": "INC-1103",
        "title": "App feels intermittent and slow",
        "service": "",
        "environment": "",
        "priority": "",
        "description": "Some users mentioned requests are slow today. Please check what is going on.",
    },
}


def submit_ticket_to_backend(
    backend_url: str,
    payload: dict[str, Any],
    timeout_seconds: float = REQUEST_TIMEOUT_SECONDS,
) -> tuple[Optional[TriageResponse], Optional[str]]:
    """Call FastAPI triage endpoint and return parsed response or user-friendly error."""
    url = f"{backend_url.rstrip('/')}/api/v1/incidents/triage"
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            resp = client.post(url, json=payload)
        if resp.status_code == 200:
            return TriageResponse.model_validate(resp.json()), None
        try:
            err_body = resp.json()
        except Exception:
            err_body = resp.text
        return None, f"Backend returned HTTP {resp.status_code}: {err_body}"
    except httpx.TimeoutException:
        return None, "Request to backend API timed out. Check backend service status."
    except Exception as exc:
        return None, f"Could not reach backend API at {backend_url}: {type(exc).__name__}"


def render_report(result: TriageResponse) -> None:
    """Render full structured triage report, evidence, trace, and export buttons."""
    report = result.report

    if result.status.value == "completed":
        st.success(f"Triage completed (`{result.run_id}`) in {result.processing_duration_ms:.1f} ms")
    elif result.status.value == "partial":
        st.warning(
            f"Triage completed with partial coverage (`{result.run_id}`) in "
            f"{result.processing_duration_ms:.1f} ms. Review warnings and missing information below."
        )
    else:
        st.error(f"Triage failed (`{result.run_id}`).")

    st.subheader("Incident Summary")
    st.write(report.incident_summary)

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Category", report.classification.category.value)
    col2.metric("Severity", report.classification.severity.value)
    col3.metric("Service", report.extracted_facts.service_candidate or "unknown")
    col4.metric("Environment", report.extracted_facts.environment.value)

    st.caption(
        f"**Classification Rationale:** {report.classification.rationale}  \n"
        f"**Uncertainty:** {report.classification.uncertainty}"
    )

    tab_evidence, tab_actions, tab_health, tab_trace = st.tabs(
        ["Runbook Evidence & Causes", "Recommended Actions & Risks", "Service Health", "Execution Trace"]
    )

    with tab_evidence:
        st.markdown("### Potential Causes (Hypotheses)")
        for cause in report.potential_causes:
            refs = ", ".join(cause.supporting_evidence) if cause.supporting_evidence else "None"
            st.markdown(f"- **[{cause.confidence.upper()}]** {cause.hypothesis} *(Evidence: `{refs}`)*")

        st.markdown("### Retrieved Runbook Passages")
        if not report.runbook_evidence:
            st.info("No matching runbook passages were retrieved from ChromaDB.")
        else:
            for idx, ev in enumerate(report.runbook_evidence, start=1):
                score_txt = f"{ev.score:.3f}" if ev.score is not None else "N/A"
                with st.expander(
                    f"{idx}. {ev.title} — {ev.section} ({ev.source_id}::chunk_{ev.chunk_index}, score={score_txt})",
                    expanded=(idx == 1),
                ):
                    st.markdown(ev.excerpt)

    with tab_actions:
        st.markdown("### Ordered Recommended Actions (Human Review Required)")
        for action in report.recommended_actions:
            badge = "Human Approval Required" if action.human_approval_required else "Read-only / Clarification"
            st.markdown(
                f"**{action.step_order}. {action.action}**  \n"
                f"`{badge}` | *Rationale:* {action.rationale} | *Risk:* {action.risk}"
            )

        st.markdown("### Escalation & Missing Information")
        st.info(f"**Escalation Recommendation:** {report.escalation_recommendation}")
        if report.missing_information:
            st.markdown("**Missing Information:**")
            for item in report.missing_information:
                st.markdown(f"- {item}")
        if report.risk_and_impact_notes:
            st.markdown("**Risk & Impact Notes:**")
            for note in report.risk_and_impact_notes:
                st.markdown(f"- {note}")
        if report.limitations_and_warnings:
            st.markdown("**Limitations & Warnings:**")
            for warn in report.limitations_and_warnings:
                st.warning(warn)

    with tab_health:
        health = report.service_health
        st.markdown("### Mock Service Health Result")
        st.write(
            {
                "service": health.service,
                "status": health.status.value,
                "latency_ms": health.latency_ms,
                "checked_at": health.checked_at,
                "skipped_reason": health.skipped_reason,
                "error": health.error,
            }
        )
        if health.diagnostics:
            st.markdown("**Diagnostic Signals:**")
            for diag in health.diagnostics:
                st.markdown(f"- {diag}")

    with tab_trace:
        st.markdown("### Workflow & Tool Execution Trace")
        trace_rows = [
            {
                "Step": ev.step,
                "Tool": ev.tool_name,
                "Status": ev.status.value,
                "Duration (ms)": ev.duration_ms,
                "Summary": ev.summary,
            }
            for ev in result.tool_trace
        ]
        st.dataframe(trace_rows, use_container_width=True)
        if result.errors:
            st.markdown("**Recorded Errors:**")
            for err in result.errors:
                st.error(err)

    st.markdown("### Export Triage Report")
    exp_col1, exp_col2 = st.columns(2)
    exp_col1.download_button(
        label="Download Report (JSON)",
        data=report_to_json(result),
        file_name=f"{result.run_id}-triage-report.json",
        mime="application/json",
    )
    exp_col2.download_button(
        label="Download Report (Markdown)",
        data=report_to_markdown(result),
        file_name=f"{result.run_id}-triage-report.md",
        mime="text/markdown",
    )


def main() -> None:
    st.set_page_config(
        page_title="Autonomous IT Incident Triage Agent",
        page_icon="🛠️",
        layout="wide",
    )

    st.title("Autonomous IT Incident Triage Agent")
    st.caption(
        "Read-only decision-support prototype: retrieves ChromaDB runbooks, checks allowlisted mock service health, "
        "and generates an evidence-grounded triage report for human review."
    )

    with st.sidebar:
        st.header("Configuration")
        backend_url = st.text_input("FastAPI Backend URL", value=BACKEND_API_URL)
        st.markdown("---")
        st.header("Load Sample Ticket")
        sample_choice = st.selectbox("Sample Scenarios", ["(Custom)"] + list(SAMPLE_TICKETS.keys()))
        if sample_choice != "(Custom)" and st.button("Populate Form"):
            sample = SAMPLE_TICKETS[sample_choice]
            st.session_state["ticket_id"] = sample["ticket_id"]
            st.session_state["title"] = sample["title"]
            st.session_state["service"] = sample["service"]
            st.session_state["environment"] = sample["environment"]
            st.session_state["priority"] = sample["priority"]
            st.session_state["description"] = sample["description"]
        st.markdown("---")
        st.caption(
            "Guardrail: All recommendations require human verification before operational execution."
        )

    service_options = ["", *DEFAULT_ALLOWED_SERVICES, "custom-other"]
    env_options = ["", *[e.value for e in EnvironmentType]]
    prio_options = ["", *[s.value for s in IncidentSeverity]]

    with st.form("ticket_form"):
        c1, c2, c3 = st.columns([2, 1, 1])
        title = c1.text_input("Ticket Title (optional)", value=st.session_state.get("title", ""))
        ticket_id = c2.text_input("Ticket ID (optional)", value=st.session_state.get("ticket_id", ""))
        priority = c3.selectbox(
            "Priority (optional)",
            options=prio_options,
            index=prio_options.index(st.session_state.get("priority", ""))
            if st.session_state.get("priority", "") in prio_options
            else 0,
        )

        c4, c5 = st.columns(2)
        default_svc = st.session_state.get("service", "")
        svc_choice = c4.selectbox(
            "Affected Service (optional)",
            options=service_options,
            index=service_options.index(default_svc) if default_svc in service_options else 0,
        )
        custom_svc = ""
        if svc_choice == "custom-other":
            custom_svc = c4.text_input("Custom Service Identifier", value="")
        environment = c5.selectbox(
            "Environment (optional)",
            options=env_options,
            index=env_options.index(st.session_state.get("environment", ""))
            if st.session_state.get("environment", "") in env_options
            else 0,
        )

        description = st.text_area(
            "Incident Description *",
            value=st.session_state.get("description", ""),
            height=140,
            placeholder="Describe observed symptoms, error codes, affected endpoints, and timeframe...",
        )
        submitted = st.form_submit_button("Run Incident Triage", type="primary")

    if submitted:
        chosen_service = custom_svc.strip() if svc_choice == "custom-other" else svc_choice
        payload: dict[str, Any] = {"description": description}
        if ticket_id.strip():
            payload["ticket_id"] = ticket_id.strip()
        if title.strip():
            payload["title"] = title.strip()
        if chosen_service:
            payload["service"] = chosen_service
        if environment:
            payload["environment"] = environment
        if priority:
            payload["priority"] = priority

        with st.spinner("Running LangGraph triage workflow..."):
            result, err = submit_ticket_to_backend(backend_url=backend_url, payload=payload)

        if err:
            st.error(err)
        elif result is not None:
            st.session_state["last_result"] = result

    if "last_result" in st.session_state:
        render_report(st.session_state["last_result"])


if __name__ == "__main__":
    main()
