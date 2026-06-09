"""Regression: stream_agent_loop emits `rounds_exhausted` only when the round
cap is hit while still working, and NOT on a normal finish.

The decision is a `for/else` in the loop: the `else` runs only if no `break`
fired (break = done / budget / error). A refactor that adds a stray break or
return, or moves the done-break, could silently flip this. See PR #1999 / #1997.
"""

import asyncio
import json

import src.agent_loop as al


def _collect(gen):
    async def _run():
        return [c async for c in gen]
    return asyncio.run(_run())


def _types(chunks):
    out = []
    for c in chunks:
        if c.startswith("data: ") and not c.startswith("data: [DONE]"):
            try:
                out.append(json.loads(c[6:]))
            except Exception:
                pass
    return out


def _text(events):
    return "".join(str(e.get("delta") or "") for e in events if isinstance(e, dict))


def _metrics(events):
    for event in events:
        if isinstance(event, dict) and event.get("type") == "metrics":
            return event.get("data") or {}
    return {}


def _patch_common(monkeypatch):
    # Skip RAG/tool-index, MCP, and settings lookups; keep the real loop body,
    # _resolve_tool_blocks, and parse_tool_blocks.
    monkeypatch.setattr(al, "get_setting", lambda key, default=None: default, raising=False)
    monkeypatch.setattr(al, "get_mcp_manager", lambda: None, raising=False)
    monkeypatch.setattr(al, "estimate_tokens", lambda *a, **k: 10, raising=False)

    async def _fake_exec(block, *a, **k):
        return ("bash", {"output": "ok", "exit_code": 0})
    monkeypatch.setattr(al, "execute_tool_block", _fake_exec, raising=False)


def _run_loop(monkeypatch, round_text, max_rounds=2):
    async def _fake_stream(_candidates, messages, **kwargs):
        yield f'data: {json.dumps({"delta": round_text})}\n\n'
        yield "data: [DONE]\n\n"
    monkeypatch.setattr(al, "stream_llm_with_fallback", _fake_stream, raising=False)

    gen = al.stream_agent_loop(
        "http://x/v1", "m",
        [{"role": "user", "content": "do a long multi-step task"}],
        max_rounds=max_rounds,
        relevant_tools={"bash"},
    )
    return _types(_collect(gen))


def test_emits_rounds_exhausted_when_cap_hit_mid_task(monkeypatch):
    _patch_common(monkeypatch)
    # Every round returns a tool block -> never "done" -> loop exhausts the cap.
    events = _run_loop(monkeypatch, "```bash\necho hi\n```", max_rounds=2)
    assert any(e.get("type") == "rounds_exhausted" for e in events), events


def test_no_rounds_exhausted_on_normal_finish(monkeypatch):
    _patch_common(monkeypatch)
    # A plain answer (no tool block) -> done-break on round 1 -> no event.
    events = _run_loop(monkeypatch, "All done, here is your answer.", max_rounds=2)
    assert not any(e.get("type") == "rounds_exhausted" for e in events), events


def test_open_app_tool_result_becomes_visible_when_model_final_text_is_empty(monkeypatch):
    _patch_common(monkeypatch)

    calls = 0

    async def _fake_stream(_candidates, messages, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield 'data: {"type":"tool_calls","calls":[{"id":"call_open","name":"open_app","arguments":"{\\"url\\":\\"http://127.0.0.1:7000\\"}"}]}\n\n'
        yield "data: [DONE]\n\n"

    async def _fake_exec(block, *a, **k):
        assert block.tool_type == "open_app"
        return (
            "open_app",
            {
                "output": "URL: http://127.0.0.1:7000/login\nTitle: Odysseus - Login",
                "url": "http://127.0.0.1:7000/login",
                "title": "Odysseus - Login",
                "exit_code": 0,
            },
        )

    monkeypatch.setattr(al, "stream_llm_with_fallback", _fake_stream, raising=False)
    monkeypatch.setattr(al, "execute_tool_block", _fake_exec, raising=False)

    events = _types(_collect(al.stream_agent_loop(
        "http://x/v1",
        "qwen3:8b",
        [{"role": "user", "content": "use open_app to open http://127.0.0.1:7000"}],
        max_rounds=2,
        owner="admin",
        relevant_tools={"open_app"},
    )))

    visible = _text(events)
    assert "URL: http://127.0.0.1:7000/login" in visible
    assert "Title: Odysseus - Login" in visible
    assert "URL: http://127.0.0.1:7000/login" in "\n".join(_metrics(events).get("round_texts", []))


def test_malformed_native_tool_json_is_visible(monkeypatch):
    _patch_common(monkeypatch)

    async def _fake_stream(_candidates, messages, **kwargs):
        yield 'data: {"type":"tool_calls","calls":[{"id":"bad","name":"open_app","arguments":"{\\"url\\": \\"http://127.0.0.1:7000\\""}]}\n\n'
        yield "data: [DONE]\n\n"

    monkeypatch.setattr(al, "stream_llm_with_fallback", _fake_stream, raising=False)

    events = _types(_collect(al.stream_agent_loop(
        "http://x/v1",
        "qwen3:8b",
        [{"role": "user", "content": "use open_app"}],
        max_rounds=1,
        owner="admin",
        relevant_tools={"open_app"},
    )))

    visible = _text(events)
    assert "Tool call error:" in visible
    assert "Malformed tool call JSON for `open_app`" in visible


def test_no_valid_tool_call_after_schemas_is_visible(monkeypatch):
    _patch_common(monkeypatch)

    async def _fake_stream(_candidates, messages, **kwargs):
        yield "data: [DONE]\n\n"

    monkeypatch.setattr(al, "stream_llm_with_fallback", _fake_stream, raising=False)

    events = _types(_collect(al.stream_agent_loop(
        "http://x/v1",
        "qwen3:8b",
        [{"role": "user", "content": "use open_app"}],
        max_rounds=1,
        owner="admin",
        relevant_tools={"open_app"},
    )))

    visible = _text(events)
    assert "did not emit a valid tool call" in visible
    assert "qwen3:8b" in visible


def test_tool_exception_becomes_visible_failure(monkeypatch):
    _patch_common(monkeypatch)

    calls = 0

    async def _fake_stream(_candidates, messages, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield 'data: {"type":"tool_calls","calls":[{"id":"call_open","name":"open_app","arguments":"{\\"url\\":\\"http://127.0.0.1:7000\\"}"}]}\n\n'
        yield "data: [DONE]\n\n"

    async def _fake_exec(block, *a, **k):
        raise RuntimeError("playwright exploded")

    monkeypatch.setattr(al, "stream_llm_with_fallback", _fake_stream, raising=False)
    monkeypatch.setattr(al, "execute_tool_block", _fake_exec, raising=False)

    events = _types(_collect(al.stream_agent_loop(
        "http://x/v1",
        "qwen3:8b",
        [{"role": "user", "content": "use open_app"}],
        max_rounds=2,
        owner="admin",
        relevant_tools={"open_app"},
    )))

    visible = _text(events)
    assert "Tool `open_app` failed" in visible
    assert "playwright exploded" in visible
