# Security

- Never commit API secrets, local databases, user logs, or private data.
- API credentials are stored via `keyring`; there is no plaintext fallback. The backend is inspected at runtime: Windows Credential Manager (WinVault), macOS Keychain, and Linux Secret Service/KWallet are accepted; fail/null/plaintext-file backends are refused and the active backend name is shown in API Manager.
- The isolated browser blocks downloads and file choosers, accepts only credential-free HTTP(S), and never uses the user's default Chrome profile.
- Provider requests disclose prompt and conversation context to that provider. Do not enter sensitive content unless you accept that disclosure.
- Chat responses are not executable commands. AI plans pass a strict allowlist parser, are shown to the user, and each action needs explicit approval before an application-owned handler runs. There is no model-generated code, shell command, or arbitrary Python path.
- Desktop automation is limited to: launching an executable the user added to a local allowlist (no command arguments, `shell=False`), listing/focusing/requesting graceful close of a window the user selected, a fixed shortcut set, a click at the current pointer position, and typing text the user reviewed. Screenshots and window titles stay local.
- Every window action carries the approval-time **HWND + PID + title** as one immutable `WindowIdentity`. The identity is re-checked immediately before the action runs (executor precondition) *and* inside the window layer, so a stale handle, a recycled handle owned by another process, or a retitled window aborts the action before any input is sent. A window action without an approved identity is refused outright.
- Focus is confirmed, not assumed: after `SetForegroundWindow` the app polls `GetForegroundWindow` (bounded) and aborts if the approved window did not become foreground. Clicks and shortcut/typing calls run only while that identity is confirmed foreground; identity is re-verified between typing chunks.
- Closing posts `WM_CLOSE` and then observes the window. The result distinguishes "window gone" from "still open, possibly prompting to save". The app never reports success merely because `PostMessage` returned, and never terminates a process.
- The planner schema rejects unknown tools, non-string tool names, wrong value types, missing or extra fields, and model-supplied HWND/PID/title. The model cannot choose which window to act on; the user selects it.
- Plans can never delete or overwrite files: create/copy/move fail if the destination exists, and move is copy-verify-unlink.
- File helper confines paths to user-selected roots and refuses overwrite; destructive deletion is not implemented. Search reads names only within bounded entry counts, and file contents are not read for metadata actions.
- Browser helper only permits HTTP(S), uses an app-managed profile, and does not automate logins or bypass CAPTCHA/MFA.
- Report security issues privately to the repository maintainer; do not include live credentials in reports.

## Why ECDSA P-256 for update signatures

Alternatives were considered before choosing. The decision is recorded here because "we picked
a curve" is not a security argument.

### The requirement

The updater needs **one** property that TLS and SHA-256 cannot provide: proof that a release was
published by the project, not merely that the bytes arrived intact over a channel. An attacker
who gains access to the GitHub account can replace the ZIP *and* the manifest and recompute every
hash. Only a signature key that lives outside GitHub breaks that attack.

So what matters is: small key, small signature, fast verification, no secret in the client, and a
loud, reliable refusal on failure.

### Options

| Option | Verdict |
|---|---|
| **HTTPS + SHA-256 only** | Rejected. Nothing binds the bytes to the project; account takeover is enough. |
| **RSA-2048/4096** | Rejected. Works, but signatures are 256–512 bytes and packing/verification is slower; no benefit here over ECDSA, and larger manifests. |
| **Ed25519** | Rejected *for this build*, not on strength. It is an excellent signature scheme, but the updater must run on Python 3.11+ on Windows with the **`cryptography`** wheel. Ed25519 support is present, yet it is a narrower compatibility surface on older FIPS-flavoured Windows images, and the project already depends on `cryptography` for other primitives. ECDSA P-256 is the most widely available EC path in that wheel with the fewest platform questions. |
| **TUF (The Update Framework)** | Rejected as *scope*, not as security. TUF is the strongest model — separate root, targets, snapshot, and timestamp roles with key rotation and expiry. Adopting it properly means a key hierarchy, a signed metadata repository, expiry handling, and rotation drills. For a single-maintainer desktop app shipping one artifact, that machinery would be under-used and more likely to be misconfigured, which is worse than a simpler, fully-tested design. TUF is the right upgrade if this ever becomes multi-maintainer or multi-artifact. |
| **ECDSA P-256** | **Chosen.** 256-bit key, 64-byte signature, SHA-256 digest, bundled public key, no platform dependency beyond the existing `cryptography` wheel. |

### What ECDSA does and does not cover

Covered: authenticity of the manifest (therefore of the package it names), and integrity of the
package via the signed SHA-256.

Not covered: **replay**. If an attacker served an *older, genuinely signed* release, the signature
would still verify. That is why the updater independently requires
`target version > installed version` and honours `min_version`. Combined with GitHub's immutable
releases and a tag ruleset, downgrade and rollback attacks are refused.

**Limitations to state plainly:** ECDSA depends on a correct random nonce per signature (the
`cryptography` library handles this); a compromised private key can sign anything, so the key is
kept offline in `uploads/`, git-ignored, and never shipped. P-256 (rather than P-384/P-521) is
chosen for speed and size at a 128-bit security level, which is proportionate to this threat.

### Verification is tested, not asserted

`tests/test_updater_manifest.py` proves each claim: a round-trip verifies, a single changed byte
fails, a different key fails, malformed signatures fail, a missing key fails, a missing public key
refuses everything, and the bundled key is a public key (never a private one).
`tests/test_updater_signature_audit.py` additionally derives the public key **from** the private
key and confirms it matches the embedded one, proving the pair.

## Update system trust model

The updater is the most privileged code path in the application, so its boundaries are explicit.

**What is trusted**

1. The GitHub REST API response, only for *metadata* (which release exists, which asset URLs).
2. The bundled ECDSA public key — shipped inside the application, never fetched.
3. The bytes of the manifest, exactly as downloaded.

**What is not trusted**

| Input | Why it is dangerous | Mitigation |
|---|---|---|
| Release asset bytes | An attacker with release access could swap them | SHA-256 from the signed manifest |
| The manifest itself | Could be rewritten to point at a malicious package | Detached signature over canonical manifest bytes |
| ZIP member names | `../` or absolute paths escape the staging folder | Rejected before extraction, and re-checked per member |
| ZIP contents | Could carry a database, key, or profile | Explicit forbidden-fragment and suffix lists |
| Archive size | Zip bomb | Member count, total size, and compression-ratio ceilings |
| Symlink entries | Could redirect a write outside staging | `S_ISLNK` rejected |
| Any URL | Downgrade to plain HTTP | Every download requires `https://` |
| The redirect chain | Could point anywhere | Only GitHub asset URLs from the API response are used |

**Fail-closed rules**

* No bundled public key → every update refused, even in unsigned mode.
* Signature missing and unsigned mode off → refused before download completes.
* Signature invalid → package deleted, nothing staged.
* Digest mismatch → `*.part` deleted, nothing renamed into place.
* Mode mismatch → refused before staging.
* Any apply-stage exception → previously overwritten files restored from the rollback copy.
* Health check failure → backup restored.

**What the updater cannot do**

* It cannot modify the OS vault; credentials are never read or written by it.
* It cannot delete a user file. It replaces tracked program files and restores on failure.
* It cannot run a package's code before the signature and digest both pass.
* It cannot touch `user-data`, `.venv`, `browser_profiles`, `voice_models`, logs, or caches.

**Residual risks**

* A stolen signing key allows a validly signed malicious update. Mitigate with an offline key,
  immutable releases, and a tag ruleset.
* TOCTOU between staging and applying is closed by re-hashing staged files in the helper, but a
  local attacker who can already write to the data directory is outside this model.
* The EXE helper has not been executed on real Windows; treat that path as unverified.
