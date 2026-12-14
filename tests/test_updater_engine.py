"""End-to-end pipeline: a fake GitHub serves a signed release; local data must survive."""
import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.updater import backup as B
from app.updater import manifest as M
from app.updater.downloader import AssetDownloader, DownloadError
from app.updater.engine import UpdateEngine
from app.updater.github import GitHubReleaseClient

EXE = "ROHAN_DESKTOP_AI-0.2.0-windows-x64.zip"


@pytest.fixture()
def keys():
    private = ec.generate_private_key(ec.SECP256R1())
    return (
        private.private_bytes(serialization.Encoding.PEM,
                              serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()),
        private.public_key().public_bytes(serialization.Encoding.PEM,
                                         serialization.PublicFormat.SubjectPublicKeyInfo),
    )


@pytest.fixture()
def release_bundle(tmp_path, keys):
    """Build the package, manifest, and signature exactly like the release tooling will."""
    package = tmp_path / EXE
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("app/version.py", "APP_VERSION = '0.2.0'\n")
        archive.writestr("app/new_feature.py", "VALUE = 42\n")
        archive.writestr("main.py", "# updated entry point\n")
    manifest = M.UpdateManifest.from_dict({
        "schema": 1, "version": "0.2.0", "mode": "source", "package": EXE,
        "package_size": package.stat().st_size,
        "package_sha256": M.sha256_file(package),
        "notes": "Adds a feature", "min_version": "0.1.0",
        "repository": "o/n", "tag": "v0.2.0",
        "files": {"app/version.py": M.sha256_file(package), },
    })
    # Drop the per-file map: it is optional and the package hash is the authority here.
    manifest.files = {}
    signature = M.sign_manifest(manifest, keys[0])
    return package, manifest, signature


def github_and_downloader(bundle, *, tamper_zip=False, drop_signature=False):
    package, manifest, signature = bundle
    zip_bytes = package.read_bytes()
    if tamper_zip:
        zip_bytes = zip_bytes + b"junk"

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/releases/latest"):
            assets = [
                {"name": EXE, "size": len(zip_bytes),
                 "browser_download_url": f"https://github.com/o/n/releases/download/v0.2.0/{EXE}"},
                {"name": "update-manifest.json", "size": 500,
                 "browser_download_url":
                     "https://github.com/o/n/releases/download/v0.2.0/update-manifest.json"},
            ]
            if not drop_signature:
                assets.append({"name": "update-manifest.sig", "size": 100,
                               "browser_download_url":
                                   "https://github.com/o/n/releases/download/v0.2.0/update-manifest.sig"})
            return httpx.Response(200, json={
                "tag_name": "v0.2.0", "name": "0.2.0", "body": "Adds a feature",
                "draft": False, "prerelease": False, "published_at": "2026-01-02T00:00:00Z",
                "html_url": "https://github.com/o/n/releases/tag/v0.2.0", "assets": assets,
            })
        if url.endswith("update-manifest.json"):
            return httpx.Response(200, text=json.dumps(manifest.to_dict()))
        if url.endswith("update-manifest.sig"):
            return httpx.Response(200, text=signature)
        if url.endswith(EXE):
            return httpx.Response(200, content=zip_bytes)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = GitHubReleaseClient(repo=("o", "n"), min_interval_seconds=0,
                                 client=httpx.Client(transport=transport))
    downloader = AssetDownloader(client=httpx.Client(transport=transport))
    return client, downloader


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "app").mkdir(parents=True)
    (root / "app" / "version.py").write_text("APP_VERSION = '0.1.0'\n")
    (root / "main.py").write_text("# old\n")
    (root / ".venv" / "bin").mkdir(parents=True)
    (root / ".venv" / "bin" / "python").write_bytes(b"interpreter")
    (root / "user-data" / "database").mkdir(parents=True)
    db = root / "user-data" / "database" / "app.db"
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    connection.execute("INSERT INTO settings VALUES ('default_model', 'kept')")
    connection.commit()
    connection.close()
    return root


def engine_for(project, client, downloader, keys, **kwargs):
    data = project / "user-data"
    return UpdateEngine(
        data, client=client, downloader=downloader, project_root=project,
        public_key=keys[1] if kwargs.pop("with_key", True) else None, **kwargs)


def test_full_signed_update_succeeds_and_preserves_user_data(project, release_bundle, keys):
    client, downloader = github_and_downloader(release_bundle)
    engine = engine_for(project, client, downloader, keys)

    check = engine.check()
    assert check.has_update
    assert check.latest.notes == "Adds a feature"

    outcome = engine.install(check.latest)

    assert outcome.ok, outcome.message + "\n" + "\n".join(outcome.lines())
    assert (project / "app" / "version.py").read_text() == "APP_VERSION = '0.2.0'\n"
    assert (project / "app" / "new_feature.py").read_text() == "VALUE = 42\n"
    # Preservation promises:
    assert (project / ".venv" / "bin" / "python").read_bytes() == b"interpreter"
    connection = sqlite3.connect(project / "user-data" / "database" / "app.db")
    assert connection.execute("SELECT value FROM settings").fetchone()[0] == "kept"
    connection.close()
    # A verified backup exists beside the database.
    backups = list((project / "user-data" / "database" / "backups").glob("pre-update-*.zip"))
    assert backups, "a pre-update backup must always be created"
    names = [s.name for s in outcome.stages]
    assert names == ["check", "select", "download", "signature", "integrity", "stage",
                     "backup", "apply", "health", "done"]


def test_stage_results_record_the_signature_check(project, release_bundle, keys):
    client, downloader = github_and_downloader(release_bundle)
    outcome = engine_for(project, client, downloader, keys).install(
        engine_for(project, client, downloader, keys).check().latest)
    signature_stage = next(s for s in outcome.stages if s.name == "signature")
    assert signature_stage.ok
    assert "verified" in signature_stage.detail.lower()


def test_tampered_package_bytes_are_rejected_before_staging(project, release_bundle, keys):
    client, downloader = github_and_downloader(release_bundle, tamper_zip=True)
    engine = engine_for(project, client, downloader, keys)
    outcome = engine.install(engine.check().latest)
    assert not outcome.ok
    assert outcome.status in ("download_failed", "integrity_failed")
    assert (project / "app" / "version.py").read_text() == "APP_VERSION = '0.1.0'\n"


def test_missing_signature_blocks_the_update_by_default(project, release_bundle, keys):
    client, downloader = github_and_downloader(release_bundle, drop_signature=True)
    outcome = engine_for(project, client, downloader, keys).install(
        engine_for(project, client, downloader, keys).check().latest)
    assert not outcome.ok
    assert outcome.status == "unsigned_blocked"
    assert (project / "app" / "version.py").read_text() == "APP_VERSION = '0.1.0'\n"


def test_unsigned_mode_still_installs_when_explicitly_enabled(project, release_bundle, keys):
    client, downloader = github_and_downloader(release_bundle, drop_signature=True)
    engine = engine_for(project, client, downloader, keys, allow_unsigned=True)
    outcome = engine.install(engine.check().latest)
    assert outcome.ok, outcome.message
    assert (project / "app" / "version.py").read_text() == "APP_VERSION = '0.2.0'\n"


def test_no_public_key_refuses_an_unsigned_fallback(project, release_bundle, keys):
    client, downloader = github_and_downloader(release_bundle, drop_signature=True)
    engine = engine_for(project, client, downloader, keys, with_key=False, allow_unsigned=True)
    outcome = engine.install(engine.check().latest)
    assert not outcome.ok
    assert "public key" in outcome.message.lower() or outcome.status == "signature_failed"


def test_wrong_key_fails_signature_verification(project, release_bundle, keys):
    client, downloader = github_and_downloader(release_bundle)
    other = ec.generate_private_key(ec.SECP256R1())
    wrong_pub = other.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    engine = engine_for(project, client, downloader, (None, wrong_pub))
    outcome = engine.install(engine.check().latest)
    assert not outcome.ok
    assert outcome.status == "signature_failed"
    assert (project / "app" / "version.py").read_text() == "APP_VERSION = '0.1.0'\n"


def test_health_failure_restores_the_backup(project, release_bundle, keys, monkeypatch):
    """A package that installs but reports the wrong version must be rolled back."""
    from app.updater import modes
    client, downloader = github_and_downloader(release_bundle)
    monkeypatch.setattr(modes, "health_check",
                        lambda v, d, root=None, check_version=True:
                        (False, "simulated failure"))
    engine = engine_for(project, client, downloader, keys)
    outcome = engine.install(engine.check().latest)
    assert not outcome.ok
    assert outcome.status == "health_failed"
    assert outcome.rolled_back
    # The database was restored from the pre-update backup.
    connection = sqlite3.connect(project / "user-data" / "database" / "app.db")
    assert connection.execute("SELECT value FROM settings").fetchone()[0] == "kept"
    connection.close()


def test_cancelling_before_download_stops_cleanly(project, release_bundle, keys):
    client, downloader = github_and_downloader(release_bundle)
    engine = engine_for(project, client, downloader, keys, cancel=lambda: True)
    outcome = engine.install(engine.check().latest)
    assert not outcome.ok
    assert outcome.status == "cancelled"


def test_engine_records_a_missing_package_asset(project, keys):
    def handler(request):
        return httpx.Response(200, json={
            "tag_name": "v0.3.0", "draft": False, "prerelease": False,
            "body": "", "assets": []})

    client = GitHubReleaseClient(repo=("o", "n"), min_interval_seconds=0,
                                 client=httpx.Client(transport=httpx.MockTransport(handler)))
    engine = UpdateEngine(project / "user-data", client=client,
                          downloader=AssetDownloader(client=httpx.Client(
                              transport=httpx.MockTransport(handler))),
                          project_root=project, public_key=keys[1])
    outcome = engine.install(engine.check().latest)
    assert not outcome.ok
    assert outcome.status == "missing_asset"


def test_exe_mode_requires_a_restart_instead_of_swapping_live_files(tmp_path, release_bundle, keys):
    install = tmp_path / "install"
    install.mkdir()
    (install / "ROHAN_DESKTOP_AI.exe").write_bytes(b"MZ old")
    (install / "user-data" / "database").mkdir(parents=True)
    connection = sqlite3.connect(install / "user-data" / "database" / "app.db")
    connection.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    connection.commit()
    connection.close()

    package, manifest, signature = release_bundle
    # Rebuild the manifest as an EXE-mode package.
    manifest.mode = "exe"
    signature = M.sign_manifest(manifest, keys[0])

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/releases/latest"):
            return httpx.Response(200, json={
                "tag_name": "v0.2.0", "draft": False, "prerelease": False, "body": "",
                "assets": [
                    {"name": EXE, "size": 10, "browser_download_url": f"https://x/{EXE}"},
                    {"name": "update-manifest.json", "size": 9,
                     "browser_download_url": "https://x/update-manifest.json"},
                    {"name": "update-manifest.sig", "size": 9,
                     "browser_download_url": "https://x/update-manifest.sig"},
                ]})
        if url.endswith("update-manifest.json"):
            return httpx.Response(200, text=json.dumps(manifest.to_dict()))
        if url.endswith("update-manifest.sig"):
            return httpx.Response(200, text=signature)
        return httpx.Response(200, content=package.read_bytes())

    transport = httpx.MockTransport(handler)
    engine = UpdateEngine(
        install / "user-data",
        client=GitHubReleaseClient(repo=("o", "n"), min_interval_seconds=0,
                                   client=httpx.Client(transport=transport)),
        downloader=AssetDownloader(client=httpx.Client(transport=transport)),
        project_root=install, public_key=keys[1], mode="exe")
    outcome = engine.install(engine.check().latest)
    assert outcome.ok, outcome.message
    assert outcome.status == "restart_required"
    assert (install / "ROHAN_DESKTOP_AI.exe").read_bytes() == b"MZ old"
    assert (install / "user-data" / "database" / "app.db").is_file()


def test_backup_contains_the_database_and_is_restorable(tmp_path):
    root = tmp_path / "data"
    (root / "database").mkdir(parents=True)
    db = root / "database" / "app.db"
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    connection.execute("INSERT INTO settings VALUES ('k', 'original')")
    connection.commit()
    connection.close()

    result = B.create_pre_update_backup(root, version_from="0.1.0")
    assert result.path.is_file()
    assert result.database_ok is True

    connection = sqlite3.connect(db)
    connection.execute("UPDATE settings SET value='changed'")
    connection.commit()
    connection.close()

    B.restore_backup(result.path, root)
    connection = sqlite3.connect(db)
    assert connection.execute("SELECT value FROM settings").fetchone()[0] == "original"
    connection.close()


def test_backup_refuses_when_there_is_no_database(tmp_path):
    with pytest.raises(B.BackupError, match="No local database"):
        B.create_pre_update_backup(tmp_path)


def test_prune_keeps_the_newest_backups(tmp_path):
    root = tmp_path / "data"
    (root / "database").mkdir(parents=True)
    db = root / "database" / "app.db"
    sqlite3.connect(db).close()
    for _ in range(7):
        B.create_pre_update_backup(root)
        import time
        time.sleep(0.01)
    kept = list((root / "database" / "backups").glob("pre-update-*.zip"))
    assert len(kept) == 7
    B.prune_backups(root / "database" / "backups", keep=3)
    assert len(list((root / "database" / "backups").glob("pre-update-*.zip"))) == 3


def test_downloader_rejects_non_https():
    downloader = AssetDownloader(client=httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200))))
    with pytest.raises(DownloadError, match="HTTPS"):
        downloader.download("http://insecure/x.zip", Path("/tmp/x.zip"))


def test_downloader_rejects_a_digest_mismatch(tmp_path):
    def handler(request):
        return httpx.Response(200, content=b"payload", headers={"Content-Length": "7"})

    downloader = AssetDownloader(client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(DownloadError, match="SHA-256"):
        downloader.download("https://x/y.zip", tmp_path / "y.zip",
                            expected_size=7, expected_sha256="0" * 64)
    assert not (tmp_path / "y.zip").exists()
    assert not list(tmp_path.glob("*.part"))


def test_downloader_rejects_a_size_mismatch(tmp_path):
    def handler(request):
        return httpx.Response(200, content=b"payload")

    downloader = AssetDownloader(client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(DownloadError, match="bytes"):
        downloader.download("https://x/y.zip", tmp_path / "y.zip", expected_size=999)


def test_download_progress_is_reported(tmp_path):
    seen = []

    def handler(request):
        return httpx.Response(200, content=b"x" * 1000, headers={"Content-Length": "1000"})

    downloader = AssetDownloader(client=httpx.Client(transport=httpx.MockTransport(handler)))
    result = downloader.download("https://x/y.zip", tmp_path / "y.zip",
                                 expected_sha256=hashlib.sha256(b"x" * 1000).hexdigest(),
                                 progress=lambda done, total: seen.append((done, total)))
    assert result.size == 1000
    assert seen and seen[-1][0] == 1000
