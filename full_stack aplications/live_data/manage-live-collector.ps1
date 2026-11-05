# Run from PowerShell: .\manage-live-collector.ps1
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$script:ProjectRoot = $PSScriptRoot

function Assert-LocalPrerequisites {
    $settingsPath = Join-Path $script:ProjectRoot '.env'
    $inventoryPath = Join-Path $script:ProjectRoot 'inventory/devices.json'
    if (-not (Test-Path -LiteralPath $settingsPath -PathType Leaf)) {
        throw 'Create .env from .env.example and set both database passwords.'
    }
    if (-not (Test-Path -LiteralPath $inventoryPath -PathType Leaf)) {
        throw 'Create inventory/devices.json from inventory/devices.example.json and enter approved devices.'
    }

    $settings = @{}
    foreach ($line in Get-Content -LiteralPath $settingsPath) {
        if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$') {
            $settings[$matches[1]] = $matches[2].Trim('"', "'")
        }
    }
    if ($settings['ENABLE_REAL_POLLING'] -ne 'YES_I_APPROVE_THE_LIST') {
        throw 'Set ENABLE_REAL_POLLING=YES_I_APPROVE_THE_LIST in .env after reviewing the inventory.'
    }
    foreach ($key in @('POSTGRES_PASSWORD', 'COLLECTOR_WRITER_PASSWORD')) {
        if ([string]::IsNullOrWhiteSpace($settings[$key]) -or $settings[$key] -like 'replace_with_*') {
            throw "Set a real $key value in .env."
        }
    }
    if ($settings['POSTGRES_PASSWORD'] -eq $settings['COLLECTOR_WRITER_PASSWORD']) {
        throw 'Use different owner and collector writer passwords in .env.'
    }

    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Install Docker Desktop and start it before using this menu.'
    }
    & docker info --format '{{.ServerVersion}}' *> $null
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker Desktop is not running or its Linux engine is unavailable.'
    }
}

function Invoke-Compose {
    param([string[]]$ComposeArgs, [switch]$Capture)
    Push-Location -LiteralPath $script:ProjectRoot
    try {
        if ($Capture) {
            $output = & docker compose @ComposeArgs
            if ($LASTEXITCODE -ne 0) {
                throw "Docker Compose failed. Review the error above and the local configuration."
            }
            return ($output | Out-String).Trim()
        }
        & docker compose @ComposeArgs
        if ($LASTEXITCODE -ne 0) {
            throw "Docker Compose failed. Review the error above and the local configuration."
        }
    }
    finally {
        Pop-Location
    }
}

function Get-ApprovedDevices {
    Assert-LocalPrerequisites
    Invoke-Compose -ComposeArgs @('config', '--quiet') | Out-Null
    Invoke-Compose -ComposeArgs @('build', 'collector') | Out-Null
    $raw = Invoke-Compose -ComposeArgs @(
        'run', '-T', '--rm', '--no-deps', '--entrypoint', 'python',
        'collector', '/app/start.py', '--list'
    ) -Capture
    try {
        $result = ConvertFrom-Json -InputObject $raw
    }
    catch {
        throw 'The approved inventory list could not be read from the collector container.'
    }
    foreach ($device in $result.devices) {
        Write-Output $device
    }
}

function Start-Collection {
    $devices = @(Get-ApprovedDevices)
    if ($devices.Count -eq 0) {
        throw 'There are no approved active thermostats in inventory/devices.json.'
    }
    Write-Host "Starting collection for $($devices.Count) approved active thermostat(s)..."
    Invoke-Compose -ComposeArgs @('up', '-d', '--build', '--wait')
}

function Test-OneConnection {
    param([string]$Selection)
    $devices = @(Get-ApprovedDevices)
    if ($devices.Count -eq 0) {
        throw 'There are no approved active thermostats in inventory/devices.json.'
    }
    Write-Host 'Approved active thermostats:'
    for ($index = 0; $index -lt $devices.Count; $index++) {
        $device = $devices[$index]
        $name = if ([string]::IsNullOrWhiteSpace($device.inventory_name)) { '-' } else { $device.inventory_name }
        $unit = if ([string]::IsNullOrWhiteSpace($device.unit)) { '-' } else { $device.unit }
        Write-Host "  $($index + 1). $($device.thermostat_id) | $name | $($device.building) | unit $unit | $($device.ip_address)"
    }
    if ([string]::IsNullOrWhiteSpace($Selection)) {
        $Selection = Read-Host 'Enter a number or thermostat ID'
    }
    if ([string]::IsNullOrWhiteSpace($Selection)) {
        throw 'Choose a listed number or thermostat ID.'
    }
    $selectedId = Invoke-Compose -ComposeArgs @(
        'run', '-T', '--rm', '--no-deps', '--entrypoint', 'python',
        'collector', '/app/start.py', '--select', $Selection
    ) -Capture
    if ([string]::IsNullOrWhiteSpace($selectedId)) {
        throw 'The selected thermostat could not be validated.'
    }
    Write-Host "Making one read-only /query/info request for $selectedId..."
    Invoke-Compose -ComposeArgs @(
        'run', '-T', '--rm', '--no-deps', '--entrypoint', 'python',
        'collector', '/app/check_connection.py', $selectedId
    )
}

function Show-Menu {
    while ($true) {
        Write-Host ''
        Write-Host 'Live thermostat collector'
        Write-Host '  1. Start collection'
        Write-Host '  2. Test one thermostat connection'
        Write-Host '  3. Exit'
        $choice = Read-Host 'Choose an option'
        try {
            switch ($choice) {
                '1' { Start-Collection }
                '2' { Test-OneConnection }
                '3' { return }
                default { Write-Host 'Enter 1, 2, or 3.' }
            }
        }
        catch {
            Write-Host "Error: $($_.Exception.Message)" -ForegroundColor Red
        }
    }
}

if ($MyInvocation.InvocationName -ne '.') {
    Show-Menu
}
