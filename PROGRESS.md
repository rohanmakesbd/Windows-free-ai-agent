# Development checkpoint

Updated: 2026-12-13
Release candidate: **0.1.0** — prepared for Windows 11 validation, not validated on Windows.
Update system: **GitHub Releases**, implemented and unit-tested; nothing published.

## Current milestone
Windows handoff packaging and final validation preparation are complete. A clean, secret-scanned
source ZIP with SHA-256 and a per-file manifest exists under `handoff/`. A full Windows validation
runner (`scripts/windows_doctor.py` + `scripts/Run-WindowsValidation.ps1`) reports every check
separately. Application data supports installed and portable modes. Remaining work is **execution
on real Windows 11**, which has not yet been possible in the development environment.

## Pre-release audit (this cycle)

The audit caught two real defects, not just documentation gaps.

| # | Priority | Finding | Resolution |
|---|---|---|---|
| 1 | Repository detection | `detect_repository` fell back to a module constant but always tried `git` first, and in a frozen build a writable `.git` could have redirected the updater | New `app/updater/config.py` is the installed-mode source of truth. Order is explicit → env → **frozen: config only** → source: git remote → config. Verified by extracting the ZIP, deleting `.git`, and detecting the repo successfully. |
| 2 | Version consistency | The workflow accepted an arbitrary tag and a hard-coded `default: "0.2.0"`, which is how a `v0.1.0` tag could label v0.2.0 assets | `scripts/check_version_consistency.py` compares `app/version.py`, README, CHANGELOG, workflow, docs, and the tag; CI runs it **before** building and again against the tag. The hard-coded default is gone; the version is read from one place. |
| 3 | Signing audit | Only the "happy path" was tested | New adversarial suite proves canonicalisation, single-byte tampering, replay onto a newer manifest, key substitution, truncated and malformed signatures, and that the private key derives the bundled public key. |
| 4 | CI readiness | Publishing permissions and key handling were untested | Tests assert the publish job needs a tag or explicit dispatch, that permissions stay minimal, that the key is never echoed or uploaded, and that the temp key file is removed. |
| 5 | Bootstrap package | Archive name was hard-coded and nothing enforced a single top-level folder | Builder derives the name from `app/version.py` and refuses to write an archive with more than one root. |
| 6 | Data preservation | No procedure existed for an existing install | `scripts/bootstrap_update.ps1` with `-WhatIf`, database backup first, allowlisted copies, and post-copy verification that `.venv` and data survived. |
| 7 | Validation | Ten audit scenarios were implicit | `tests/test_updater_integration.py` and `tests/test_updater_signature_audit.py` make each one explicit. |

### Doctor

Now 22 checks (was 18). Four update-specific checks pass here: signing key is a valid EC public
key with no private material bundled; shipped repository configuration resolves without `.git`;
version consistency across file/tag/assets/docs; no key material under `app/`.

### Final numbers

- **360 tests pass** (was 303).
- pyflakes clean, secret scan clean, version consistency clean.
- Doctor: 12 PASS, 2 FAIL (Qt runtime unavailable in the Linux development
  container), 8 SKIP.
- Bootstrap ZIP: `handoff/ROHAN_DESKTOP_AI-0.1.0.zip`, 100 files + manifest,
  212.4 KiB, SHA-256 `c1408ae1141ecf18f98fd9665a23f1fcbf79c66adc46c79c9bec3a531f7335c0`.

## Update system (earlier this cycle)

GitHub Releases is the primary and only update source. New package `app/updater/`:

| Module | Responsibility |
|---|---|
| `github.py` | REST client: repo from git remote, `/releases/latest`, draft/prerelease filtering, ETag + `If-Modified-Since`, 6-hour throttle, rate-limit and offline degradation |
| `manifest.py` | Schema validation, compatibility gate, SHA-256, ECDSA P-256 signature sign/verify |
| `downloader.py` | HTTPS-only streaming, `*.part` staging, size cap, progress, cancel |
| `staging.py` | Zip-slip/symlink/bomb rejection, allowlist, per-file re-hash, `staged.json` |
| `modes.py` | Source vs EXE application, protected-path rules, health check, pending marker |
| `engine.py` | Ordered pipeline with per-stage results and rollback |
| `helper.py` | Dependency-free EXE swap/relaunch helper (`ROHAN_UPDATE_HELPER.exe`) |
| `backup.py` | Pre-update DB+settings backup, restore, pruning |

Supporting work: `app/version.py` (SemVer), `app/updater/keys/update-signing-key.pub` (bundled
public key), `scripts/build_release.py` (five signed assets, never uploads),
`.github/workflows/windows-release.yml` (13 build steps, publish gated on a tag), Update Center UI
page, `docs/UPDATES.md`.

### Security decisions worth remembering

* Signature over **canonical manifest bytes** (sorted keys, no whitespace), not over the file.
* A build with **no bundled public key refuses every update**, even in unsigned mode.
* Package mode must equal running mode, or the update is refused as `mode_mismatch`.
* A package carrying a database, key, profile, log, or cache is rejected at inspection time.
* The private key lives in `uploads/` (git-ignored); CI reads it from `UPDATE_SIGNING_KEY` and
  deletes the temp file.

## New features (earlier this cycle)
- **Handoff packaging** — `scripts/build_handoff.py` builds `ROHAN_DESKTOP_AI-0.1.0.zip`
  (source, tests, docs, scripts, requirements, spec, checklist), writes a SHA-256 file and a
  per-file `RELEASE_MANIFEST.json`, and supports `--verify` (checksum, zip integrity, forbidden
  members). Archives are reproducible (fixed timestamps, sorted input).
- **Secret scanning** — `scripts/secret_scan.py` flags provider key shapes, private-key blocks,
  hardcoded-secret assignments, and forbidden file types (`.db`, `.log`, `.pem`, `.env`, ...).
  Findings are redacted and the scan runs before packaging and in the test suite.
- **Windows doctor** — `scripts/windows_doctor.py` with 18 independently reported checks: Python
  version, dependencies, PySide6 import, credential backend, database init, database restore,
  provider configuration, live-key *presence only*, browser, voice, voice model, desktop
  automation, live desktop identity refusal, no-`.env`, no-bundled-data, offline suite,
  application startup, EXE startup. `--json`, `--report`, `--only`, `--strict`.
- **Validation runner** — `scripts/Run-WindowsValidation.ps1` performs 20 numbered steps and writes
  JSON + Markdown evidence per step to `validation-reports/`. `scripts/run_windows_tests.ps1` is
  now a forwarding shim.
- **Portable mode** — `app/utils/paths.py` supports `portable.txt` / `ROHAN_PORTABLE=1`, placing
  data in `<app>\\user-data`. Credentials remain in the OS vault in both modes (tested).
- **Packaging** — `rohan_desktop_ai.spec` (recreated) refuses to build when user data or secrets
  are in the tree, bundles nothing user-specific, and validates via stubbed execution in tests;
  `scripts/build_windows_exe.ps1` gates on tests and a secret check.
- **Docs** — new `docs/TROUBLESHOOTING.md` and `docs/API_KEYS_AND_LIVE_TESTING.md`; README,
  INSTALLATION, ARCHITECTURE, SECURITY, and WINDOWS_TESTING rewritten for the release candidate.
- **Dependency split** — `requirements.txt` (core), `requirements-optional-windows.txt`,
  `requirements-optional-voice.txt`; `requirements-dev.txt` gains pyflakes.

## Fixed issues (this cycle)
- `.gitignore` contained `*.spec` and `*.zip`, which would have silently excluded the build spec
  and the handoff artifact from version control. Now scoped to build output only.
- The spec's own leak guard was tripped by the handoff ZIP (correct behaviour) but lacked a
  `handoff/` exclusion and reported absolute paths; fixed to report relative paths and skip
  build/handoff dirs.
- `scripts/Run-WindowsValidation.ps1` initially contained a placeholder no-op `webview` import;
  replaced with a real dependency check.
- Portable mode did not exist; the APP could only write to `%LOCALAPPDATA%`, so a USB/folder copy
  could not run cleanly. Implemented and tested, including the guarantee that portable mode does
  not move secrets to disk.
- `tests/test_credentials.py` and `tests/test_paths_modes.py` double-namespaced fake keyring
  backends, causing false "insecure backend" results. Test harness corrected (the production
  check was right).
- Old `run_windows_tests.ps1` duplicated logic and would drift from the new runner; replaced with a
  forwarding shim.
- Unused imports removed across app/tests/scripts; `pyflakes` is clean.

## Test results (offline; not Windows, not live)
- `pytest -q` → **360 passed** in ~5.7 s.
- `python -m compileall -q app main.py tests scripts` → clean.
- `python -m pyflakes app tests main.py scripts` → clean.
- `python scripts/secret_scan.py` → CLEAN (99 text files scanned).
- `python scripts/build_handoff.py` → 100 files, 212.4 KiB, SHA-256
  `c1408ae1141ecf18f98fd9665a23f1fcbf79c66adc46c79c9bec3a531f7335c0`; `--verify` OK, 0 forbidden
  members.
- New coverage: handoff selection/archive/verify/tamper, secret scan positives/negatives/redaction,
  repository-is-clean, doctor check coverage and per-check reporting, no-secret-leak in doctor,
  PowerShell script shape, legacy shim, portable/installed data paths, credentials-not-on-disk.
- The manifest hash above is regenerated with any source edit; always read the current
  `handoff/*.sha256` rather than a hash copied from this file.
- `main.py` without a Qt runtime prints a clear message and exits 2 (verified here).

### Windows doctor result on this Linux host (expected, not Windows evidence)
7 PASS (python, database, database restore, provider config, no `.env`, no bundled data, offline
suite) · 4 FAIL (dependencies, PySide6 import, application startup — all due to missing Qt runtime;
plus nothing else) · 7 SKIP (credential backend, live API, browser, voice, voice model, desktop
automation, desktop identity, EXE) — Qt import fails on `libGL.so.1`.

## Windows testing status
**Pending — nothing has run on Windows 11.** No Windows host is available here. Specifically
untested: real `WM_CLOSE` behaviour, HWND recycling by the Windows shell, DPI scaling at
100/150/200%, Bengali `SendInput` into real applications, windows without a readable title,
minimised-vs-hidden windows, UIPI against elevated targets, Windows Credential Manager, physical
microphone/TTS, Playwright Chromium, and the built EXE on a clean profile.

`docs/WINDOWS_TESTING.md` holds the checklist and an evidence table where every row is still
"Pending". Linux results must not be copied into it.

## Known limitations (unchanged, by design)
- No shell/Python execution, process kill, file deletion, file overwrite, form submission,
  CAPTCHA/MFA bypass, or online speech.
- Cancellation is cooperative: an in-flight HTTP request, native call, or browser action may only
  unwind when it returns; a transmitted provider request cannot be recalled.
- The EXE is unsigned; SmartScreen will warn.

## Next exact development task (bootstrap application)

Extract `handoff/ROHAN_DESKTOP_AI-0.1.0.zip` (verify its SHA-256 first) and apply it with
`scripts/bootstrap_update.ps1 -WhatIf`, then for real. Confirm `.venv`, the database, and the
Credential Manager entries survive, then open Update Center. Record the result in
`docs/WINDOWS_TESTING.md`.

## Next exact development task (update system)

Before any release is published: (1) run the Windows checklist, including a real EXE-mode upgrade
with the helper; (2) set the `UPDATE_SIGNING_KEY` repository secret; (3) enable immutable releases
and a `v*.*.*` tag ruleset; (4) tag `v0.1.0`, let the workflow build and verify, then decide to
publish. Nothing is published by this session.

## Next exact development task (Windows validation)
On Windows 11: extract the handoff ZIP, verify its SHA-256, `python -m pip install -r
requirements.txt -r requirements-dev.txt`,
`python scripts/windows_doctor.py`, then `.\scripts\Run-WindowsValidation.ps1`, then the manual
window-identity and audio cases, then `.\scripts\build_windows_exe.ps1` and launch the EXE on a
clean profile. Fill the evidence table with real results. After that: live provider verification
with a key entered inside the app (`docs/API_KEYS_AND_LIVE_TESTING.md`).

## Validation commands
```
python -m pytest -q
python -m compileall -q app main.py tests scripts
python -m pyflakes app tests main.py scripts
python scripts/secret_scan.py
python scripts/windows_doctor.py
python scripts/build_handoff.py && python scripts/build_handoff.py --verify handoff/<zip>
git diff --check
```

## Dependencies
Core: Python 3.11+, PySide6, httpx, keyring. Optional Windows: pywin32, pyautogui, playwright
(+Chromium), pyinstaller. Optional voice: vosk, sounddevice, pyttsx3, plus a user-supplied model.
Dev: pytest, pyflakes.

## Publication status
Prepared for an initial public release. Nothing has been published: no Release, no tag, and
no build asset exists in the repository yet.

## Resume instruction
Read this checkpoint, run the validation commands above, and continue with "Next exact development
task". Never describe offline/fake-host results as Windows or live-API validation. Do not commit,
push, or publish without explicit user approval.
