"""Repeatable evaluation runner for the Autonomous IT Incident Triage Agent."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import tempfile
from typing import Any

import httpx

from app.agent.graph import IncidentTriageWorkflow
from app.api.schemas import TicketRequest
from app.core.config import Settings
from app.core.constants import PROMPT_VERSION, ToolExecutionStatus
from app.rag.ingest import ingest_runbooks
from app.rag.store import ChromaRunbookStore
from app.tools.health_tool import ServiceHealthTool
from app.tools.runbook_tool import RunbookRetrievalTool
from mock_services.app import create_mock_sync_transport


def percentile(sorted_values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile on non-empty sorted list."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (len(sorted_values) - 1) * pct
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    frac = rank - low
    return sorted_values[low] + frac * (sorted_values[high] - sorted_values[low])


def run_evaluation(
    dataset_path: Path,
    output_path: Path,
    live_mock_api: bool = False,
) -> dict[str, Any]:
    """Execute workflow across labelled tickets and compute metrics from actual runs."""
    raw_dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    tickets = raw_dataset["tickets"]

    with tempfile.TemporaryDirectory(
        prefix="eval_chroma_", ignore_cleanup_errors=True
    ) as tmp_dir:
        settings = Settings(chroma_persist_dir=tmp_dir)
        store = ChromaRunbookStore(settings=settings)
        ingest_stats = ingest_runbooks(
            source_dir=Path(settings.runbook_source_dir),
            settings=settings,
            store=store,
            rebuild=True,
        )

        runbook_tool = RunbookRetrievalTool(store=store, settings=settings)
        if live_mock_api:
            health_tool = ServiceHealthTool(settings=settings)
        else:
            health_tool = ServiceHealthTool(
                settings=settings, transport=create_mock_sync_transport()
            )

        workflow = IncidentTriageWorkflow(
            settings=settings,
            runbook_tool=runbook_tool,
            health_tool=health_tool,
        )

        per_ticket: list[dict[str, Any]] = []
        cat_hits = 0
        sev_hits = 0
        retrieval_eligible = 0
        retrieval_hits = 0
        routing_hits = 0
        completeness_hits = 0
        latencies_ms: list[float] = []

        for item in tickets:
            ticket = TicketRequest(
                ticket_id=item["ticket_id"],
                title=item.get("title"),
                description=item["description"],
                service=item.get("service"),
                environment=item.get("environment"),
                priority=item.get("priority"),
            )
            result = workflow.run(ticket)
            latencies_ms.append(result.processing_duration_ms)

            pred_cat = result.report.classification.category.value
            pred_sev = result.report.classification.severity.value
            cat_match = pred_cat == item["expected_category"]
            sev_match = pred_sev == item["expected_severity"]
            cat_hits += int(cat_match)
            sev_hits += int(sev_match)

            retrieved_sources = [ev.source_id for ev in result.report.runbook_evidence]
            expected_source = item.get("expected_runbook_source_id")
            hit_at_k: bool | None = None
            if expected_source is not None:
                retrieval_eligible += 1
                hit_at_k = expected_source in retrieved_sources
                retrieval_hits += int(hit_at_k)

            health_events = [
                e for e in result.tool_trace if e.step == "check_service_health"
            ]
            health_executed = any(
                e.status != ToolExecutionStatus.SKIPPED for e in health_events
            )
            routing_match = health_executed == bool(item["expected_health_check_executed"])
            routing_hits += int(routing_match)

            complete = bool(
                result.report.incident_summary
                and result.report.potential_causes
                and result.report.recommended_actions
                and result.tool_trace
            )
            completeness_hits += int(complete)

            per_ticket.append(
                {
                    "ticket_id": item["ticket_id"],
                    "run_id": result.run_id,
                    "status": result.status.value,
                    "predicted_category": pred_cat,
                    "expected_category": item["expected_category"],
                    "category_match": cat_match,
                    "predicted_severity": pred_sev,
                    "expected_severity": item["expected_severity"],
                    "severity_match": sev_match,
                    "retrieved_sources": retrieved_sources,
                    "expected_runbook_source_id": expected_source,
                    "retrieval_hit_at_k": hit_at_k,
                    "health_check_executed": health_executed,
                    "routing_match": routing_match,
                    "complete_report": complete,
                    "latency_ms": result.processing_duration_ms,
                }
            )

    sorted_latencies = sorted(latencies_ms)
    total = len(tickets)
    summary = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_version": raw_dataset.get("dataset_version", "unknown"),
        "prompt_version": PROMPT_VERSION,
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "embedding_provider": settings.embedding_provider,
        "retrieval_top_k": settings.retrieval_top_k,
        "ingested_chunks": ingest_stats["chunks_ingested"],
        "ticket_count": total,
        "metrics": {
            "category_accuracy": round(cat_hits / total, 4) if total else 0.0,
            "severity_accuracy": round(sev_hits / total, 4) if total else 0.0,
            "retrieval_hit_at_k": (
                round(retrieval_hits / retrieval_eligible, 4)
                if retrieval_eligible
                else 0.0
            ),
            "retrieval_eligible_count": retrieval_eligible,
            "health_routing_accuracy": round(routing_hits / total, 4) if total else 0.0,
            "report_completeness_rate": round(completeness_hits / total, 4) if total else 0.0,
            "latency_mean_ms": round(statistics.mean(sorted_latencies), 2) if sorted_latencies else 0.0,
            "latency_p50_ms": round(percentile(sorted_latencies, 0.50), 2),
            "latency_p95_ms": round(percentile(sorted_latencies, 0.95), 2),
        },
        "results": per_ticket,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run repeatable incident triage evaluation.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("evaluation/dataset/labelled_tickets.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("evaluation/results/latest_eval.json"),
    )
    parser.add_argument(
        "--live-mock-api",
        action="store_true",
        help="Query live MOCK_API_BASE_URL instead of in-process ASGI mock service.",
    )
    args = parser.parse_args()
    summary = run_evaluation(
        dataset_path=args.dataset,
        output_path=args.output,
        live_mock_api=args.live_mock_api,
    )
    print(json.dumps(summary["metrics"], indent=2))


if __name__ == "__main__":
    main()
