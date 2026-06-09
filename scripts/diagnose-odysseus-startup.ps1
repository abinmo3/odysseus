#Requires -Version 5.1
<#
Print a local startup diagnostic for the Windows Odysseus stack.

This is read-only. It checks Ollama, the UI/backend port, backend health,
the configured model endpoint/profile, and the local operator tool registry.
#>

param(
    [string]$Root = "C:\AI\Odysseus",
    [string]$Model = $env:ODYSSEUS_READY_MODEL
)

$ErrorActionPreference = "Continue"
if (-not $Model) { $Model = "qwen3:8b" }

function Write-Section {
    param([Parameter(Mandatory = $true)][string]$Name)
    Write-Host ""
    Write-Host ("== {0} ==" -f $Name)
}

function Write-Check {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][bool]$Ok,
        [string]$Detail = ""
    )
    $state = if ($Ok) { "OK" } else { "FAIL" }
    if ($Detail) {
        Write-Host ("{0}: {1} - {2}" -f $Name, $state, $Detail)
    } else {
        Write-Host ("{0}: {1}" -f $Name, $state)
    }
}

function Test-LocalPort {
    param([Parameter(Mandatory = $true)][int]$Port)
    try {
        $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
            Where-Object { $_.LocalAddress -in @("127.0.0.1", "0.0.0.0", "::", "::1") } |
            Select-Object -First 1
        return [bool]$conn
    } catch {
        return $false
    }
}

function Get-Json {
    param(
        [Parameter(Mandatory = $true)][string]$Uri,
        [int]$TimeoutSeconds = 5
    )
    try {
        return Invoke-RestMethod -UseBasicParsing -Uri $Uri -TimeoutSec $TimeoutSeconds
    } catch {
        return [pscustomobject]@{ __error = $_.Exception.Message }
    }
}

Write-Host ("Odysseus startup diagnostic at {0}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"))
Write-Host ("Root: {0}" -f $Root)
Write-Host ("Expected startup model: {0}" -f $Model)

Write-Section "Ollama"
$ollamaProcess = Get-Process -Name "ollama" -ErrorAction SilentlyContinue | Select-Object -First 1
Write-Check "Ollama process" ([bool]$ollamaProcess) ($(if ($ollamaProcess) { "pid=$($ollamaProcess.Id)" } else { "" }))
$ollamaPort = Test-LocalPort -Port 11434
Write-Check "Port 11434 listening" $ollamaPort
$tags = Get-Json "http://localhost:11434/api/tags" 10
if ($tags.__error) {
    Write-Check "Ollama /api/tags" $false $tags.__error
    $models = @()
} else {
    $models = @($tags.models | ForEach-Object { $_.name } | Where-Object { $_ })
    Write-Check "Ollama /api/tags" $true ("models={0}" -f ($models -join ", "))
}
Write-Check ("Model {0} available" -f $Model) ($models -contains $Model)

Write-Section "Odysseus HTTP"
$port7000 = Test-LocalPort -Port 7000
Write-Check "Port 7000 listening" $port7000
$health = Get-Json "http://127.0.0.1:7000/api/health" 5
Write-Check "Backend /api/health" (-not $health.__error) ($(if ($health.__error) { $health.__error } else { "status=$($health.status)" }))
$ready = Get-Json "http://127.0.0.1:7000/api/ready?deep=true" 10
if ($ready.__error) {
    Write-Check "Backend /api/ready?deep=true" $false $ready.__error
} else {
    Write-Check "Backend /api/ready?deep=true" ([bool]$ready.ready) ("deep=$($ready.deep)")
    if ($ready.checks) {
        $ready.checks.PSObject.Properties | ForEach-Object {
            $check = $_.Value
            $detail = ""
            if ($check.error) { $detail = [string]$check.error }
            elseif ($check.model) { $detail = [string]$check.model }
            elseif ($check.url) { $detail = [string]$check.url }
            Write-Check ("ready.checks.{0}" -f $_.Name) ([bool]$check.ok) $detail
        }
    }
}

Write-Section "Configured Endpoint/Profile"
$pythonExe = Join-Path $Root "venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $pythonExe)) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $pythonExe = $cmd.Source }
}

if (-not $pythonExe -or -not (Test-Path -LiteralPath $pythonExe)) {
    Write-Check "Python" $false "No Python interpreter found"
} else {
    $py = @'
import json
import sqlite3
import sys
from pathlib import Path

root = Path(sys.argv[1])
model = sys.argv[2]
settings_path = root / "data" / "settings.json"
db_path = root / "data" / "app.db"

settings = {}
try:
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
except Exception as exc:
    print("settings_error=" + str(exc))

for key in ("default_endpoint_id", "default_model", "utility_endpoint_id", "utility_model"):
    print(f"{key}={settings.get(key, '')}")

conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row

print("matching_tool_profiles:")
for row in conn.execute(
    "select id, name, base_url, is_enabled, supports_tools, cached_models, pinned_models, owner "
    "from model_endpoints order by created_at"
):
    cached = json.loads(row["cached_models"] or "[]")
    pinned = json.loads(row["pinned_models"] or "[]")
    models = pinned or cached
    if row["supports_tools"] == 1 and row["is_enabled"] == 1 and (not models or model in models):
        print(json.dumps(dict(row), ensure_ascii=False))

print("latest_sessions:")
for row in conn.execute(
    "select id, name, model, endpoint_url, owner, updated_at "
    "from sessions order by updated_at desc limit 5"
):
    print(json.dumps(dict(row), ensure_ascii=False))

try:
    from src.agent_tools import FUNCTION_TOOL_SCHEMAS
    names = {s.get("function", {}).get("name") for s in FUNCTION_TOOL_SCHEMAS}
    print("tool_open_app_registered=" + str("open_app" in names))
    print("tool_inspect_screen_registered=" + str("inspect_screen" in names))
except Exception as exc:
    print("tool_schema_error=" + str(exc))

try:
    import playwright.async_api  # noqa: F401
    print("playwright_python_import=True")
except Exception as exc:
    print("playwright_python_import=False")
    print("playwright_error=" + str(exc))
'@
    $py | & $pythonExe - $Root $Model
}
