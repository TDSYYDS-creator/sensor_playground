param([string]$Config = "configs/settings.json")
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$ProjectPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $ProjectPython)) { $ProjectPython = "python" }
& $ProjectPython (Join-Path $PSScriptRoot "launch.py") --config $Config
exit $LASTEXITCODE
