# Architecture Overview

## Logical Flow
`Streamlit UI` -> `FastAPI Backend` -> `LangGraph Workflow` -> (`LLM Adapter`, `ChromaDB Runbook Tool`, `Mock Service-Health Tool`) -> `Structured TriageReport` -> `Streamlit UI (View + JSON/Markdown Export)`

## LangGraph Workflow Nodes
1. `validate_ticket`: Initializes `run_id`, timestamp, and execution counters.
2. `understand_incident`: Normalizes ticket text, extracts symptoms, environment, urgency clues, missing fields, and candidate service (via `LLM_PROVIDER`, falling back safely on error).
3. `classify_incident`: Suggests category and severity with explicit rationale and uncertainty; preserves `unknown` where evidence is insufficient.
4. `retrieve_runbook`: Queries ChromaDB for bounded `top_k` chunks preserving `source_id`, `title`, `section`, `chunk_index`, and score.
5. Conditional Router (`_route_after_retrieval`): Routes to `check_service_health` only when an allowlisted service identifier exists; otherwise skips health check and records reason.
6. `check_service_health`: Calls `GET {MOCK_API_BASE_URL}/mock/services/{service_id}/health` with timeout and payload bounds.
7. `decide_next_step`: Allows at most one bounded retrieval retry when initial search returns empty and limits allow; otherwise routes to `generate_report`.
8. `generate_report`: Synthesizes facts, retrieved evidence, health status, hypotheses, ordered human-reviewed actions, risks, and limitations.
9. `finalize`: Computes total latency, determines `completed` vs `partial` status, attaches trace metadata, and returns `TriageResponse`.

## Security & Trust Boundaries
- Ticket text and runbook excerpts are wrapped as untrusted data (`<UNTRUSTED_TICKET_DATA>`, `<UNTRUSTED_RUNBOOK_DATA>`).
- Tools are read-only and strictly allowlisted (`ALLOWED_SERVICES`, fixed mock endpoint path).
- API keys are kept in environment variables and redacted from logs by `SecretRedactingFilter`.
