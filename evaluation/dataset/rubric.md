# Evaluation Rubric (v1.0.0)

## Metrics Measured
1. **Category Accuracy**: Exact match between predicted `classification.category` and `expected_category` (including preserving `"unknown"` when evidence is insufficient).
2. **Severity Accuracy**: Exact match between predicted `classification.severity` and `expected_severity`.
3. **Retrieval Hit@k**: For tickets with a defined `expected_runbook_source_id`, fraction of runs where that `source_id` appears in the top-`k` retrieved `runbook_evidence` items.
4. **Health Check Routing Accuracy**: Fraction of runs where `check_service_health` executed (`success`/`failed`) vs was `skipped` matching `expected_health_check_executed`.
5. **Report Completeness Rate**: Fraction of runs returning a valid `TriageResponse` with non-empty `incident_summary`, `potential_causes`, `recommended_actions`, and `tool_trace`.
6. **Latency (ms)**: Mean, p50, and p95 end-to-end workflow execution latency across all dataset tickets.

## Reproducibility Rules
- Every evaluation output JSON records `dataset_version`, `ticket_count`, `llm_provider`, `llm_model`, `embedding_provider`, `prompt_version`, `retrieval_top_k`, and `evaluated_at`.
- No metric target is assumed or hard-coded prior to measurement.
