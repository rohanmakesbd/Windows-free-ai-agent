"""Release automation and tooling must be safe: no accidental publish, no key leakage."""
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "windows-release.yml"


@pytest.fixture(scope="module")
def workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture
def signing_key(tmp_path):
    """Generate a throwaway EC P-256 keypair so the signing-dependent release tests run

    without depending on the repository secret ``UPDATE_SIGNING_KEY`` (which is only
    present in tag-push / publish runs, never in plain pull-request CI). The private
    key is written to a temp file and handed to ``build_release.py`` via ``--key``;
    the matching public key is returned for signature verification.
    """
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    key_path = tmp_path / "test-signing-key.pem"
    key_path.write_bytes(private_pem)
    return key_path, public_pem


def test_workflow_file_exists_and_parses(workflow):
    assert isinstance(workflow, dict)
    assert "jobs" in workflow


def test_publishing_requires_a_tag_or_an_explicit_dispatch(workflow):
    condition = workflow["jobs"]["publish"]["if"]
    assert "refs/tags/v" in condition
    assert "workflow_dispatch" in condition


def test_pull_requests_can_build_but_never_publish(workflow):
    triggers = workflow.get("on") or workflow.get(True)
    assert "pull_request" in triggers
    publish_if = workflow["jobs"]["publish"]["if"]
    assert "pull_request" not in publish_if


def test_build_runs_the_required_validation_sequence(workflow):
    steps = workflow["jobs"]["build"]["steps"]
    names = [step.get("name", "") for step in steps]
    joined = " | ".join(names).lower()
    for required in ("dependencies", "tests", "secret scan", "doctor",
                     "spec validation", "build the application", "validate the built package",
                     "build release assets", "verify the generated assets", "upload"):
        assert required in joined, f"missing workflow step: {required}"


def test_tests_run_before_the_build(workflow):
    names = [step.get("name", "").lower() for step in workflow["jobs"]["build"]["steps"]]
    assert names.index(next(n for n in names if "tests" in n)) < \
        names.index(next(n for n in names if "build the application" in n))


def test_secret_scan_and_doctor_precede_packaging(workflow):
    names = [step.get("name", "").lower() for step in workflow["jobs"]["build"]["steps"]]
    build_at = names.index(next(n for n in names if "build the application" in n))
    assert names.index(next(n for n in names if "secret scan" in n)) < build_at
    assert names.index(next(n for n in names if "doctor" in n)) < build_at


def test_publish_job_creates_a_downloadable_release(workflow):
    """A user must be able to download a ready-to-run build from the Releases page."""
    names = [step.get("name", "") for step in workflow["jobs"]["publish"]["steps"]]
    assert any("Publish the GitHub Release" in n for n in names)
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "gh release create" in text
    assert "windows-x64.zip" in text
    assert "--latest" in text


def test_publish_job_publishes_only_explicit_assets(workflow):
    """A stray file must never be attached to a public release."""
    text = WORKFLOW.read_text(encoding="utf-8")
    publish = text[text.index("Publish the GitHub Release"):]
    assert "$files" in publish
    assert "RELEASE_NOTES.md" in publish
    assert "update-manifest.json" in publish


def test_publish_job_refuses_to_overwrite_an_existing_release(workflow):
    names = [step.get("name", "") for step in workflow["jobs"]["publish"]["steps"]]
    assert any("Guard against re-publishing" in n for n in names)
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "gh api" in text
    assert "already exists" in text
    assert "Refuse to rebuild an already-published version" in text
    assert "Require the updater signing secret before publishing" in text


def test_release_publish_requires_a_signed_update_manifest(workflow):
    steps = workflow["jobs"]["build"]["steps"]
    assets = next(step for step in steps if step.get("name") == "Build release assets")
    verify = next(step for step in steps if step.get("name") == "Verify the generated assets")
    assert "PUBLISH_REQUESTED" in assets.get("env", {})
    assert "Cannot publish an unsigned updater release" in assets["run"]
    assert "PUBLISH_REQUESTED" in verify.get("env", {})
    assert "update-manifest.sig" in verify["run"]
    assert "unsigned releases are refused" in verify["run"]
    assert "verify_release_signature.py" in verify["run"]


def test_app_checks_for_updates_after_startup_without_auto_install():
    source = (ROOT / "app" / "ui" / "main_window.py").read_text(encoding="utf-8")
    assert "QTimer.singleShot(2500, window.check_updates_on_startup)" in source
    assert "def check_updates_on_startup(self)" in source
    assert "def update_check_completed(self,result,automatic=False)" in source
    assert "self.start_update_check(automatic=True)" in source
    # Updates are only installed from the explicit Update Now UI action.
    assert "self.install_update()" not in source[source.index("def update_check_completed"):source.index("def update_failed")]


def test_publish_job_tells_gh_which_repository_to_use(workflow):
    """The publish job has no checkout, so `gh release` cannot read the repository from git.

    Without GH_REPO it stops with "fatal: not a git repository" and no release is created.
    """
    job = workflow["jobs"]["publish"]
    gh_steps = [step for step in job["steps"] if "gh release" in step.get("run", "")]
    assert gh_steps
    for step in gh_steps:
        env = {**job.get("env", {}), **step.get("env", {})}
        assert env.get("GH_REPO") == "${{ github.repository }}", step["name"]


def test_publish_job_verifies_the_download_works(workflow):
    names = [step.get("name", "") for step in workflow["jobs"]["publish"]["steps"]]
    assert any("Confirm the download is reachable" in n for n in names)


def test_workflow_never_echoes_the_signing_key(workflow):
    text = WORKFLOW.read_text(encoding="utf-8")
    # The secret may be written to a file and passed as a path, but never printed or uploaded.
    assert not re.search(r"Write-Host[^\n]*UPDATE_SIGNING_KEY\s*\}\}", text)
    for step in workflow["jobs"]["build"]["steps"]:
        run = step.get("run", "")
        if "UPDATE_SIGNING_KEY" in run:
            assert "Write-Host" not in run.split("UPDATE_SIGNING_KEY")[0][-200:]


def test_workflow_removes_the_temporary_key_file(workflow):
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "Remove-Item $keyPath" in text


def test_workflow_uses_minimal_permissions(workflow):
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["publish"]["permissions"] == {"contents": "write"}


def test_workflow_does_not_upload_the_key_as_an_artifact(workflow):
    text = WORKFLOW.read_text(encoding="utf-8")
    upload_block = text[text.index("upload-artifact"):]
    assert "signing-key" not in upload_block.split("retention-days")[0]


def test_build_release_script_refuses_a_bad_version():
    result = subprocess.run(
        [sys.executable, "scripts/build_release.py", "--version", "not-a-version",
         "--out", tempfile.mkdtemp()],
        cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert result.returncode != 0
    assert "semantic" in (result.stdout + result.stderr).lower()


def test_build_release_produces_the_full_asset_set(tmp_path, signing_key):
    result = subprocess.run(
        [sys.executable, "scripts/build_release.py", "--version", "0.9.9",
         "--mode", "source", "--out", str(tmp_path),
         "--notes-text", "Test notes", "--key", str(signing_key[0])],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    names = {path.name for path in tmp_path.iterdir()}
    assert "update-manifest.json" in names
    assert "update-manifest.sig" in names
    assert "RELEASE_NOTES.md" in names
    package = next(n for n in names if n.endswith("windows-x64.zip"))
    assert f"{package}.sha256" in names
    manifest = json.loads((tmp_path / "update-manifest.json").read_text())
    assert manifest["version"] == "0.9.9"
    assert manifest["mode"] == "source"
    assert manifest["package"] == package


def test_release_package_excludes_user_data_and_the_venv(tmp_path, signing_key):
    subprocess.run([sys.executable, "scripts/build_release.py", "--version", "0.9.8",
                    "--mode", "source", "--out", str(tmp_path), "--key", str(signing_key[0])],
                   cwd=ROOT, capture_output=True, text=True, timeout=120, check=True)
    package = next(tmp_path.glob("*windows-x64.zip"))
    with zipfile.ZipFile(package) as archive:
        names = archive.namelist()
    for forbidden in (".venv/", "user-data/", "uploads/", "handoff/", "__pycache__/",
                      "app.db", ".env", ".pem"):
        assert not any(forbidden in name for name in names), f"{forbidden} leaked into the package"


def test_release_package_stages_and_verifies(tmp_path, signing_key):
    key_path, public_pem = signing_key
    subprocess.run([sys.executable, "scripts/build_release.py", "--version", "0.9.7",
                    "--mode", "source", "--out", str(tmp_path), "--key", str(key_path)],
                   cwd=ROOT, capture_output=True, text=True, timeout=120, check=True)
    from app.updater import manifest as M
    from app.updater.staging import inspect_archive
    manifest = M.UpdateManifest.from_dict(
        json.loads((tmp_path / "update-manifest.json").read_text()))
    signature = (tmp_path / "update-manifest.sig").read_text().strip()
    package = tmp_path / manifest.package
    # Verify against the key that actually signed the manifest (a throwaway test key),
    # so the check exercises the full sign -> stage -> verify pipeline without needing
    # the production signing secret.
    M.verify_manifest_signature(manifest, signature, public_pem)
    manifest.verify_package(package)
    assert inspect_archive(package)


def test_release_signature_verifier_checks_the_shipped_public_key(tmp_path, signing_key):
    from app.updater.manifest import UpdateManifest, sign_manifest
    from scripts.verify_release_signature import verify_assets

    key_path, public_pem = signing_key
    manifest = UpdateManifest(
        schema=1, version="0.9.5", mode="source", package="app.zip",
        package_size=1, package_sha256="0" * 64,
    )
    manifest_path = tmp_path / "update-manifest.json"
    signature_path = tmp_path / "update-manifest.sig"
    public_key_path = tmp_path / "update-signing-key.pub"
    manifest_path.write_text(json.dumps(manifest.to_dict()), encoding="utf-8")
    signature_path.write_text(sign_manifest(manifest, key_path.read_bytes()), encoding="utf-8")
    public_key_path.write_bytes(public_pem)

    verify_assets(manifest_path, signature_path, public_key_path)
    wrong_key = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    public_key_path.write_bytes(wrong_key)
    with pytest.raises(ValueError, match="Signature verification failed"):
        verify_assets(manifest_path, signature_path, public_key_path)


def test_unsigned_build_is_flagged_and_fails(tmp_path):
    result = subprocess.run(
        [sys.executable, "scripts/build_release.py", "--version", "0.9.6",
         "--mode", "source", "--out", str(tmp_path), "--key", str(tmp_path / "absent.pem")],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert result.returncode != 0
    assert "UNSIGNED" in result.stdout


def test_private_signing_key_is_git_ignored():
    result = subprocess.run(["git", "check-ignore", "uploads/update-signing-key.pem"],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, "the private signing key must never be committable"
    assert "uploads" in result.stdout


def test_only_the_public_key_is_tracked_candidate():
    pub = ROOT / "app" / "updater" / "keys" / "update-signing-key.pub"
    assert pub.is_file()
    result = subprocess.run(["git", "check-ignore", str(pub.relative_to(ROOT))],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode != 0, "the public key must be committable"


def test_update_center_is_reachable_from_the_navigation():
    source = (ROOT / "app" / "ui" / "main_window.py").read_text(encoding="utf-8")
    assert '"Update Center"' in source
    assert "def update_center" in source


def test_updater_never_opens_a_browser_or_webview():
    for path in (ROOT / "app" / "updater").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for forbidden in ("webbrowser", "QDesktopServices", "QWebEngineView",
                          "subprocess.Popen([\"start\"", "ShellExecute"):
            assert forbidden not in text, f"{forbidden} in {path.name}"


def test_updater_requests_only_https_urls():
    for path in (ROOT / "app" / "updater").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "http://api.github.com" not in text
        assert "http://github.com" not in text
