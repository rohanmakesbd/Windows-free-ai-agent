# Architecture

ROHAN DESKTOP AI is a local Python desktop process. PySide6 owns the UI; SQLite, logs, and profile data reside in the current user's application data directory (Windows `%LOCALAPPDATA%/ROHAN_DESKTOP_AI`, or `~/.local/share/ROHAN_DESKTOP_AI` on development platforms). The UI's API request worker uses a direct outbound HTTPS connection to the provider; there is no hosted backend, inbound server, telemetry, or automatic file upload.

Provider adapters use the OpenAI-compatible chat-completions and model-list routes for Groq, OpenRouter, and Cerebras. Only idempotent model-list GET requests get bounded transport/status retries and honor numeric/date `Retry-After` values (automatic waits limited to 10 seconds; a longer provider delay is surfaced for manual retry rather than retried early). Chat-completion POSTs are never automatically retried to avoid duplicate inference/billing; a 429 provides a retry-after hint for a user-initiated retry. Authentication and provider errors are surfaced without response bodies or credential headers. Credentials are read from the OS keyring and are never written to SQLite. The code fails closed if secure keyring access fails. Browser, voice, and desktop integrations are optional and lazy-loaded. The separate “Plan local actions” UI path asks the selected model for strict JSON, validates it against an allowlist, shows a review, requests per-action approval for mutations/sensitive capture, and submits only application-owned handler callables to the task queue. It cannot execute arbitrary model-generated code.

## Trust boundaries

User prompts may leave the device to the selected provider. Local files are not automatically attached. Browser pages and provider responses are untrusted data. The current browser UI only opens a user-entered HTTP(S) URL in an isolated profile and displays bounded extracted text locally; page text is never automatically sent to the provider and form submission/click automation is not wired. The local task queue accepts only application-supplied callables, exposes cooperative cancellation/pause checkpoints, and records terminal states. The allowlisted executor supports browser navigate/read, local screenshot, app launch by allowlist label, window list/focus/close, a fixed shortcut set, reviewed typing, and file create/search/info/rename/copy/move. It never executes model-produced code. Window actions are bound to an approval-time identity; see below. Mutations and screenshot capture require per-action approval; the user chooses the folder parent and approves the exact resolved target. Browser page text remains local and is not included in planner context automatically.

## Window identity binding

A window action is never addressed by a bare handle. While preparing a plan, the UI resolves the
window the **user** selected and stores an immutable `WindowIdentity(handle, process_id, title)`.
That value travels with the plan into the task queue.

```
user selects window ─┐
                     ├─> WindowInfo.identity() ─> WindowBinding
plan action (model) ─┘                                   │
                                                         ▼
                          TaskExecutor precondition ─> WindowManager.verify()
                                                         │
                                              mismatch ──┴──> refuse, no input sent
                                                         │
                                                      match ──> focus()/PostMessage(WM_CLOSE)
                                                                /click()/hotkey()/SendInput()
```

Three independent gates must all pass:

1. **Binding** (`app/core/window_binding.py`) — a window tool without a confirmed identity raises
   `WindowBindingError` before approval, and `TaskExecutor` refuses a window action lacking a
   precondition.
2. **Precondition** — immediately before the handler, the live window is re-read and compared;
   a closed window, a recycled handle (different PID), or a changed title aborts the plan.
3. **Input layer** (`app/automation/desktop.py`) — focus is re-confirmed by polling
   `GetForegroundWindow`, and typing re-verifies the identity between chunks.

Closing is a *request*: the app posts `WM_CLOSE`, then observes the window and reports whether it
is gone or still open (for example, prompting to save). It never terminates a process and never
infers success from the send call returning.

## Release tooling

- `scripts/secret_scan.py` — pattern scan for key shapes, private keys, and data files; used before
  packaging and by the test suite.
- `scripts/build_handoff.py` — clean ZIP (source/tests/docs/scripts only) + SHA-256 + per-file
  manifest; `--verify` re-checks an archive and rejects forbidden members.
- `scripts/windows_doctor.py` — the readiness checks, each reported PASS/FAIL/WARN/SKIP.
- `scripts/Run-WindowsValidation.ps1` — runs them plus GUI smoke and packaging tests, writing a
  JSON + Markdown report per step.

## Data modes

Installed mode uses `%LOCALAPPDATA%\ROHAN_DESKTOP_AI`. Portable mode (a `portable.txt` marker or
`ROHAN_PORTABLE=1`) uses `<app folder>\user-data`. Credentials stay in the OS vault in both modes;
portable mode never downgrades secret storage.

## Update pipeline

GitHub Releases is the only update source. There is no hosted update service, no browser hop, and
no GitHub credential in the app.

```
UpdateEngine.check()                 GitHubReleaseClient (httpx, ETag, 6h throttle)
        │                                    │
        │  /releases/latest ─────────────────┘  draft/prerelease discarded
        ▼
   ReleaseInfo ── select_assets() ── package + manifest + signature
        │
        ▼
UpdateEngine.install(release)
   1 download        AssetDownloader (https only, size cap, *.part → rename)
   2 signature       verify_manifest_signature(ECDSA P-256, bundled public key)
   3 integrity       manifest.verify_package (size + SHA-256)
   4 stage           inspect_archive → extract → per-file re-hash → staged.json
   5 mode gate       package mode must equal running mode
   6 backup          create_pre_update_backup (db + settings, integrity checked)
   7 apply           apply_source_update | apply_exe_update (+ helper plan)
   8 health          installed_version + database opens
   9 rollback        restore_backup on any failure after step 6
```

`app/updater/` is deliberately dependency-light: `httpx` for transport, `cryptography` for
signatures, standard library for ZIP handling and SQLite. The helper imports only the standard
library so it can run while the app is not installed.

Two deployment modes exist because they have different blast radius. Source mode replaces tracked
text files and never touches `.venv`. EXE mode cannot replace a running executable, so files are
staged beside the install and a separate short-lived helper performs the swap after exit, keeping
`.update-previous` for rollback.
