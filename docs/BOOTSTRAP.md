# Bootstrap update (existing installation → release candidate)

Use this **once**, to move an existing Python installation onto a current source package. After
that, updates happen inside the app's **Update Center** — no repeated ZIP extraction.

Your situation (already installed, Python 3.12, `.venv` present) is the normal case this procedure
is written for.

---

## What is preserved — verified, not assumed

| Thing | Where it lives | Touched by bootstrap? |
|---|---|---|
| `.venv` and every installed package | `<project>\.venv` | **No.** Only `app\`, `docs\`, `scripts\`, `assets\`, `.github\` and a fixed list of files are copied |
| SQLite database | `%LOCALAPPDATA%\ROHAN_DESKTOP_AI\database\app.db` | **No.** Backed up first, outside the package |
| Conversation history | same database | **No** |
| API keys | Windows Credential Manager | **No.** Never read, never moved, never rewritten |
| Settings, language, voice preferences | same database | **No** |
| Browser profile | `…\browser_profiles\` | **No** |
| Voice model path | `…\config\`, `…\voice_models\` | **No** |
| Your own files in the project | anywhere | **No.** Untracked files are not in the copy list |

A file in the package named `*.db`, `*.pem`, `*.key`, `*.log`, or `.env` is **skipped** even if it
is present, and anything inside `.venv`, `user-data`, `uploads`, `.git`, or `build` is skipped by
path.

## Procedure

### 1. Verify the download

```powershell
Get-FileHash .\ROHAN_DESKTOP_AI-0.1.0-windows-source.zip -Algorithm SHA256
# Compare against the hash published with the package.
```

### 2. Extract to a temporary folder — not over your installation

```powershell
Expand-Archive .\ROHAN_DESKTOP_AI-0.1.0-windows-source.zip -DestinationPath $env:TEMP\rohan-package -Force
```

The archive contains exactly **one** top-level folder, so this produces
`$env:TEMP\rohan-package\ROHAN_DESKTOP_AI-0.1.0\…`.

### 3. Preview the change (writes nothing)

```powershell
cd C:\path\to\your\existing\ROHAN_DESKTOP_AI
.\scripts\bootstrap_update.ps1 -PackagePath $env:TEMP\rohan-package\ROHAN_DESKTOP_AI-0.1.0 -WhatIf
```

Read the plan: it names the current version, finds your `.venv`, locates your data directory, and
shows what it would create and copy.

### 4. Apply

```powershell
.\scripts\bootstrap_update.ps1 -PackagePath $env:TEMP\rohan-package\ROHAN_DESKTOP_AI-0.1.0
```

The script, in order: validates the package, inspects your installation, **backs up the database**
to `%LOCALAPPDATA%\ROHAN_DESKTOP_AI\database\backups\pre-bootstrap-<timestamp>.zip`, copies only
the owned paths, then verifies that `.venv`, the database, and the data directory survived. If any
check fails it stops **before** writing.

### 5. Reinstall dependencies only if requirements changed

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Your existing `.venv` is reused; this only adds or updates packages. It does not recreate the
environment and does not touch the interpreter version.

### 6. Confirm

```powershell
python main.py
```

Open **Update Center**: it should show the new version, the repository
(`rohanmakesbd/Windows-free-ai-agent`), and either "Up to date" or "No published stable release
found yet" — the latter is correct until a release is actually published.

## If something goes wrong

| Symptom | Recovery |
|---|---|
| Bootstrap stops with a FAIL | Nothing was written. Read the failing check and fix it. |
| App starts but data looks empty | Wrong data directory. Check `portable.txt` — if it exists, data is in `<project>\user-data`. |
| Database damaged | Restore the newest `pre-bootstrap-*.zip` from the backups folder (or **History & Settings → Restore**). |
| Import error after updating | Run `python -m pip install -r requirements.txt` again inside the activated `.venv`. |
| You want the old code back | The previous release package is still in `%TEMP%\rohan-package`; run bootstrap with the package and project paths swapped. |

## Why not just extract over the folder?

Because extraction has no idea what must be preserved. It would overwrite `.venv` internals on
some archives, cannot back up the database first, will happily drop a `user-data` folder into the
project, and gives you no verification that your data survived. This script replaces that guesswork
with an allowlist and a check.

## After the bootstrap

Future versions arrive through **Update Center → Check for updates → Update now**. That path
verifies a signed manifest, stages the package, backs up your database, applies, health-checks, and
rolls back on failure — see [UPDATES.md](UPDATES.md).
