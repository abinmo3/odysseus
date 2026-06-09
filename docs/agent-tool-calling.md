# Agent Tool Calling

Odysseus already has local tools wired through `src/agent_tools.py` and
`src/tool_execution.py`. Whether the model receives native function/tool schemas
is controlled per configured model endpoint by:

- table: `model_endpoints`
- column: `supports_tools`
- values:
  - `true`: send native function/tool schemas in `stream_agent_loop`
  - `false`: never send native function/tool schemas for that endpoint
  - `null`: unknown; use the existing provider/model heuristic

The decision is made in `src/agent_loop.py`. A local Ollama endpoint on
`localhost:11434` is intentionally treated as non-native by default, including
both `/v1` and `/api`, unless its matching `model_endpoints.supports_tools`
value is explicitly `true`. This avoids blindly enabling native tools for every
Ollama model, because local model behavior varies.

## Local Ollama Tool Endpoint

For local Ollama models that are known to emit real `tool_calls`, prefer a
dedicated native endpoint:

```text
base_url=http://localhost:11434/api
supports_tools=true
endpoint_kind=local
cached_models=["qwen3:8b"]
```

`build_chat_url()` maps that base URL to:

```text
http://localhost:11434/api/chat
```

The existing OpenAI-compatible Ollama endpoint can remain at `/v1` with
`supports_tools=null` for ordinary chat/fenced-tool behavior.

## Using It In The UI

To use tool-calling in a normal Odysseus chat, sign in as an admin and choose
the dedicated endpoint from the chat model picker:

1. Start a new chat, or open an existing chat you want to switch.
2. Click the model picker in the chat box.
3. Search for `qwen3:8b` or `qwen3 tools`.
4. Choose the `qwen3:8b` row whose endpoint label is
   `localhost:11434 qwen3 tools`.
5. Send an agent-mode request that needs a harmless tool, such as listing a
   known workspace directory.

Existing chats keep their stored `endpoint_url` and `model` until you switch
them manually. Picking the `qwen3 tools` row patches that session to
`http://localhost:11434/api/chat`; picking the older `localhost:11434` row keeps
using `http://localhost:11434/v1/chat/completions`.

## What Odysseus Can Control Today

When native tool sending is enabled for an endpoint, the model can call the
existing Odysseus tools that are exposed by the agent loop, including harmless
code-navigation tools such as `ls`, `grep`, and `glob`, plus admin-only tools
such as `read_file`, `write_file`, `bash`, and app management tools when the
owner is an admin.

The tool execution layer still applies the existing boundaries:

- non-admin owners cannot execute restricted tools
- file reads/writes are confined to allowed roots unless extra roots are
  explicitly configured
- destructive shell/app actions are not newly added by this change
- no desktop automation, click/fill actions, or external operator tools are enabled here

## Smoke Test

Run this from the repository root:

```powershell
python scripts\smoke_agent_tool_call.py --model qwen3:8b
```

The smoke creates `data/tool-smoke-workspace/known_agent_tool_smoke.txt`, asks
the agent to call `ls`, and fails unless both conditions are true:

- the captured agent log contains `tools_sent > 0`
- the agent emits an actual `tool_output` from `ls` that includes the marker file

The smoke writes its captured log to:

```text
logs/agent-tool-smoke.log
```

This proves the model received a real tool schema and Odysseus executed a real
local tool action. The separate read-only local app operator smoke is documented
in `docs/local-app-operator.md`.
