"""Smoke-test the minimal local app operator through the tool dispatcher.

This uses the real `execute_tool_block` path and opens the default local app
URL, http://127.0.0.1:7000. It does not click, type, upload, or write.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class CaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(self.format(record))


async def _main() -> int:
    from src.agent_tools import ToolBlock
    import src.tool_execution as tool_execution
    from src.local_app_operator import close_local_browser

    handler = CaptureHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s:%(name)s:%(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)

    try:
        # This smoke runs outside a browser-login request, so provide an admin
        # test context while still exercising execute_tool_block end to end.
        with patch.object(tool_execution, "_owner_is_admin", lambda owner: True):
            open_desc, open_result = await tool_execution.execute_tool_block(
                ToolBlock("open_app", "{}"),
                owner="smoke-admin",
            )
            inspect_desc, inspect_result = await tool_execution.execute_tool_block(
                ToolBlock("inspect_screen", "{}"),
                owner="smoke-admin",
            )

        print(f"open_desc={open_desc}")
        print(f"open_exit_code={open_result.get('exit_code')}")
        print(f"open_url={open_result.get('url')}")
        print(f"open_title={open_result.get('title')}")
        print(f"inspect_desc={inspect_desc}")
        print(f"inspect_exit_code={inspect_result.get('exit_code')}")
        print(f"inspect_url={inspect_result.get('url')}")
        print(f"inspect_title={inspect_result.get('title')}")
        text = (inspect_result.get("visible_text_summary") or "").strip()
        print(f"inspect_text_chars={len(text)}")
        print(f"inspect_text_sample={text[:180].replace(chr(10), ' ')}")

        print("captured_execution_logs:")
        for message in handler.messages:
            if (
                "Local app operator" in message
                or "Tool executed: open_app" in message
                or "Tool executed: inspect_screen" in message
            ):
                print(message)

        if open_result.get("exit_code") != 0:
            print(f"open_app failed: {open_result.get('error')}", file=sys.stderr)
            return 1
        if inspect_result.get("exit_code") != 0:
            print(f"inspect_screen failed: {inspect_result.get('error')}", file=sys.stderr)
            return 1
        if not str(open_result.get("url") or "").startswith("http://127.0.0.1:7000"):
            print("open_app did not open the default 127.0.0.1:7000 URL", file=sys.stderr)
            return 1
        if not inspect_result.get("title"):
            print("inspect_screen did not return a page title", file=sys.stderr)
            return 1
        if not text:
            print("inspect_screen did not return visible text", file=sys.stderr)
            return 1
        return 0
    finally:
        root.removeHandler(handler)
        await close_local_browser()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
