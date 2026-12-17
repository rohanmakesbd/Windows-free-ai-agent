"""Choose and write the next release version for the automatic tag workflow.

The decision itself is pure and intentionally independent of GitHub.  The command-line wrapper
looks up published release tags with ``gh api``, discovers the repository from its Git remote (or
an explicit ``--repo``), updates the small set of version-bearing source files, and runs the normal
consistency checker before it returns success.

Examples:
    python scripts/bump_version.py --dry-run
    python scripts/bump_version.py --repo owner/project --root /path/to/checkout
"""
from __future__ import annotations

import argparse
import datetime as _datetime
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Sequence
from urllib.parse import urlparse


_VERSION_RE = re.compile(r"^[vV]?\d+\.\d+\.\d+(?:-[0-9A-Za-z.\-]+)?(?:\+[0-9A-Za-z.\-]+)?$")


def _version_module(root: Path | None = None):
    """Import app.version from the checkout selected by the caller/test."""
    if root is not None and str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from app import version as version_mod
    return version_mod


def _parse(text: str):
    if not isinstance(text, str) or not _VERSION_RE.match(text.strip()):
        return None
    return _version_module().try_parse(text.strip())


def _normalise_tag(tag: str) -> str:
    return str(tag or "").strip().lstrip("vV")


def _patch(version) -> str:
    return f"{version.major}.{version.minor}.{version.patch + 1}"


def decide_next_version(
    current_version: str,
    published_tags: Iterable[str] = (),
    current_tag_exists: bool | None = None,
) -> str:
    """Return the next safe version without inspecting or changing the repository.

    If the current version is equal to or behind the latest published semantic release, a patch
    after the latest release is returned.  The same patch bump is made when the current ``vX.Y.Z``
    tag already exists.  A current version strictly ahead of all published releases is preserved;
    that is how an intentional manual minor or major edit survives the automatic workflow.

    Invalid, draft-like, or non-semantic tag text is ignored.  ``current_tag_exists`` is optional
    for easy unit tests: when omitted, the current tag is considered present if it appears in
    ``published_tags``.
    """
    current = _parse(current_version)
    if current is None:
        raise ValueError(f"Current version is not semantic: {current_version!r}")

    parsed_tags = [parsed for tag in published_tags if (parsed := _parse(_normalise_tag(tag))) is not None]
    latest = max(parsed_tags) if parsed_tags else None
    if current_tag_exists is None:
        current_tag_exists = any(parsed == current for parsed in parsed_tags)

    if current_tag_exists or (latest is not None and current <= latest):
        base = latest if latest is not None and latest >= current else current
        return _patch(base)
    return str(current)


# Small aliases make the decision function easy to find for callers and tests without creating a
# second implementation with subtly different release semantics.
def decide_bump(current_version: str, published_tags: Iterable[str] = (), current_tag_exists: bool | None = None) -> str:
    return decide_next_version(current_version, published_tags, current_tag_exists)


def bump_decision(current_version: str, published_tags: Iterable[str] = (), current_tag_exists: bool | None = None) -> str:
    return decide_next_version(current_version, published_tags, current_tag_exists)


def repository_root(start: Path | None = None) -> Path:
    """Find a checkout containing ``app/version.py`` and ``.git`` where possible."""
    start = (start or Path(__file__).resolve().parent).resolve()
    candidates = [start, *start.parents]
    for candidate in candidates:
        if (candidate / "app" / "version.py").is_file() and (candidate / ".git").exists():
            return candidate
    for candidate in candidates:
        if (candidate / "app" / "version.py").is_file():
            return candidate
    raise FileNotFoundError("Could not discover a repository containing app/version.py")


def _repo_from_remote(remote: str) -> str:
    value = str(remote or "").strip()
    if value.startswith("git@") and ":" in value:
        host, path = value.split(":", 1)
        host = host.split("@", 1)[-1]
    else:
        parsed = urlparse(value if "://" in value else "https://" + value)
        host, path = parsed.hostname or "", parsed.path
    if host.casefold() != "github.com":
        raise ValueError(f"Git remote is not a GitHub repository: {value!r}")
    path = path.strip("/").removesuffix(".git")
    if path.count("/") != 1 or any(not part for part in path.split("/")):
        raise ValueError(f"Could not read owner/repository from Git remote: {value!r}")
    return path


def discover_repository(root: Path, explicit: str = "") -> str:
    """Return ``owner/name`` from an explicit argument or the origin remote, never a constant."""
    if explicit:
        value = explicit.strip().removeprefix("https://github.com/").removeprefix("github.com/")
        value = value.strip("/").removesuffix(".git")
        if value.count("/") != 1 or any(not part for part in value.split("/")):
            raise ValueError("--repo must be GitHub owner/name")
        return value
    result = subprocess.run(
        ["git", "remote", "get-url", "origin"], cwd=root, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RuntimeError("No origin Git remote was found; pass --repo owner/name explicitly")
    return _repo_from_remote(result.stdout)


def github_release_tags(repository: str, root: Path) -> tuple[str, ...]:
    """Read published release tags using GitHub CLI's authenticated REST client."""
    command = [
        "gh", "api", f"repos/{repository}/releases", "--paginate", "--jq", ".[].tag_name"
    ]
    result = subprocess.run(command, cwd=root, capture_output=True, text=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"Could not read GitHub release tags with gh api: {detail[:500]}")
    return tuple(line.strip() for line in result.stdout.splitlines() if line.strip())


def local_tag_exists(root: Path, tag: str) -> bool:
    result = subprocess.run(["git", "tag", "--list", tag], cwd=root, capture_output=True, text=True)
    return result.returncode == 0 and tag in result.stdout.splitlines()


def read_current_version(root: Path) -> str:
    text = (root / "app" / "version.py").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    if not match:
        raise ValueError("app/version.py does not define APP_VERSION")
    if _parse(match.group(1)) is None:
        raise ValueError(f"app/version.py contains a non-semantic version: {match.group(1)!r}")
    return match.group(1)


def _replace_once(path: Path, pattern: str, replacement: str, label: str) -> str:
    text = path.read_text(encoding="utf-8")
    updated, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if count != 1:
        raise ValueError(f"Could not update {label} in {path}")
    return updated


def _changelog_with_entry(path: Path, version: str, today: str) -> str:
    text = path.read_text(encoding="utf-8") if path.is_file() else "# Changelog\n\n"
    if re.search(rf"^## \[{re.escape(version)}\](?:\s|$)", text, re.MULTILINE):
        return text
    entry = (
        f"## [{version}] — {today}\n\n"
        "### Changed\n\n"
        "- Automatic version bump for changes merged to `main`.\n\n"
    )
    marker = re.search(r"^## \[", text, re.MULTILINE)
    return text[:marker.start()] + entry + text[marker.start():] if marker else text.rstrip() + "\n\n" + entry


def _readme_with_version(path: Path, old: str, new: str) -> str:
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8")
    # Keep optional rc/beta suffixes but make the numeric release-candidate reference agree.
    return re.sub(
        rf"(Release candidate\s+[`*]*)(?:{re.escape(old)})([-`*\s])",
        rf"\g<1>{new}\g<2>", text, count=1, flags=re.IGNORECASE
    )


def version_updates(root: Path, old: str, new: str, today: str | None = None) -> dict[Path, str]:
    """Build all file contents that must change; this function performs no writes."""
    today = today or _datetime.date.today().isoformat()
    updates: dict[Path, str] = {}
    version_path = root / "app" / "version.py"
    updates[version_path] = _replace_once(
        version_path, r'^(APP_VERSION\s*=\s*["\'])[^"\']+(["\'])', rf'\g<1>{new}\g<2>', "APP_VERSION"
    )

    init_path = root / "app" / "__init__.py"
    if init_path.is_file() and re.search(r"^__version__\s*=", init_path.read_text(encoding="utf-8"), re.MULTILINE):
        updates[init_path] = _replace_once(
            init_path, r'^(\s*__version__\s*=\s*["\'])[^"\']+(["\'])', rf'\g<1>{new}\g<2>', "__version__"
        )

    installer = root / "installer.iss"
    if installer.is_file():
        updates[installer] = _replace_once(
            installer, r'^(\s*#define\s+AppVersion\s+["\'])[^"\']+(["\'])', rf'\g<1>{new}\g<2>', "installer AppVersion"
        )

    changelog = root / "CHANGELOG.md"
    if changelog.is_file():
        updates[changelog] = _changelog_with_entry(changelog, new, today)

    readme = root / "README.md"
    readme_updated = _readme_with_version(readme, old, new)
    if readme_updated and readme_updated != readme.read_text(encoding="utf-8"):
        updates[readme] = readme_updated
    return updates


def run_consistency_check(root: Path) -> None:
    checker = root / "scripts" / "check_version_consistency.py"
    environment = os.environ.copy()
    environment["ROHAN_REPOSITORY_ROOT"] = str(root)
    result = subprocess.run(
        [sys.executable, str(checker)], cwd=root, env=environment,
        capture_output=True, text=True
    )
    if result.returncode != 0:
        output = (result.stdout + "\n" + result.stderr).strip()
        raise RuntimeError("Version consistency check failed:\n" + output[-4000:])


def apply_updates(updates: dict[Path, str], dry_run: bool = False) -> tuple[Path, ...]:
    changed = tuple(path for path, content in updates.items()
                    if not path.exists() or path.read_text(encoding="utf-8") != content)
    if dry_run:
        return changed
    originals = {path: path.read_text(encoding="utf-8") for path in changed if path.exists()}
    try:
        for path in changed:
            path.write_text(updates[path], encoding="utf-8")
    except Exception:
        for path, content in originals.items():
            path.write_text(content, encoding="utf-8")
        raise
    return changed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Checkout to update; discovered from this script by default")
    parser.add_argument("--repo", default="", help="GitHub owner/name; otherwise read origin")
    parser.add_argument("--dry-run", action="store_true", help="Show the decision without writing files")
    parser.add_argument("--github-output", type=Path, help="Optional GITHUB_OUTPUT-compatible file")
    args = parser.parse_args(argv)

    root = args.root.resolve() if args.root else repository_root()
    _version_module(root)
    current = read_current_version(root)
    repository = discover_repository(root, args.repo)
    published = github_release_tags(repository, root)
    current_tag = f"v{_normalise_tag(current)}"
    next_version = decide_next_version(current, published, local_tag_exists(root, current_tag))
    updates = version_updates(root, current, next_version)
    originals = {
        path: path.read_text(encoding="utf-8")
        for path, content in updates.items()
        if path.exists() and path.read_text(encoding="utf-8") != content
    }
    changed = apply_updates(updates, dry_run=args.dry_run)

    print(f"repository={repository}")
    print(f"current={current}")
    print(f"published_latest={max((_parse(_normalise_tag(tag)) for tag in published if _parse(_normalise_tag(tag))), default=None)}")
    print(f"next={next_version}")
    print("changed=" + (",".join(str(path.relative_to(root)) for path in changed) if changed else "none"))
    if not args.dry_run:
        try:
            run_consistency_check(root)
        except Exception:
            # A failed check must not leave a half-written version set behind.
            for path, content in originals.items():
                path.write_text(content, encoding="utf-8")
            raise
    if args.github_output:
        args.github_output.parent.mkdir(parents=True, exist_ok=True)
        with args.github_output.open("a", encoding="utf-8") as output:
            output.write(f"version={next_version}\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError, FileNotFoundError) as exc:
        print(f"bump_version: {exc}", file=sys.stderr)
        raise SystemExit(1)
