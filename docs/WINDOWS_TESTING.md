# Windows 11 validation checklist

## Automated checks

From an activated virtual environment with `requirements-dev.txt` installed, run in PowerShell:

```powershell
.\scripts\Run-WindowsValidation.ps1                      # full run
.\scripts\Run-WindowsValidation.ps1 -Strict -Report C:\temp\rohan-validation
.\scripts\Run-WindowsValidation.ps1 -SkipTests             # quick device check
```

The runner performs, and reports **separately**, these checks:

| # | Check | Notes |
|---|---|---|
| 1 | Python version | 3.11+ required; newer versions only warn |
| 2 | Dependency check | `pip check` plus required imports |
| 3 | PySide6 import | Qt widgets must import |
| 4 | Windows Credential Manager | must be the active keyring backend on Windows |
| 5 | Database initialization | create, read, write, backup in a temp dir |
| 6 | Database restore | backup → modify → restore rollback |
| 7 | Provider configuration | HTTPS adapters, defaults, planner schema (offline) |
| 8 | Live API keys | reports presence only; **never** performs a live call |
| 9 | Browser dependency | Playwright + Chromium presence |
| 10 | Voice dependency | Vosk/sounddevice import (optional) |
| 11 | Voice model | user-supplied Vosk model folder |
| 12 | Desktop automation | pywin32/pyautogui, window enumeration, FAILSAFE state |
| 13 | Desktop identity refusal | live window verified, mismatched PID refused |
| 14 | No `.env`/bundled secrets | release hygiene |
| 15 | No bundled data | no `.db`/keys/certificates in the tree |
| 16 | Offline test suite | full pytest run |
| 17 | Application startup | real `MainWindow` built offscreen, all pages, clean close |
| 18 | EXE startup | launches `dist\ROHAN_DESKTOP_AI\ROHAN_DESKTOP_AI.exe` if present |
| 19 | Packaging spec | spec validation tests |
| 20 | Application data location | installed vs portable path |

Results land in `validation-reports\windows-validation-<timestamp>.json` and `.md` (one row and
one output block per step). The runner does not test physical audio/display devices and does not
make live provider calls. `scripts\run_windows_tests.ps1` is now a shim that forwards to it.

### Recorded status on this host

**Pending — nothing below has been executed on Windows 11.** The sandbox used for development is
Linux and lacks `libGL.so.1`, `libxkbcommon`, and a Windows credential vault, so the GUI, vault,
desktop, audio, and EXE checks could not run there. Linux results must never be recorded as
Windows evidence.

## Manual integration/security checks

- Confirm `keyring.get_keyring()` selects the Windows Credential Manager backend. Add a test credential through API Manager, confirm it is masked/not stored in SQLite or logs, restart the app, test it, then remove it and confirm removal.
- Configure a provider key only inside the app. Test invalid key, valid connection, an unavailable model, rate-limit response if encountered, offline network, and timeout. Record whether tests are mocks or actual provider calls; never include key material in output.
- Choose a live model list result and send non-sensitive prompt text. Check local reported-token versus estimated-token display and provider dashboard separately.
- Install optional Vosk + sounddevice and a user-selected model. Verify input device selection, microphone privacy permission, Bengali/English accuracy only for matching models, Stop Listening and device failure. Check TTS voice availability, sentence-boundary stop behavior, and audio stays local.
- Install Playwright Chromium. Verify app-owned profile is separate from the user's Chrome profile; manually navigate and read page text; ensure it is not automatically submitted to AI. Test malformed URL, page timeout, emergency close, and sign-in/MFA remain manual.
- Install optional PyAutoGUI. Confirm failsafe is enabled (mouse to a screen corner aborts), capture a screenshot only after confirmation, and verify the file remains under local app temporary storage.
- Install optional pywin32. Verify installed-app detection lists registry/Start Menu entries, add only a harmless executable (e.g. Notepad), relaunch the app, confirm the allowlist persisted, launch it after approval, and confirm no arguments/shell are used. Test a denied non-allowlisted name.
- Verify window listing excludes the app itself, focus/graceful close of a test Notepad window, that a closed/reused handle is rejected, and that a window with unsaved changes shows its own save prompt. Verify close never force-kills.
- In a disposable test document, verify approved text entry with English and Bengali text, click at the pointer position, pointer move, and the fixed shortcut list. Confirm the target window check blocks input when focus changes between approval and send. Note that elevated target windows may reject input; record the error instead of retrying.
- Exercise safe file operations end-to-end in a scratch folder: search by name, metadata, create file/folder, rename, copy, move. Confirm an existing destination is refused, no delete occurs, cancellation is reported, and the task details list exact paths. Do not run these tests in a personal documents folder.
- Test high-DPI scaling (100%/150%/200%) for pointer coordinates and screenshot bounds.
- Exercise approved folder creation/rejection, task approval/rejection, cancellation while queued/running, Emergency Stop, app close while workers are active, backup/restore recovery, WAL persistence across restart, and corrupted backup rejection.
- Window identity safety (all cases must refuse, never act): close the target window after selecting it (stale HWND); open a different app until Windows reuses the handle (recycled HWND); verify a window whose PID differs; retitle the target between approval and execution; keep another window foreground so focus cannot be confirmed; force `SetForegroundWindow` to fail; and verify a WM_CLOSE that the app ignores reports "still open", not "closed".
- Build with the Windows packaging config only after these checks: `.\scripts\build_windows_exe.ps1` then `dist\ROHAN_DESKTOP_AI\ROHAN_DESKTOP_AI.exe`. Verify startup on a clean Windows 11 profile, `%LOCALAPPDATA%\ROHAN_DESKTOP_AI` creation, Credential Manager backend, optional-module messages, and record code-signing/SmartScreen status.

## Evidence log template

| Check | Environment/build | Mock or real | Result | Notes |
|---|---|---|---|---|
| Python/deps/doctor | Windows 11 | local | Pending | run Run-WindowsValidation.ps1 |
| PySide GUI smoke | Windows 11 | local | Pending | |
| Credential Manager | Windows 11 | OS vault | Pending | |
| Provider request | provider/model | real, user key held locally | Pending | |
| Voice devices/model | device/model | local | Pending | |
| Browser | versions | local | Pending | |
| Desktop/apps | versions | local | Pending | |
| EXE startup | clean Windows profile | local | Pending | |
