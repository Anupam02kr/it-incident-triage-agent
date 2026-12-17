"""Report formatting utilities for JSON and Markdown exports."""

from app.api.schemas import TriageResponse


def report_to_json(response: TriageResponse) -> str:
    """Serialize full triage response to pretty-printed JSON."""
    return response.model_dump_json(indent=2)


def report_to_markdown(response: TriageResponse) -> str:
    """Render a human-readable Markdown report from a TriageResponse."""
    report = response.report
    facts = report.extracted_facts
    cls = report.classification
    health = report.service_health

    lines: list[str] = [
        f"# Incident Triage Report ({response.run_id})",
        "",
        f"- **Ticket ID:** {response.ticket_id or 'N/A'}",
        f"- **Status:** {response.status.value}",
        f"- **Created At:** {response.created_at}",
        f"- **Duration:** {response.processing_duration_ms:.1f} ms",
        "",
        "## Incident Summary",
        report.incident_summary,
        "",
        "## Classification",
        f"- **Category:** {cls.category.value}",
        f"- **Severity:** {cls.severity.value}",
        f"- **Rationale:** {cls.rationale}",
        f"- **Uncertainty:** {cls.uncertainty}",
        "",
        "## Extracted Facts",
        f"- **Service Candidate:** {facts.service_candidate or 'unknown'} (allowlisted: {facts.service_allowlisted})",
        f"- **Environment:** {facts.environment.value}",
        f"- **Symptoms:** {', '.join(facts.symptoms) if facts.symptoms else 'None identified'}",
        f"- **Urgency Indicators:** {', '.join(facts.urgency_indicators) if facts.urgency_indicators else 'None identified'}",
        "",
        "## Service Health Check",
        f"- **Service:** {health.service or 'N/A'}",
        f"- **Status:** {health.status.value}",
        f"- **Latency (ms):** {health.latency_ms if health.latency_ms is not None else 'N/A'}",
        f"- **Checked At:** {health.checked_at or 'N/A'}",
    ]
    if health.skipped_reason:
        lines.append(f"- **Skipped Reason:** {health.skipped_reason}")
    if health.error:
        lines.append(f"- **Error:** {health.error}")
    if health.diagnostics:
        lines.append("- **Diagnostics:**")
        for diag in health.diagnostics:
            lines.append(f"  - {diag}")

    lines.extend(["", "## Runbook Evidence"])
    if report.runbook_evidence:
        for idx, ev in enumerate(report.runbook_evidence, start=1):
            score_str = f"{ev.score:.3f}" if ev.score is not None else "N/A"
            lines.append(
                f"### {idx}. {ev.title} — {ev.section} (`{ev.source_id}::chunk_{ev.chunk_index}`, score={score_str})"
            )
            lines.append(ev.excerpt)
            lines.append("")
    else:
        lines.append("No matching runbook evidence retrieved.")
        lines.append("")

    lines.append("## Potential Causes (Hypotheses)")
    if report.potential_causes:
        for cause in report.potential_causes:
            refs = ", ".join(cause.supporting_evidence) if cause.supporting_evidence else "None"
            lines.append(f"- **[{cause.confidence.upper()}]** {cause.hypothesis} _(Evidence: {refs})_")
    else:
        lines.append("- None identified.")

    lines.extend(["", "## Recommended Actions"])
    if report.recommended_actions:
        for action in report.recommended_actions:
            approval = "Human approval required" if action.human_approval_required else "Read-only / informational"
            lines.append(
                f"{action.step_order}. **{action.action}** ({approval})\n"
                f"   - *Rationale:* {action.rationale}\n"
                f"   - *Risk:* {action.risk}"
            )
    else:
        lines.append("No actions generated.")

    lines.extend(["", "## Risk, Missing Information & Escalation"])
    lines.append(f"- **Escalation Recommendation:** {report.escalation_recommendation}")
    if report.risk_and_impact_notes:
        lines.append("- **Risk & Impact Notes:**")
        for note in report.risk_and_impact_notes:
            lines.append(f"  - {note}")
    if report.missing_information:
        lines.append("- **Missing Information:**")
        for item in report.missing_information:
            lines.append(f"  - {item}")
    if report.limitations_and_warnings:
        lines.append("- **Limitations & Warnings:**")
        for warn in report.limitations_and_warnings:
            lines.append(f"  - {warn}")

    lines.extend(["", "## Execution Trace"])
    for event in response.tool_trace:
        lines.append(
            f"- `{event.step}` ({event.tool_name}) — **{event.status.value}** "
            f"[{event.duration_ms:.1f} ms]: {event.summary}"
        )

    if response.errors:
        lines.extend(["", "## Recorded Errors"])
        for err in response.errors:
            lines.append(f"- {err}")

    return "\n".join(lines).strip() + "\n"
