"""Source vs EXE application. The critical promise: user data and .venv are never touched."""
import zipfile
from pathlib import Path

import pytest

from app.updater import modes
from app.updater import staging as S
from app.updater.manifest import UpdateManifest, sha256_file


def make_zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def stage(tmp_path, members, mode="source", version="0.2.0"):
    archive = make_zip(tmp_path / f"p-{version}.zip", members)
    manifest = UpdateManifest.from_dict({
        "schema": 1, "version": version, "mode": mode, "package": archive.name,
        "package_size": archive.stat().st_size,
        "package_sha256": sha256_file(archive),
    })
    return S.stage_package(archive, manifest, tmp_path / "data")


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "app").mkdir(parents=True)
    (root / "app" / "version.py").write_text("APP_VERSION = '0.1.0'")
    (root / "main.py").write_text("# old entry")
    (root / ".venv" / "lib").mkdir(parents=True)
    (root / ".venv" / "lib" / "site.py").write_text("# installed packages")
    (root / "user-data" / "database").mkdir(parents=True)
    (root / "user-data" / "database" / "app.db").write_bytes(b"SQLite format 3\0user rows")
    (root / "notes.txt").write_text("user's own file")
    return root


def test_mode_is_source_when_not_frozen():
    assert modes.running_mode() == "source"


@pytest.mark.parametrize("relative", [
    ".venv/lib/site.py", "user-data/database/app.db", "app/app.db",
    "logs/app.log", ".git/config", "dist/x.exe", "uploads/key.pem",
])
def test_protected_paths_are_never_written(relative):
    assert modes.is_protected(relative) is True


@pytest.mark.parametrize("relative", ["app/main.py", "docs/x.md", "main.py"])
def test_source_owned_paths_are_writable(relative):
    assert modes.is_protected(relative) is False
    assert modes.is_source_owned(relative) is True


def test_untracked_user_files_are_not_source_owned():
    assert modes.is_source_owned("notes.txt") is False
    assert modes.is_source_owned("secrets/local.txt") is False


def test_source_update_replaces_code_and_preserves_everything_else(tmp_path, project):
    staged = stage(tmp_path, {"app/version.py": b"APP_VERSION = '0.2.0'",
                              "main.py": b"# new entry"})
    result = modes.apply_source_update(staged, project)

    assert (project / "app" / "version.py").read_text() == "APP_VERSION = '0.2.0'"
    assert (project / "main.py").read_text() == "# new entry"
    # The three promises:
    assert (project / ".venv" / "lib" / "site.py").read_text() == "# installed packages"
    assert (project / "user-data" / "database" / "app.db").read_bytes().startswith(b"SQLite")
    assert (project / "notes.txt").read_text() == "user's own file"
    assert result.installed_version == "0.2.0"
    assert result.needs_restart is True
    assert not (project / ".update-rollback").exists()


def test_source_update_refuses_a_user_data_member_even_if_staged(tmp_path, project):
    staged = stage(tmp_path, {"app/version.py": b"x"})
    # Simulate a package that somehow carries a protected path.
    staged.files["user-data/database/app.db"] = "0" * 64
    before = (project / "user-data" / "database" / "app.db").read_bytes()
    result = modes.apply_source_update(staged, project)
    assert (project / "user-data" / "database" / "app.db").read_bytes() == before
    assert "user-data/database/app.db" in result.skipped


def test_source_update_writes_atomically_without_partial_files(tmp_path, project):
    staged = stage(tmp_path, {"app/new_module.py": b"VALUE = 1\n" * 100})
    modes.apply_source_update(staged, project)
    assert (project / "app" / "new_module.py").exists()
    assert not list(project.rglob("*.new")), "temporary files must not survive"


def test_a_write_failure_rolls_back_every_change(tmp_path, project):
    staged = stage(tmp_path, {"app/version.py": b"APP_VERSION = '0.2.0'",
                              "main.py": b"# new entry"})
    original_version = (project / "app" / "version.py").read_text()

    real_write = modes._atomic_write
    calls = {"n": 0}

    def flaky(target, data):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full")
        return real_write(target, data)

    modes._atomic_write = flaky
    try:
        with pytest.raises(modes.ApplyError, match="reverted"):
            modes.apply_source_update(staged, project)
    finally:
        modes._atomic_write = real_write

    assert (project / "app" / "version.py").read_text() == original_version
    assert (project / "main.py").read_text() == "# old entry"


def test_exe_mode_prepares_files_without_touching_the_install(tmp_path):
    install = tmp_path / "install"
    install.mkdir()
    (install / "ROHAN_DESKTOP_AI.exe").write_bytes(b"MZ old binary")
    staged = stage(tmp_path, {"ROHAN_DESKTOP_AI.exe": b"MZ new binary",
                              "_internal/base.py": b"lib"}, mode="exe")
    result = modes.apply_exe_update(staged, install)

    assert (install / "ROHAN_DESKTOP_AI.exe").read_bytes() == b"MZ old binary", \
        "the live executable must not be replaced while it is running"
    assert (install / ".update-incoming" / "ROHAN_DESKTOP_AI.exe").read_bytes() == b"MZ new binary"
    assert result.needs_restart is True
    assert result.mode == "exe"


def test_exe_update_with_no_program_files_is_refused(tmp_path):
    install = tmp_path / "install"
    install.mkdir()
    staged = stage(tmp_path, {"ROHAN_DESKTOP_AI.exe": b"MZ new"}, mode="exe")
    staged.files = {"app/app.db": "0" * 64}
    with pytest.raises(modes.ApplyError, match="no program files"):
        modes.apply_exe_update(staged, install)


def test_helper_command_is_built_for_the_right_mode(tmp_path):
    install = tmp_path / "install"
    install.mkdir()
    staged = stage(tmp_path, {"app/a.py": b"x"}, mode="exe")
    command = modes.plan_exe_update(staged, install, tmp_path / "data", tmp_path / "b.zip")
    assert "helper.py" in " ".join(command)
    assert str(install.resolve()) in command


def test_pending_update_round_trip(tmp_path):
    assert modes.read_pending_update(tmp_path) is None
    modes.write_pending_update(tmp_path, {"version": "0.2.0", "mode": "exe"})
    assert modes.read_pending_update(tmp_path)["version"] == "0.2.0"
    modes.clear_pending_update(tmp_path)
    assert modes.read_pending_update(tmp_path) is None


def test_health_check_detects_a_version_mismatch(tmp_path):
    ok, detail = modes.health_check("9.9.9", tmp_path)
    assert ok is False
    assert "expected" in detail


def test_health_check_passes_for_the_running_version(tmp_path):
    from app import version as V
    ok, detail = modes.health_check(V.APP_VERSION, tmp_path / "data")
    assert ok is True
    assert "passed" in detail
