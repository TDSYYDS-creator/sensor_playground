$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$ProjectPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $ProjectPython)) { $ProjectPython = "python" }
& $ProjectPython (Join-Path $PSScriptRoot "stop.py")
# Only this project's dashboard, never all node.exe processes.
$DashboardPath = Join-Path $PSScriptRoot "web\server.js"
$DashboardPattern = [regex]::Escape($DashboardPath) + '(?:"|\s|$)'
function Get-ProjectDashboard {
    @(Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object { $_.CommandLine -match $DashboardPattern })
}
$Deadline = (Get-Date).AddSeconds(10)
do {
    $Remaining = @(Get-ProjectDashboard)
    if ($Remaining.Count -eq 0) { break }
    Start-Sleep -Milliseconds 500
} while ((Get-Date) -lt $Deadline)
foreach ($ProcessInfo in $Remaining) {
    # Recheck identity just before stopping to avoid killing a reused PID.
    $Current = Get-CimInstance Win32_Process -Filter "ProcessId=$($ProcessInfo.ProcessId)"
    if ($Current -and $Current.Name -eq 'node.exe' -and $Current.CommandLine -match $DashboardPattern) {
        Stop-Process -Id $Current.ProcessId -Force -ErrorAction Stop
        Write-Host "Stopped leftover project dashboard PID $($Current.ProcessId)."
    }
}
$Listeners = @(Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue)
if ($Listeners.Count) {
    Write-Warning ('Port 3000 is still owned by another process: ' + (($Listeners.OwningProcess | Select-Object -Unique) -join ', '))
} else {
    Write-Host 'Port 3000 has no listener. You can start the platform again.'
}
