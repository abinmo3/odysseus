"""Local-instance readiness and startup self-checks.

Beyond ``/api/health`` liveness, this confirms the self-hosted instance is
whole and at home. The default probe stays cheap; the optional deep probe is
for Windows startup orchestration and verifies the local Ollama tool profile
before the stack is treated as ready.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse


DEFAULT_STARTUP_MODEL = "qwen3:8b"
REQUIRED_OPERATOR_TOOLS = frozenset({"open_app", "inspect_screen"})


def _ollama_tags_url() -> str:
    raw = (
        os.getenv("ODYSSEUS_OLLAMA_URL")
        or os.getenv("OLLAMA_BASE_URL")
        or os.getenv("OLLAMA_URL")
        or "http://localhost:11434"
    ).strip().rstrip("/")
    parsed = urlparse(raw if "://" in raw else "http://" + raw)
    scheme = parsed.scheme or "http"
    netloc = parsed.netloc or parsed.path
    path = (parsed.path if parsed.netloc else "").rstrip("/")
    for suffix in ("/v1/chat/completions", "/v1", "/api/chat", "/api/tags", "/api"):
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    root = f"{scheme}://{netloc}{path}".rstrip("/")
    return root + "/api/tags"


def _fetch_ollama_models(timeout_seconds: float = 5.0) -> Tuple[bool, List[str], str]:
    try:
        import httpx

        tags_url = _ollama_tags_url()
        response = httpx.get(tags_url, timeout=timeout_seconds)
        response.raise_for_status()
        data = response.json() or {}
        models = [
            str(item.get("name") or item.get("model") or "").strip()
            for item in (data.get("models") or [])
            if item.get("name") or item.get("model")
        ]
        return True, models, tags_url
    except Exception as exc:
        return False, [], f"{_ollama_tags_url()} - {exc}"


def _configured_model() -> Tuple[str, str]:
    env_model = (os.getenv("ODYSSEUS_READY_MODEL") or "").strip()
    if env_model:
        return env_model, "ODYSSEUS_READY_MODEL"
    try:
        from src.settings import get_setting

        for key in ("default_model", "utility_model"):
            value = (get_setting(key, "") or "").strip()
            if value:
                return value, key
    except Exception:
        pass
    return DEFAULT_STARTUP_MODEL, "default"


def _parse_model_list(raw: object) -> List[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [str(item or "").strip() for item in data if str(item or "").strip()]


def _find_tool_endpoint_for_model(model: str) -> Optional[Dict[str, object]]:
    from core.database import ModelEndpoint, SessionLocal
    from src.endpoint_resolver import build_chat_url, normalize_base

    db = SessionLocal()
    try:
        rows = db.query(ModelEndpoint).filter(
            ModelEndpoint.is_enabled == True,
            ModelEndpoint.supports_tools == True,
        ).all()
        for endpoint in rows:
            models = (
                _parse_model_list(getattr(endpoint, "pinned_models", None))
                or _parse_model_list(getattr(endpoint, "cached_models", None))
            )
            if models and model not in models:
                continue
            base_url = normalize_base(endpoint.base_url or "")
            return {
                "id": endpoint.id,
                "name": endpoint.name,
                "base_url": endpoint.base_url,
                "chat_url": build_chat_url(base_url),
                "owner": getattr(endpoint, "owner", None),
                "models": models,
            }
    finally:
        db.close()
    return None


def _check_tool_schemas() -> Dict[str, object]:
    try:
        from src.agent_tools import FUNCTION_TOOL_SCHEMAS

        names = {
            schema.get("function", {}).get("name")
            for schema in FUNCTION_TOOL_SCHEMAS
            if isinstance(schema, dict)
        }
        missing = sorted(REQUIRED_OPERATOR_TOOLS - names)
        return {
            "ok": not missing,
            "required": sorted(REQUIRED_OPERATOR_TOOLS),
            "missing": missing,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "required": sorted(REQUIRED_OPERATOR_TOOLS)}


def _check_playwright_installed() -> Dict[str, object]:
    try:
        from playwright.async_api import async_playwright  # noqa: F401

        return {"ok": True}
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "hint": (
                "Install with venv\\Scripts\\pip.exe install playwright and "
                "venv\\Scripts\\python.exe -m playwright install chromium"
            ),
        }


def _add_deep_checks(checks: Dict[str, Dict[str, object]]) -> None:
    ollama_ok, models, source = _fetch_ollama_models()
    checks["ollama"] = {
        "ok": ollama_ok,
        "url": source if ollama_ok else source.split(" - ", 1)[0],
        "models": models,
    }
    if not ollama_ok:
        checks["ollama"]["error"] = source

    model, model_source = _configured_model()
    checks["configured_model"] = {
        "ok": bool(model) and model in models,
        "model": model,
        "source": model_source,
        "available": model in models,
    }

    try:
        endpoint = _find_tool_endpoint_for_model(model)
        checks["tool_endpoint_profile"] = {
            "ok": endpoint is not None,
            "model": model,
            "endpoint": endpoint,
        }
        if endpoint is None:
            checks["tool_endpoint_profile"]["error"] = (
                "No enabled ModelEndpoint with supports_tools=true contains the configured model."
            )
    except Exception as exc:
        checks["tool_endpoint_profile"] = {"ok": False, "model": model, "error": str(exc)}

    checks["tool_schemas"] = _check_tool_schemas()
    checks["local_app_operator"] = _check_playwright_installed()


def check_readiness(include_external: bool = False) -> Dict[str, object]:
    """Run readiness checks and return a JSON-serialisable report.

    ``ready`` is True only when every critical check passes. ``local_first`` is
    informational: a remote database can be valid, so it does not gate
    readiness. Set ``include_external=True`` for startup orchestration to also
    require Ollama, the configured model, the tool-capable endpoint profile,
    and local operator dependencies.
    """
    from core.constants import APP_VERSION, DATA_DIR
    from core.database import DATABASE_URL, engine
    from sqlalchemy import text as sql_text

    checks: Dict[str, Dict[str, object]] = {}

    try:
        with engine.connect() as conn:
            conn.execute(sql_text("SELECT 1"))
        checks["database"] = {"ok": True}
    except Exception as exc:
        checks["database"] = {"ok": False, "error": str(exc)}

    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        probe = os.path.join(DATA_DIR, f".ready_probe_{uuid.uuid4().hex}")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(probe)
        checks["data_dir"] = {"ok": True, "path": DATA_DIR}
    except Exception as exc:
        checks["data_dir"] = {"ok": False, "error": str(exc)}

    local_first = (
        DATABASE_URL.startswith("sqlite")
        or "localhost" in DATABASE_URL
        or "127.0.0.1" in DATABASE_URL
    )
    checks["local_first"] = {"ok": True, "local": local_first}

    if include_external:
        _add_deep_checks(checks)

    critical_names = [name for name in checks if name != "local_first"]
    ready = all(bool(checks[name].get("ok")) for name in critical_names)
    return {
        "ready": ready,
        "version": APP_VERSION,
        "checks": checks,
        "deep": bool(include_external),
        "timestamp": datetime.utcnow().isoformat(),
    }
