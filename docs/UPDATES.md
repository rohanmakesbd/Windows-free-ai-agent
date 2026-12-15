# Updates

ROHAN DESKTOP AI updates itself from **GitHub Releases**. One click in the app; no ZIP
extraction, no Python setup, no manual file copying, no browser redirect.

Installed version: `app/version.py` → `APP_VERSION`.

---

## 1. How the app checks

| Step | Detail |
|---|---|
| When | Once shortly after startup, or on demand from **Update Center → Check for updates** |
| Install consent | The app only notifies about a newer version; the user must choose **Update now** and confirm. No automatic install/restart. |
| Endpoint | `GET https://api.github.com/repos/<owner>/<repo>/releases/latest` |
| Repository | Read from `git remote get-url origin`, else `ROHAN_UPDATE_REPO`, else the built-in default |
| Auth | **None.** The repository is public; the app never asks for a GitHub token |
| Filtering | `draft` and `prerelease` releases are discarded server-side *and* client-side |
| Comparing | Semantic version comparison; build metadata ignored; a prerelease never beats its final release |
| Throttle | At most one real request per 6 hours (persisted); the rest are served from cache |
| Conditional | `ETag` + `If-Modified-Since`; a `304` costs no rate-limit allowance |
| Failures | Offline, `403` rate limit, `404`, `5xx`, or a non-SemVer tag → reported in the Update Center, **never** blocking normal use |

Unauthenticated GitHub API allows 60 requests/hour per IP. At one check per six hours the updater
uses four per day, and conditional requests normally cost nothing.

## 2. What a release contains

Every Windows x64 release must publish all five assets:

```
ROHAN_DESKTOP_AI-<version>-windows-x64.zip        the application package
update-manifest.json                              version, mode, size, SHA-256, notes
update-manifest.sig                               detached ECDSA P-256 signature (base64)
ROHAN_DESKTOP_AI-<version>-windows-x64.zip.sha256 checksum for manual verification
RELEASE_NOTES.md                                  what changed
```

`update-manifest.json`:

```json
{
  "schema": 1,
  "version": "0.2.0",
  "mode": "exe",
  "package": "ROHAN_DESKTOP_AI-0.2.0-windows-x64.zip",
  "package_size": 48123904,
  "package_sha256": "9f2c…",
  "min_version": "0.1.0",
  "repository": "rohanmakesbd/Windows-free-ai-agent",
  "tag": "v0.2.0",
  "published_at": "2026-02-01T10:00:00Z",
  "notes": "What changed…",
  "files": {}
}
```

The **canonical bytes** that get signed are the manifest re-serialised with sorted keys and no
whitespace. Any change to any field invalidates the signature.

## 3. The install pipeline

```
Update now
  └─ download manifest  ──→  compatibility check (min_version, target > current, mode matches)
  └─ download package   ──→  size + SHA-256 checked against the manifest
  └─ signature check    ──→  ECDSA P-256 over canonical manifest bytes, using the bundled key
  └─ stage              ──→  ZIP inspected first (no ../, no symlinks, no data files), extracted
                             to a staging folder, every file re-hashed
  └─ backup             ──→  SQLite database + settings zipped, integrity-checked
  └─ apply              ──→  source mode: tracked files replaced, .venv and user data untouched
                             exe mode: files prepared, swap happens in the helper after exit
  └─ health check       ──→  installed version matches, database still opens
  └─ rollback           ──→  on any failure, the backup is restored and nothing is left half-done
```

Nothing is downloaded, staged, or applied before the signature and digest both pass.

## 4. Data preservation

An update **never** touches:

| Item | Where it lives | Why it is safe |
|---|---|---|
| Conversations, tasks, settings | `%LOCALAPPDATA%\ROHAN_DESKTOP_AI\database\app.db` | Outside the install directory; explicitly excluded from packages |
| API keys | Windows Credential Manager | Never in a file at all |
| Browser profile | `…\browser_profiles\` | Excluded from packages and from the source allowlist |
| Voice preferences + model | `…\config\`, `…\voice_models\` | Excluded |
| `.venv` and installed packages | Project folder | Source updates only write tracked source paths |
| Backups | `…\database\backups\` | Never inside a package |

A package that tries to carry any of these is **rejected at inspection time**, before extraction.

## 5. Signing

The updater refuses unsigned updates by default.

* Private key: `uploads/update-signing-key.pem` (git-ignored, never shipped, never committed).
* Public key: `app/updater/keys/update-signing-key.pub` (inside the app, inside the package).
* Algorithm: ECDSA over P-256 with SHA-256, base64 with a `base64:` prefix.
* If a build has **no** bundled public key, every update is refused — including in unsigned mode,
  because that configuration means the build itself is untrustworthy.

Unsigned mode (a checkbox in the Update Center) exists only for builds where you knowingly accept
the risk. It still enforces the SHA-256.

Generate a key pair:

```bash
python - <<'PY'
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
key = ec.generate_private_key(ec.SECP256R1())
open("uploads/update-signing-key.pem","wb").write(key.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption()))
open("app/updater/keys/update-signing-key.pub","wb").write(key.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
PY
```

Store the private key in the repository secret `UPDATE_SIGNING_KEY` for CI, and keep an offline
copy. Losing it means shipping a new public key in a manual release.

## 6. Building a release locally (no publishing)

```powershell
python scripts/build_release.py --version 0.2.0 --mode exe `
    --source-dir dist\ROHAN_DESKTOP_AI --out release-assets
```

It refuses a non-SemVer version and writes the five assets. **It never uploads anything.**

## 7. GitHub Actions

`.github/workflows/windows-release.yml`

| Trigger | Behaviour |
|---|---|
| Pull request | Tests, secret scan, doctor, EXE build, asset build. **No publish.** |
| Push tag `v*.*.*` | The same, then the publish job is eligible |
| Manual dispatch | Build-only unless you tick `publish` |

The key is written to a temp file from the secret, used, and deleted. It is never printed, never
uploaded as an artifact, and never cached. A publish-triggered run now fails closed unless
`UPDATE_SIGNING_KEY` is configured and produces `update-manifest.sig`; unsigned artifacts remain
available only for non-publishing validation builds. Publishing an existing tag/version is refused;
bump `app/version.py` and create a new tag instead.

**Publishing a tag** creates the GitHub Release automatically, so users can download a
ready-to-run Windows build from the Releases page:

```powershell
git tag v0.2.0
git push origin v0.2.0     # triggers build -> validate -> publish
```

The publish job attaches only an explicit allowlist of assets (the ZIP, its `.sha256`, the
manifest, the signature, and the release notes), refuses to overwrite an existing release, and
verifies the download URL responds before finishing. For a manual run without publishing, use
**Actions → Windows Release → Run workflow** and leave `publish` unticked.

To publish assets that were built locally instead:

```powershell
gh release create v0.2.0 release-assets/* --title "ROHAN DESKTOP AI 0.2.0" --notes-file release-assets/RELEASE_NOTES.md
```

## 8. Immutable releases (recommended)

GitHub can make a published release's tag and assets immutable. Enable it so a published release
cannot be re-pointed or have its assets swapped — the strongest guarantee that what the app
verifies today is still what it verified tomorrow.

1. Repository → **Settings** → **General** → *Releases* → enable **Immutable releases**.
2. Optionally add a ruleset on tags matching `v*.*.*` to block tag deletion or force-push.
3. Publish releases only through the workflow, so the protected path is the only path.

With immutable releases on, a compromised account cannot silently replace the ZIP under an
existing tag. Combined with the manifest signature, that closes both the substitution and the
replay path.

## 9. Source mode vs EXE mode

| | Source mode (Python from the project folder) | EXE mode (PyInstaller build) |
|---|---|---|
| Detection | `sys.frozen` absent | `sys.frozen` present |
| What is replaced | `app/`, `docs/`, `scripts/`, entry points, requirements, spec | `ROHAN_DESKTOP_AI.exe`, `_internal/` |
| `.venv` | Untouched | Not applicable |
| User data | Untouched | Untouched (lives in `%LOCALAPPDATA%`) |
| Restart | Self-restart recommended | Helper swaps files after exit, then relaunches |
| Helper | Not needed | `ROHAN_UPDATE_HELPER.exe` (or `helper.py`) |
| Failure | Files restored from the rollback copy | Helper restores `.update-previous` |

A release declares its mode. Installing an `exe` package into a source install (or the reverse) is
refused with `mode_mismatch` rather than half-applied.

## 10. Recovery

| Symptom | What to do |
|---|---|
| "Signature verification failed" | Do not proceed. The release is not from the project's key. |
| "Package SHA-256 mismatch" | Re-download; a proxy or disk error changed the bytes. |
| "This update requires version X" | Install the intermediate release first. |
| "mode_mismatch" | Pick the release asset built for your mode. |
| Update applied but the app fails to start | Restore the newest `pre-update-*.zip` from `…\database\backups\` via **History & Settings → Restore**. |
| Rate limited | Wait an hour; conditional requests will resume automatically. |

## 11. Current limitations

* No delta/incremental updates — the full package is downloaded (~1 MB source, tens of MB EXE).
* No silent background restart: the user launches the new version explicitly.
* The EXE helper path has **never run on Windows** in this workspace. It is unit-tested with
  simulated folders only. Treat EXE updates as untested until the Windows checklist records a
  real upgrade.
* Linux/macOS builds are out of scope for the updater; the release naming is Windows x64.
