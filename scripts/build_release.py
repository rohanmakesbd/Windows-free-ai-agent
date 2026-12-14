"""Build the release assets GitHub Releases will serve. Never publishes anything.

Given a built Windows application folder (or a source tree), this produces exactly the five
assets the updater expects in one release:

    ROHAN_DESKTOP_AI-<version>-windows-x64.zip   the application package
    update-manifest.json                          what to install, and its SHA-256
    update-manifest.sig                           detached signature over the manifest
    ROHAN_DESKTOP_AI-<version>-windows-x64.zip.sha256
    RELEASE_NOTES.md

The signing key comes from ``uploads/update-signing-key.pem`` (git-ignored) or the path given by
``--key``. Without a key the manifest is written unsigned and the command exits non-zero, because
an unsigned release cannot be installed by default.

Usage:
    python scripts/build_release.py --version 0.2.0 --mode source --source-dir .
    python scripts/build_release.py --version 0.2.0 --mode exe \
        --source-dir dist/ROHAN_DESKTOP_AI --notes CHANGELOG.md
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import version as version_mod  # noqa: E402
from app.updater import manifest as manifest_mod  # noqa: E402

DEFAULT_KEY = ROOT / "uploads" / "update-signing-key.pem"
PACKAGE_NAME = "ROHAN_DESKTOP_AI-{version}-windows-x64.zip"
SKIP_PARTS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
              "user-data", "handoff", "uploads", "dist", "build", "validation-reports",
              ".update-rollback", "updates", "node_modules"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".db", ".sqlite", ".sqlite3", ".log", ".pem", ".key",
                 ".pfx", ".p12", ".part", ".tmp"}
SKIP_NAMES = {".env", "portable.txt", "credentials.json", "secrets.json",
              "server-access-token", "update-cache.json", "pending.json"}
# Source mode ships only what the running application needs.
SOURCE_INCLUDE = ("app", "docs", "scripts", "assets", "main.py", "README.md", "PROGRESS.md",
                  "CHANGELOG.md", "requirements.txt", "requirements-optional-windows.txt",
                  "requirements-optional-voice.txt", "rohan_desktop_ai.spec", "LICENSE")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def select_files(source_dir: Path, mode: str) -> list[Path]:
    """Collect the files that belong in a package, never user data or secrets."""
    source_dir = source_dir.resolve()
    chosen: list[Path] = []
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(source_dir)
        if any(part in SKIP_PARTS for part in relative.parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIXES or path.name in SKIP_NAMES:
            continue
        if mode == "source":
            first = relative.parts[0]
            if first not in SOURCE_INCLUDE and relative.name not in SOURCE_INCLUDE:
                continue
        chosen.append(path)
    return chosen


def build_package(source_dir: Path, mode: str, out_path: Path, version: str) -> tuple[Path, dict]:
    files = select_files(source_dir, mode)
    if not files:
        raise SystemExit(f"No files selected from {source_dir}. Wrong --source-dir?")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    hashes = {}
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            relative = path.relative_to(source_dir.resolve()).as_posix()
            info = zipfile.ZipInfo(relative, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            data = path.read_bytes()
            archive.writestr(info, data)
            hashes[relative] = hashlib.sha256(data).hexdigest()
    print(f"  package: {out_path.name} ({out_path.stat().st_size:,} bytes, {len(files)} files)")
    return out_path, hashes


def write_assets(package: Path, version: str, mode: str, repository: str,
                 notes_text: str, key_path: Path | None, out_dir: Path,
                 min_version: str) -> int:
    digest = sha256_file(package)
    manifest = manifest_mod.UpdateManifest.from_dict({
        "schema": manifest_mod.MANIFEST_SCHEMA,
        "version": version,
        "mode": mode,
        "package": package.name,
        "package_size": package.stat().st_size,
        "package_sha256": digest,
        "notes": notes_text.strip()[:20000],
        "published_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "min_version": min_version,
        "repository": repository,
        "tag": f"v{version}",
        "files": {},
    })
    manifest_path = out_dir / "update-manifest.json"
    manifest_path.write_text(json.dumps(manifest.to_dict(), indent=2, sort_keys=True),
                             encoding="utf-8")
    print(f"  manifest: {manifest_path.name}")

    (out_dir / f"{package.name}.sha256").write_text(f"{digest}  {package.name}\n",
                                                    encoding="utf-8")
    (out_dir / "RELEASE_NOTES.md").write_text(notes_text.strip() + "\n", encoding="utf-8")
    print("  checksum + release notes written")

    if key_path is None or not Path(key_path).is_file():
        print("\n  WARNING: no signing key found; the manifest is UNSIGNED.")
        print("  An unsigned release cannot be installed unless a user explicitly enables it.")
        return 1
    signature = manifest_mod.sign_manifest(manifest, Path(key_path).read_bytes())
    (out_dir / "update-manifest.sig").write_text(signature + "\n", encoding="utf-8")
    print(f"  signature: update-manifest.sig (key {Path(key_path).name})")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build signed release assets (no publishing).")
    parser.add_argument("--version", required=True, help="Semantic version, e.g. 0.2.0")
    parser.add_argument("--mode", choices=("source", "exe"), default="source")
    parser.add_argument("--source-dir", default=".", help="Tree or built app folder to package")
    parser.add_argument("--out", default="release-assets")
    parser.add_argument("--key", default=str(DEFAULT_KEY))
    parser.add_argument("--notes", default="", help="Path to a Markdown notes file")
    parser.add_argument("--notes-text", default="", help="Inline release notes")
    parser.add_argument("--min-version", default="", help="Oldest version that may update")
    parser.add_argument("--repository", default="")
    parser.add_argument("--allow-unsigned", action="store_true")
    args = parser.parse_args(argv)

    version = version_mod.normalise_tag(args.version)
    if version_mod.try_parse(version) is None:
        raise SystemExit(f"--version must be semantic, got {args.version!r}")
    source_dir = Path(args.source_dir)
    if not source_dir.is_dir():
        raise SystemExit(f"--source-dir not found: {source_dir}")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.notes:
        notes_text = Path(args.notes).read_text(encoding="utf-8")
    elif args.notes_text:
        notes_text = args.notes_text
    else:
        notes_text = f"# ROHAN DESKTOP AI {version}\n\nBuilt {datetime.now(timezone.utc):%Y-%m-%d}."

    repository = args.repository
    if not repository:
        from app.updater.github import detect_repository
        owner, name = detect_repository()
        repository = f"{owner}/{name}"

    print(f"Building release assets for {version} ({args.mode} mode)")
    package_path = out_dir / PACKAGE_NAME.format(version=version)
    package, _hashes = build_package(source_dir, args.mode, package_path, version)
    key_path = Path(args.key) if args.key else None
    code = write_assets(package, version, args.mode, repository, notes_text, key_path,
                        out_dir, args.min_version)
    print(f"\nAssets in {out_dir}:")
    for item in sorted(out_dir.iterdir()):
        print(f"  {item.name}  ({item.stat().st_size:,} bytes)")
    print("\nNothing was uploaded. Publish these assets to a GitHub Release when you decide to.")
    if code and not args.allow_unsigned:
        return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
