param([string]$Config = "configs/settings.monitor.json")   # 默认使用实测配置
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$ProjectPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $ProjectPython)) { $ProjectPython = "python" }
& $ProjectPython (Join-Path $PSScriptRoot "launch.py") --config $Config
exit $LASTEXITCODE
