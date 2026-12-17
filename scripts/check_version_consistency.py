"""Verify every place a version appears agrees with ``app/version.py``.

Single source of truth: ``app/version.py`` → ``APP_VERSION``.

Run before building anything, and in CI before a release is created. Exits non-zero on any
mismatch, so a tag can never disagree with the code it labels.

Usage:
    python scripts/check_version_consistency.py                # check the working tree
    python scripts/check_version_consistency.py --tag v0.1.0   # also require the tag to match
    python scripts/check_version_consistency.py --json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("ROHAN_REPOSITORY_ROOT", Path(__file__).resolve().parents[1])).resolve()
sys.path.insert(0, str(ROOT))

from app import version as version_mod  # noqa: E402


def read_app_version() -> str:
    text = (ROOT / "app" / "version.py").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("app/version.py does not define a literal APP_VERSION")
    return match.group(1)


def read_package_init_version() -> str:
    path = ROOT / "app" / "__init__.py"
    if not path.is_file():
        return ""
    match = re.search(r'^__version__\s*=\s*[\"\']([^\"\']+)[\"\']',
                      path.read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1) if match else ""


def read_installer_version() -> str:
    """Read Inno Setup's fallback version; CI supplies the same value explicitly."""
    path = ROOT / "installer.iss"
    if not path.is_file():
        return ""
    match = re.search(r'^\s*#define\s+AppVersion\s+[\"\']([^\"\']+)[\"\']',
                      path.read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1) if match else ""


def read_workflow_versions() -> dict[str, str]:
    """Pull the version strings the release workflow hard-codes or derives."""
    path = ROOT / ".github" / "workflows" / "windows-release.yml"
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8")
    found = {}
    # Anchor on the "version:" input key, so the boolean "publish" default can never match.
    default = re.search(
        r'^\s*version:\s*\n\s*description:\s*"[^"\n]*"\s*\n'
        r'\s*required:\s*\w+\s*\n\s*default:\s*"([^"]*)"',
        text, re.MULTILINE)
    if default and default.group(1).strip():
        found["workflow_dispatch_default"] = default.group(1).strip()
    minimal = re.search(r'"--min-version",\s*"([^"]+)"', text)
    if minimal:
        found["workflow_min_version"] = minimal.group(1)
    return found


def read_readme_version() -> str:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    match = re.search(r"Release candidate `([0-9]+\.[0-9]+\.[0-9]+)", text)
    return match.group(1) if match else ""


def read_doc_versions() -> dict[str, str]:
    results = {}
    for name in ("PROGRESS.md", "docs/UPDATES.md", "docs/INSTALLATION.md"):
        path = ROOT / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        matches = re.findall(r"ROHAN_DESKTOP_AI-(\d+\.\d+\.\d+)-windows-x64", text)
        if matches:
            results[name] = sorted(set(matches))[0]
    return results


def git_tag() -> str:
    result = subprocess.run(["git", "describe", "--tags", "--exact-match"], cwd=ROOT,
                            capture_output=True, text=True)
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def collect(tag_override: str | None = None) -> dict:
    app_version = read_app_version()
    parsed = version_mod.try_parse(app_version)
    report = {
        "app_version": app_version,
        "app_version_valid_semver": parsed is not None,
        "imported_version_matches": version_mod.APP_VERSION == app_version,
        "problems": [],
        "checks": {},
    }
    if parsed is None:
        report["problems"].append(f"app/version.py APP_VERSION is not SemVer: {app_version!r}")
    if not report["imported_version_matches"]:
        report["problems"].append(
            "The imported module version differs from the file on disk "
            f"({version_mod.APP_VERSION} vs {app_version}); the package may be stale.")

    package_init = read_package_init_version()
    report["checks"]["package_init_version"] = package_init
    if package_init and package_init != app_version:
        report["problems"].append(
            f"app/__init__.py says {package_init} but app/version.py says {app_version}")
    elif package_init and version_mod.try_parse(package_init) is None:
        report["problems"].append(f"app/__init__.py version is not SemVer: {package_init!r}")

    installer = read_installer_version()
    report["checks"]["installer_version"] = installer
    if installer and installer != app_version:
        report["problems"].append(
            f"installer.iss fallback AppVersion is {installer} but app/version.py says {app_version}")
    elif installer and version_mod.try_parse(installer) is None:
        report["problems"].append(f"installer.iss AppVersion is not SemVer: {installer!r}")

    workflow = read_workflow_versions()
    report["checks"]["workflow"] = workflow
    for key in ("workflow_dispatch_default", "workflow_min_version"):
        value = workflow.get(key)
        if value and version_mod.try_parse(value) is None:
            report["problems"].append(f"{key} is not SemVer: {value!r}")
    # A hard-coded default in the workflow is exactly how the v0.2.0 / v0.1.0 drift happened.
    if workflow.get("workflow_dispatch_default") and parsed:
        if workflow["workflow_dispatch_default"] != app_version:
            report["problems"].append(
                f"The workflow's manual-dispatch default "
                f"({workflow['workflow_dispatch_default']}) does not match app/version.py "
                f"({app_version})")
    if workflow.get("workflow_min_version"):
        floor = version_mod.parse(workflow["workflow_min_version"])
        if parsed and parsed < floor:
            report["problems"].append(
                f"app version {app_version} is below the workflow min_version "
                f"{workflow['workflow_min_version']}")

    readme = read_readme_version()
    report["checks"]["readme_release_candidate"] = readme
    if readme and readme != app_version:
        report["problems"].append(
            f"README says release candidate {readme} but app/version.py says {app_version}")

    changelog = ROOT / "CHANGELOG.md"
    if changelog.is_file():
        latest = re.search(r"^## \[([0-9.]+)\]", changelog.read_text(encoding="utf-8"),
                           re.MULTILINE)
        if latest:
            report["checks"]["changelog_latest"] = latest.group(1)
            if latest.group(1) != app_version:
                report["problems"].append(
                    f"CHANGELOG.md's newest entry is {latest.group(1)} but app/version.py is "
                    f"{app_version}. Add a changelog entry before releasing.")

    docs = read_doc_versions()
    report["checks"]["docs_package_examples"] = docs
    for name, value in docs.items():
        # Documentation uses illustrative versions; only flag one that claims to BE current.
        if value == app_version:
            continue
        if version_mod.try_parse(value) is None:
            report["problems"].append(f"{name} contains an invalid version: {value!r}")

    tag = (tag_override or "").strip() or git_tag()
    report["checks"]["git_tag"] = tag
    if tag:
        normalised = version_mod.normalise_tag(tag)
        if version_mod.try_parse(normalised) is None:
            report["problems"].append(f"Git tag is not SemVer: {tag!r}")
        elif normalised != app_version:
            report["problems"].append(
                f"Git tag {tag} does not match app/version.py ({app_version}). "
                "Bump app/version.py before tagging.")

    expected_asset = f"ROHAN_DESKTOP_AI-{app_version}-windows-x64.zip"
    report["checks"]["expected_asset_name"] = expected_asset
    report["checks"]["expected_tag"] = f"v{app_version}"
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", default="", help="Require this tag to match app/version.py")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    report = collect(args.tag)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Single source of truth: app/version.py = {report['app_version']}")
        print(f"  expected tag        : {report['checks']['expected_tag']}")
        print(f"  expected asset      : {report['checks']['expected_asset_name']}")
        for key, value in report["checks"].items():
            if isinstance(value, dict):
                for sub_key, sub_value in value.items():
                    print(f"  {sub_key:28}: {sub_value}")
            else:
                print(f"  {key:28}: {value}")
        if report["problems"]:
            print("\nPROBLEMS:")
            for problem in report["problems"]:
                print(f"  - {problem}")
        else:
            print("\nAll version references agree.")
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
