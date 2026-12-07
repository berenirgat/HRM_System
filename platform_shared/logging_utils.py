"""Structured JSON logging with automatic PII masking (MOD-05, PRI-02/03)."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any


SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "secret",
    "totp_secret",
    "token",
    "access_token",
    "mfa_challenge_token",
    "national_id",
    "tc_kimlik",
    "ssn",
    "iban",
    "bank_account",
    "base_salary",
    "net_salary",
    "gross_salary",
    "salary",
    "authorization",
}

_IBAN_PATTERN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,26}\b")
_TCKN_PATTERN = re.compile(r"\b\d{11}\b")


def mask_value(key: str, value: Any) -> Any:
    """Redact or mask sensitive fields so PII never leaks into logs."""
    key_lower = key.lower()
    if key_lower in SENSITIVE_KEYS:
        if value is None:
            return None
        text = str(value)
        if len(text) <= 4:
            return "***"
        return f"***{text[-2:]}" if key_lower in {"iban", "national_id", "tc_kimlik"} else "[REDACTED]"
    if isinstance(value, str):
        masked = _IBAN_PATTERN.sub("[MASKED_IBAN]", value)
        masked = _TCKN_PATTERN.sub("[MASKED_ID]", masked)
        return masked
    if isinstance(value, dict):
        return mask_dict(value)
    if isinstance(value, list):
        return [mask_value(key, item) for item in value]
    return value


def mask_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively mask sensitive keys inside a dictionary."""
    return {k: mask_value(k, v) for k, v in data.items()}


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with masked context fields."""

    def __init__(self, service_name: str) -> None:
        super().__init__()
        self.service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self.service_name,
            "logger": record.name,
            "message": mask_value("message", record.getMessage()),
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload["context"] = mask_dict(extra_fields)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def get_logger(service_name: str, logger_name: str | None = None) -> logging.Logger:
    """Create or retrieve a structured JSON logger for a microservice."""
    name = logger_name or service_name
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(StructuredJsonFormatter(service_name))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def log_event(logger: logging.Logger, level: int, message: str, **context: Any) -> None:
    """Log a message with structured context automatically scrubbed for PII."""
    logger.log(level, message, extra={"extra_fields": context})

