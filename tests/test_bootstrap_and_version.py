"""Bootstrap script safety, version consistency, and repository configuration."""
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = ROOT / "scripts" / "bootstrap_update.ps1"
VERSION_CHECK = ROOT / "scripts" / "check_version_consistency.py"


def test_bootstrap_script_exists_and_supports_whatif():
    text = BOOTSTRAP.read_text(encoding="utf-8")
    assert "SupportsShouldProcess" in text
    assert "$WhatIfPreference" in text


def test_bootstrap_protects_the_venv_and_user_data():
    text = BOOTSTRAP.read_text(encoding="utf-8")
    for protected in (".venv", "venv", "user-data", "uploads"):
        assert protected in text
    assert "$ProtectedDirs" in text


def test_bootstrap_backs_up_the_database_before_copying():
    text = BOOTSTRAP.read_text(encoding="utf-8")
    backup_at = text.index("Compress-Archive")
    copy_at = text.index("4. Copy program files")
    assert backup_at < copy_at, "a backup must be taken before any file is copied"


def test_bootstrap_refuses_to_run_over_a_database_only_change():
    text = BOOTSTRAP.read_text(encoding="utf-8")
    assert "Stopping before any file is written" in text


def test_bootstrap_skips_secret_and_data_suffixes():
    text = BOOTSTRAP.read_text(encoding="utf-8")
    for suffix in ("*.db", "*.pem", "*.key", "*.log", "*.sqlite", ".env"):
        assert suffix in text


def test_bootstrap_never_mentions_a_credential_operation():
    text = BOOTSTRAP.read_text(encoding="utf-8").lower()
    for forbidden in ("keyring", "set_password", "credential_manager", "reg add"):
        assert forbidden not in text


def test_bootstrap_verifies_after_copying():
    text = BOOTSTRAP.read_text(encoding="utf-8")
    assert "5. Verify the result" in text
    assert ".venv disappeared" in text


def test_version_checker_reports_the_single_source_of_truth():
    result = subprocess.run([sys.executable, str(VERSION_CHECK), "--json"],
                            cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout
    import json
    report = json.loads(result.stdout)
    assert report["app_version_valid_semver"]
    assert report["imported_version_matches"]
    assert report["problems"] == []
    assert report["checks"]["expected_tag"] == f"v{report['app_version']}"
    assert report["app_version"] in report["checks"]["expected_asset_name"]
    assert report["checks"]["installer_version"] == report["app_version"]
    assert report["checks"]["package_init_version"] == report["app_version"]


def test_version_checker_rejects_a_mismatched_tag():
    result = subprocess.run([sys.executable, str(VERSION_CHECK), "--tag", "v9.9.9"],
                            cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 1
    assert "does not match" in result.stdout


def test_version_checker_accepts_the_correct_tag():
    import json
    report = json.loads(subprocess.run(
        [sys.executable, str(VERSION_CHECK), "--json"], cwd=ROOT,
        capture_output=True, text=True, timeout=60).stdout)
    tag = report["checks"]["expected_tag"]
    result = subprocess.run([sys.executable, str(VERSION_CHECK), "--tag", tag],
                            cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout


def test_app_version_is_the_single_literal_definition():
    """No other module may define APP_VERSION; everything imports app.version."""
    offenders = []
    for path in list((ROOT / "app").rglob("*.py")) + list((ROOT / "scripts").rglob("*.py")):
        if path.name == "version.py" and path.parent.name == "app":
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r'^APP_VERSION\s*=', text, re.MULTILINE):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"duplicate version definitions: {offenders}"


def test_no_hardcoded_release_version_in_the_workflow():
    text = (ROOT / ".github" / "workflows" / "windows-release.yml").read_text(encoding="utf-8")
    version_block = text[text.index("      version:"):text.index("      publish:")]
    assert 'default: ""' in version_block, \
        "the workflow must not hard-code a version default; it is read from app/version.py"


def test_workflow_validates_the_tag_against_the_file():
    text = (ROOT / ".github" / "workflows" / "windows-release.yml").read_text(encoding="utf-8")
    assert "check_version_consistency.py" in text
    assert "--tag" in text
    assert "does not match app/version.py" in text


def test_docs_exist_for_bootstrap_and_updates():
    assert (ROOT / "docs" / "BOOTSTRAP.md").is_file()
    assert (ROOT / "docs" / "UPDATES.md").is_file()


def test_readme_points_at_the_bootstrap_guide():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "BOOTSTRAP.md" in text or "bootstrap" in text.lower()
