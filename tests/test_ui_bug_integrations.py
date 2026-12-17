"""Integration coverage for the real MainWindow wiring.

These tests intentionally call MainWindow methods rather than only testing the helper classes. They
are skipped with the other Qt tests on headless images where PySide6 cannot load its OpenGL library.
"""
import json
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
    from app.ui import main_window
    if main_window.QMainWindow is None:
        pytest.skip(f"Qt is not available here: {main_window._QT_IMPORT_ERROR}", allow_module_level=True)
except ImportError as exc:  # pragma: no cover - depends on the machine
    pytest.skip(f"Qt is not available here: {exc}", allow_module_level=True)

from app.automation.application_launcher import InstalledApplication
from app.core.command_parser import parse_plan


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ROHAN_PORTABLE", raising=False)
    from PySide6.QtCore import QSettings
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "qsettings"))
    from app.ui import main_window
    monkeypatch.setattr(main_window.MainWindow, "_credential_exists", lambda self, name: True)
    win = main_window.MainWindow()
    win.show()
    qapp.processEvents()
    yield win
    win.close()
    qapp.processEvents()


def test_prepare_plan_action_detects_and_persists_an_unallowlisted_app(window, tmp_path, monkeypatch):
    executable = tmp_path / "Chrome.exe"
    executable.write_text("fake executable", encoding="utf-8")
    executable.chmod(0o755)
    detected = InstalledApplication("Chrome", executable)
    assert window.application_launcher.list_allowed() == {}
    detected_requests = []

    def detect_common(name):
        detected_requests.append(name)
        return detected

    monkeypatch.setattr(window.application_launcher, "detect_common", detect_common)
    monkeypatch.setattr(window, "_confirm_detected_app", lambda requested, result: True)

    action = parse_plan(json.dumps({
        "summary": "Open Chrome",
        "actions": [{"tool": "desktop.app.launch", "args": {"name": "Chrome"}}],
    })).actions[0]
    target, description = window.prepare_plan_action(action)

    assert detected_requests == ["Chrome"]
    assert target["name"] == "Chrome"
    assert "Chrome" in description
    assert window.application_launcher.list_allowed()["Chrome"] == executable.resolve()
    saved = json.loads(window.db.setting("allowed_apps"))
    assert saved["Chrome"] == str(executable.resolve())


class CountingPlanEngine:
    plan_calls = 0
    instances = 0
    last_usage = {"available": False}
    response_received = True
    last_response_text = ""

    def __init__(self, credentials, provider, model=None):
        type(self).instances += 1

    def plan(self, command):
        type(self).plan_calls += 1
        return SimpleNamespace(to_dict=lambda: {
            "summary": "Create the approved folder",
            "actions": [{"tool": "filesystem.create_folder", "args": {"name": "approved-folder"}}],
        })


def test_plan_command_approval_uses_stored_plan_without_a_second_ai_call(window, tmp_path, monkeypatch):
    from app.ui import main_window

    CountingPlanEngine.plan_calls = 0
    CountingPlanEngine.instances = 0
    monkeypatch.setattr(main_window, "AIEngine", CountingPlanEngine)
    monkeypatch.setattr(main_window, "CredentialManager", lambda: object())
    monkeypatch.setattr(window, "prepare_plan_action", lambda action: (
        {"target": tmp_path / "approved-folder"}, "Create folder: approved-folder"
    ))
    executed = []
    monkeypatch.setattr(window, "_execute_prepared_plan", lambda pending: executed.append(pending["plan_data"]))

    def synchronous_worker(callback, on_done, on_error):
        try:
            on_done(callback())
        except Exception as exc:  # make a test failure visible through the real error callback
            on_error(str(exc))

    monkeypatch.setattr(window, "start_worker", synchronous_worker)
    window.set_compose_mode("action")
    window.chat_input.setText("create the approved folder")
    window.plan_command()

    assert CountingPlanEngine.plan_calls == 1
    assert window._pending_action is not None
    assert window._pending_actions.action is window._pending_action
    assert window._pending_actions.action["plan_data"]["summary"] == "Create the approved folder"

    window.chat_input.setText("অনুমোদন করেছি")
    window.plan_command()

    assert CountingPlanEngine.plan_calls == 1
    assert CountingPlanEngine.instances == 1
    assert executed and executed[0]["summary"] == "Create the approved folder"
    assert window._pending_action is None
    assert window._pending_actions.action is None


def test_update_check_completion_updates_the_visible_status(window, monkeypatch):
    class FakeUpdateEngine:
        def __init__(self):
            self.allow_unsigned = False
            self.force_values = []

        def check(self, force=False):
            self.force_values.append(force)
            return SimpleNamespace(
                status="update",
                latest=None,
                from_cache=False,
                has_update=True,
                summary=lambda: "Update available: 0.1.3 (installed 0.1.2)",
            )

    engine = FakeUpdateEngine()
    monkeypatch.setattr(window, "_update_engine_instance", lambda: engine)

    def synchronous_worker(callback, on_done, on_error):
        try:
            assert window.update_status.text() == "Checking GitHub Releases…"
            on_done(callback())
        except Exception as exc:
            on_error(str(exc))

    monkeypatch.setattr(window, "start_worker", synchronous_worker)
    window.update_check_button.click()

    assert engine.force_values == [True]
    assert window.update_status.text().startswith("Update available")
    assert "Checking GitHub Releases" not in window.update_status.text()
