"""Unit tests for ticket and report schemas."""

from pydantic import ValidationError
import pytest

from app.api.schemas import TicketRequest
from app.core.constants import EnvironmentType, IncidentSeverity


def test_ticket_request_rejects_empty_and_whitespace_description():
    with pytest.raises(ValidationError):
        TicketRequest(description="")
    with pytest.raises(ValidationError):
        TicketRequest(description="   \n\t  ")


def test_ticket_request_normalizes_aliases():
    ticket = TicketRequest(
        description="Checkout is returning 502 errors",
        environment="prod",
        priority="critical",
        service="  payment-gateway  ",
    )
    assert ticket.environment == EnvironmentType.PRODUCTION
    assert ticket.priority == IncidentSeverity.P1
    assert ticket.service == "payment-gateway"


def test_ticket_request_rejects_invalid_environment_and_priority():
    with pytest.raises(ValidationError):
        TicketRequest(description="Valid text", environment="mars-cluster")
    with pytest.raises(ValidationError):
        TicketRequest(description="Valid text", priority="P99")
