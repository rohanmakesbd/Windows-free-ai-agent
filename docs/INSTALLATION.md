# Installation (Windows 11)

## 1. Prerequisites

- Windows 11 (x64), with permission to install apps for your user.
- Python 3.11 or 3.12 from <https://www.python.org/downloads/windows/>. Tick *py launcher*.
- Git (only if you intend to clone/update; the handoff ZIP needs no Git).

Verify:

```powershell
py -3.11 --version
```

## 2. Install from the handoff ZIP

```powershell
# After receiving ROHAN_DESKTOP_AI-<version>.zip and its .sha256:
Get-FileHash .\ROHAN_DESKTOP_AI-0.1.0-rc1.zip -Algorithm SHA256
# Compare the printed hash with the .sha256 file before extracting.
Expand-Archive .\ROHAN_DESKTOP_AI-0.1.0-rc1.zip -DestinationPath .
cd .\ROHAN_DESKTOP_AI-0.1.0-rc1
```

The archive contains source, tests, docs, requirements, build scripts, and the validation
checklist. It contains no Git history, virtual environment, database, log, cache, model, or key.
If `Get-FileHash` and the checksum file disagree, stop and request a fresh ZIP.

## 3. Create the environment

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If PowerShell blocks activation, run once in that shell:
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`.

## 4. Optional features

```powershell
# Desktop automation (window identity checks, Bengali text entry, screenshots)
python -m pip install -r requirements-optional-windows.txt
python -m playwright install chromium

# Offline voice (also choose a Vosk model folder inside the app)
python -m pip install -r requirements-optional-voice.txt
```

No speech model ships with the project. Download a Vosk model that matches the language you will
speak — English and Bengali need different models — and select its folder on the Voice page. The
choice is remembered locally.

## 5. First run

```powershell
python main.py
```

Then:

1. Confirm the dashboard shows providers as *not configured*.
2. API Manager shows the credential vault as `WinVaultKeyring (keyring.backends.Windows) — secure`.
   If it does not, do not add a key; see [Troubleshooting](TROUBLESHOOTING.md).
3. Add a provider key **inside the app** and test the connection.
4. Models → fetch the live list → set a default.
5. AI Chat → send one short, non-sensitive message.

Guided walkthrough: [API keys and live testing](API_KEYS_AND_LIVE_TESTING.md).

## 6. Where data goes

Default: `%LOCALAPPDATA%\ROHAN_DESKTOP_AI` (database, logs, browser profile, screenshots, voice
model path). Credentials go to Windows Credential Manager, never to that folder.

**Portable mode** — put an empty file named `portable.txt` next to `main.py` (or the EXE), or set
`ROHAN_PORTABLE=1`. Data moves to `<app folder>\user-data`, so the folder can live on a USB stick.
Credentials still use the OS vault, so a portable profile is not a portable *vault*.

## 7. Building the EXE

```powershell
.\scripts\build_windows_exe.ps1
```

Produces `dist\ROHAN_DESKTOP_AI\ROHAN_DESKTOP_AI.exe` (one folder, unsigned). The build refuses to
run if tests fail or if user data/secrets are present in the tree. The EXE bundles no keys,
database, browser profile, or speech model; optional integrations remain separate installs.

This build has **not** been produced or validated in the development sandbox (Linux, no shared
`libpython`, no Qt runtime). Treat it as prepared-but-unvalidated until the checklist in
[Windows 11 validation](WINDOWS_TESTING.md) is recorded on a real Windows 11 machine.

## 8. Validation

```powershell
python scripts\windows_doctor.py
.\scripts\Run-WindowsValidation.ps1
```

Reports land in `validation-reports\`. Record results in `docs/WINDOWS_TESTING.md`; never copy a
Linux result into a Windows row.
