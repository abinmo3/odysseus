"""Smoke-test Odysseus native tool sending through stream_agent_loop.

This is intentionally local-only and harmless: it asks the configured model to
call the built-in `ls` tool against a temporary workspace directory.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class CaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(self.format(record))


def _parse_json_list(raw: Any) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    out: list[str] = []
    for item in data:
        value = str(item or "").strip()
        if value and value not in out:
            out.append(value)
    return out


def _endpoint_models(endpoint: Any) -> list[str]:
    pinned = _parse_json_list(getattr(endpoint, "pinned_models", None))
    cached = _parse_json_list(getattr(endpoint, "cached_models", None))
    return pinned or cached


def _select_endpoint(endpoint_id: str, model: str) -> Any:
    from core.database import ModelEndpoint, SessionLocal

    db = SessionLocal()
    try:
        query = db.query(ModelEndpoint).filter(ModelEndpoint.is_enabled == True)
        rows = query.all()
        if endpoint_id:
            for endpoint in rows:
                if endpoint.id == endpoint_id:
                    return endpoint
            raise SystemExit(f"Endpoint {endpoint_id!r} was not found or is disabled")

        matches = []
        for endpoint in rows:
            base_url = (endpoint.base_url or "").lower()
            if endpoint.supports_tools is not True:
                continue
            if "localhost:11434" not in base_url and "127.0.0.1:11434" not in base_url:
                continue
            if "/api" not in base_url:
                continue
            models = _endpoint_models(endpoint)
            if models and model not in models:
                continue
            matches.append(endpoint)

        if not matches:
            raise SystemExit(
                "No enabled local Ollama /api endpoint with supports_tools=true "
                f"was found for model {model!r}."
            )
        return matches[0]
    finally:
        db.close()


def _parse_sse_events(chunk: str) -> list[Any]:
    events: list[Any] = []
    for block in chunk.split("\n\n"):
        block = block.strip()
        if not block or not block.startswith("data:"):
            continue
        data = block[5:].strip()
        if data == "[DONE]":
            events.append("[DONE]")
            continue
        if not data:
            continue
        try:
            events.append(json.loads(data))
        except json.JSONDecodeError:
            events.append({"delta": data})
    return events


async def _run(args: argparse.Namespace) -> int:
    from src.agent_loop import stream_agent_loop
    from src.endpoint_resolver import build_chat_url, build_headers, normalize_base

    workspace = Path(args.workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    marker = workspace / "known_agent_tool_smoke.txt"
    marker.write_text("Odysseus agent tool smoke marker.\n", encoding="utf-8")

    endpoint = _select_endpoint(args.endpoint_id, args.model)
    base_url = normalize_base(endpoint.base_url)
    endpoint_url = build_chat_url(base_url)
    headers = build_headers(endpoint.api_key, base_url)

    logs_dir = REPO_ROOT / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "agent-tool-smoke.log"

    capture = CaptureHandler()
    capture.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(capture.formatter)

    agent_logger = logging.getLogger("src.agent_loop")
    previous_level = agent_logger.level
    agent_logger.setLevel(logging.INFO)
    agent_logger.addHandler(capture)
    agent_logger.addHandler(file_handler)

    tool_starts: list[dict[str, Any]] = []
    tool_outputs: list[dict[str, Any]] = []
    text_preview: list[str] = []

    try:
        messages = [
            {
                "role": "user",
                "content": (
                    "Use the ls tool now to list the current workspace directory. "
                    "Call the tool exactly once with path '.'. Do not answer in prose "
                    "before using the tool."
                ),
            }
        ]
        async for chunk in stream_agent_loop(
            endpoint_url=endpoint_url,
            model=args.model,
            messages=messages,
            headers=headers,
            temperature=0.0,
            max_tokens=args.max_tokens,
            max_rounds=1,
            max_tool_calls=1,
            owner=args.owner,
            relevant_tools={"ls"},
            workspace=str(workspace),
        ):
            for event in _parse_sse_events(chunk):
                if not isinstance(event, dict):
                    continue
                if event.get("type") == "tool_start":
                    tool_starts.append(event)
                elif event.get("type") == "tool_output":
                    tool_outputs.append(event)
                elif event.get("delta"):
                    text_preview.append(str(event.get("delta"))[:200])
    finally:
        agent_logger.removeHandler(capture)
        agent_logger.removeHandler(file_handler)
        agent_logger.setLevel(previous_level)
        file_handler.close()

    tools_sent_values: list[int] = []
    for message in capture.messages:
        match = re.search(r"tools_sent=(\d+)", message)
        if match:
            tools_sent_values.append(int(match.group(1)))

    max_tools_sent = max(tools_sent_values, default=0)
    output_blob = json.dumps(tool_outputs, ensure_ascii=False)
    passed = (
        max_tools_sent > 0
        and any(event.get("tool") == "ls" for event in tool_starts)
        and "known_agent_tool_smoke.txt" in output_blob
    )

    print(f"endpoint_id={endpoint.id}")
    print(f"endpoint_url={endpoint_url}")
    print(f"model={args.model}")
    print(f"workspace={workspace}")
    print(f"log_path={log_path}")
    print(f"tools_sent_max={max_tools_sent}")
    print(f"tool_starts={json.dumps(tool_starts, ensure_ascii=False)}")

    if passed:
        print("PASS: agent sent a tool schema and executed ls against the workspace.")
        return 0

    print("FAIL: expected tools_sent>0, ls tool_start, and marker file in tool_output.")
    if text_preview:
        print("text_preview=" + "".join(text_preview)[:500])
    print("tool_outputs=" + output_blob[:1000])
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a harmless local agent tool-call smoke test.")
    parser.add_argument("--endpoint-id", default="", help="Specific ModelEndpoint id to use.")
    parser.add_argument("--model", default="qwen3:8b", help="Local Ollama model to smoke-test.")
    parser.add_argument("--workspace", default=str(REPO_ROOT / "data" / "tool-smoke-workspace"))
    parser.add_argument("--owner", default="admin", help="Owner used for admin-only tool policy.")
    parser.add_argument("--max-tokens", type=int, default=256)
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
