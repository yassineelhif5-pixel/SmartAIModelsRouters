"""Structured logging with secret redaction.

``configure_logging()`` installs one handler on the ``hif`` logger:

- ``HIF_LOG_FORMAT=json`` (default) writes one JSON object per line, ready for Loki,
  Elasticsearch, Datadog or ``jq``; ``text`` writes readable lines for a terminal.
- ``HIF_LOG_LEVEL`` sets the level (default ``INFO``).

Every record passes through :class:`RedactingFilter`, which masks API keys, bearer
tokens and JWTs in the message, its arguments and any extra fields, including the
exact values of provider keys present in the environment. Prompts and model answers
are never logged by HIF; only identifiers, models, token counts and outcomes.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from typing import Any

MASK = "[REDACTED]"

_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),                 # Anthropic
    re.compile(r"sk-(?:proj-|or-v1-)?[A-Za-z0-9_\-]{16,}"),   # OpenAI, OpenRouter, DeepSeek...
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),                    # Google
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),                 # GitHub tokens
    re.compile(r"hf_[A-Za-z0-9]{20,}"),                        # Hugging Face
    re.compile(r"xai-[A-Za-z0-9]{20,}"),                       # xAI
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),                       # Groq
    re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),  # JWT
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=\-]{12,}"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password|authorization)\s*[=:]\s*)"
               r"[\"']?[^\s\"',;]{8,}"),
)

_SECRET_ENV_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "APIKEY")
_RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime"}


def _environment_secrets() -> list[str]:
    values = []
    for name, value in os.environ.items():
        if value and len(value) >= 12 and any(h in name.upper() for h in _SECRET_ENV_HINTS):
            values.append(value)
    return sorted(values, key=len, reverse=True)


def redact(text: str, known: list[str] | None = None) -> str:
    for value in known if known is not None else _environment_secrets():
        text = text.replace(value, MASK)
    for pattern in _PATTERNS:
        if pattern.groups:
            text = pattern.sub(lambda m: m.group(1) + MASK, text)
        else:
            text = pattern.sub(MASK, text)
    return text


def _clean(value: Any, known: list[str]) -> Any:
    if isinstance(value, str):
        return redact(value, known)
    if isinstance(value, dict):
        return {k: _clean(v, known) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_clean(v, known) for v in value)
    return value


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        known = _environment_secrets()
        record.msg = redact(str(record.msg), known)
        if record.args:
            args = record.args if isinstance(record.args, tuple) else (record.args,)
            record.args = tuple(_clean(a, known) if isinstance(a, (str, dict, list, tuple))
                                else a for a in args)
        for key, value in list(vars(record).items()):
            if key not in _RESERVED:
                setattr(record, key, _clean(value, known))
        return True


class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _RESERVED:
                payload[key] = value
        if record.exc_info:
            payload["error"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str | None = None, fmt: str | None = None,
                      stream: Any = None) -> logging.Logger:
    """Configure the ``hif`` logger once; safe to call from every entry point."""
    logger = logging.getLogger("hif")
    for handler in list(logger.handlers):
        if getattr(handler, "_hif", False):
            logger.removeHandler(handler)
    handler = logging.StreamHandler(stream or sys.stderr)
    handler._hif = True  # type: ignore[attr-defined]
    chosen = (fmt or os.getenv("HIF_LOG_FORMAT", "json")).strip().lower()
    handler.setFormatter(JSONFormatter() if chosen == "json" else logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(RedactingFilter())
    logger.addHandler(handler)
    logger.setLevel((level or os.getenv("HIF_LOG_LEVEL", "INFO")).upper())
    logger.propagate = False
    return logger
