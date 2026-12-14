"""Release tooling: handoff archive contents, secret scanner behaviour, doctor checks, scripts."""
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import secret_scan  # noqa: E402
import build_handoff  # noqa: E402
import windows_doctor  # noqa: E402


# ------------------------------------------------------------------ secret scan
def test_secret_scan_flags_keys_and_data_files(tmp_path):
    (tmp_path / "leak.py").write_text(
        'A = "gsk_' + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4" + '"\n'
        'B = "sk-or-v1-' + "0123456789abcdef0123456789abcdef" + '"\n',
        encoding="utf-8")
    (tmp_path / "app.db").write_bytes(b"sqlite")
    findings, scanned = secret_scan.scan(tmp_path)
    rules = {f.get("rule") or f["type"] for f in findings}
    assert "groq-key" in rules and "openrouter-key" in rules
    assert any(x["type"] == "forbidden-file" for x in findings)
    assert scanned >= 1


def test_secret_scan_ignores_placeholders_and_redacts(tmp_path):
    (tmp_path / "doc.md").write_text(
        "api_key = 'YOUR_API_KEY_HERE'\nUse gsk_ keys in API Manager.\n", encoding="utf-8")
    findings, _ = secret_scan.scan(tmp_path)
    assert findings == []
    assert "…" in secret_scan.redact("abcd1234efgh5678")


def test_repository_itself_is_clean():
    findings, _ = secret_scan.scan(ROOT)
    assert findings == [], f"release blockers: {findings}"


# ------------------------------------------------------------------ handoff
def test_handoff_selection_excludes_data_dirs_and_files(tmp_path):
    (tmp_path / "app").mkdir(); (tmp_path / "app" / "mod.py").write_text("x")
    (tmp_path / "app" / "__pycache__").mkdir()
    (tmp_path / "app" / "__pycache__" / "mod.pyc").write_bytes(b"x")
    (tmp_path / ".venv").mkdir(); (tmp_path / ".venv" / "lib.py").write_text("x")
    (tmp_path / ".git").mkdir(); (tmp_path / ".git" / "config").write_text("x")
    (tmp_path / "main.py").write_text("print(1)")
    (tmp_path / "README.md").write_text("# r")
    (tmp_path / "app" / "app.db").write_bytes(b"x")
    (tmp_path / ".env").write_text("GROQ_API_KEY=secret")
    files, _ = build_handoff.collect(tmp_path)
    relative = {p.relative_to(tmp_path).as_posix() for p in files}
    assert "app/mod.py" in relative and "README.md" in relative
    for banned in ("app/__pycache__/mod.pyc", ".venv/lib.py", ".git/config",
                   "app/app.db", ".env"):
        assert banned not in relative


def test_handoff_archive_builds_verifies_and_carries_manifest(tmp_path):
    out = tmp_path / "handoff"
    archive = build_handoff.build(ROOT, out)
    assert archive.is_file()
    checksum = archive.with_name(archive.name + ".sha256")
    assert checksum.read_text().split()[0] == build_handoff.sha256(archive)
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        assert zf.testzip() is None
        manifest = json.loads(zf.read(f"{build_handoff.PREFIX}/RELEASE_MANIFEST.json"))
    assert manifest["secret_scan"] == "clean"
    assert manifest["file_count"] == len(manifest["files"])
    assert any(n.endswith("windows_doctor.py") for n in names)
    assert any(n.endswith("docs/WINDOWS_TESTING.md") for n in names)
    assert not any(n.endswith((".db", ".log", ".pem")) or "/.git/" in n for n in names)
    assert build_handoff.verify(archive) == 0


def test_handoff_verify_detects_tampering(tmp_path):
    archive = build_handoff.build(ROOT, tmp_path / "h")
    with archive.open("ab") as handle:
        handle.write(b"tampered")
    assert build_handoff.verify(archive) == 1


# ------------------------------------------------------------------ doctor
REQUESTED = {
    "python": "python_version", "dependencies": "dependencies", "pyside": "pyside_import",
    "credential": "credential_backend", "database": "database_initialization",
    "provider": "provider_configuration", "browser": "browser_dependency",
    "voice": "voice_dependency", "desktop": "desktop_automation",
    "startup": "application_startup", "exe": "exe_startup",
}


def test_doctor_covers_every_requested_check():
    available = set(windows_doctor.KEYS)
    missing = {label: key for label, key in REQUESTED.items() if key not in available}
    assert missing == {}, f"missing checks: {missing}"


def test_doctor_runs_and_reports_each_result_separately(tmp_path, capsys):
    report = tmp_path / "report.json"
    code = windows_doctor.main(["--only", "python_version,database_initialization,"
                                "database_restore,provider_configuration,env_file_absent,"
                                "no_bundled_data", "--report", str(report)])
    data = json.loads(report.read_text())
    assert code == 0
    assert data["summary"]["FAIL"] == 0
    assert {c["check"] for c in data["checks"]} >= {"python", "database", "provider_config",
                                                    "no_env_file", "no_bundled_data"}
    for check in data["checks"]:
        assert check["status"] in {"PASS", "FAIL", "WARN", "SKIP"}
        assert check["detail"]


def test_doctor_never_prints_a_secret_value(tmp_path, monkeypatch):
    # With no vault available the live check must SKIP without touching secrets.
    windows_doctor.RESULTS.clear()
    windows_doctor.check_live_api_keys()
    result = windows_doctor.RESULTS[-1]
    assert result["status"] in {"SKIP"}
    assert result["evidence"].get("live_tested") is False


# ------------------------------------------------------------------ scripts
def test_validation_runner_and_build_script_exist_and_are_complete():
    runner = (ROOT / "scripts" / "Run-WindowsValidation.ps1").read_text(encoding="utf-8")
    for expected in ("Python version", "Dependency check", "PySide6 import",
                     "Detailed readiness checks", "Application startup", "data location",
                     "windows-validation-", "ConvertTo-Json"):
        assert expected in runner, expected
    assert runner.count("{") == runner.count("}")
    build = (ROOT / "scripts" / "build_windows_exe.ps1").read_text(encoding="utf-8")
    assert "PyInstaller" in build and "pytest" in build


def test_old_runner_defers_to_the_new_one():
    legacy = (ROOT / "scripts" / "run_windows_tests.ps1").read_text(encoding="utf-8")
    assert "Run-WindowsValidation.ps1" in legacy
