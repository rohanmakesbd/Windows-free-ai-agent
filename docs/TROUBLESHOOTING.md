# Troubleshooting

Start with `python scripts/windows_doctor.py`. It prints one line per check and exits non-zero
only on a real failure. On Windows, `.\scripts\Run-WindowsValidation.ps1` runs everything and
writes a JSON + Markdown report under `validation-reports\`.

## Startup

**`ModuleNotFoundError: libGL.so.1` / `libxkbcommon.so.0` (Linux only)**
The Qt runtime needs system graphics libraries. Install your distribution's Qt/OpenGL runtime
(`libgl1`, `libxkbcommon0` on Debian/Ubuntu). This never happens on Windows 11; it is a Linux
sandbox limitation, not an application bug.

**`PySide6 could not load` printed instead of a window**
`pip install -r requirements.txt` in the same interpreter you launch with. Verify with
`python -c "from PySide6.QtWidgets import QApplication"`.

**Window opens but a page is empty**
Click through every page once; a Qt widget error would have prevented the window from building.
Run `python tests/windows_smoke.py` (Windows) — it builds all pages and fails loudly.

## Credentials

**"A secure operating-system credential vault is unavailable"**
`keyring` selected a fail/null/plaintext backend. On Windows, reinstall `keyring` and confirm
`python -c "import keyring; print(keyring.get_keyring().__class__)"` shows
`keyring.backends.Windows.WinVaultKeyring`. Do **not** work around this by editing code to write
keys to a file — the app refuses that on purpose.

**Key saved but Test connection returns 401**
The key is wrong, revoked, or for a different provider. Remove and re-add it.

**Test connection returns 429**
Rate limit. The message states the retry interval. This project never auto-retries chat POSTs
(a retry could duplicate a billable request).

## Providers and models

**"No model selected" / model not found**
Open **Models**, fetch the live list for the provider, select one, **Set selected default**.
Model catalogs change; a stale default is the usual cause.

**Chat reply never appears**
Check the status line under the chat box. If a request is in flight, sending another is refused
on purpose to avoid duplicate requests. Use **Emergency Stop** to cancel; note that an
already-transmitted request cannot be recalled.

## Voice

**"Offline Vosk model not found"**
Install `vosk`, `sounddevice`, `pyttsx3` (`requirements-optional-voice.txt`) and choose a Vosk
model folder on the Voice page. No model is bundled. The path is remembered locally.

**"Microphone capture or offline recognition failed"**
Check Windows microphone privacy settings, that the device is not in exclusive use, and that the
model matches the language you speak. Bengali and English need different models.

**TTS silent**
`pyttsx3` uses the installed Windows voices. Install a system voice for the language, and confirm
volume/device selection in Windows.

## Browser

**"Install Playwright and its Chromium browser"**
`pip install playwright` then `python -m playwright install chromium`. The app launches its own
profile under the app data folder, never your default Chrome profile.

**Page never loads**
Navigation is bounded to 15 s. Check the URL is absolute HTTP(S) with no embedded credentials.
Downloads and file pickers are blocked by design.

## Desktop automation

**Controls say "requires Windows"**
`pywin32` and `pyautogui` are optional and Windows-only. Install
`requirements-optional-windows.txt` on Windows 11.

**"The window title changed after approval" / "recycled handle"**
Working as intended: the window you approved no longer matched at execution time, so nothing was
sent. Refresh the window list and select the target again.

**"The approved window did not become the foreground window"**
Windows can refuse foreground activation (another window holds focus, or the target is elevated).
The action is cancelled rather than typed into the wrong window. Bring the target forward and
retry; for elevated windows, run the target without elevation.

**Typed text is rejected for an elevated app**
Windows UIPI blocks synthetic input into higher-integrity processes. This app reports the failure
instead of retrying; it will not attempt to bypass UIPI.

**Close request says "still open"**
The application is prompting to save or ignoring `WM_CLOSE`. The app never force-kills. Handle the
prompt manually.

## Files

**"Destination already exists; overwrite is disabled"**
By design. Delete and overwrite are not implemented. Choose a new name.

**"Path is outside configured allowed directories"**
Paths are limited to the folder you pick in the dialog. Pick the folder again if you moved the
file between approval and execution.

## Database

**"File is not a compatible ROHAN DESKTOP AI database backup"**
Wrong file, or a database from a newer schema. Restore only backups created by this app.

**App will not start after a crash**
Close the app, copy `%LOCALAPPDATA%\ROHAN_DESKTOP_AI\database\app.db` somewhere safe, then restore
an earlier backup from the Settings page. A pre-restore snapshot is kept automatically.

## Packaging

**PyInstaller: "Python shared library was not found"**
The build host's Python was compiled without a shared library, or you are on a minimal Linux
container. Build on Windows 11 with python.org Python; this project only claims a Windows build.

**SmartScreen warns about the EXE**
The build is unsigned. Sign it with your own certificate before distributing, and do not describe
an unsigned build as trusted.

**EXE starts then exits immediately**
Run it from a console build (`console=True` temporarily) or check
`%LOCALAPPDATA%\ROHAN_DESKTOP_AI\logs\application.log`. A missing optional package should produce a
message in the UI, never a silent exit — if you see a silent exit, treat it as a bug and record it.

## Release checklist failures

**`scripts/secret_scan.py` reports a finding**
Remove the file or value. Never "fix" it by deleting the test — the scan failing is the correct
outcome for a real secret.

**Handoff ZIP verify says MISMATCH**
Re-run `python scripts/build_handoff.py`. If it still mismatches, the archive was modified after
checksumming; rebuild rather than distributing it.
