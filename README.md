# ROHAN DESKTOP AI

**A Bengali-first AI desktop assistant for Windows 11 — it chats, listens, speaks, and operates
your own computer through an approval-gated action allowlist, while every byte of your data stays
on your machine.**

ROHAN DESKTOP AI is a Python and PySide6 desktop application that puts a capable assistant on your
own PC instead of in someone's cloud. It talks to the AI provider *you* choose — Groq, OpenRouter,
or Cerebras — using a key *you* supply, which is stored only in Windows Credential Manager.
Conversations, settings, and task history live in a local SQLite database. There is no hosted
backend, no account to create, no telemetry, and no remote access.

What makes it different is restraint. The assistant can *propose* an action — open an application,
focus a window, type Bengali text, read a page in an isolated browser — but it can never perform
one without your explicit approval of that specific action and that specific target. Only a fixed
allowlist of tools exists, and nothing the model writes is ever executed as code.

Bengali and English are treated as first-class throughout: Bengali text entry works through Unicode
input, the voice assistant supports Bengali models offline, and the interface is designed to be
usable without English fluency.

---

## Features

### A calm, chat-first interface
The app opens on a single chat screen: a greeting, one input box, and a sidebar with **New chat**,
search, your list of chats, **Emergency stop** and **Settings**. Type a question and press Enter, or
switch the box to **Computer task** to let the assistant propose desktop actions that always wait for
your approval. The sidebar and chat screen come in Bengali (default) and English; choose the language
and your name under Settings → General & data.

### Chat with the model you choose
Three OpenAI-compatible provider adapters (Groq, OpenRouter, Cerebras) over HTTPS. Fetch the live
model list, pick a default, test the connection, and chat in a background worker that never freezes
the window. Token usage is shown as separately reported and estimated figures — never presented as
a billing total.

### Offline voice assistant
Speech recognition runs **locally** with Vosk; replies are spoken with your system's speech engine.
Audio is captured only while you hold the microphone open, the transcript is never uploaded, and
you choose the recognition model — English and Bengali need different ones. No cloud speech service
is involved at any point.

### Desktop automation, with approval
Detect installed applications, launch from an explicit allowlist, list and focus windows, type
reviewed text, use a fixed shortcut set, click an approved point, and capture screenshots. Every
window action is bound to the window's identity at approval time (handle **plus** process ID
**plus** title) and re-verified immediately before execution, so a recycled or retitled window
cancels the action instead of receiving your input.

### Explicit chat attachments
Use the **+** menu to select multiple `.txt`, `.md`, `.csv`, `.pdf`, or `.docx` files for local text extraction, or attach `.png`/`.jpg`/`.jpeg` images as filename-only references. Nothing is selected or uploaded automatically; extracted text is added to the prompt only when you press Send, and each attachment can be removed before sending.

### Browser automation in isolation
An app-owned Playwright profile, separate from your everyday browser. Downloads and file pickers
are blocked, navigation is bounded, and page text stays on your machine — it is never
automatically forwarded to the AI provider. Sign-in and MFA remain entirely under your control.

### Permission system
Each proposed action is shown with its resolved target *before* anything runs, and each one needs
its own approval. There are no blanket grants. Every decision is written to a local permission log
you can read. Emergency stop, pause, and resume are always available, with honest reporting about
what can and cannot be interrupted mid-flight.

### Local-first architecture
SQLite in WAL mode with additive migrations, integrity-checked backup and restore, and a
pre-restore snapshot. Data lives in `%LOCALAPPDATA%\ROHAN_DESKTOP_AI` (or a portable `user-data`
folder if you prefer a USB stick). Credentials never touch that folder.

### Built-in updater
Checks the project's public GitHub Releases through the GitHub REST API — no browser, no account,
no token. Updates are verified against a signed manifest and a SHA-256, staged safely, and
protected by an automatic pre-update backup with rollback on failure.

---

## Download

**Installable Windows builds are published on the [Releases page](../../releases).**

1. Open [Releases](../../releases) and pick the newest version.
2. Download `ROHAN_DESKTOP_AI-<version>-Setup.exe` and its `.sha256` checksum file.
3. Verify the installer checksum in PowerShell:

   ```powershell
   Get-FileHash .\ROHAN_DESKTOP_AI-<version>-Setup.exe -Algorithm SHA256
   ```

   Compare the SHA-256 value with the text in the matching `.sha256` file.
4. Double-click the `Setup.exe` and follow the installer. It installs for the current Windows user,
   adds a Start menu shortcut, and offers an optional desktop shortcut. No Python installation is
   required.

The `.zip` asset is retained for the built-in updater and portable/manual use; it is **not** the
normal installer. In **Actions → Windows Release**, the workflow-dispatch publish option is checked
by default: the successful run publishes a GitHub Release with the named `...-Setup.exe` file and
prints a direct installer link in the run summary. Download the `.exe` from that Release—no ZIP
extraction is needed. The **workflow artifact** named `ROHAN_DESKTOP_AI-<version>-Setup.exe` also
downloads as a plain `.exe`, but it needs a GitHub sign-in, expires after 30 days, and is intended
for test builds, not normal installation.

> If the Releases page has no Setup.exe yet, run **Windows Release** from Actions with **Publish a
> GitHub Release** enabled, or wait for a version-tagged release. Use
> [Running from source](#running-from-source) only if you intend to develop the app.

---

## Local-first & privacy

| What | Where it lives | Leaves your computer? |
|---|---|---|
| Conversation history | Local SQLite database | No |
| Settings, task history | Local SQLite database | No |
| **API keys** | **Windows Credential Manager only** | **No** |
| Permission log | Local SQLite database | No |
| Browser profile | App-owned folder | No |
| Voice recordings | Never written to disk | No |

- **All user data stays on your computer.** There is no cloud database, no sync service, and no
  telemetry. Deleting the data folder removes everything except your vault entries.
- **API keys are stored only in Windows Credential Manager.** They are never written to a file, a
  database, a log, or any server. The app verifies the credential backend at runtime and refuses to
  fall back to insecure storage — if a secure vault is unavailable, it declines to save the key
  rather than writing it in plaintext.
- **No browser cookies or passwords are ever collected.** The automated browser uses its own
  isolated profile. The application does not read your everyday browser's cookies, saved passwords,
  or session data.
- **Only submitted chat text reaches a provider.** When you explicitly attach a text document and
  press Send, its locally extracted text is included in the prompt sent to the provider you selected.
  Image attachments remain filename-only references; binary files, screenshots, and local page
  contents are never uploaded automatically.

Full detail: [Privacy](docs/PRIVACY.md) · [Security](docs/SECURITY.md)

---

## Running from source

**Requirements:** Windows 11 (x64) and Python 3.11 or newer.

```powershell
# 1. Get the code
git clone https://github.com/rohanmakesbd/Windows-free-ai-agent.git
cd Windows-free-ai-agent

# 2. Create and activate a virtual environment
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# 4. Run
python main.py
```

If PowerShell blocks activation, run this once in the current window:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

### Optional features

```powershell
# Desktop automation, browser automation, and packaging
python -m pip install -r requirements-optional-windows.txt
python -m playwright install chromium

# Offline voice (Vosk + local TTS); then choose a Vosk model folder inside the app
python -m pip install -r requirements-optional-voice.txt
```

No speech model ships with the project. Download one that matches the language you will speak.

### First run

1. Click the gear at the bottom of the sidebar to open **Settings**, choose **API keys** (the page
   older documents call *API Manager*), confirm the credential vault reads `WinVaultKeyring … secure`,
   then add your own provider key. Never put a key in a file.
2. In Settings open **Models**, fetch the live list, and choose a default.
3. Go back (the arrow, or Esc), type a short, non-sensitive message in the input box and press Enter.
4. In Settings open **Updates** (*Update Center*) to check for a newer release.

Guided walkthrough: [API keys and live testing](docs/API_KEYS_AND_LIVE_TESTING.md).
Working from an existing installation? Use the [bootstrap procedure](docs/BOOTSTRAP.md).

---

## Tech stack

| Layer | Choice |
|---|---|
| Language | Python 3.11+ |
| Desktop UI | **PySide6** (Qt 6) |
| Local storage | **SQLite** (WAL, additive migrations) |
| HTTP client | **HTTPX** (direct provider calls, no SDK) |
| Credentials | **keyring** → Windows Credential Manager |
| Browser automation | **Playwright** (isolated profile) |
| Voice | **Vosk** (offline ASR) + local system TTS |
| Desktop control | **pywin32**, **PyAutoGUI** (optional) |
| Packaging | **PyInstaller** (one-folder build) |

---

## Security

- **You supply your own API keys.** The project maintainers never request, collect, transmit, or
  store them. You add a key yourself, inside the app, in API Manager.
- **Keys live in Windows Credential Manager**, never in files, databases, logs, or the cloud. If a
  secure vault is unavailable the app refuses to save rather than degrading to plaintext.
- **Nothing the model writes is executed.** Plans are strict JSON, validated against an allowlist
  schema and approved action by action.
- **No shell, no process kill, no file deletion or overwrite, no form submission, no MFA bypass.**
- **Updates are signed.** Release manifests are verified with an ECDSA P-256 signature over
  canonical bytes, plus a SHA-256 of the package. Packages that try to carry a database, key,
  profile, or log are rejected before extraction.
- **Release hygiene is automated.** Every build and pull request runs a secret scan, and packaging
  refuses to proceed if user data or key material is present in the tree.

Found a vulnerability? Please report it privately rather than in a public issue. See
[Security](docs/SECURITY.md) for the trust model and reporting guidance.

---

## Status

**Early development — version 0.1.x.**

- **Windows 11 only.** There is no macOS or Linux build. The GUI requires Windows.
- **Under active development.** Interfaces, behaviour, and configuration may change between
  releases, and some features are incomplete or untested.
- **Honest testing state.** The offline test suite passes, but this release has **not** yet been
  validated end-to-end on a real Windows 11 machine, has not made a live provider request in CI,
  and the packaged EXE build path is prepared but unproven. Those items are tracked as *Pending*
  in [Windows 11 validation](docs/WINDOWS_TESTING.md).
- **Not production software.** Do not rely on it for irreversible operations.

Known limitations are documented rather than hidden — see [Troubleshooting](docs/TROUBLESHOOTING.md).

---

## Automatic versioning and releases

Changes merged to `main` that touch `app/` or `tests/` start **Automatic version tag**. It uses the
repository's GitHub remote and `gh api` to read published release tags, then runs
`scripts/bump_version.py`. A current version that is equal to or behind the newest release gets a
patch bump; the script updates `app/version.py`, the package/installer references, and the
changelog, runs `scripts/check_version_consistency.py`, commits the changes as
`github-actions[bot]`, and pushes `vX.Y.Z`. That tag triggers the existing **Windows Release**
workflow, which retains its refusal to overwrite an existing GitHub Release.

A deliberate minor or major release is still a manual edit: change `APP_VERSION` in
`app/version.py` (for example, `0.2.0` or `1.0.0`) in the same change, update its release notes,
and let the automatic workflow validate and tag that version. Do not create the tag by hand on
`main`; the workflow owns the commit and tag. Use `python scripts/bump_version.py --dry-run` to
inspect the decision locally, and ensure `gh` is authenticated before a non-dry run.

---

## Contributing

This is an early, single-maintainer project, so there is no formal contribution process yet.
Feedback, bug reports, and suggestions are genuinely welcome through
[Issues](../../issues) — especially Windows 11 testing results, since real-device validation is the
biggest gap.

If you do send code: keep changes focused, run `python -m pytest -q` and
`python scripts/secret_scan.py` before opening a pull request, and never commit a real API key,
a personal file path, or a private signing key.

---

## License

Released under the [MIT License](LICENSE).

Third-party dependencies keep their own licenses. You are responsible for your provider's terms,
quotas, and any charges that apply to your own API usage.

---

## Documentation

| Document | What it covers |
|---|---|
| [Installation](docs/INSTALLATION.md) | Full Windows setup, portable mode, building the EXE |
| [API keys and live testing](docs/API_KEYS_AND_LIVE_TESTING.md) | Adding a key safely, testing the connection |
| [Bootstrap update](docs/BOOTSTRAP.md) | Updating an existing installation without losing data |
| [Updates](docs/UPDATES.md) | How the GitHub Releases updater works, and how releases are built |
| [Architecture](docs/ARCHITECTURE.md) | Module layout, trust boundaries, approval pipeline |
| [Security](docs/SECURITY.md) | Threat model, credential handling, update signing |
| [Privacy](docs/PRIVACY.md) | Exactly what leaves the machine and when |
| [Windows 11 validation](docs/WINDOWS_TESTING.md) | The checklist and its current evidence |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Common failures and fixes |
| [Changelog](CHANGELOG.md) | What changed, release by release |
