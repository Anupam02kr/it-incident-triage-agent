"""LLM provider adapter with timeouts, bounded retries, structured parsing, and offline deterministic mode."""

from collections import OrderedDict
import json
import re
import time
from typing import Any, Optional, Type, TypeVar

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.api.schemas import (
    ClassificationResult,
    IncidentFacts,
    PotentialCause,
    RecommendedAction,
    RunbookEvidenceItem,
    ServiceHealthResult,
    TicketRequest,
    TriageReport,
)
from app.agent.prompts import (
    SYSTEM_PROMPT,
    build_classification_prompt,
    build_report_prompt,
    build_understanding_prompt,
)
from app.core.config import Settings, get_settings
from app.core.constants import (
    EnvironmentType,
    IncidentCategory,
    IncidentSeverity,
    SERVICE_ALIASES,
    ServiceHealthStatus,
)
from app.core.logging import get_logger
from app.tools.health_tool import resolve_allowlisted_service

logger = get_logger(__name__)

ModelT = TypeVar("ModelT", bound=BaseModel)


class LLMAdapterError(RuntimeError):
    """Raised when the configured LLM provider fails or produces invalid output."""


class _UnderstandingPayload(BaseModel):
    symptoms: list[str] = Field(default_factory=list)
    service_candidate: Optional[str] = None
    environment: EnvironmentType = EnvironmentType.UNKNOWN
    urgency_indicators: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)


class _ReportSynthesisPayload(BaseModel):
    incident_summary: str
    potential_causes: list[PotentialCause] = Field(default_factory=list)
    recommended_actions: list[RecommendedAction] = Field(default_factory=list)
    risk_and_impact_notes: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    escalation_recommendation: str = (
        "Human on-call verification required before taking remediation actions."
    )


def _extract_json_object(raw_text: str) -> str:
    """Extract JSON object substring from raw model text (handles markdown code fences)."""
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"\s*```$", "", stripped)
        stripped = stripped.strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


class LLMAdapter:
    """Replaceable LLM adapter configured via environment variables."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.transport = transport

    def _call_openai_compatible(self, user_prompt: str) -> str:
        if not self.settings.llm_api_key:
            raise LLMAdapterError(
                "LLM_API_KEY is required when LLM_PROVIDER=openai_compatible."
            )

        url = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.settings.llm_model,
            "temperature": self.settings.llm_temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        }

        last_error: Optional[Exception] = None
        attempts = self.settings.llm_max_retries + 1
        for attempt in range(attempts):
            try:
                client_kwargs: dict[str, Any] = {
                    "timeout": self.settings.request_timeout_seconds,
                    "follow_redirects": False,
                }
                if self.transport is not None:
                    client_kwargs["transport"] = self.transport

                with httpx.Client(**client_kwargs) as client:
                    response = client.post(url, headers=headers, json=payload)

                if len(response.content) > self.settings.max_response_bytes:
                    raise LLMAdapterError("LLM response exceeded maximum allowed byte limit.")

                if response.status_code in {429, 500, 502, 503, 504}:
                    raise LLMAdapterError(
                        f"Transient LLM provider HTTP {response.status_code}"
                    )
                if response.status_code >= 400:
                    raise LLMAdapterError(
                        f"LLM provider rejected request with HTTP {response.status_code}"
                    )

                data = response.json()
                content = data["choices"][0]["message"]["content"]
                if not isinstance(content, str) or not content.strip():
                    raise LLMAdapterError("LLM provider returned empty message content.")
                return content

            except (httpx.TimeoutException, httpx.TransportError, LLMAdapterError) as exc:
                last_error = exc
                if attempt < attempts - 1:
                    time.sleep(min(0.25 * (2**attempt), 2.0))
                    continue
                break
            except Exception as exc:
                raise LLMAdapterError(
                    f"Unexpected LLM provider failure: {type(exc).__name__}"
                ) from exc

        raise LLMAdapterError(f"LLM call failed after {attempts} attempt(s): {last_error}")

    def _parse_with_bounded_repair(
        self,
        raw_content: str,
        model_cls: Type[ModelT],
    ) -> ModelT:
        """Validate model output against Pydantic schema, attempting one bounded JSON repair."""
        json_candidate = _extract_json_object(raw_content)
        try:
            data = json.loads(json_candidate)
            return model_cls.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as initial_err:
            if self.settings.llm_provider != "openai_compatible":
                raise LLMAdapterError(f"Schema validation failed: {initial_err}") from initial_err

            repair_prompt = (
                "Repair the following malformed JSON so it strictly conforms to the schema "
                f"fields {list(model_cls.model_fields.keys())}. Return ONLY valid JSON.\n\n"
                f"Validation error: {initial_err}\n"
                f"Original text:\n{json_candidate[:3000]}"
            )
            repaired_raw = self._call_openai_compatible(repair_prompt)
            repaired_candidate = _extract_json_object(repaired_raw)
            try:
                repaired_data = json.loads(repaired_candidate)
                return model_cls.model_validate(repaired_data)
            except (json.JSONDecodeError, ValidationError) as repair_err:
                raise LLMAdapterError(
                    f"Malformed LLM output could not be repaired: {repair_err}"
                ) from repair_err

    def understand_incident(self, ticket: TicketRequest) -> IncidentFacts:
        """Extract normalized incident facts from the ticket."""
        if self.settings.llm_provider == "openai_compatible":
            prompt = build_understanding_prompt(
                title=ticket.title,
                description=ticket.description,
                service=ticket.service,
                environment=ticket.environment.value if ticket.environment else None,
                priority=ticket.priority.value if ticket.priority else None,
            )
            raw = self._call_openai_compatible(prompt)
            parsed = self._parse_with_bounded_repair(raw, _UnderstandingPayload)
            candidate = ticket.service or parsed.service_candidate
            canonical, allowlisted = resolve_allowlisted_service(
                candidate, self.settings.allowed_services_set
            )
            env = ticket.environment or parsed.environment
            return IncidentFacts(
                symptoms=parsed.symptoms or [ticket.description[:140]],
                service_candidate=canonical,
                service_allowlisted=allowlisted,
                environment=env,
                urgency_indicators=parsed.urgency_indicators,
                missing_information=parsed.missing_information,
                original_description=ticket.description,
            )

        return self._deterministic_understand(ticket)

    def classify_incident(
        self,
        ticket: TicketRequest,
        facts: IncidentFacts,
    ) -> ClassificationResult:
        """Suggest incident category and severity with explicit uncertainty."""
        if self.settings.llm_provider == "openai_compatible":
            prompt = build_classification_prompt(
                facts_json=facts.model_dump_json(indent=2),
                priority=ticket.priority.value if ticket.priority else None,
            )
            raw = self._call_openai_compatible(prompt)
            return self._parse_with_bounded_repair(raw, ClassificationResult)

        return self._deterministic_classify(ticket, facts)

    def generate_report_body(
        self,
        ticket: TicketRequest,
        facts: IncidentFacts,
        classification: ClassificationResult,
        runbook_evidence: list[RunbookEvidenceItem],
        health_result: ServiceHealthResult,
        limitations: list[str],
    ) -> TriageReport:
        """Synthesize structured triage report from verified facts and retrieved evidence."""
        if self.settings.llm_provider == "openai_compatible":
            evidence_json = json.dumps(
                [item.model_dump() for item in runbook_evidence], indent=2
            )
            prompt = build_report_prompt(
                facts_json=facts.model_dump_json(indent=2),
                classification_json=classification.model_dump_json(indent=2),
                health_json=health_result.model_dump_json(indent=2),
                evidence_json=evidence_json,
            )
            raw = self._call_openai_compatible(prompt)
            synthesis = self._parse_with_bounded_repair(raw, _ReportSynthesisPayload)
            merged_missing = list(
                dict.fromkeys([*facts.missing_information, *synthesis.missing_information])
            )
            return TriageReport(
                incident_summary=synthesis.incident_summary,
                extracted_facts=facts,
                classification=classification,
                service_health=health_result,
                runbook_evidence=runbook_evidence,
                potential_causes=synthesis.potential_causes,
                recommended_actions=synthesis.recommended_actions,
                risk_and_impact_notes=synthesis.risk_and_impact_notes,
                missing_information=merged_missing,
                escalation_recommendation=synthesis.escalation_recommendation,
                limitations_and_warnings=limitations,
            )

        return self._deterministic_report(
            ticket=ticket,
            facts=facts,
            classification=classification,
            runbook_evidence=runbook_evidence,
            health_result=health_result,
            limitations=limitations,
        )

    def _deterministic_understand(self, ticket: TicketRequest) -> IncidentFacts:
        """Rule-based deterministic extraction used for offline mode and baseline testing."""
        combined_text = f"{ticket.title or ''} {ticket.description}".lower()

        symptom_keywords = [
            ("503", "HTTP 503 Service Unavailable errors"),
            ("502", "HTTP 502 Bad Gateway errors"),
            ("500", "HTTP 500 Internal Server Error responses"),
            ("401", "HTTP 401 Unauthorized failures"),
            ("timeout", "Request or upstream timeouts"),
            ("latency", "Elevated response latency"),
            ("slow", "Degraded / slow response times"),
            ("connection pool", "Database connection pool exhaustion"),
            ("deadlock", "Database lock or deadlock contention"),
            ("replication lag", "Replica lag / stale reads"),
            ("queue", "Message queue backlog / lag"),
            ("webhook", "Webhook delivery or processor failures"),
            ("tls", "TLS handshake or certificate issues"),
            ("certificate", "TLS/SSL certificate issue"),
            ("login", "User login / authentication failures"),
            ("token", "OAuth / JWT token issuance or validation error"),
            ("payment", "Payment capture or checkout failure"),
            ("email", "Email or notification delivery delay"),
        ]
        symptoms = [label for kw, label in symptom_keywords if kw in combined_text]
        if not symptoms:
            first_sentence = ticket.description.split(".")[0].strip()
            symptoms = [first_sentence[:160]] if first_sentence else ["Unspecified service issue"]

        raw_service = ticket.service
        if not raw_service:
            for alias in sorted(SERVICE_ALIASES.keys(), key=len, reverse=True):
                if re.search(rf"\b{re.escape(alias)}\b", combined_text):
                    raw_service = SERVICE_ALIASES[alias]
                    break

        canonical_service, allowlisted = resolve_allowlisted_service(
            raw_service, self.settings.allowed_services_set
        )

        env = ticket.environment or EnvironmentType.UNKNOWN
        if env == EnvironmentType.UNKNOWN:
            if re.search(r"\b(prod|production)\b", combined_text):
                env = EnvironmentType.PRODUCTION
            elif re.search(r"\b(staging|stage)\b", combined_text):
                env = EnvironmentType.STAGING
            elif re.search(r"\b(dev|development)\b", combined_text):
                env = EnvironmentType.DEVELOPMENT
            elif re.search(r"\b(qa|test)\b", combined_text):
                env = EnvironmentType.QA

        urgency_terms = [
            ("outage", "Reported outage"),
            ("down", "Service reported down"),
            ("all users", "Broad user impact ('all users')"),
            ("checkout", "Revenue-critical checkout path impacted"),
            ("cannot log in", "Users blocked from logging in"),
            ("spike", "Sudden error spike"),
            ("production", "Production environment mentioned"),
            ("urgent", "Explicit urgency indicator"),
            ("critical", "Explicit critical indicator"),
        ]
        urgency_indicators = [label for kw, label in urgency_terms if kw in combined_text]

        missing: list[str] = []
        if not canonical_service:
            missing.append("Affected service identifier is missing or could not be inferred.")
        elif not allowlisted:
            missing.append(
                f"Service '{canonical_service}' is outside the allowlisted services; confirm exact service ID."
            )
        if env == EnvironmentType.UNKNOWN:
            missing.append("Target environment (production/staging/dev) was not specified.")
        if ticket.priority is None:
            missing.append("Initial reporter priority was not provided.")
        if not re.search(r"\b(since|started|utc|am|pm|\d{2}:\d{2}|minutes?|hours?)\b", combined_text):
            missing.append("Incident start time and timeline were not provided.")

        return IncidentFacts(
            symptoms=symptoms,
            service_candidate=canonical_service,
            service_allowlisted=allowlisted,
            environment=env,
            urgency_indicators=urgency_indicators,
            missing_information=missing,
            original_description=ticket.description,
        )

    def _deterministic_classify(
        self,
        ticket: TicketRequest,
        facts: IncidentFacts,
    ) -> ClassificationResult:
        """Deterministic category & severity classification preserving unknown when uncertain."""
        text = f"{ticket.title or ''} {ticket.description}".lower()
        service = facts.service_candidate or ""

        category_scores: dict[IncidentCategory, int] = {
            IncidentCategory.AUTHENTICATION: 0,
            IncidentCategory.PAYMENT_PROCESSING: 0,
            IncidentCategory.DATABASE: 0,
            IncidentCategory.NETWORK_GATEWAY: 0,
            IncidentCategory.MESSAGING_NOTIFICATIONS: 0,
        }

        if service == "auth-service" or any(
            k in text for k in ("auth", "login", "oauth", "token", "401", "session", "sso")
        ):
            category_scores[IncidentCategory.AUTHENTICATION] += 3
        if service == "payment-gateway" or any(
            k in text for k in ("payment", "checkout", "billing", "card", "webhook", "stripe")
        ):
            category_scores[IncidentCategory.PAYMENT_PROCESSING] += 3
        if service == "postgres-primary" or any(
            k in text for k in ("postgres", "database", "db", "connection pool", "replication", "sql", "lock")
        ):
            category_scores[IncidentCategory.DATABASE] += 3
        if service == "api-gateway" or any(
            k in text for k in ("api-gateway", "gateway", "502", "ingress", "tls", "routing", "edge")
        ):
            category_scores[IncidentCategory.NETWORK_GATEWAY] += 3
        if service == "notification-worker" or any(
            k in text for k in ("notification", "email", "smtp", "mailer", "sms", "alert queue")
        ):
            category_scores[IncidentCategory.MESSAGING_NOTIFICATIONS] += 3

        best_category = IncidentCategory.UNKNOWN
        best_score = 0
        for cat, score in category_scores.items():
            if score > best_score:
                best_score = score
                best_category = cat

        if best_score == 0:
            category = IncidentCategory.UNKNOWN
            cat_reason = "No strong service or domain signals matched known incident categories."
        else:
            category = best_category
            cat_reason = f"Matched category '{category.value}' based on service/symptom keywords."

        severity = IncidentSeverity.UNKNOWN
        sev_reason = "Insufficient impact/urgency evidence to assign severity."
        if ticket.priority and ticket.priority != IncidentSeverity.UNKNOWN:
            severity = ticket.priority
            sev_reason = f"Aligned with reporter-supplied priority '{ticket.priority.value}'."
        elif any(k in text for k in ("outage", "down", "all users", "cannot log in", "checkout failing")):
            severity = (
                IncidentSeverity.P1
                if facts.environment in {EnvironmentType.PRODUCTION, EnvironmentType.UNKNOWN}
                else IncidentSeverity.P2
            )
            sev_reason = "High-impact outage/blocking keywords detected."
        elif any(k in text for k in ("503", "502", "timeout", "degraded", "connection pool", "spike")):
            severity = IncidentSeverity.P2
            sev_reason = "Service degradation or elevated error indicators detected."
        elif any(k in text for k in ("slow", "delay", "backlog", "intermittent")):
            severity = IncidentSeverity.P3
            sev_reason = "Localized latency or backlog indicators without full outage."
        elif any(k in text for k in ("question", "minor", "cosmetic", "dev")):
            severity = IncidentSeverity.P4
            sev_reason = "Low-urgency or non-production indicator."

        uncertainty_notes: list[str] = []
        if category == IncidentCategory.UNKNOWN:
            uncertainty_notes.append("Category remains unknown until affected service is clarified.")
        if severity == IncidentSeverity.UNKNOWN:
            uncertainty_notes.append("Severity remains unknown due to missing scope and impact metrics.")
        if facts.environment == EnvironmentType.UNKNOWN:
            uncertainty_notes.append("Environment is unknown; production impact cannot be confirmed.")

        return ClassificationResult(
            category=category,
            severity=severity,
            rationale=f"{cat_reason} {sev_reason}".strip(),
            uncertainty=" ".join(uncertainty_notes)
            if uncertainty_notes
            else "Preliminary classification requires human confirmation.",
        )

    def _deterministic_report(
        self,
        ticket: TicketRequest,
        facts: IncidentFacts,
        classification: ClassificationResult,
        runbook_evidence: list[RunbookEvidenceItem],
        health_result: ServiceHealthResult,
        limitations: list[str],
    ) -> TriageReport:
        """Build an evidence-grounded structured report without fabricating citations."""
        service_label = facts.service_candidate or "unspecified service"
        summary_parts = [
            f"Ticket reports issues affecting {service_label} ({facts.environment.value} environment).",
            f"Observed symptoms: {', '.join(facts.symptoms[:4])}.",
        ]
        if health_result.status in {
            ServiceHealthStatus.HEALTHY,
            ServiceHealthStatus.DEGRADED,
            ServiceHealthStatus.DOWN,
        }:
            summary_parts.append(
                f"Mock health check reports status '{health_result.status.value}'"
                + (
                    f" with latency {health_result.latency_ms}ms."
                    if health_result.latency_ms is not None
                    else "."
                )
            )
        elif health_result.skipped_reason:
            summary_parts.append(f"Health check skipped: {health_result.skipped_reason}")
        elif health_result.error:
            summary_parts.append(f"Health check failed: {health_result.error}")

        potential_causes: list[PotentialCause] = []
        if health_result.diagnostics:
            evidence_refs = [f"health:{health_result.service}"]
            if runbook_evidence:
                evidence_refs.append(
                    f"runbook:{runbook_evidence[0].source_id}#{runbook_evidence[0].section}"
                )
            potential_causes.append(
                PotentialCause(
                    hypothesis=(
                        f"Active degradation signaled by service diagnostics: "
                        f"{health_result.diagnostics[0]}"
                    ),
                    confidence="medium",
                    supporting_evidence=evidence_refs,
                )
            )

        if runbook_evidence:
            top = runbook_evidence[0]
            potential_causes.append(
                PotentialCause(
                    hypothesis=(
                        f"Symptom pattern aligns with failure mode documented in "
                        f"'{top.title}' ({top.section})."
                    ),
                    confidence="medium" if len(runbook_evidence) >= 2 else "low",
                    supporting_evidence=[
                        f"runbook:{item.source_id}#{item.section}"
                        for item in runbook_evidence[:2]
                    ],
                )
            )
        else:
            potential_causes.append(
                PotentialCause(
                    hypothesis="Root cause cannot be hypothesized reliably because no matching runbook evidence was retrieved.",
                    confidence="low",
                    supporting_evidence=["ticket:original_description"],
                )
            )

        recommended_actions: list[RecommendedAction] = []
        step = 1
        if facts.missing_information:
            recommended_actions.append(
                RecommendedAction(
                    step_order=step,
                    action=(
                        "Confirm missing ticket details with reporter: "
                        + "; ".join(facts.missing_information[:3])
                    ),
                    rationale="Clarifying service, environment, and timeline prevents misrouting.",
                    risk="Low (read-only information gathering).",
                    human_approval_required=False,
                )
            )
            step += 1

        if runbook_evidence:
            seen_sources: set[str] = set()
            for item in runbook_evidence:
                key = f"{item.source_id}:{item.section}"
                if key in seen_sources:
                    continue
                seen_sources.add(key)
                recommended_actions.append(
                    RecommendedAction(
                        step_order=step,
                        action=(
                            f"Follow diagnostic guidance in '{item.title}' "
                            f"(section '{item.section}') and verify against live metrics."
                        ),
                        rationale=f"Retrieved runbook chunk {item.source_id}::chunk_{item.chunk_index} matches incident context.",
                        risk="Verify before running any state-changing commands in production.",
                        human_approval_required=True,
                    )
                )
                step += 1
                if step > 4:
                    break
        else:
            recommended_actions.append(
                RecommendedAction(
                    step_order=step,
                    action="Search internal runbooks manually and inspect service logs/metrics for the affected timeframe.",
                    rationale="No relevant runbook passages were retrieved from ChromaDB.",
                    risk="Low (read-only diagnostics).",
                    human_approval_required=True,
                )
            )
            step += 1

        if health_result.status in {ServiceHealthStatus.DEGRADED, ServiceHealthStatus.DOWN}:
            recommended_actions.append(
                RecommendedAction(
                    step_order=step,
                    action=(
                        f"Inspect live dashboards and error logs for '{health_result.service}' "
                        f"to confirm '{health_result.status.value}' state."
                    ),
                    rationale="Mock health check reported non-healthy service diagnostics.",
                    risk="Read-only verification step; obtain approval before failover or restarts.",
                    human_approval_required=True,
                )
            )

        risk_notes = [
            "Automated triage recommendations are decision support only and require human verification.",
        ]
        if facts.environment == EnvironmentType.PRODUCTION or classification.severity == IncidentSeverity.P1:
            risk_notes.append("Potential production / high-severity customer impact detected.")
        if health_result.status == ServiceHealthStatus.DOWN:
            risk_notes.append(f"Service '{health_result.service}' is currently reporting DOWN.")

        escalation = "Escalate to primary on-call SRE immediately for human verification."
        if classification.severity in {IncidentSeverity.P3, IncidentSeverity.P4}:
            escalation = "Route to L2 service owner queue for review during normal triage SLA."
        elif classification.severity == IncidentSeverity.UNKNOWN:
            escalation = "Hold escalation pending clarification of affected service and severity."

        return TriageReport(
            incident_summary=" ".join(summary_parts),
            extracted_facts=facts,
            classification=classification,
            service_health=health_result,
            runbook_evidence=runbook_evidence,
            potential_causes=potential_causes,
            recommended_actions=recommended_actions,
            risk_and_impact_notes=risk_notes,
            missing_information=facts.missing_information,
            escalation_recommendation=escalation,
            limitations_and_warnings=limitations,
        )
