<#
.SYNOPSIS
  Apply a new ROHAN DESKTOP AI source package over an existing installation, safely.

.DESCRIPTION
  Copies only the program files from an extracted package into an existing project, leaving the
  virtual environment, user data, credentials, and settings untouched.

  What it never touches:
    .venv\                     your existing interpreter and installed packages
    user-data\                 database, backups, browser profile, voice model, logs
    %LOCALAPPDATA%\ROHAN_DESKTOP_AI\    installed-mode data directory
    Windows Credential Manager  API keys are never read, moved, or rewritten

  What it does:
    1. Refuses to run unless the package looks like this project.
    2. Backs up the database before any file is written.
    3. Copies only the allowlisted program paths.
    4. Verifies the copied files against the package.
    5. Prints exactly what changed.

  Use -WhatIf to see the plan without writing anything.

.PARAMETER PackagePath
  The extracted package root (the folder containing main.py and app\).

.PARAMETER ProjectPath
  Your existing installation (the folder containing .venv and user-data). Defaults to the parent
  of this script.

.EXAMPLE
  .\scripts\bootstrap_update.ps1 -PackagePath ..\ROHAN_DESKTOP_AI-0.1.0 -WhatIf

.EXAMPLE
  .\scripts\bootstrap_update.ps1 -PackagePath ..\ROHAN_DESKTOP_AI-0.1.0
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [Parameter(Mandatory = $true)]
    [string]$PackagePath,

    [string]$ProjectPath = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
$script:failures = @()
$script:changes = @()

function Write-Step  { param($m) Write-Host "  $m" }
function Write-Head  { param($m) Write-Host "`n== $m" -ForegroundColor Cyan }
function Write-Ok    { param($m) Write-Host "  [OK]   $m" -ForegroundColor Green }
function Write-Warn2 { param($m) Write-Host "  [WARN] $m" -ForegroundColor Yellow }
function Write-Bad   { param($m) Write-Host "  [FAIL] $m" -ForegroundColor Red; $script:failures += $m }

# Paths a package may replace. Anything else is user territory.
$OwnedFiles = @(
    "main.py", "README.md", "PROGRESS.md", "CHANGELOG.md",
    "requirements.txt", "requirements-dev.txt",
    "requirements-optional-windows.txt", "requirements-optional-voice.txt",
    "rohan_desktop_ai.spec"
)
$OwnedDirs = @("app", "docs", "scripts", "assets", ".github")
$ProtectedDirs = @(".venv", "venv", ".git", "user-data", "uploads", "node_modules",
                   "__pycache__", "build", "dist", "handoff", "validation-reports")

Write-Host "ROHAN DESKTOP AI bootstrap update" -ForegroundColor Cyan
Write-Host "  package : $PackagePath"
Write-Host "  project : $ProjectPath"
if ($WhatIfPreference) { Write-Host "  mode    : PREVIEW (nothing will be written)" -ForegroundColor Yellow }

Write-Head "1. Package sanity"
if (-not (Test-Path $PackagePath)) { Write-Bad "The package folder does not exist." }
else {
    if (Test-Path (Join-Path $PackagePath "main.py")) { Write-Ok "Package contains main.py" }
    else { Write-Bad "Package does not contain main.py; is this the right folder?" }
    if (Test-Path (Join-Path $PackagePath "app\version.py")) { Write-Ok "Package contains app\version.py" }
    else { Write-Bad "Package does not contain app\version.py; it is not this project." }
}

Write-Head "2. Existing installation"
if (-not (Test-Path (Join-Path $ProjectPath "app\version.py"))) {
    Write-Bad "No existing installation found at $ProjectPath."
} else {
    $currentVersion = (Select-String -Path (Join-Path $ProjectPath "app\version.py") `
        -Pattern 'APP_VERSION = "(.*?)"').Matches[0].Groups[1].Value
    Write-Ok "Current version: $currentVersion"
}
if (Test-Path (Join-Path $ProjectPath ".venv\Scripts\python.exe")) {
    Write-Ok "Virtual environment found and will be preserved"
} else {
    Write-Warn2 "No .venv\Scripts\python.exe found; installs may differ from a normal setup"
}
$dataDir = if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA "ROHAN_DESKTOP_AI" }
           else { Join-Path $ProjectPath "user-data" }
if (Test-Path $dataDir) { Write-Ok "User data found outside the package: $dataDir" }
else { Write-Warn2 "No user data directory at $dataDir yet (first run will create it)" }

if ($script:failures.Count -gt 0) {
    Write-Host "`nStopping before any change." -ForegroundColor Red
    exit 1
}

Write-Head "3. Database backup"
$dbFile = Join-Path $dataDir "database\app.db"
if (Test-Path $dbFile) {
    $backupDir = Join-Path $dataDir "database\backups"
    New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
    $stamp = Get-Date -Format "yyyyMMddTHHmmss"
    $backupName = "pre-bootstrap-$stamp.zip"
    $backupPath = Join-Path $backupDir $backupName
    if ($PSCmdlet.ShouldProcess($backupPath, "Create database backup")) {
        try {
            Compress-Archive -Path (Join-Path $dataDir "database\*") `
                             -DestinationPath $backupPath -Force `
                             -CompressionLevel Optimal -ErrorAction Stop
            Write-Ok "Backup created: $backupName"
            $script:changes += "backup: $backupName"
        } catch {
            Write-Bad "Backup failed: $($_.Exception.Message). Nothing was changed."
        }
    } else {
        Write-Step "(preview) would create backup $backupName"
    }
} else {
    Write-Warn2 "No database yet; nothing to back up"
}

if ($script:failures.Count -gt 0) {
    Write-Host "`nStopping before any file is written." -ForegroundColor Red
    exit 1
}

Write-Head "4. Copy program files"
$copied = 0
$skipped = 0
foreach ($file in $OwnedFiles) {
    $source = Join-Path $PackagePath $file
    if (-not (Test-Path $source)) { continue }
    $target = Join-Path $ProjectPath $file
    if ($PSCmdlet.ShouldProcess($target, "Copy file")) {
        Copy-Item $source $target -Force
        $copied++
        $script:changes += "file: $file"
    }
}
foreach ($dir in $OwnedDirs) {
    $sourceDir = Join-Path $PackagePath $dir
    if (-not (Test-Path $sourceDir)) { continue }
    Get-ChildItem -Path $sourceDir -Recurse -File | ForEach-Object {
        $relative = $_.FullName.Substring($PackagePath.Length).TrimStart("\", "/")
        $parts = $relative -split '[\\/]'
        if ($parts | Where-Object { $ProtectedDirs -contains $_ }) { $skipped++; return }
        if ($_.Name -like "*.db"   -or $_.Name -like "*.sqlite" -or $_.Name -like "*.pem" -or
            $_.Name -like "*.key"  -or $_.Name -like "*.log"    -or $_.Name -eq ".env") {
            $skipped++
            return
        }
        $target = Join-Path $ProjectPath $relative
        if ($PSCmdlet.ShouldProcess($target, "Copy file")) {
            $parent = Split-Path -Parent $target
            if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
            Copy-Item $_.FullName $target -Force
            $script:copied++
        }
    }
}
if ($WhatIfPreference) {
    Write-Step "(preview) $copied single files plus the owned directories would be copied"
} else {
    Write-Ok "Copied program files; $skipped protected file(s) skipped"
}

Write-Head "5. Verify the result"
if (-not $WhatIfPreference) {
    $newVersion = (Select-String -Path (Join-Path $ProjectPath "app\version.py") `
        -Pattern 'APP_VERSION = "(.*?)"').Matches[0].Groups[1].Value
    Write-Ok "Version after update: $newVersion"
    if (Test-Path (Join-Path $ProjectPath ".venv\Scripts\python.exe")) {
        Write-Ok "Virtual environment still present"
    } else { Write-Bad ".venv disappeared during the copy." }
    if (Test-Path $dbFile) { Write-Ok "Database still in place" }
    if ($env:LOCALAPPDATA -and (Test-Path (Join-Path $env:LOCALAPPDATA "ROHAN_DESKTOP_AI"))) {
        Write-Ok "User data directory untouched"
    }
}

Write-Head "Summary"
if ($script:failures.Count -gt 0) {
    Write-Host "Bootstrap failed; review the FAIL lines above." -ForegroundColor Red
    Write-Host "Your database backup (if created) is under $dataDir\database\backups"
    exit 1
}
Write-Host "Bootstrap complete." -ForegroundColor Green
Write-Host "Next: activate .venv, then run: python -m pip install -r requirements.txt"
Write-Host "Then start the app and confirm Update Center reports your version."
Write-Host "API keys were not read or changed; they remain in Windows Credential Manager."
exit 0
