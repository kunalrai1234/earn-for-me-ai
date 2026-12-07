"""Structured logging configuration with secret redaction."""

from __future__ import annotations

import logging
import re
from typing import Any


SECRET_REDACT_PATTERN = re.compile(
    r"(?i)(api[_-]?key|token|password|secret|authorization)\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.+/=]{8,})['\"]?"
)


class SecretRedactingFilter(logging.Filter):
    """Redacts accidental credentials or tokens from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = SECRET_REDACT_PATTERN.sub(r"\1=[REDACTED]", record.msg)
        if record.args:
            redacted_args: list[Any] = []
            for arg in record.args if isinstance(record.args, tuple) else (record.args,):
                if isinstance(arg, str):
                    redacted_args.append(SECRET_REDACT_PATTERN.sub(r"\1=[REDACTED]", arg))
                else:
                    redacted_args.append(arg)
            record.args = tuple(redacted_args)
        return True


def configure_logging(level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger("freelancing_agency")
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
        handler.setFormatter(formatter)
        handler.addFilter(SecretRedactingFilter())
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    return logger
