# Local App Operator

Odysseus includes a minimal admin-only local browser operator for inspecting
apps served on this machine.

## Tools

### `open_app`

`open_app` opens a local HTTP app in a headless Chromium browser and returns a
read-only screen summary.

- Default URL: `http://127.0.0.1:7000`
- Allowed hosts: `http://127.0.0.1` and `http://localhost`
- Returned data: current URL, page title, visible text summary, and visible
  controls when available

### `inspect_screen`

`inspect_screen` inspects the page most recently opened by `open_app`.

- Returned data: current URL, page title, visible text summary, and a small
  list of visible buttons, links, inputs, textareas, and selects
- It is read-only and does not interact with the page.

## Current Limits

These tools cannot click, type, fill forms, upload files, download files, run
desktop automation, write files, write databases, or call arbitrary APIs.

Click and fill actions are intentionally left out until the read-only layer is
proven safe in normal Odysseus chat sessions.

## Security

The tools follow the existing admin tool policy:

- They are hidden from regular/public users by `blocked_tools_for_owner`.
- They are blocked again at execution time if a non-admin call reaches the
  dispatcher.
- They also respect the existing `can_use_browser` privilege switch in normal
  chat routing.

The browser URL allowlist is strict:

- `http://127.0.0.1...` is allowed.
- `http://localhost...` is allowed.
- External hosts, `https://`, credentials in URLs, and other schemes are
  refused.

The browser also aborts external subresource requests. This prevents a local
page from using the operator as an accidental bridge to public websites or
remote assets.

## Dependency

This operator uses Python Playwright with Chromium. For a fresh local setup:

```powershell
venv\Scripts\pip.exe install playwright
venv\Scripts\python.exe -m playwright install chromium
```

The broader built-in Playwright MCP browser path remains optional and separate.
This operator does not expose that broader MCP click/fill surface.
