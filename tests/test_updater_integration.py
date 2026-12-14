"""The ten release-audit scenarios, exercised as a real pipeline rather than as units.

Scenario isolation matters: the "ZIP with no .git" test copies the application to a temporary tree
and deletes every VCS directory, so a passing result proves installed mode does not need a clone.
"""
import json
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.updater import backup as B
from app.updater import manifest as M
from app.updater.downloader import AssetDownloader
from app.updater.engine import UpdateEngine
from app.updater.github import GitHubReleaseClient, detect_repository

ROOT = Path(__file__).resolve().parents[1]
EXE = "ROHAN_DESKTOP_AI-0.5.0-windows-x64.zip"


@pytest.fixture()
def keys():
    private = ec.generate_private_key(ec.SECP256R1())
    return (
        private.private_bytes(serialization.Encoding.PEM,
                              serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
        private.public_key().public_bytes(serialization.Encoding.PEM,
                                         serialization.PublicFormat.SubjectPublicKeyInfo),
    )


# ---------------------------------------------------------------------------------------------
# 1 + 2: a ZIP install with no .git must still identify the repository
# ---------------------------------------------------------------------------------------------
def test_repository_fallback_works_in_a_tree_with_no_git(tmp_path, monkeypatch):
    """Copy only the updater package, strip every VCS trace, and detect the repo."""
    clone = tmp_path / "installed"
    (clone / "app").mkdir(parents=True)
    for name in ("__init__.py", "version.py"):
        shutil.copy(ROOT / "app" / name, clone / "app" / name)
    shutil.copytree(ROOT / "app" / "updater", clone / "app" / "updater",
                    ignore=shutil.ignore_patterns("__pycache__"))
    assert not (clone / ".git").exists()

    monkeypatch.delenv("ROHAN_UPDATE_REPO", raising=False)
    result = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, '.');"
         "from app.updater.github import detect_repository;"
         "print(detect_repository())"],
        cwd=clone, capture_output=True, text=True,
        env={**__import__("os").environ, "PYTHONPATH": ""})
    assert result.returncode == 0, result.stderr
    assert "rohanmakesbd" in result.stdout
    assert "Windows-free-ai-agent" in result.stdout


def test_git_remote_is_used_in_a_source_checkout():
    assert detect_repository() == ("rohanmakesbd", "Windows-free-ai-agent")


def test_environment_override_wins_over_git(monkeypatch):
    monkeypatch.setenv("ROHAN_UPDATE_REPO", "someone/fork")
    assert detect_repository() == ("someone", "fork")


def test_frozen_build_ignores_a_hostile_git_remote(tmp_path, monkeypatch):
    """In an installed build a writable .git must never be able to redirect the updater."""
    import app.updater.github as gh
    monkeypatch.setattr(gh, "is_frozen", lambda: True)
    monkeypatch.setattr(gh, "_git_remote_repository", lambda: ("attacker", "evil"))
    monkeypatch.delenv("ROHAN_UPDATE_REPO", raising=False)
    assert gh.detect_repository() == ("rohanmakesbd", "Windows-free-ai-agent")


def test_installed_client_hits_the_configured_api_path(tmp_path):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(404, json={"message": "Not Found"})

    client = GitHubReleaseClient(repo=None, min_interval_seconds=0,
                                 client=httpx.Client(transport=httpx.MockTransport(handler)))
    client.check()
    assert seen and seen[0].endswith(
        "/repos/rohanmakesbd/Windows-free-ai-agent/releases/latest")


# ---------------------------------------------------------------------------------------------
# 3: version mismatch rejection
# ---------------------------------------------------------------------------------------------
def test_an_older_or_equal_manifest_is_refused(tmp_path):
    package = tmp_path / "p.zip"
    package.write_bytes(b"PK\x03\x04 payload")
    for version in ("0.1.0", "0.0.9"):
        manifest = M.UpdateManifest.from_dict({
            "schema": 1, "version": version, "mode": "source", "package": "p.zip",
            "package_size": package.stat().st_size,
            "package_sha256": M.sha256_file(package)})
        with pytest.raises(M.ManifestError, match="not newer"):
            manifest.check_compatibility("0.1.0")


def test_a_manifest_below_min_version_is_refused(tmp_path):
    package = tmp_path / "p.zip"
    package.write_bytes(b"PK\x03\x04 payload")
    manifest = M.UpdateManifest.from_dict({
        "schema": 1, "version": "0.5.0", "mode": "source", "package": "p.zip",
        "package_size": package.stat().st_size,
        "package_sha256": M.sha256_file(package), "min_version": "0.4.0"})
    with pytest.raises(M.ManifestError, match="requires version"):
        manifest.check_compatibility("0.1.0")


# ---------------------------------------------------------------------------------------------
# 4 + 5 + 6: key pair, signed acceptance, invalid rejection
# ---------------------------------------------------------------------------------------------
def build_release(tmp_path, keys, *, sign=True, tamper_after_signing=False,
                  mode="source", version="0.5.0"):
    package = tmp_path / (EXE if mode == "exe" else f"ROHAN_DESKTOP_AI-{version}-windows-x64.zip")
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("app/version.py", f'APP_VERSION = "{version}"\n')
        archive.writestr("app/installed.py", "READY = True\n")
    manifest = M.UpdateManifest.from_dict({
        "schema": 1, "version": version, "mode": mode, "package": package.name,
        "package_size": package.stat().st_size,
        "package_sha256": M.sha256_file(package), "notes": "Integration release",
        "min_version": "0.1.0", "repository": "rohanmakesbd/Windows-free-ai-agent",
        "tag": f"v{version}"})
    signature = M.sign_manifest(manifest, keys[0]) if sign else ""
    if tamper_after_signing:
        # Same bytes length, different content: the signature must notice.
        data = bytearray(package.read_bytes())
        data[-1] ^= 0xFF
        package.write_bytes(bytes(data))
    return package, manifest, signature


def fake_github(package, manifest, signature, *, serve_signature=True, serve_manifest=None):
    payload = serve_manifest or manifest.to_dict()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/releases/latest"):
            assets = [
                {"name": package.name, "size": package.stat().st_size,
                 "browser_download_url": f"https://github.com/x/{package.name}"},
                {"name": "update-manifest.json", "size": 100,
                 "browser_download_url": "https://github.com/x/update-manifest.json"},
            ]
            if serve_signature:
                assets.append({"name": "update-manifest.sig", "size": 100,
                               "browser_download_url": "https://github.com/x/update-manifest.sig"})
            return httpx.Response(200, json={
                "tag_name": f"v{manifest.version}", "name": str(manifest.version),
                "body": manifest.notes, "draft": False, "prerelease": False,
                "published_at": "2026-01-01T00:00:00Z", "assets": assets})
        if url.endswith("update-manifest.json"):
            return httpx.Response(200, text=json.dumps(payload))
        if url.endswith("update-manifest.sig"):
            return httpx.Response(200, text=signature)
        return httpx.Response(200, content=package.read_bytes())

    transport = httpx.MockTransport(handler)
    return (GitHubReleaseClient(repo=("x", "y"), min_interval_seconds=0,
                                client=httpx.Client(transport=transport)),
            AssetDownloader(client=httpx.Client(transport=transport)))


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "app").mkdir(parents=True)
    (root / "app" / "version.py").write_text('APP_VERSION = "0.1.0"\n')
    (root / "app" / "old.py").write_text("OLD = True\n")
    (root / ".venv" / "Scripts").mkdir(parents=True)
    (root / ".venv" / "Scripts" / "python.exe").write_bytes(b"MZ venv interpreter")
    (root / "user-data" / "database").mkdir(parents=True)
    db = root / "user-data" / "database" / "app.db"
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    connection.executemany("INSERT INTO settings VALUES (?,?)", [
        ("default_provider", "Groq"), ("language", "বাংলা"), ("voice_model", "bn-model")])
    connection.commit()
    connection.close()
    return root


def engine(project, keys, client, downloader, **kwargs):
    return UpdateEngine(project / "user-data", client=client, downloader=downloader,
                        project_root=project, public_key=keys[1], **kwargs)


def test_signed_manifest_is_accepted_and_applied(project, keys, tmp_path):
    package, manifest, signature = build_release(tmp_path, keys)
    client, downloader = fake_github(package, manifest, signature)
    outcome = engine(project, keys, client, downloader).install(
        engine(project, keys, client, downloader).check().latest)
    assert outcome.ok, outcome.message
    assert (project / "app" / "version.py").read_text() == 'APP_VERSION = "0.5.0"\n'


def test_an_unsigned_manifest_is_rejected_by_default(project, keys, tmp_path):
    package, manifest, signature = build_release(tmp_path, keys, sign=False)
    client, downloader = fake_github(package, manifest, signature, serve_signature=False)
    outcome = engine(project, keys, client, downloader).install(
        engine(project, keys, client, downloader).check().latest)
    assert not outcome.ok
    assert (project / "app" / "version.py").read_text() == 'APP_VERSION = "0.1.0"\n'


def test_a_tampered_package_is_rejected(project, keys, tmp_path):
    package, manifest, signature = build_release(tmp_path, keys, tamper_after_signing=True)
    client, downloader = fake_github(package, manifest, signature)
    outcome = engine(project, keys, client, downloader).install(
        engine(project, keys, client, downloader).check().latest)
    assert not outcome.ok
    assert outcome.status in ("download_failed", "integrity_failed")


def test_a_manifest_that_disagrees_with_the_asset_name_is_rejected(project, keys, tmp_path):
    package, manifest, signature = build_release(tmp_path, keys)
    wrong = manifest.to_dict()
    wrong["package"] = "something-else.zip"
    client, downloader = fake_github(package, manifest, signature, serve_manifest=wrong)
    outcome = engine(project, keys, client, downloader).install(
        engine(project, keys, client, downloader).check().latest)
    assert not outcome.ok
    assert outcome.status in ("mismatch", "signature_failed")


# ---------------------------------------------------------------------------------------------
# 7 + 8 + 9: source update, database and credential preservation
# ---------------------------------------------------------------------------------------------
def test_source_update_preserves_database_and_venv(project, keys, tmp_path):
    package, manifest, signature = build_release(tmp_path, keys)
    client, downloader = fake_github(package, manifest, signature)
    outcome = engine(project, keys, client, downloader).install(
        engine(project, keys, client, downloader).check().latest)
    assert outcome.ok, outcome.message

    connection = sqlite3.connect(project / "user-data" / "database" / "app.db")
    rows = dict(connection.execute("SELECT key, value FROM settings").fetchall())
    connection.close()
    assert rows == {"default_provider": "Groq", "language": "বাংলা",
                    "voice_model": "bn-model"}
    assert (project / ".venv" / "Scripts" / "python.exe").read_bytes() == b"MZ venv interpreter"


def test_credentials_are_never_written_by_an_update(project, keys, tmp_path):
    """A fake OS vault proves the updater never calls it and never persists a secret."""
    from app.security import credential_manager

    calls = []

    class WinVaultKeyring:  # named to match the real Windows backend the app allowlists
        __module__ = "keyring.backends.Windows"

        def set_password(self, service, user, password):
            calls.append(("set", service))

        def get_password(self, service, user):
            calls.append(("get", service))
            return None

        def delete_password(self, service, user):
            calls.append(("delete", service))

    vault = WinVaultKeyring()
    import sys as _sys
    module = type(_sys)("keyring")
    module.get_keyring = lambda: vault
    module.set_password = vault.set_password
    module.get_password = vault.get_password
    module.delete_password = vault.delete_password
    module.errors = type(_sys)("errors")
    module.errors.PasswordDeleteError = KeyError
    original = _sys.modules.get("keyring")
    _sys.modules["keyring"] = module
    try:
        manager = credential_manager.CredentialManager()
        manager.save("Groq", "before-update-key")
        calls.clear()

        package, manifest, signature = build_release(tmp_path, keys)
        client, downloader = fake_github(package, manifest, signature)
        outcome = engine(project, keys, client, downloader).install(
            engine(project, keys, client, downloader).check().latest)
        assert outcome.ok, outcome.message
        assert calls == [], f"the updater touched the credential vault: {calls}"
        # And nothing in the project or data directory gained the secret.
        for path in list(project.rglob("*")) + list((project / "user-data").rglob("*")):
            if path.is_file() and path.suffix not in (".zip", ".db", ".db-wal"):
                assert b"before-update-key" not in path.read_bytes()
    finally:
        if original is None:
            _sys.modules.pop("keyring", None)
        else:
            _sys.modules["keyring"] = original


# ---------------------------------------------------------------------------------------------
# 10: rollback
# ---------------------------------------------------------------------------------------------
def test_rollback_restores_the_previous_source_and_database(project, keys, tmp_path, monkeypatch):
    from app.updater import modes
    package, manifest, signature = build_release(tmp_path, keys)
    client, downloader = fake_github(package, manifest, signature)
    monkeypatch.setattr(modes, "health_check",
                        lambda v, d, root=None, check_version=True:
                        (False, "simulated post-update failure"))
    engine_instance = engine(project, keys, client, downloader)
    outcome = engine_instance.install(engine_instance.check().latest)

    assert not outcome.ok
    assert outcome.rolled_back
    connection = sqlite3.connect(project / "user-data" / "database" / "app.db")
    rows = dict(connection.execute("SELECT key, value FROM settings").fetchall())
    connection.close()
    assert rows["language"] == "বাংলা"
    assert (project / ".venv" / "Scripts" / "python.exe").exists()


def test_backup_is_created_before_any_write(project, keys, tmp_path):
    seen = {}

    def watch_report(stage):
        if stage.name == "apply":
            seen["backups"] = list(
                (project / "user-data" / "database" / "backups").glob("pre-update-*.zip"))

    package, manifest, signature = build_release(tmp_path, keys)
    client, downloader = fake_github(package, manifest, signature)
    outcome = engine(project, keys, client, downloader, report=watch_report).install(
        engine(project, keys, client, downloader).check().latest)
    assert outcome.ok
    assert seen.get("backups"), "a backup must exist before files are applied"


def test_restore_from_the_generated_backup_works_after_a_later_corruption(project, keys, tmp_path):
    package, manifest, signature = build_release(tmp_path, keys)
    client, downloader = fake_github(package, manifest, signature)
    outcome = engine(project, keys, client, downloader).install(
        engine(project, keys, client, downloader).check().latest)
    assert outcome.ok
    backup_path = outcome.backup_path
    assert backup_path and backup_path.is_file()

    db = project / "user-data" / "database" / "app.db"
    connection = sqlite3.connect(db)
    connection.execute("DELETE FROM settings WHERE key='language'")
    connection.commit()
    connection.close()

    B.restore_backup(backup_path, project / "user-data")
    connection = sqlite3.connect(db)
    assert dict(connection.execute("SELECT key,value FROM settings"))["language"] == "বাংলা"
    connection.close()
