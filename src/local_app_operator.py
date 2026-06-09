"""Minimal local browser operator for localhost-only app inspection.

This module intentionally exposes only read-only browser actions. It does not
click, type, upload files, download files, or reach non-local URLs.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

DEFAULT_LOCAL_APP_URL = "http://127.0.0.1:7000"
ALLOWED_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})
DEFAULT_TEXT_LIMIT = 2000
MAX_TEXT_LIMIT = 8000
MAX_VISIBLE_CONTROLS = 25

_playwright = None
_browser = None
_page = None
_lock: Optional[asyncio.Lock] = None


class LocalAppOperatorError(ValueError):
    """Raised when a local app operator request is refused or cannot run."""


def _get_lock() -> asyncio.Lock:
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


def _hostname(url: str) -> Optional[str]:
    try:
        return urlparse(url).hostname
    except Exception:
        return None


def validate_local_app_url(url: Optional[str] = None) -> str:
    """Return a normalized URL if it is an allowed local HTTP app URL."""
    candidate = (url or DEFAULT_LOCAL_APP_URL).strip()
    if not candidate:
        candidate = DEFAULT_LOCAL_APP_URL
    parsed = urlparse(candidate)
    if parsed.scheme != "http":
        raise LocalAppOperatorError(
            "Only http://127.0.0.1 and http://localhost URLs are allowed."
        )
    if not parsed.netloc:
        raise LocalAppOperatorError("A full localhost URL is required.")
    if parsed.username or parsed.password:
        raise LocalAppOperatorError("Credentials in local app URLs are not allowed.")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_LOCAL_HOSTS:
        raise LocalAppOperatorError(
            "External URLs are blocked. Use http://127.0.0.1 or http://localhost only."
        )
    return candidate


def is_allowed_browser_resource(url: str) -> bool:
    """Return True when a browser request is local-only or inert."""
    parsed = urlparse(url)
    if parsed.scheme in {"about", "data"}:
        return True
    if parsed.scheme != "http":
        return False
    return (parsed.hostname or "").lower() in ALLOWED_LOCAL_HOSTS


def _coerce_text_limit(value: Any) -> int:
    try:
        limit = int(value)
    except (TypeError, ValueError):
        limit = DEFAULT_TEXT_LIMIT
    return max(200, min(limit, MAX_TEXT_LIMIT))


def _compact_visible_text(text: str, max_chars: int) -> str:
    lines = []
    for line in (text or "").splitlines():
        compact = re.sub(r"\s+", " ", line).strip()
        if compact:
            lines.append(compact)
    summary = "\n".join(lines)
    if len(summary) > max_chars:
        return summary[:max_chars].rstrip() + f"\n... (truncated, {len(summary)} chars total)"
    return summary


async def _ensure_page():
    global _playwright, _browser, _page
    if _page is not None and not _page.is_closed():
        return _page

    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise LocalAppOperatorError(
            "Playwright is not installed. Install it with "
            "`venv\\Scripts\\pip.exe install playwright` and "
            "`venv\\Scripts\\python.exe -m playwright install chromium`."
        ) from exc

    _playwright = await async_playwright().start()
    _browser = await _playwright.chromium.launch(headless=True)
    _page = await _browser.new_page()

    async def _guard_route(route):
        request_url = route.request.url
        if is_allowed_browser_resource(request_url):
            await route.continue_()
            return
        logger.warning("Local app operator blocked external browser request: %s", request_url)
        await route.abort()

    await _page.route("**/*", _guard_route)
    return _page


async def close_local_browser() -> None:
    """Close the held browser state. Used by smoke tests and app shutdown hooks."""
    global _playwright, _browser, _page
    page, browser, playwright = _page, _browser, _playwright
    _page = None
    _browser = None
    _playwright = None
    if page is not None and not page.is_closed():
        await page.close()
    if browser is not None:
        await browser.close()
    if playwright is not None:
        await playwright.stop()


async def open_app(url: Optional[str] = None, *, max_text_chars: Any = None) -> Dict[str, Any]:
    """Open a localhost-only app URL and return a read-only screen snapshot."""
    target_url = validate_local_app_url(url)
    async with _get_lock():
        page = await _ensure_page()
        await page.goto(target_url, wait_until="domcontentloaded", timeout=15000)
        if not is_allowed_browser_resource(page.url):
            raise LocalAppOperatorError(
                f"Navigation left the local allowlist and was blocked: {page.url}"
            )
        result = await _inspect_page(page, _coerce_text_limit(max_text_chars))
        result["opened_url"] = target_url
        logger.info(
            "Local app operator open_app executed: requested=%s current=%s title=%r",
            target_url,
            result.get("url"),
            result.get("title"),
        )
        return result


async def inspect_screen(*, max_text_chars: Any = None) -> Dict[str, Any]:
    """Inspect the currently open local app page without interacting with it."""
    async with _get_lock():
        if _page is None or _page.is_closed():
            raise LocalAppOperatorError("No local app page is open. Call open_app first.")
        if not is_allowed_browser_resource(_page.url):
            raise LocalAppOperatorError(
                f"Current page is outside the local allowlist and cannot be inspected: {_page.url}"
            )
        result = await _inspect_page(_page, _coerce_text_limit(max_text_chars))
        logger.info(
            "Local app operator inspect_screen executed: current=%s title=%r text_chars=%s",
            result.get("url"),
            result.get("title"),
            len(result.get("visible_text_summary") or ""),
        )
        return result


async def _inspect_page(page, max_text_chars: int) -> Dict[str, Any]:
    title = await page.title()
    visible_text = await page.evaluate(
        """() => document.body ? document.body.innerText || "" : "" """
    )
    controls: List[Dict[str, str]] = await page.evaluate(
        """
        () => Array.from(document.querySelectorAll('button, a, input, textarea, select'))
          .filter((el) => {
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width > 0 && rect.height > 0 &&
                   style.visibility !== 'hidden' &&
                   style.display !== 'none' &&
                   !el.closest('[aria-hidden="true"]');
          })
          .slice(0, 25)
          .map((el) => {
            const tag = el.tagName.toLowerCase();
            const text = (el.innerText || el.value || el.placeholder ||
                          el.getAttribute('aria-label') || el.name || el.id || '').trim();
            const item = { role: tag, label: text.slice(0, 120) };
            if (tag === 'a') item.href = el.href || '';
            if (tag === 'input') item.type = el.type || 'text';
            return item;
          })
        """
    )
    return {
        "url": page.url,
        "title": title,
        "visible_text_summary": _compact_visible_text(str(visible_text or ""), max_text_chars),
        "visible_controls": controls[:MAX_VISIBLE_CONTROLS],
        "exit_code": 0,
    }
