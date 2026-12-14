"""Windows readiness checks for ROHAN DESKTOP AI.

Called by scripts/Run-WindowsValidation.ps1, but runnable directly:

    python scripts/windows_doctor.py            # human-readable table
    python scripts/windows_doctor.py --json     # machine-readable
    python scripts/windows_doctor.py --only database,provider

Every check reports PASS, FAIL, WARN (optional/best-effort), or SKIP (not applicable on this
host). Checks never contact a provider, never read a stored API key, and never write user data
outside a temporary directory. A check that needs an optional package reports SKIP, not PASS.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

RESULTS = []


def record(name, status, detail, evidence=None):
    RESULTS.append({"check": name, "status": status, "detail": detail,
                    "evidence": evidence or {}})
    symbol = {"PASS": "[PASS]", "FAIL": "[FAIL]", "WARN": "[WARN]", "SKIP": "[SKIP]"}[status]
    print(f"{symbol} {name}: {detail}")
    return status


def check(fn):
    """Run one check, converting unexpected exceptions into a FAIL with a safe message."""
    def wrapped():
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - report, never crash the runner
            return record(fn.__name__.replace("check_", ""), "FAIL",
                          f"{type(exc).__name__}: {str(exc)[:300]}",
                          {"traceback": traceback.format_exc(limit=2)})
    wrapped.__name__ = fn.__name__
    return wrapped


# --------------------------------------------------------------------- checks
@check
def check_python_version():
    version = sys.version_info
    detail = f"Python {version.major}.{version.minor}.{version.micro} ({sys.executable})"
    if version < (3, 11):
        return record("python", "FAIL", detail + " — 3.11+ required")
    if version >= (3, 14):
        return record("python", "WARN", detail + " — newer than the validated 3.11/3.12 range")
    return record("python", "PASS", detail)


@check
def check_dependencies():
    missing = []
    for module, label in (("PySide6", "PySide6"), ("httpx", "httpx"), ("keyring", "keyring")):
        try:
            __import__(module)
        except ImportError:
            missing.append(label)
    if missing:
        return record("dependencies", "FAIL",
                      "Missing required packages: " + ", ".join(missing),
                      {"install": "python -m pip install -r requirements.txt"})
    return record("dependencies", "PASS", "PySide6, httpx, and keyring import successfully")


@check
def check_pyside_import():
    from PySide6 import QtCore
    from PySide6.QtWidgets import QApplication
    assert QApplication is not None
    return record("pyside", "PASS", f"PySide6 {QtCore.__version__} imports (Qt widgets available)")


@check
def check_application_startup():
    """Build the real MainWindow offscreen with throwaway data; no provider or device access."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    temp = tempfile.mkdtemp(prefix="rohan-doctor-qt-")
    old_local = os.environ.get("LOCALAPPDATA")
    os.environ["LOCALAPPDATA"] = temp
    try:
        from PySide6.QtWidgets import QApplication
        from app.ui.main_window import MainWindow
        app = QApplication.instance() or QApplication([])
        window = MainWindow()
        pages = [window.nav.item(i).text() for i in range(window.nav.count())]
        for index in range(window.pages.count()):
            window.nav.setCurrentRow(index)
            if window.pages.currentIndex() != index:
                return record("app_startup", "FAIL", f"Navigation failed at page {index}")
        window.close()
        app.processEvents()
        return record("app_startup", "PASS",
                      f"Main window built with {len(pages)} pages and closed cleanly",
                      {"pages": pages, "temp_data": temp})
    finally:
        if old_local is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = old_local


@check
def check_credential_backend():
    from app.security.credential_manager import CredentialManager
    described = CredentialManager.describe_backend()
    backend_module = described.split("(")[-1].split(")")[0].lower() if "(" in described else ""
    is_windows = sys.platform == "win32"
    try:
        CredentialManager()  # constructor enforces a secure backend
        secure = True
    except Exception as exc:
        status = "SKIP" if not is_windows else "FAIL"
        return record("credential_backend", status,
                      f"{described} — {exc}"
                      + ("" if is_windows else " (expected on a non-Windows host)"),
                      {"backend": described, "windows": is_windows})
    if is_windows and "windows" not in backend_module:
        return record("credential_backend", "FAIL",
                      f"{described} — expected Windows Credential Manager", {"backend": described})
    return record("credential_backend", "PASS" if secure else "FAIL",
                  f"Active backend: {described}", {"backend": described})


@check
def check_database_initialization():
    from app.database.db_manager import Database
    temp = Path(tempfile.mkdtemp(prefix="rohan-doctor-db-"))
    db = Database(temp / "doctor.db")
    db.set_setting("doctor", "ok")
    if db.setting("doctor") != "ok":
        return record("database", "FAIL", "Settings round-trip failed")
    db.add_message("user", "doctor check")
    if not db.messages():
        return record("database", "FAIL", "Message persistence failed")
    backup = db.backup()
    if not Path(backup).is_file():
        return record("database", "FAIL", "Backup was not created")
    with db.connect() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    return record("database", "PASS", f"Init, settings, history, and backup OK (journal={mode})",
                  {"database": str(temp / "doctor.db")})


@check
def check_database_restore():
    from app.database.db_manager import Database
    temp = Path(tempfile.mkdtemp(prefix="rohan-doctor-restore-"))
    db = Database(temp / "main.db")
    db.set_setting("marker", "before")
    snapshot = db.backup()
    db.set_setting("marker", "after")
    db.restore(snapshot)
    value = db.setting("marker")
    if value != "before":
        return record("database_restore", "FAIL", f"Restore did not roll back (got {value!r})")
    return record("database_restore", "PASS", "Backup restore rolled back the setting correctly")


@check
def check_provider_configuration():
    """Validate adapters offline with a fake transport: no key is read and no request is sent."""
    from app.core.command_parser import ALLOWED_TOOLS
    from app.providers.catalog import CONFIGS, FALLBACK_MODELS
    if not CONFIGS:
        return record("provider_config", "FAIL", "No providers configured")
    for name, config in CONFIGS.items():
        if not config.base_url.startswith("https://"):
            return record("provider_config", "FAIL", f"{name} does not use HTTPS")
        if not FALLBACK_MODELS.get(name):
            return record("provider_config", "FAIL", f"{name} has no default model")
    for required in ("browser.navigate", "desktop.window.close", "filesystem.create_file"):
        if required not in ALLOWED_TOOLS:
            return record("provider_config", "FAIL", f"Planner allowlist missing {required}")
    return record("provider_config", "PASS",
                  f"{len(CONFIGS)} HTTPS provider adapters, defaults, and planner schema loaded",
                  {"providers": sorted(CONFIGS)})


@check
def check_live_api_keys():
    """Report *presence only* (never the value) of stored keys."""
    from app.security.credential_manager import CredentialManager
    from app.providers.catalog import CONFIGS
    try:
        credentials = CredentialManager()
    except Exception as exc:
        return record("live_api", "SKIP",
                      f"No usable credential vault on this host ({exc}); live API test not attempted",
                      {"live_tested": False})
    present = [name for name in CONFIGS if credentials.get(name)]
    missing = [name for name in CONFIGS if name not in present]
    if present:
        return record("live_api", "SKIP",
                      f"Key stored for: {', '.join(present)}. Live request NOT performed by this "
                      "runner; run it manually from the app and record the result.",
                      {"configured": present, "not_configured": missing, "live_tested": False})
    return record("live_api", "SKIP",
                  "No provider key stored. Add a key inside the app (API Manager) to test live; "
                  "never put a key in this repository.", {"configured": [], "live_tested": False})


@check
def check_browser_dependency():
    try:
        import playwright
        assert playwright is not None
    except ImportError:
        return record("browser", "SKIP",
                      "Playwright not installed (optional). Install with requirements-optional-windows.txt")
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as driver:
            executable = driver.chromium.executable_path
        if executable and Path(executable).is_file():
            return record("browser", "PASS", f"Playwright Chromium present: {executable}")
        return record("browser", "WARN",
                      "Playwright installed but Chromium is missing; run "
                      "python -m playwright install chromium")
    except Exception as exc:
        return record("browser", "WARN", f"Playwright present but Chromium check failed: {exc}")


@check
def check_voice_dependency():
    try:
        import vosk
        assert vosk is not None
    except ImportError:
        return record("voice", "SKIP", "Vosk not installed (optional voice stack)")
    try:
        import sounddevice as sd
        device_count = len(sd.query_devices())
    except Exception as exc:
        return record("voice", "WARN", f"Vosk present but sounddevice failed: {str(exc)[:200]}")
    return record("voice", "PASS",
                  f"Vosk and sounddevice import successfully ({device_count} audio devices)")


@check
def check_voice_model():
    from app.utils.paths import data_dir
    candidates = [data_dir() / "voice_models" / "vosk"]
    found = next((path for path in candidates if path.is_dir() and any(path.iterdir())), None)
    if not found:
        return record("voice_model", "SKIP",
                      f"No Vosk model installed under {candidates[0]} (user supplies one)")
    return record("voice_model", "PASS", f"Vosk model directory present: {found}")


@check
def check_desktop_automation():
    if sys.platform != "win32":
        return record("desktop_automation", "SKIP", "Not Windows; PyAutoGUI/pywin32 checks skipped")
    problems = []
    for module in ("win32gui", "win32con", "win32process"):
        try:
            __import__(module)
        except ImportError:
            problems.append(module)
    try:
        import pyautogui
        failsafe = getattr(pyautogui, "FAILSAFE", False)
    except ImportError:
        problems.append("pyautogui")
        failsafe = None
    if problems:
        return record("desktop_automation", "SKIP",
                      "Optional packages missing: " + ", ".join(problems),
                      {"install": "python -m pip install -r requirements-optional-windows.txt"})
    from app.automation.window_manager import WindowManager
    windows = WindowManager().list_windows()
    return record("desktop_automation", "PASS",
                  f"pywin32/pyautogui available; {len(windows)} visible windows; "
                  f"PyAutoGUI FAILSAFE={failsafe}",
                  {"visible_windows": len(windows), "failsafe": failsafe})


@check
def check_desktop_identity_refusal():
    """Prove a stale identity is refused using the real WindowManager against a real handle."""
    if sys.platform != "win32":
        return record("desktop_identity", "SKIP", "Requires Windows")
    from app.automation.window_manager import WindowActionError, WindowIdentity, WindowManager
    manager = WindowManager(settle_seconds=0.1)
    windows = [w for w in manager.list_windows() if w.process_id]
    if not windows:
        return record("desktop_identity", "SKIP", "No visible window available to test against")
    target = windows[0]
    identity = WindowIdentity(target.handle, target.process_id, target.title)
    manager.verify(identity)  # should succeed
    try:
        manager.verify(WindowIdentity(target.handle, target.process_id + 1, target.title))
    except WindowActionError as exc:
        return record("desktop_identity", "PASS",
                      f"Live identity verified; mismatched PID refused ({exc})")
    return record("desktop_identity", "FAIL", "Mismatched PID was not refused")


@check
def check_env_file_absent():
    offenders = [name for name in (".env", "secrets.json", "credentials.json")
                 if (ROOT / name).exists()]
    if offenders:
        return record("no_env_file", "FAIL", "Remove before shipping: " + ", ".join(offenders))
    return record("no_env_file", "PASS", "No .env/secrets file in the source tree")


@check
def check_no_bundled_data():
    offenders = []
    # uploads/ is the developer's git-ignored signing vault: it must exist locally and must
    # never be shipped, so it is excluded here and blocked by the spec and handoff builder.
    ignored_parts = {".venv", "build", "dist", ".git", "user-data", "handoff",
                     "uploads", "validation-reports", ".update-rollback", "__pycache__"}
    for pattern in ("*.db", "*.sqlite", "*.sqlite3", "*.key", "*.pem"):
        offenders.extend(str(path.relative_to(ROOT)) for path in ROOT.rglob(pattern)
                         if not any(part in ignored_parts for part in path.relative_to(ROOT).parts))
    if offenders:
        return record("no_bundled_data", "FAIL",
                      "Local data or secrets present: " + ", ".join(offenders[:10]))
    return record("no_bundled_data", "PASS", "No database, key, or certificate files in the tree")


@check
def check_offline_test_suite():
    process = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests",
                              "--ignore=tests/windows_smoke.py"],
                             cwd=ROOT, capture_output=True, text=True, timeout=900)
    tail = (process.stdout or "").strip().splitlines()[-1:] or ["no output"]
    status = "PASS" if process.returncode == 0 else "FAIL"
    return record("offline_tests", status, f"pytest: {tail[0]}", {"returncode": process.returncode})


@check
def check_exe_startup():
    candidates = [ROOT / "dist" / "ROHAN_DESKTOP_AI" / "ROHAN_DESKTOP_AI.exe",
                  ROOT / "ROHAN_DESKTOP_AI.exe"]
    exe = next((path for path in candidates if path.is_file()), None)
    if not exe:
        return record("exe_startup", "SKIP",
                      "No built EXE found. Run scripts/build_windows_exe.ps1 first.")
    result = subprocess.Popen([str(exe)], cwd=str(exe.parent))
    try:
        code = result.wait(timeout=20)
    except subprocess.TimeoutExpired:
        result.terminate()
        return record("exe_startup", "PASS", f"EXE launched and stayed running: {exe}")
    return record("exe_startup", "FAIL", f"EXE exited immediately with code {code}",
                  {"exe": str(exe)})


@check
def check_update_signing_key():
    """The bundled public key must be a real EC public key, and never a private one."""
    from app.updater.manifest import load_public_key_pem
    pem = load_public_key_pem()
    if not pem:
        return record("update_signing_key", "FAIL",
                      "No bundled update public key: every update would be refused.")
    text = pem.decode("utf-8", "replace")
    if "PRIVATE KEY" in text:
        return record("update_signing_key", "FAIL",
                      "The bundled key file contains PRIVATE key material. Remove it immediately.")
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key = serialization.load_pem_public_key(pem)
        if not isinstance(key, ec.EllipticCurvePublicKey):
            raise ValueError("not an EC key")
        curve = key.curve.name
    except Exception as exc:
        return record("update_signing_key", "FAIL",
                      f"Bundled update public key is unusable ({type(exc).__name__}).")
    return record("update_signing_key", "PASS",
                  f"EC public key present (curve {curve}); no private material bundled.")


@check
def check_update_repository_configuration():
    """Installed mode must know its repository without needing a .git directory."""
    try:
        from app.updater import config as update_config
        owner, name = update_config.repository()
    except Exception as exc:
        return record("update_repository", "FAIL",
                      f"Shipped update configuration is unreadable ({type(exc).__name__}).")
    if not owner or not name:
        return record("update_repository", "FAIL", "Repository owner/name is empty.")
    return record("update_repository", "PASS",
                  f"Shipped configuration: {owner}/{name} (no .git required).")


@check
def check_update_version_consistency():
    """app/version.py, the README, and the workflow must not disagree."""
    import subprocess as sp
    import sys as _sys
    script = ROOT / "scripts" / "check_version_consistency.py"
    if not script.is_file():
        return record("version_consistency", "SKIP", "check_version_consistency.py is missing")
    result = sp.run([_sys.executable, str(script), "--json"], capture_output=True, text=True,
                    cwd=str(ROOT), timeout=60)
    try:
        import json as _json
        report = _json.loads(result.stdout)
    except ValueError:
        return record("version_consistency", "FAIL", "Version report was unreadable.")
    if report.get("problems"):
        return record("version_consistency", "FAIL",
                      "; ".join(report["problems"])[:300])
    return record("version_consistency", "PASS",
                  f"app/version.py {report['app_version']} matches tag, assets, and docs.")


@check
def check_update_signing_key_not_in_tree():
    """A private signing key must never sit inside a shippable tree."""
    found = []
    tree = ROOT / "app"
    if tree.is_dir():
        for path in list(tree.rglob("*.pem")) + list(tree.rglob("*.key")):
            found.append(str(path.relative_to(ROOT)))
    if found:
        return record("private_key_in_tree", "FAIL",
                      "Private key material inside app/: " + ", ".join(found[:5]))
    vault = ROOT / "uploads"
    if vault.is_dir():
        state = "present locally, git-ignored, excluded from packages"
    else:
        state = "not present locally"
    return record("private_key_in_tree", "PASS",
                  f"No key material under app/. Signing vault: {state}.")


CHECKS = [
    check_python_version, check_dependencies, check_pyside_import, check_application_startup,
    check_credential_backend, check_database_initialization, check_database_restore,
    check_provider_configuration, check_live_api_keys, check_browser_dependency,
    check_voice_dependency, check_voice_model, check_desktop_automation,
    check_desktop_identity_refusal, check_env_file_absent, check_no_bundled_data,
    check_offline_test_suite, check_exe_startup,
    check_update_signing_key, check_update_repository_configuration,
    check_update_version_consistency, check_update_signing_key_not_in_tree,
]
KEYS = {fn.__name__.replace("check_", ""): fn for fn in CHECKS}


def main(argv=None):
    parser = argparse.ArgumentParser(description="ROHAN DESKTOP AI Windows readiness checks")
    parser.add_argument("--json", action="store_true", help="emit JSON report")
    parser.add_argument("--only", help="comma-separated check names to run")
    parser.add_argument("--report", help="write the JSON report to this path")
    parser.add_argument("--strict", action="store_true",
                        help="treat WARN/SKIP as failure (release gate)")
    args = parser.parse_args(argv)

    selected = CHECKS
    if args.only:
        wanted = {name.strip() for name in args.only.split(",") if name.strip()}
        missing = wanted - set(KEYS)
        if missing:
            print(f"unknown checks: {', '.join(sorted(missing))}", file=sys.stderr)
            return 2
        selected = [KEYS[name] for name in KEYS if name in wanted]

    print(f"ROHAN DESKTOP AI doctor — {sys.platform}, {sys.version.split()[0]}")
    print("-" * 78)
    for fn in selected:
        fn()

    summary = {status: sum(1 for r in RESULTS if r["status"] == status)
               for status in ("PASS", "FAIL", "WARN", "SKIP")}
    print("-" * 78)
    print("Summary: " + ", ".join(f"{count} {status}" for status, count in summary.items()))
    if summary["FAIL"]:
        print("Result: FAILED")
    elif args.strict and (summary["WARN"] or summary["SKIP"]):
        print("Result: NOT RELEASE-READY (strict mode: WARN/SKIP present)")
    else:
        print("Result: OK for the checks that apply on this host")

    report = {"platform": sys.platform, "python": sys.version.split()[0],
              "summary": summary, "checks": RESULTS}
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Report written to {args.report}")
    if args.json:
        print(json.dumps(report, indent=2))
    if summary["FAIL"] or (args.strict and (summary["WARN"] or summary["SKIP"])):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
