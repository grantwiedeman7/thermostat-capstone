# Menu dispatch tests. Docker and HTTP are replaced by local functions.
$ErrorActionPreference = 'Stop'
. (Join-Path (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)) 'manage-live-collector.ps1')

$script:Calls = @()
$script:BlockPrerequisites = $false
$script:BlockInventory = $false

function Assert-LocalPrerequisites {
    if ($script:BlockPrerequisites) { throw 'Missing local settings' }
}

function Invoke-Compose {
    param([string[]]$ComposeArgs, [switch]$Capture)
    $script:Calls += ($ComposeArgs -join ' ')
    if ($ComposeArgs -contains '--list') {
        if ($script:BlockInventory) { throw 'Inventory approval failed' }
        return '{"devices":[{"thermostat_id":"T101","inventory_name":"101","building":"Tara","unit":"101","ip_address":"10.20.30.41"},{"thermostat_id":"T105","inventory_name":"105","building":"Tara","unit":"105","ip_address":"10.20.30.45"}]}'
    }
    if ($ComposeArgs -contains '--select') { return 'T105' }
}

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw $Message }
}

function Assert-Throws {
    param([scriptblock]$Action, [string]$Message)
    $threw = $false
    try { & $Action | Out-Null } catch { $threw = $true }
    Assert-True $threw $Message
}

$script:BlockPrerequisites = $true
Assert-Throws { Start-Collection } 'Start should reject missing prerequisites.'
Assert-Throws { Test-OneConnection -Selection '1' } 'Test should reject missing prerequisites.'
Assert-True ($script:Calls.Count -eq 0) 'No Compose command should run before prerequisites pass.'
$script:BlockPrerequisites = $false

$script:BlockInventory = $true
Assert-Throws { Start-Collection } 'Start should reject unapproved inventory.'
Assert-Throws { Test-OneConnection -Selection '1' } 'Test should reject unapproved inventory.'
Assert-True (@($script:Calls | Where-Object { $_ -eq 'up -d --build --wait' }).Count -eq 0) 'Collector must not start after failed inventory validation.'
Assert-True (@($script:Calls | Where-Object { $_ -like '*check_connection.py*' }).Count -eq 0) 'No connection check should run after failed inventory validation.'
$script:BlockInventory = $false

$script:Calls = @()
Start-Collection | Out-Null
Assert-True (@($script:Calls | Where-Object { $_ -eq 'up -d --build --wait' }).Count -eq 1) 'Start must invoke the expected Compose command once.'
Assert-True (@($script:Calls | Where-Object { $_ -like '*--list' }).Count -eq 1) 'Start must validate inventory first.'

$script:Calls = @()
Test-OneConnection -Selection '2' | Out-Null
Assert-True (@($script:Calls | Where-Object { $_ -eq 'up -d --build --wait' }).Count -eq 0) 'Connection test must not start continuous collection.'
Assert-True (@($script:Calls | Where-Object { $_ -like '*--select 2' }).Count -eq 1) 'Connection test must validate the menu selection.'
Assert-True (@($script:Calls | Where-Object { $_ -like '*check_connection.py T105' }).Count -eq 1) 'Connection test must invoke the single-request checker once.'

Write-Host 'Menu command tests passed.'
