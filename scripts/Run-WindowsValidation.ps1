<#
.SYNOPSIS
    Full Windows 11 validation runner for ROHAN DESKTOP AI.

.DESCRIPTION
    Runs every check that can be automated on Windows and records each result separately:
    Python version, dependencies, PySide6 import, Windows Credential Manager, database init,
    provider configuration, browser dependency, voice dependency, desktop automation,
    application startup, and EXE startup.

    It never reads or prints an API key value, never sends a provider request, and never writes
    outside a temporary data directory except for the report it produces.

.PARAMETER Python
    Python launcher to use. Defaults to 'py -3.11' if available, else 'python'.

.PARAMETER Report
    Directory for the JSON/Markdown report. Defaults to .\validation-reports.

.PARAMETER Strict
    Treat WARN/SKIP as failures. Use only for a release gate on a fully provisioned machine.

.PARAMETER SkipTests
    Skip the offline pytest suite (useful for a quick device check).

.EXAMPLE
    .\scripts\Run-WindowsValidation.ps1
    .\scripts\Run-WindowsValidation.ps1 -Strict -Report C:\temp\rohan-report

.NOTES
    Results are evidence for THIS machine only. A Linux result must never be presented as
    Windows validation.
#>
[CmdletBinding()]
param(
    [string]$Python = "",
    [string]$Report = "validation-reports",
    [switch]$Strict,
    [switch]$SkipTests
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

function Write-Section($text) {
    Write-Host ""
    Write-Host ("=" * 78) -ForegroundColor DarkGray
    Write-Host $text -ForegroundColor Cyan
    Write-Host ("=" * 78) -ForegroundColor DarkGray
}

function Resolve-Python {
    if ($Python) { return $Python }
    $py311 = Get-Command py -ErrorAction SilentlyContinue
    if ($py311) {
        & py -3.11 --version 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { return "py -3.11" }
    }
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python) { return "python" }
    throw "No Python launcher found. Install Python 3.11+ from python.org and enable 'py'. "
}

function Invoke-Step {
    param(
        [string]$Name,
        [scriptblock]$Action
    )
    Write-Section $Name
    $started = Get-Date
    try {
        $output = & $Action 2>&1
        $code = $LASTEXITCODE
        if ($null -eq $code) { $code = 0 }
        $output | ForEach-Object { Write-Host $_ }
        $status = if ($code -eq 0) { "PASS" } else { "FAIL" }
        return [pscustomobject]@{
            Name       = $Name
            Status     = $status
            ExitCode   = $code
            Seconds    = [math]::Round(((Get-Date) - $started).TotalSeconds, 2)
            Output     = ($output | Out-String).Trim()
        }
    }
    catch {
        Write-Host $_.Exception.Message -ForegroundColor Red
        return [pscustomobject]@{
            Name     = $Name
            Status   = "FAIL"
            ExitCode = -1
            Seconds  = [math]::Round(((Get-Date) - $started).TotalSeconds, 2)
            Output   = $_.Exception.Message
        }
    }
}

$pythonCmd = Resolve-Python
$results = @()
$reportDir = Join-Path $repoRoot $Report
New-Item -ItemType Directory -Force -Path $reportDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"

Write-Host "ROHAN DESKTOP AI — Windows validation" -ForegroundColor Green
Write-Host "Host: $env:COMPUTERNAME  OS: $([System.Environment]::OSVersion.VersionString)"
Write-Host "Python command: $pythonCmd"
Write-Host "Report directory: $reportDir"

# ---------------------------------------------------------------- 1. environment
$results += Invoke-Step "1. Python version" {
    Invoke-Expression "$pythonCmd --version"
}

$results += Invoke-Step "2. Dependency check" {
    Invoke-Expression "$pythonCmd -m pip check"
    Invoke-Expression "$pythonCmd -c ""import httpx, keyring, PySide6; print('required imports OK')"""
}

$results += Invoke-Step "3. PySide6 import" {
    Invoke-Expression "$pythonCmd -c ""from PySide6 import QtCore; from PySide6.QtWidgets import QApplication; print('PySide6', QtCore.__version__)"""
}

# ---------------------------------------------------------------- 2. doctor checks
$doctorArgs = @("scripts/windows_doctor.py", "--report", (Join-Path $reportDir "doctor-$stamp.json"))
if ($Strict) { $doctorArgs += "--strict" }
if ($SkipTests) { $doctorArgs += "--only" ; $doctorArgs += "python_version,dependencies,pyside_import,application_startup,credential_backend,database_initialization,database_restore,provider_configuration,live_api_keys,browser_dependency,voice_dependency,voice_model,desktop_automation,desktop_identity_refusal,env_file_absent,no_bundled_data,exe_startup" }

$results += Invoke-Step "4-15. Detailed readiness checks (doctor)" {
    Invoke-Expression "$pythonCmd $($doctorArgs -join ' ')"
}

# ---------------------------------------------------------------- 3. GUI smoke
$results += Invoke-Step "16. Application startup (windowed smoke)" {
    Invoke-Expression "$pythonCmd tests/windows_smoke.py"
}

# ---------------------------------------------------------------- 4. packaging spec
$results += Invoke-Step "17. Packaging spec validation" {
    Invoke-Expression "$pythonCmd -m pytest -q tests/test_packaging_spec.py"
}

# ---------------------------------------------------------------- 5. data location
$results += Invoke-Step "18. Application data location" {
    Invoke-Expression "$pythonCmd -c ""from app.utils.paths import data_dir, describe_mode; print('mode:', describe_mode()); print('path:', data_dir())"""
}

# ---------------------------------------------------------------- report
$passed = @($results | Where-Object { $_.Status -eq "PASS" }).Count
$failed = @($results | Where-Object { $_.Status -eq "FAIL" }).Count

$jsonPath = Join-Path $reportDir "windows-validation-$stamp.json"
$mdPath = Join-Path $reportDir "windows-validation-$stamp.md"

$summary = [pscustomobject]@{
    GeneratedUtc = (Get-Date).ToUniversalTime().ToString("o")
    Host         = $env:COMPUTERNAME
    Os           = [System.Environment]::OSVersion.VersionString
    Python       = $pythonCmd
    Passed       = $passed
    Failed       = $failed
    Results      = $results
}
$summary | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 $jsonPath

$md = @()
$md += "# ROHAN DESKTOP AI — Windows validation report"
$md += ""
$md += "- Generated (UTC): $($summary.GeneratedUtc)"
$md += "- Host: $($summary.Host)"
$md += "- OS: $($summary.Os)"
$md += "- Python: $($summary.Python)"
$md += "- Passed: $passed / Failed: $failed"
$md += ""
$md += "| # | Step | Status | Seconds | Exit |"
$md += "|---|------|--------|---------|------|"
$i = 1
foreach ($r in $results) {
    $md += "| $i | $($r.Name) | $($r.Status) | $($r.Seconds) | $($r.ExitCode) |"
    $i++
}
$md += ""
$md += "## Step output"
foreach ($r in $results) {
    $md += ""
    $md += "### $($r.Name) — $($r.Status)"
    $md += '```'
    $md += $r.Output
    $md += '```'
}
$md += ""
$md += "## Still manual"
$md += "- Add a provider key inside the app, test the connection, and send one non-sensitive chat."
$md += "- Microphone permission, chosen Vosk model language, and local TTS playback."
$md += "- Window identity cases (stale/recycled/retitled/foreground/failed focus/ignored close)."
$md += "- Pointer/typing behaviour under 100%/150%/200% display scaling."
$md += "- EXE launch on a clean Windows profile and code-signing/SmartScreen status."
$md | Set-Content -Encoding UTF8 $mdPath

Write-Section "Summary"
Write-Host "Passed: $passed   Failed: $failed"
Write-Host "JSON: $jsonPath"
Write-Host "Markdown: $mdPath"
Write-Host ""
Write-Host "Reminder: this report covers automated checks on this machine only." -ForegroundColor Yellow
Write-Host "Live provider, audio device, and EXE-on-clean-profile results must be recorded manually." -ForegroundColor Yellow

if ($failed -gt 0) { exit 1 }
exit 0
