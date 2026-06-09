import json

import pytest

from src.agent_tools import ToolBlock
from src.local_app_operator import (
    DEFAULT_LOCAL_APP_URL,
    LocalAppOperatorError,
    is_allowed_browser_resource,
    validate_local_app_url,
)
from src.tool_schemas import FUNCTION_TOOL_SCHEMAS, function_call_to_tool_block


@pytest.mark.parametrize(
    "url",
    [
        None,
        "http://127.0.0.1:7000",
        "http://localhost:7000/path?x=1",
    ],
)
def test_validate_local_app_url_allows_local_http(url):
    validated = validate_local_app_url(url)

    assert validated == (url or DEFAULT_LOCAL_APP_URL)


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:7000",
        "http://192.168.1.10:7000",
        "http://example.com",
        "file:///C:/tmp/index.html",
        "http://user:pass@localhost:7000",
    ],
)
def test_validate_local_app_url_blocks_external_or_unsafe_urls(url):
    with pytest.raises(LocalAppOperatorError):
        validate_local_app_url(url)


def test_browser_resource_guard_blocks_external_requests():
    assert is_allowed_browser_resource("http://127.0.0.1:7000/static/app.js") is True
    assert is_allowed_browser_resource("http://localhost:7000/static/app.js") is True
    assert is_allowed_browser_resource("data:text/plain,hello") is True
    assert is_allowed_browser_resource("https://example.com/app.js") is False
    assert is_allowed_browser_resource("http://example.com/app.js") is False


def test_native_schemas_include_local_operator_tools():
    names = {schema["function"]["name"] for schema in FUNCTION_TOOL_SCHEMAS}

    assert "open_app" in names
    assert "inspect_screen" in names


def test_function_calls_convert_local_operator_args_to_tool_blocks():
    block = function_call_to_tool_block(
        "open_app",
        json.dumps({"url": "http://127.0.0.1:7000", "max_text_chars": 500}),
    )

    assert block == ToolBlock(
        "open_app",
        json.dumps({"url": "http://127.0.0.1:7000", "max_text_chars": 500}),
    )

    inspect_block = function_call_to_tool_block("inspect_screen", "{}")
    assert inspect_block == ToolBlock("inspect_screen", "{}")


@pytest.mark.asyncio
async def test_local_operator_tools_require_admin(monkeypatch):
    import src.tool_execution as tool_execution

    monkeypatch.setattr(tool_execution, "_owner_is_admin", lambda owner: False)

    for tool_name in ("open_app", "inspect_screen"):
        desc, result = await tool_execution.execute_tool_block(
            ToolBlock(tool_name, "{}"),
            owner="regular-user",
        )

        assert desc == f"{tool_name}: BLOCKED"
        assert result["exit_code"] == 1
        assert "requires an admin" in result["error"]
