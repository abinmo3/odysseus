"""Tests for the readiness / integrity self-check (src/readiness.py)."""

from pathlib import Path

from src import readiness
from src.readiness import check_readiness


def test_readiness_reports_core_subsystems():
    result = check_readiness()

    assert {"ready", "version", "checks", "timestamp"}.issubset(result.keys())
    checks = result["checks"]
    for name in ("database", "data_dir", "local_first"):
        assert name in checks, f"missing check: {name}"

    assert checks["database"]["ok"] is True, checks["database"]
    assert checks["data_dir"]["ok"] is True, checks["data_dir"]
    assert result["ready"] is True, result


def test_local_first_check_is_informational_never_fatal():
    result = check_readiness()
    lf = result["checks"]["local_first"]

    assert lf["ok"] is True
    assert "local" in lf


def test_deep_readiness_reports_ollama_model_endpoint_and_tools(monkeypatch):
    monkeypatch.setenv("ODYSSEUS_READY_MODEL", "qwen3:8b")
    monkeypatch.setattr(
        readiness,
        "_fetch_ollama_models",
        lambda: (True, ["qwen3:8b", "llama3.1:8b"], "http://localhost:11434/api/tags"),
    )
    monkeypatch.setattr(
        readiness,
        "_find_tool_endpoint_for_model",
        lambda model: {
            "id": "qwen3tls",
            "name": "localhost:11434 qwen3 tools",
            "base_url": "http://localhost:11434/api",
            "chat_url": "http://localhost:11434/api/chat",
        },
    )
    monkeypatch.setattr(readiness, "_check_playwright_installed", lambda: {"ok": True})

    result = check_readiness(include_external=True)

    assert result["ready"] is True, result
    assert result["deep"] is True
    assert result["checks"]["configured_model"]["model"] == "qwen3:8b"
    assert result["checks"]["tool_endpoint_profile"]["endpoint"]["id"] == "qwen3tls"
    assert result["checks"]["tool_schemas"]["ok"] is True


def test_deep_readiness_fails_when_configured_model_is_missing(monkeypatch):
    monkeypatch.setenv("ODYSSEUS_READY_MODEL", "qwen3:8b")
    monkeypatch.setattr(
        readiness,
        "_fetch_ollama_models",
        lambda: (True, ["llama3.1:8b"], "http://localhost:11434/api/tags"),
    )
    monkeypatch.setattr(readiness, "_find_tool_endpoint_for_model", lambda model: None)
    monkeypatch.setattr(readiness, "_check_playwright_installed", lambda: {"ok": True})

    result = check_readiness(include_external=True)

    assert result["ready"] is False
    assert result["checks"]["configured_model"]["ok"] is False
    assert result["checks"]["tool_endpoint_profile"]["ok"] is False


def test_ready_route_is_auth_exempt_for_startup_probe():
    source = Path("app.py").read_text(encoding="utf-8")

    assert '"/api/ready"' in source
    assert "check_readiness(include_external=deep)" in source
