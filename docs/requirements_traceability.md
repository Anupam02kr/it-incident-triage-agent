# Requirements Traceability Matrix (SRS FR-001 to FR-020)

| SRS ID | Requirement | Implementation | Verification |
|---|---|---|---|
| FR-001 | Ticket submission | `app/api/schemas.py` (`TicketRequest`), `app/api/routes.py` | `tests/integration/test_api.py` |
| FR-002 | Input validation (4xx) | `TicketRequest` validators, `app/api/main.py` 400 handler | `tests/unit/test_schemas.py`, `tests/integration/test_api.py` |
| FR-003 | Ticket normalization | `LLMAdapter.understand_incident`, `understand_incident` node | `tests/unit/test_llm_adapter.py`, `tests/workflow/test_workflow.py` |
| FR-004 | Classification | `LLMAdapter.classify_incident`, `classify_incident` node | `tests/unit/test_llm_adapter.py`, `tests/workflow/test_workflow.py` |
| FR-005 | Runbook retrieval | `app/tools/runbook_tool.py`, `app/rag/store.py` | `tests/integration/test_rag.py` |
| FR-006 | Source attribution | `RunbookChunk`, `RunbookEvidenceItem` metadata | `tests/unit/test_ingest.py`, `tests/integration/test_rag.py` |
| FR-007 | Allowlisted health check | `app/tools/health_tool.py`, `mock_services/app.py` | `tests/unit/test_tools.py`, `tests/integration/test_mock_service.py` |
| FR-008 | Health normalization | `ServiceHealthTool.run`, `ServiceHealthResult` | `tests/unit/test_tools.py` |
| FR-009 | Graph orchestration | `app/agent/graph.py`, `app/agent/state.py`, `app/agent/nodes.py` | `tests/workflow/test_workflow.py` |
| FR-010 | Conditional routing | `_route_after_retrieval` in `app/agent/graph.py` | `tests/workflow/test_workflow.py` |
| FR-011 | Bounded execution | `max_tool_calls`, `max_graph_iterations` guards | `tests/workflow/test_workflow.py` |
| FR-012 | Grounded synthesis | `generate_report` node, `app/agent/prompts.py` | `tests/workflow/test_workflow.py` |
| FR-013 | Structured report | `TriageReport` schema validation | `tests/unit/test_schemas.py`, `tests/workflow/test_workflow.py` |
| FR-014 | Independent error handling | Tool/LLM fallback & partial report paths | `tests/workflow/test_workflow.py` |
| FR-015 | Per-run trace | `ToolTraceEvent` list on `TriageResponse` | `tests/workflow/test_workflow.py` |
| FR-016 | Streamlit UI display | `app/ui/streamlit_app.py` | `tests/unit/test_ui_helpers.py` |
| FR-017 | JSON/Markdown export | `app/services/report_service.py`, UI download buttons | `tests/unit/test_report_service.py` |
| FR-018 | Runbook ingestion | `app/rag/ingest.py` (`python -m app.rag.ingest`) | `tests/unit/test_ingest.py`, `tests/integration/test_rag.py` |
| FR-019 | Environment config | `app/core/config.py`, `.env.example` | `tests/unit/test_config.py` |
| FR-020 | Repeatable evaluation | `evaluation/dataset/labelled_tickets.json`, `evaluation/scripts/run_evaluation.py` | `tests/integration/test_evaluation.py` |
