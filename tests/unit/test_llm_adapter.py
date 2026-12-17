"""Unit tests for LLM adapter: deterministic mode, retries, and malformed output repair."""

import json

import httpx
import pytest

from app.api.schemas import TicketRequest
from app.core.config import Settings
from app.core.constants import IncidentCategory, IncidentSeverity
from app.services.llm_adapter import LLMAdapter, LLMAdapterError


def test_deterministic_adapter_preserves_unknown_for_ambiguous_ticket(test_settings: Settings):
    adapter = LLMAdapter(settings=test_settings)
    ticket = TicketRequest(description="Something looks odd today.")
    facts = adapter.understand_incident(ticket)
    cls = adapter.classify_incident(ticket, facts)
    assert facts.service_candidate is None
    assert cls.category == IncidentCategory.UNKNOWN
    assert cls.severity == IncidentSeverity.UNKNOWN


def test_openai_compatible_retries_on_503_and_repairs_malformed_json():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(status_code=503, json={"error": "rate limit"})
        if calls["count"] == 2:
            # Malformed JSON missing closing brace
            return httpx.Response(
                status_code=200,
                json={"choices": [{"message": {"content": '{"symptoms": ["503"], "environment": "production"'}}]},
            )
        # Repaired JSON
        return httpx.Response(
            status_code=200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "symptoms": ["503 error"],
                                    "service_candidate": "auth-service",
                                    "environment": "production",
                                    "urgency_indicators": ["blocking login"],
                                    "missing_information": [],
                                }
                            )
                        }
                    }
                ]
            },
        )

    cfg = Settings(
        llm_provider="openai_compatible",
        llm_api_key="test-key",
        llm_max_retries=1,
    )
    adapter = LLMAdapter(settings=cfg, transport=httpx.MockTransport(handler))
    facts = adapter.understand_incident(TicketRequest(description="Auth failing with 503"))
    assert calls["count"] == 3
    assert facts.service_candidate == "auth-service"
    assert facts.service_allowlisted is True


def test_openai_compatible_fails_safely_when_unrepairable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            json={"choices": [{"message": {"content": "not json at all"}}]},
        )

    cfg = Settings(
        llm_provider="openai_compatible",
        llm_api_key="test-key",
        llm_max_retries=0,
    )
    adapter = LLMAdapter(settings=cfg, transport=httpx.MockTransport(handler))
    with pytest.raises(LLMAdapterError):
        adapter.understand_incident(TicketRequest(description="Database slow"))
