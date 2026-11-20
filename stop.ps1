$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$ProjectPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $ProjectPython)) { $ProjectPython = "python" }
& $ProjectPython (Join-Path $PSScriptRoot "stop.py")
