# Build an unsigned Windows EXE for ROHAN DESKTOP AI.
# Run from the repository root on Windows 11 in an activated virtual environment.
# This script never embeds API keys, models, databases, or browser profiles.
$ErrorActionPreference = 'Stop'

Write-Host 'ROHAN DESKTOP AI - Windows build'

& py -3.11 --version
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 launcher not found.' }

Write-Host 'Installing runtime + packaging dependencies...'
& py -3.11 -m pip install --upgrade pip
& py -3.11 -m pip install -r requirements.txt
& py -3.11 -m pip install 'pyinstaller>=6,<7'
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }

Write-Host 'Running the offline test suite before packaging...'
& py -3.11 -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Tests failed; refusing to package.' }

Write-Host 'Checking that no secret-looking file is in the checkout...'
$risky = Get-ChildItem -Recurse -File -Include *.key,*.pem,secrets.json,*.db | Where-Object {
    $_.FullName -notmatch '\\\.venv\\|\\build\\|\\dist\\|\\tests\\'
}
if ($risky) { throw "Remove local secrets/user data before packaging: $($risky.FullName -join ', ')" }

Write-Host 'Building with PyInstaller...'
& py -3.11 -m PyInstaller rohan_desktop_ai.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }

$exe = Join-Path 'dist\ROHAN_DESKTOP_AI' 'ROHAN_DESKTOP_AI.exe'
if (-not (Test-Path $exe)) { throw "Expected executable not found: $exe" }
Write-Host "Built (unsigned): $exe"

Write-Host ''
Write-Host 'Manual post-build checks (not automated by this script):'
Write-Host ' - Launch on a clean Windows 11 profile and confirm the database is created under %LOCALAPPDATA%.'
Write-Host ' - Confirm Windows Credential Manager is the active keyring backend and no key is stored on disk.'
Write-Host ' - Confirm optional modules report a clear message when not installed.'
Write-Host ' - Record code-signing status; an unsigned binary will show a SmartScreen warning.'
Write-Host ' - Do not claim release readiness until docs/WINDOWS_TESTING.md is fully recorded.'
