"""Unit tests for configuration and secret-redacting logging."""

import logging

from pydantic import ValidationError
import pytest

from app.core.config import Settings
from app.core.logging import SecretRedactingFilter


def test_settings_parses_allowlist_and_cors():
    settings = Settings(
        allowed_services="auth-service, payment-gateway , ",
        cors_origins="http://localhost:8501, http://127.0.0.1:8501",
    )
    assert settings.allowed_services_set == {"auth-service", "payment-gateway"}
    assert settings.cors_origins_list == [
        "http://localhost:8501",
        "http://127.0.0.1:8501",
    ]


def test_settings_rejects_overlap_greater_than_chunk_size():
    with pytest.raises(ValidationError):
        Settings(chunk_size=200, chunk_overlap=200)


def test_secret_redacting_filter_masks_api_keys_and_bearer_tokens():
    flt = SecretRedactingFilter(extra_secrets=["my-super-secret-token-123"])
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Calling provider with sk-abc123456789 and Bearer xyz987 and my-super-secret-token-123",
        args=None,
        exc_info=None,
    )
    assert flt.filter(record) is True
    assert "sk-abc123456789" not in record.msg
    assert "Bearer xyz987" not in record.msg
    assert "my-super-secret-token-123" not in record.msg
    assert "[REDACTED]" in record.msg
