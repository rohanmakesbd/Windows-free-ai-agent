"""Build a clean Windows handoff ZIP from the working tree.

    python scripts/build_handoff.py                 # build + checksum + manifest
    python scripts/build_handoff.py --verify        # verify an existing ZIP checksum
    python scripts/build_handoff.py --root . --out handoff

The archive contains source, tests, docs, requirements, build scripts, and the Windows
checklist. It never contains .git, virtual environments, caches, databases, keys, .env files,
logs, user data, or build output. A secret scan runs before packaging and aborts on findings.
Nothing is committed or pushed by this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

def _app_version() -> str:
    """Read APP_VERSION from app/version.py so the archive name can never drift."""
    import re
    text = (Path(__file__).resolve().parents[1] / "app" / "version.py").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("Cannot read APP_VERSION from app/version.py")
    return match.group(1)


VERSION = _app_version()
PREFIX = f"ROHAN_DESKTOP_AI-{VERSION}"
DEFAULT_ZIP = f"{PREFIX}.zip"

INCLUDE_DIRS = ("app", "tests", "docs", "scripts", ".github")
INCLUDE_FILES = (
    "main.py",
    "README.md",
    "PROGRESS.md",
    "requirements.txt",
    "requirements-dev.txt",
    "requirements-optional-windows.txt",
    "requirements-optional-voice.txt",
    "rohan_desktop_ai.spec",
    ".gitignore",
    ".env.example",
    "CHANGELOG.md",
)

EXCLUDE_PARTS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
                 "uploads", ".update-rollback", "validation-reports",
                 ".ruff_cache", "build", "dist", "node_modules", "user-data", "handoff",
                 ".idea", ".vscode", ".arena", ".cache", ".local"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".db", ".sqlite", ".sqlite3", ".log", ".key", ".pem",
                    ".p12", ".pfx", ".tmp", ".zip", ".sha256"}
EXCLUDE_NAMES = {".env", "secrets.json", "credentials.json", "portable.txt",
                 "RELEASE_MANIFEST.json"}


def assert_single_root(members, expected_prefix: str) -> None:
    """Every member must live under exactly one top-level folder.

    A ZIP whose files sit at the root, or under two different roots, makes a user extract it
    into a duplicate nested project. This is checked before the archive is written.
    """
    roots = {name.split("/", 1)[0] for name in members}
    if roots != {expected_prefix}:
        raise SystemExit(
            f"Archive would have {len(roots)} top-level entries {sorted(roots)[:4]}; "
            f"exactly one is required ({expected_prefix}).")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def collect(root: Path):
    selected, skipped = [], []
    for name in INCLUDE_FILES:
        path = root / name
        if path.is_file():
            selected.append(path)
        else:
            skipped.append(name)
    for directory in INCLUDE_DIRS:
        base = root / directory
        if not base.is_dir():
            skipped.append(directory)
            continue
        for path in sorted(base.rglob("*")):
            if path.is_dir():
                continue
            if any(part in EXCLUDE_PARTS for part in path.relative_to(root).parts):
                continue
            if path.suffix.lower() in EXCLUDE_SUFFIXES or path.name in EXCLUDE_NAMES:
                continue
            selected.append(path)
    return selected, skipped


def run_secret_scan(root: Path) -> int:
    scanner = root / "scripts" / "secret_scan.py"
    if not scanner.is_file():
        print("WARNING: secret_scan.py missing; cannot verify the tree.")
        return 1
    result = subprocess.run([sys.executable, str(scanner), "--path", str(root)],
                            capture_output=True, text=True)
    print(result.stdout.strip())
    if result.returncode != 0:
        print("Refusing to package: secret scan reported findings.", file=sys.stderr)
    return result.returncode


def build(root: Path, out_dir: Path) -> Path:
    if run_secret_scan(root) != 0:
        raise SystemExit(1)

    files, skipped = collect(root)
    if not files:
        raise SystemExit("No files selected; refusing to build an empty archive.")

    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / f"{PREFIX}.zip"
    manifest = {
        "name": "ROHAN DESKTOP AI",
        "version": VERSION,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "archive": archive.name,
        "contents": "source, tests, docs, requirements, build scripts, Windows checklist",
        "excluded": sorted(EXCLUDE_PARTS) + sorted(EXCLUDE_SUFFIXES) + sorted(EXCLUDE_NAMES),
        "secret_scan": "clean",
        "files": [],
    }
    # Enforce a single top-level folder before writing anything.
    planned = [f"{PREFIX}/{path.relative_to(root).as_posix()}" for path in files]
    planned.append(f"{PREFIX}/RELEASE_MANIFEST.json")
    assert_single_root(planned, PREFIX)

    # Fixed timestamp for reproducible archives.
    stamp = (2026, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in files:
            arcname = f"{PREFIX}/{path.relative_to(root).as_posix()}"
            info = zipfile.ZipInfo(arcname, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, path.read_bytes())
            manifest["files"].append({
                "path": path.relative_to(root).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            })

    manifest["file_count"] = len(manifest["files"])
    manifest_path = out_dir / "RELEASE_MANIFEST.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Bundle the manifest inside the archive as well, then re-write the outer copy.
    with zipfile.ZipFile(archive, "a", compression=zipfile.ZIP_DEFLATED) as zf:
        info = zipfile.ZipInfo(f"{PREFIX}/RELEASE_MANIFEST.json", date_time=stamp)
        info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(info, json.dumps(manifest, indent=2))

    digest = sha256(archive)
    checksum_file = out_dir / f"{archive.name}.sha256"
    checksum_file.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")

    print(f"Built {archive}")
    print(f"  files:     {manifest['file_count']} (+ manifest)")
    print(f"  size:      {archive.stat().st_size / 1024:.1f} KiB")
    print(f"  sha256:    {digest}")
    print(f"  checksum:  {checksum_file.name}")
    print(f"  manifest:  {manifest_path.name}")
    if skipped:
        print(f"  skipped:   {', '.join(skipped)}")
    return archive


def verify(archive: Path) -> int:
    checksum_file = archive.with_name(archive.name + ".sha256")
    if not checksum_file.is_file():
        print(f"error: missing {checksum_file.name}", file=sys.stderr)
        return 2
    expected = checksum_file.read_text(encoding="utf-8").split()[0]
    actual = sha256(archive)
    ok = expected == actual
    print(f"expected {expected}\nactual   {actual}\n{'OK' if ok else 'MISMATCH'}")
    if not ok:
        return 1
    with zipfile.ZipFile(archive) as zf:
        bad = zf.testzip()
        names = zf.namelist()
    if bad:
        print(f"corrupt member: {bad}", file=sys.stderr)
        return 1
    forbidden = [n for n in names
                 if n.endswith((".db", ".sqlite", ".log", ".pem", ".key"))
                 or "/.git/" in n or "/__pycache__/" in n or "/.venv/" in n]
    print(f"members {len(names)}; forbidden {len(forbidden)}")
    for name in forbidden:
        print(f"  forbidden: {name}")
    return 1 if forbidden else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build or verify the Windows handoff ZIP.")
    parser.add_argument("--root", default=".", help="source tree to package")
    parser.add_argument("--out", default="handoff", help="output directory")
    parser.add_argument("--verify", metavar="ZIP", help="verify an existing archive")
    args = parser.parse_args(argv)

    if args.verify:
        return verify(Path(args.verify))
    build(Path(args.root).resolve(), Path(args.out).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
