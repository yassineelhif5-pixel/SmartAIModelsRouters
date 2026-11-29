"""Structured logs never contain secrets."""

from __future__ import annotations

import io
import json
import logging

from hif.log import MASK, configure_logging, redact


def test_redact_known_key_formats():
    samples = [
        "sk-ant-api03-abcdefghijklmnopqrstuvwxyz",
        "sk-proj-ABCDEFGHIJKLMNOPQRSTUV123456",
        "AIzaSyA1234567890abcdefghijklmnop",
        "Authorization: Bearer abcdefghijklmnop123456",
        "api_key=supersecretvalue123",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop",
    ]
    for sample in samples:
        cleaned = redact(f"failed with {sample} today", known=[])
        assert MASK in cleaned, sample
        assert "abcdefghijklmnop" not in cleaned.split(MASK)[-1] or sample.startswith("Authorization")


def test_environment_secret_values_are_masked(monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "plain-looking-value-123")
    assert "plain-looking-value-123" not in redact("key plain-looking-value-123 rejected")


def test_json_logs_are_redacted_and_structured(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-SECRETSECRETSECRET123456")
    stream = io.StringIO()
    configure_logging(level="INFO", fmt="json", stream=stream)
    logging.getLogger("hif.engine").warning(
        "Provider call failed with key %s", "sk-proj-SECRETSECRETSECRET123456",
        extra={"event": "provider_error", "model": "openai/gpt-6.2-sol",
               "error": "401 invalid key sk-proj-SECRETSECRETSECRET123456"},
    )
    line = json.loads(stream.getvalue().strip().splitlines()[-1])
    assert line["event"] == "provider_error" and line["level"] == "warning"
    assert line["model"] == "openai/gpt-6.2-sol"
    assert "SECRETSECRET" not in json.dumps(line)
