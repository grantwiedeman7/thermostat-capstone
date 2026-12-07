param(
    [string]$OutputDirectory = (Join-Path $PSScriptRoot 'dist')
)
$ErrorActionPreference = 'Stop'
$compiler = @('Framework64', 'Framework') | ForEach-Object {
    Join-Path $env:WINDIR "Microsoft.NET/$_/v4.0.30319/csc.exe"
} | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (!$compiler) { throw 'Windows .NET Framework C# compiler was not found.' }

$destination = (New-Item -ItemType Directory -Path $OutputDirectory -Force).FullName
$binary = Join-Path $destination 'MUFO Collector Center.exe'
$icon = Join-Path $PSScriptRoot 'mufo.ico'
$source = Join-Path $PSScriptRoot 'Launcher.cs'
& $compiler /nologo /target:winexe "/win32icon:$icon" "/out:$binary" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll $source
if ($LASTEXITCODE) { throw 'Launcher compilation failed.' }
$test = Start-Process -FilePath $binary -ArgumentList '--self-test' -WindowStyle Hidden -PassThru -Wait
if ($test.ExitCode) { throw 'Embedded icon and URL self-test failed.' }
$sum = (Get-FileHash -LiteralPath $binary -Algorithm SHA256).Hash.ToLowerInvariant()
"$sum *MUFO Collector Center.exe" | Set-Content -LiteralPath (Join-Path $destination 'SHA256SUMS.txt') -Encoding ascii
Write-Output $binary
