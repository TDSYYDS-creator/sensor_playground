# Run on the computer HOSTING Sensor Playground, in Administrator PowerShell.
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [ValidateSet('Enable', 'Status', 'Disable')]
    [string]$Mode = 'Status'
)
$ErrorActionPreference = 'Stop'
$statePath = Join-Path (Split-Path -Parent $PSScriptRoot) 'runtime\campus-access-state.json'
$prefix = '10.180.0.0/16'
$gateway = '10.180.0.1'

function Get-ExactRoute($item) {
    @(Get-NetRoute -AddressFamily IPv4 -PolicyStore ActiveStore |
        Where-Object { $_.DestinationPrefix -eq $item.Prefix -and
            $_.InterfaceIndex -eq $item.Index -and $_.NextHop -eq $item.Hop })
}
function Remove-OwnedRoutes($state) {
    # Reverse order: remove subnet route before its gateway host route.
    $items = @($state.Routes)
    [array]::Reverse($items)
    foreach ($item in $items) {
        foreach ($route in (Get-ExactRoute $item)) {
            if ($route.RouteMetric -ne $item.Metric) {
                throw "Route was changed outside this script; refusing to remove $($item.Prefix)."
            }
            $route | Remove-NetRoute -Confirm:$false
        }
    }
}

if ($Mode -ne 'Status') {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Open PowerShell as Administrator, then run this script again.'
    }
}

if ($Mode -eq 'Disable') {
    if (-not (Test-Path -LiteralPath $statePath)) {
        Write-Host 'No changes owned by this script are recorded.'
        return
    }
    $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    if ($state.Computer -ne $env:COMPUTERNAME) {
        throw 'State belongs to another computer. Do not copy runtime state between computers.'
    }
    if ($PSCmdlet.ShouldProcess($env:COMPUTERNAME, 'Remove only routes recorded by campus-access')) {
        Remove-OwnedRoutes $state
        Remove-Item -LiteralPath $statePath
        Write-Host 'Temporary campus routes removed.'
    }
    return
}

$addresses = @(Get-NetIPAddress -AddressFamily IPv4 | Where-Object {
    $_.IPAddress -like '10.180.*' -and $_.PrefixLength -eq 16 -and
    $_.AddressState -eq 'Preferred'
})
if ($addresses.Count -ne 1) {
    throw 'Expected exactly one active 10.180.x.x/16 address. Check network settings; nothing changed.'
}
$address = $addresses[0]
$index = $address.InterfaceIndex
$defaults = @(Get-NetRoute -AddressFamily IPv4 -PolicyStore ActiveStore |
    Where-Object { $_.InterfaceIndex -eq $index -and
        $_.DestinationPrefix -eq '0.0.0.0/0' -and $_.NextHop -eq $gateway })
if ($defaults.Count -eq 0) { throw 'Expected campus gateway 10.180.0.1 on this interface; nothing changed.' }

Write-Host "Server: $($address.IPAddress); interface: $($address.InterfaceAlias) ($index)"
Write-Host "Browser URL: http://$($address.IPAddress):3000/"
if ($Mode -eq 'Status') {
    Get-NetRoute -AddressFamily IPv4 -PolicyStore ActiveStore |
        Where-Object { $_.InterfaceIndex -eq $index -and
            ($_.DestinationPrefix -eq $prefix -or $_.DestinationPrefix -eq "$gateway/32") } |
        Format-Table DestinationPrefix,NextHop,InterfaceIndex,RouteMetric
    Write-Host 'More-specific routes (including VPN and earlier /32 routes) can still take precedence.'
    return
}
if (Test-Path -LiteralPath $statePath) {
    throw 'State already exists. Run -Mode Status, or -Mode Disable before enabling again.'
}
$direct = @(Get-NetRoute -AddressFamily IPv4 -PolicyStore ActiveStore |
    Where-Object { $_.InterfaceIndex -eq $index -and
        $_.DestinationPrefix -eq $prefix -and $_.NextHop -eq '0.0.0.0' })
if ($direct.Count -ne 1 -or $direct[0].RouteMetric -le 7) {
    throw 'Unexpected on-link route or metric; refusing automatic changes.'
}
$planned = @(
    # Keep the gateway itself directly reachable.
    [pscustomobject]@{ Prefix = "$gateway/32"; Index = $index; Hop = '0.0.0.0'; Metric = 7 },
    [pscustomobject]@{ Prefix = $prefix; Index = $index; Hop = $gateway; Metric = 7 }
)
foreach ($item in $planned) {
    if ((Get-ExactRoute $item).Count -gt 0) {
        throw "A planned route already exists: $($item.Prefix) via $($item.Hop). Nothing changed."
    }
}
Write-Warning 'This changes ALL server traffic to 10.180.0.0/16, not just TCP 3000. Campus gateway forwarding must be permitted.'
if (-not $PSCmdlet.ShouldProcess($env:COMPUTERNAME, 'Add temporary gateway and campus-subnet routes')) { return }
$state = [pscustomobject]@{ Computer = $env:COMPUTERNAME; Routes = @() }
New-Item -ItemType Directory -Path (Split-Path $statePath) -Force | Out-Null
try {
    foreach ($item in $planned) {
        # Record intent first, so interrupted execution can be undone.
        $state.Routes += $item
        $state | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $statePath -Encoding UTF8
        New-NetRoute -DestinationPrefix $item.Prefix -InterfaceIndex $item.Index `
            -NextHop $item.Hop -RouteMetric $item.Metric -PolicyStore ActiveStore | Out-Null
    }
    Write-Host 'Enabled for 10.180.0.0/16. Routes expire on reboot; other client networks are unchanged.'
    Write-Host 'Test from another device. Undo with: .\scripts\campus-access.ps1 -Mode Disable'
} catch {
    $originalError = $_
    try {
        Remove-OwnedRoutes $state
        Remove-Item -LiteralPath $statePath -ErrorAction SilentlyContinue
    } catch { Write-Warning 'Automatic rollback incomplete. Keep the state file and run -Mode Disable.' }
    throw $originalError
}
