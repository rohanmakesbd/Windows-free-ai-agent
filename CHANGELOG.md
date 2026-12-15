# Changelog

All notable changes to ROHAN DESKTOP AI. Versions follow [Semantic Versioning](https://semver.org/).
The version in `app/version.py` is the single source of truth for every other version reference.

## [Unreleased]

### Fixed
- The app now checks GitHub Releases shortly after startup and alerts the user when a newer
  version is available; it never installs or restarts without explicit user action.
- Release publishing now refuses already-published versions before spending time on a build and
  refuses unsigned manifests or signatures that do not match the app's bundled public key.

## [0.1.0] — 2026-12-13

First release candidate. Not yet validated on Windows 11, and no release has been published.

### Added

**Update system (GitHub Releases)**
- Public GitHub REST API client: repository from shipped configuration, draft/prerelease
  filtering, ETag and `If-Modified-Since` conditional requests, six-hour throttle, offline and
  rate-limit degradation.
- Signed update manifests (ECDSA P-256 over canonical JSON) with SHA-256 integrity and version
  compatibility gates.
- Safe staging: zip-slip, symlink, decompression-bomb and local-data rejection, with per-file
  re-hashing before use.
- Two application modes: source mode replaces tracked files only; EXE mode prepares files and
  swaps them through a post-exit helper.
- Automatic pre-update backup of the database and settings, health check, and rollback on failure.
- Update Center page with release notes, per-stage progress, and an opt-in unsigned mode.
- Release tooling (`scripts/build_release.py`) and a Windows GitHub Actions workflow that builds,
  validates, and signs — and publishes only for a tag, never for a pull request.

**Windows distribution**
- Bootstrap script (`scripts/bootstrap_update.ps1`) that updates program files while preserving
  `.venv`, the database, and Windows Credential Manager.
- Version consistency checker (`scripts/check_version_consistency.py`) enforced in CI.
- Clean handoff archive builder with a secret scan, SHA-256, per-file manifest, and a single
  top-level folder.

**Application**
- Desktop assistant with Groq, OpenRouter, and Cerebras adapters over HTTPS.
- Approval-gated action allowlist: window identity binding (HWND + PID + title), app launch
  allowlist, files, screenshots, and an isolated browser profile.
- Offline voice assistant (Vosk + local TTS), Bengali and English.
- SQLite local storage with WAL, additive migrations, and integrity-checked backup/restore.
- Credentials only in the OS vault; the backend is verified at runtime and refuses to fall back.

### Security
- No plaintext credential fallback; an insecure keyring is refused and named.
- Update packages cannot carry a database, key, log, cache, browser profile, or voice model.
- The private signing key is never committed, never packaged, and never published.

### Known limitations
- Window, credential, audio, browser, and EXE behaviour are untested on Windows 11.
- Live provider requests are untested; they require a key entered inside the app.
- Cancellation is cooperative; an in-flight request may not be interrupted immediately.
- The EXE update helper has not run on real Windows.
