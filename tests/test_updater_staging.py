"""Staging must be a hard security boundary: path traversal, symlinks, bombs, data leaks."""
import zipfile
from pathlib import Path

import pytest

from app.updater import staging as S
from app.updater.manifest import UpdateManifest, sha256_file


def make_zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def make_manifest(archive: Path, mode="source", files=None, version="0.2.0") -> UpdateManifest:
    return UpdateManifest.from_dict({
        "schema": 1, "version": version, "mode": mode, "package": archive.name,
        "package_size": archive.stat().st_size,
        "package_sha256": sha256_file(archive),
        "files": files or {},
    })


def test_a_normal_package_stages_successfully(tmp_path):
    archive = make_zip(tmp_path / "p.zip", {
        "app/version.py": b"APP_VERSION='0.2.0'",
        "main.py": b"print('hi')",
        "docs/CHANGELOG.md": b"# new",
    })
    staged = S.stage_package(archive, make_manifest(archive), tmp_path / "data")
    assert staged.version == "0.2.0"
    assert (staged.root / "app" / "version.py").read_bytes().startswith(b"APP_VERSION")
    assert len(staged.files) == 3
    assert staged.marker.is_file()


@pytest.mark.parametrize("evil_name", [
    "../escape.py",
    "app/../../escape.py",
    "/etc/passwd",
    "C:/Windows/System32/evil.dll",
    "app\\..\\..\\escape.py",
])
def test_path_traversal_is_rejected(tmp_path, evil_name):
    archive = make_zip(tmp_path / "p.zip", {evil_name: b"evil", "app/ok.py": b"fine"})
    with pytest.raises(S.StagingError):
        S.inspect_archive(archive)


def test_symlink_member_is_rejected(tmp_path):
    archive = tmp_path / "p.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        info = zipfile.ZipInfo("app/link.py")
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(S.StagingError, match="[Ss]ymbolic link"):
        S.inspect_archive(archive)


@pytest.mark.parametrize("member", [
    ".venv/pyvenv.cfg", ".git/config", "__pycache__/x.pyc",
    "user-data/database/app.db", "app/app.db", "logs/app.log",
    "browser_profiles/Default/Cookies", "voice_models/m/vosk.conf",
    "uploads/update-signing-key.pem", ".env",
])
def test_local_data_and_build_residue_are_rejected(tmp_path, member):
    archive = make_zip(tmp_path / "p.zip", {member: b"leak"})
    with pytest.raises(S.StagingError):
        S.inspect_archive(archive)


@pytest.mark.parametrize("member", ["tools/evil.py", "random.exe", "setup.ps1"])
def test_unexpected_top_level_entries_are_rejected(tmp_path, member):
    archive = make_zip(tmp_path / "p.zip", {member: b"x"})
    with pytest.raises(S.StagingError, match="Unexpected top-level"):
        S.inspect_archive(archive)


def test_empty_archive_is_rejected(tmp_path):
    archive = zipfile.ZipFile(tmp_path / "p.zip", "w")
    archive.close()
    with pytest.raises(S.StagingError, match="empty"):
        S.inspect_archive(tmp_path / "p.zip")


def test_non_zip_file_is_rejected(tmp_path):
    bogus = tmp_path / "p.zip"
    bogus.write_bytes(b"this is not a zip at all")
    with pytest.raises(S.StagingError, match="not a valid ZIP"):
        S.inspect_archive(bogus)


def test_decompression_bomb_is_rejected(tmp_path):
    archive = tmp_path / "p.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("app/big.py", b"\0" * (8 * 1024 * 1024))
    with pytest.raises(S.StagingError, match="[Bb]omb"):
        S.inspect_archive(archive)


def test_too_many_members_is_rejected(tmp_path):
    members = {f"app/f{i}.py": b"x" for i in range(S.MAX_MEMBERS + 1)}
    archive = make_zip(tmp_path / "p.zip", members)
    with pytest.raises(S.StagingError, match="too many files"):
        S.inspect_archive(archive)


def test_per_file_manifest_hashes_are_enforced(tmp_path):
    archive = make_zip(tmp_path / "p.zip", {"app/a.py": b"real"})
    manifest = make_manifest(archive, files={"app/a.py": "0" * 64})
    with pytest.raises(S.StagingError, match="hash mismatch"):
        S.stage_package(archive, manifest, tmp_path / "data")


def test_manifest_listing_an_absent_file_is_rejected(tmp_path):
    archive = make_zip(tmp_path / "p.zip", {"app/a.py": b"real"})
    manifest = make_manifest(archive, files={"app/ghost.py": "0" * 64})
    with pytest.raises(S.StagingError, match="missing from the package"):
        S.stage_package(archive, manifest, tmp_path / "data")


def test_staging_is_verified_again_before_use(tmp_path):
    archive = make_zip(tmp_path / "p.zip", {"app/a.py": b"real"})
    staged = S.stage_package(archive, make_manifest(archive), tmp_path / "data")
    S.verify_staged(staged)
    (staged.root / "app" / "a.py").write_bytes(b"tampered after staging")
    with pytest.raises(S.StagingError, match="modified after staging"):
        S.verify_staged(staged)


def test_a_deleted_staged_file_is_detected(tmp_path):
    archive = make_zip(tmp_path / "p.zip", {"app/a.py": b"real"})
    staged = S.stage_package(archive, make_manifest(archive), tmp_path / "data")
    (staged.root / "app" / "a.py").unlink()
    with pytest.raises(S.StagingError, match="disappeared"):
        S.verify_staged(staged)


def test_missing_marker_is_detected(tmp_path):
    archive = make_zip(tmp_path / "p.zip", {"app/a.py": b"real"})
    staged = S.stage_package(archive, make_manifest(archive), tmp_path / "data")
    staged.marker.unlink()
    with pytest.raises(S.StagingError, match="marker is missing"):
        S.verify_staged(staged)


def test_versions_are_staged_into_separate_folders(tmp_path):
    """Staging a new version must never mutate the previous stage in place."""
    first = make_zip(tmp_path / "a.zip", {"app/a.py": b"v1"})
    staged_one = S.stage_package(first, make_manifest(first), tmp_path / "data")
    second = make_zip(tmp_path / "b.zip", {"app/a.py": b"v2"})
    staged_two = S.stage_package(second, make_manifest(second, version="0.3.0"),
                                 tmp_path / "data")
    assert staged_one.version == "0.2.0"
    assert staged_two.version == "0.3.0"
    assert staged_one.root != staged_two.root
    assert (staged_one.root / "app" / "a.py").read_bytes() == b"v1"
    assert (staged_two.root / "app" / "a.py").read_bytes() == b"v2"


def test_cleanup_keeps_only_the_requested_stage(tmp_path):
    archive = make_zip(tmp_path / "p.zip", {"app/a.py": b"x"})
    keep = S.stage_package(archive, make_manifest(archive, version="0.5.0"), tmp_path / "data")
    drop = S.stage_package(archive, make_manifest(archive, version="0.4.0"), tmp_path / "data")
    removed = S.cleanup_staging(tmp_path / "data", keep_version="0.5.0")
    assert keep.root.parent.is_dir()
    assert not drop.root.parent.exists()
    assert removed
