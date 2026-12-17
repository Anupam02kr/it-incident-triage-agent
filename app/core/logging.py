"""Structured logging with secret redaction."""

import logging
import re
from typing import Iterable


SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(sk-[A-Za-z0-9_\-]{8,})"),
    re.compile(r"(Bearer\s+[A-Za-z0-9_\-\.=]+)", re.IGNORECASE),
    re.compile(r"(api[_-]?key\s*[=:]\s*['\"]?)([^'\"\s,;]+)", re.IGNORECASE),
)


class SecretRedactingFilter(logging.Filter):
    """Logging filter that masks common credential patterns and configured secrets."""

    def __init__(self, extra_secrets: Iterable[str] | None = None) -> None:
        super().__init__()
        self._extra_secrets = [s for s in (extra_secrets or ()) if s and len(s) >= 6]

    def _redact(self, text: str) -> str:
        masked = text
        for secret in self._extra_secrets:
            if secret in masked:
                masked = masked.replace(secret, "[REDACTED]")
        for pattern in SECRET_PATTERNS:
            if pattern.groups >= 2:
                masked = pattern.sub(r"\1[REDACTED]", masked)
            else:
                masked = pattern.sub("[REDACTED]", masked)
        return masked

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._redact(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: self._redact(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    self._redact(arg) if isinstance(arg, str) else arg
                    for arg in record.args
                )
        return True


def configure_logging(level: str = "INFO", extra_secrets: Iterable[str] | None = None) -> None:
    """Configure root logger with consistent formatting and secret redaction."""
    root_logger = logging.getLogger()
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root_logger.setLevel(numeric_level)

    if not root_logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
        handler.setFormatter(formatter)
        root_logger.addHandler(handler)

    redactor = SecretRedactingFilter(extra_secrets=extra_secrets)
    for handler in root_logger.handlers:
        handler.filters = [f for f in handler.filters if not isinstance(f, SecretRedactingFilter)]
        handler.addFilter(redactor)


def get_logger(name: str) -> logging.Logger:
    """Return a module logger."""
    return logging.getLogger(name)
