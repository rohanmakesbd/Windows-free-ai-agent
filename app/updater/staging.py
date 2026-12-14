"""Stage a verified update package on disk, safely, without touching the live install.

This is the most security-sensitive part of the update system, so the rules are explicit:

* The ZIP is inspected *before* anything is extracted. Members with absolute paths, ``..``
  segments, drive letters, symlinks, or entries outside the package allowlist are rejected.
* Everything is extracted under one staging root, and every joined path is resolved and
  re-checked against that root, so ``../`` tricks cannot escape.
* Local data is never staged: no database, logs, cache, browser profile, or key material may
  appear in an update package.
* The staged tree is self-describing (``staged.json``) so the helper re-verifies it before use.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from app.updater.manifest import UpdateManifest, sha256_bytes, sha256_file

STAGING_SCHEMA = 1
MAX_MEMBERS = 20000
MAX_UNCOMPRESSED = 1024 * 1024 * 1024
MAX_RATIO = 200

_FORBIDDEN_FRAGMENTS = (
    ".git/", ".env", "app.db", ".sqlite", "credentials", "browser_profiles/",
    "voice_models/", "/logs/", "/cache/", "node_modules/", "__pycache__/",
)
_FORBIDDEN_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".db-wal", ".db-shm")
_ALLOWED_ROOTS = (
    "main.py", "app/", "requirements.txt", "requirements-optional-windows.txt",
    "requirements-optional-voice.txt", "README.md", "PROGRESS.md", "docs/", "assets/",
    "rohan_desktop_ai.spec", "scripts/", "LICENSE", "CHANGELOG.md",
    "ROHAN_DESKTOP_AI.exe", "_internal/",
)
# Normalised once so the membership test is case-insensitive, like Windows itself.
_ALLOWED_ROOTS_LOWER = tuple(root.lower() for root in _ALLOWED_ROOTS)


class StagingError(RuntimeError):
    """The package is unsafe or could not be staged. Installation is refused."""


def inspect_archive(archive_path: Path) -> list[str]:
    """Return member names after proving the archive is safe to extract. Raises StagingError."""
    path = Path(archive_path)
    if not path.is_file():
        raise StagingError("Update package is missing.")
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if not infos:
                raise StagingError("Update package is empty.")
            if len(infos) > MAX_MEMBERS:
                raise StagingError(f"Update package has too many files ({len(infos)}).")
            total = sum(info.file_size for info in infos)
            if total > MAX_UNCOMPRESSED:
                raise StagingError("Update package expands beyond the safety limit.")
            compressed = sum(info.compress_size for info in infos) or 1
            if total / compressed > MAX_RATIO:
                raise StagingError("Update package looks like a decompression bomb.")
            names = []
            for info in infos:
                name = info.filename.replace("\\", "/")
                _validate_member(name, info)
                names.append(name)
            if not names:
                raise StagingError("Update package has no usable files.")
            return names
    except zipfile.BadZipFile:
        raise StagingError("Update package is not a valid ZIP archive.") from None
    except OSError as exc:
        raise StagingError(f"Could not read the update package ({type(exc).__name__}).") from None


def _validate_member(name: str, info: zipfile.ZipInfo) -> None:
    if not name or name.startswith("/"):
        raise StagingError(f"Absolute path in package: {name!r}")
    if any(segment == ".." for segment in name.split("/")):
        raise StagingError(f"Unsafe path in package: {name!r}")
    if ":" in name.split("/")[0]:
        raise StagingError(f"Drive-qualified path in package: {name!r}")
    mode = info.external_attr >> 16
    if mode and stat.S_ISLNK(mode):
        raise StagingError(f"Symbolic link in package: {name!r}")
    lowered = name.lower()
    if lowered.endswith("/"):
        return
    if lowered.endswith(_FORBIDDEN_SUFFIXES):
        raise StagingError(f"Secret or key material in package: {name!r}")
    for fragment in _FORBIDDEN_FRAGMENTS:
        if fragment in "/" + lowered:
            raise StagingError(f"Local data or build residue in package: {name!r}")
    if not lowered.startswith(_ALLOWED_ROOTS_LOWER):
        raise StagingError(f"Unexpected top-level entry in package: {name!r}")


@dataclass
class StagedUpdate:
    root: Path
    version: str
    mode: str
    package_sha256: str
    files: dict = field(default_factory=dict)

    @property
    def marker(self) -> Path:
        return self.root.parent / "staged.json"

    def write_marker(self, extra: dict | None = None) -> Path:
        payload = {
            "schema": STAGING_SCHEMA,
            "version": self.version,
            "mode": self.mode,
            "package_sha256": self.package_sha256,
            "files": dict(sorted(self.files.items())),
        }
        payload.update(extra or {})
        self.marker.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return self.marker


def staging_root(data_root: Path) -> Path:
    root = Path(data_root) / "updates"
    root.mkdir(parents=True, exist_ok=True)
    return root


def stage_package(archive_path: Path, manifest: UpdateManifest, data_root: Path,
                  signature_text: str = "", allow_unsigned: bool = False) -> StagedUpdate:
    """Extract a verified package into a fresh staging folder and hash what landed."""
    inspect_archive(archive_path)
    root = staging_root(data_root) / f"stage-{manifest.version}"
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    payload_root = root / "payload"
    payload_root.mkdir(parents=True, exist_ok=True)
    resolved_root = payload_root.resolve()
    files: dict[str, str] = {}
    try:
        with zipfile.ZipFile(archive_path) as archive:
            for info in archive.infolist():
                name = info.filename.replace("\\", "/")
                if name.endswith("/"):
                    continue
                _validate_member(name, info)
                target = (payload_root / name).resolve()
                if not str(target).startswith(str(resolved_root) + os.sep):
                    raise StagingError(f"Member escapes the staging folder: {name!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, target.open("wb") as sink:
                    shutil.copyfileobj(source, sink)
                files[name] = sha256_file(target)
    except (OSError, zipfile.BadZipFile) as exc:
        shutil.rmtree(root, ignore_errors=True)
        raise StagingError(f"Could not stage the update ({type(exc).__name__}).") from None

    if not files:
        shutil.rmtree(root, ignore_errors=True)
        raise StagingError("Update package contained no files to install.")

    if manifest.files:
        for name, expected in manifest.files.items():
            actual = files.get(name)
            if actual is None:
                shutil.rmtree(root, ignore_errors=True)
                raise StagingError(f"Manifest file is missing from the package: {name}")
            if actual.lower() != expected.lower():
                shutil.rmtree(root, ignore_errors=True)
                raise StagingError(f"Manifest hash mismatch for {name}")

    staged = StagedUpdate(payload_root, manifest.version, manifest.mode,
                          manifest.package_sha256, files)
    staged.write_marker({
        "allow_unsigned": bool(allow_unsigned),
        "signature_sha256": sha256_bytes((signature_text or "").encode("utf-8")),
        "manifest": manifest.to_dict(),
    })
    return staged


def verify_staged(staged: StagedUpdate) -> None:
    """Re-hash a staged tree. The helper calls this before applying anything."""
    if not staged.marker.is_file():
        raise StagingError("Staging marker is missing; refusing to install.")
    try:
        payload = json.loads(staged.marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise StagingError("Staging marker is unreadable; refusing to install.") from None
    if payload.get("schema") != STAGING_SCHEMA:
        raise StagingError("Staging marker schema is not supported.")
    for name, expected in (payload.get("files") or {}).items():
        target = staged.root / name
        if not target.is_file():
            raise StagingError(f"Staged file disappeared: {name}")
        if sha256_file(target) != expected:
            raise StagingError(f"Staged file was modified after staging: {name}")


def cleanup_staging(data_root: Path, keep_version: str | None = None) -> list[Path]:
    """Remove old staging folders, keeping at most the one named ``keep_version``."""
    removed: list[Path] = []
    root = Path(data_root) / "updates"
    if not root.is_dir():
        return removed
    for folder in sorted(root.glob("stage-*")):
        if keep_version and folder.name == f"stage-{keep_version}":
            continue
        shutil.rmtree(folder, ignore_errors=True)
        removed.append(folder)
    return removed
