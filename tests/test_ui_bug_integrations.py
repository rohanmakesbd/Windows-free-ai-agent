"""Integration coverage for the real MainWindow wiring.

These tests intentionally call MainWindow methods rather than only testing the helper classes. They
are skipped with the other Qt tests on headless images where PySide6 cannot load its OpenGL library.
"""
import json
import os
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox
    from app.ui import main_window
    if main_window.QMainWindow is None:
        pytest.skip(f"Qt is not available here: {main_window._QT_IMPORT_ERROR}", allow_module_level=True)
except ImportError as exc:  # pragma: no cover - depends on the machine
    pytest.skip(f"Qt is not available here: {exc}", allow_module_level=True)

from app.automation.application_launcher import InstalledApplication
from app.core.command_parser import parse_plan
from app.updater.github import ReleaseInfo, UpdateCheckResult
from app.version import Version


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


def visible_message_box():
    return next((widget for widget in QApplication.topLevelWidgets()
                 if isinstance(widget, QMessageBox) and widget.isVisible()), None)


def schedule_message_button_click(button_text, observed):
    """Drive a real modal QMessageBox while its nested Qt event loop is running."""
    def click_button():
        box = visible_message_box()
        if box is None:
            QTimer.singleShot(1, click_button)
            return
        observed["text"] = box.text()
        observed["buttons"] = [button.text() for button in box.buttons()]
        button = next((candidate for candidate in box.buttons() if candidate.text() == button_text), None)
        if button is None:
            QTimer.singleShot(1, click_button)
            return
        button.click()

    QTimer.singleShot(0, click_button)


def wait_for_worker(qapp, worker, timeout=5.0):
    deadline = time.monotonic() + timeout
    while worker.isRunning() and time.monotonic() < deadline:
        qapp.processEvents()
        QTest.qWait(10)
    qapp.processEvents()
    assert not worker.isRunning(), "timed out waiting for the real Qt Worker"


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
    confirmation = {}
    schedule_message_button_click("যুক্ত করুন ও খুলুন", confirmation)

    action = parse_plan(json.dumps({
        "summary": "Open Chrome",
        "actions": [{"tool": "desktop.app.launch", "args": {"name": "Chrome"}}],
    })).actions[0]
    target, description = window.prepare_plan_action(action)

    assert detected_requests == ["Chrome"]
    assert confirmation["text"] == (
        f"Chrome পাওয়া গেছে at {executable}। এটা Desktop Control-এ যুক্ত করে এখনই খুলবো?"
    )
    assert set(confirmation["buttons"]) == {"যুক্ত করুন ও খুলুন", "বাতিল"}
    assert target["name"] == "Chrome"
    assert "Chrome" in description
    assert window.application_launcher.list_allowed()["Chrome"] == executable.resolve()
    saved = json.loads(window.db.setting("allowed_apps"))
    assert saved["Chrome"] == str(executable.resolve())


def test_declining_detected_app_preserves_error_and_opens_desktop_settings(window, tmp_path, monkeypatch):
    executable = tmp_path / "Chrome.exe"
    executable.write_text("fake executable", encoding="utf-8")
    detected = InstalledApplication("Chrome", executable)
    monkeypatch.setattr(window.application_launcher, "detect_common", lambda name: detected)
    opened_settings = []
    monkeypatch.setattr(window, "open_settings", lambda key: opened_settings.append(key))
    dialogs = {}

    def drive_dialogs():
        box = visible_message_box()
        if box is None:
            QTimer.singleShot(1, drive_dialogs)
            return
        labels = {button.text() for button in box.buttons()}
        if "confirmation" not in dialogs and "যুক্ত করুন ও খুলুন" in labels:
            dialogs["confirmation"] = (box.text(), labels)
            next(button for button in box.buttons() if button.text() == "বাতিল").click()
            QTimer.singleShot(0, drive_dialogs)
        elif "recovery" not in dialogs and "Desktop Control সেটিংসে যান" in labels:
            dialogs["recovery"] = (box.text(), labels)
            next(button for button in box.buttons()
                 if button.text() == "Desktop Control সেটিংসে যান").click()
        else:
            QTimer.singleShot(1, drive_dialogs)

    action = parse_plan(json.dumps({
        "summary": "Open Chrome",
        "actions": [{"tool": "desktop.app.launch", "args": {"name": "Chrome"}}],
    })).actions[0]
    QTimer.singleShot(0, drive_dialogs)
    target, description = window.prepare_plan_action(action)

    assert target is None and description == ""
    assert dialogs["confirmation"][1] == {"যুক্ত করুন ও খুলুন", "বাতিল"}
    assert dialogs["recovery"][0].startswith(
        "No applications are allowlisted. Add an executable in Desktop Control first."
    )
    assert dialogs["recovery"][1] == {"Desktop Control সেটিংসে যান", "বাতিল"}
    assert opened_settings == ["Desktop Control"]
    assert window.application_launcher.list_allowed() == {}


def test_no_detected_app_keeps_error_and_offers_desktop_settings(window, monkeypatch):
    monkeypatch.setattr(window.application_launcher, "detect_common", lambda name: None)
    opened_settings = []
    monkeypatch.setattr(window, "open_settings", lambda key: opened_settings.append(key))
    recovery = {}
    schedule_message_button_click("Desktop Control সেটিংসে যান", recovery)

    action = parse_plan(json.dumps({
        "summary": "Open an unknown app",
        "actions": [{"tool": "desktop.app.launch", "args": {"name": "UnknownApp"}}],
    })).actions[0]
    target, description = window.prepare_plan_action(action)

    assert target is None and description == ""
    assert recovery["text"].startswith(
        "No applications are allowlisted. Add an executable in Desktop Control first."
    )
    assert set(recovery["buttons"]) == {"Desktop Control সেটিংসে যান", "বাতিল"}
    assert opened_settings == ["Desktop Control"]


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


def test_plan_command_approval_uses_stored_plan_without_a_second_ai_call(window, qapp, tmp_path, monkeypatch):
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

    window.set_compose_mode("action")
    window.chat_input.setText("create the approved folder")
    window.plan_command()
    plan_worker = window._workers[-1]
    assert isinstance(plan_worker, main_window.Worker)
    wait_for_worker(qapp, plan_worker)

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


def newer_update_result():
    release = ReleaseInfo(
        tag="v0.1.3",
        version=Version(0, 1, 3),
        name="ROHAN DESKTOP AI 0.1.3",
        notes="Integration-test release notes",
        published_at="2026-12-17T00:00:00Z",
        html_url="https://github.com/rohanmakesbd/Windows-free-ai-agent/releases/tag/v0.1.3",
    )
    return UpdateCheckResult(status="update", current_version="0.1.2", latest=release)


def test_update_check_success_uses_real_qt_worker_and_typed_signal(window, qapp, monkeypatch):
    class SuccessfulUpdateEngine:
        def __init__(self):
            self.allow_unsigned = False
            self.force_values = []

        def check(self, force=False):
            self.force_values.append(force)
            return newer_update_result()

    engine = SuccessfulUpdateEngine()
    monkeypatch.setattr(window, "_update_engine_instance", lambda: engine)

    assert window.update_status.text() == "No update check has run in this session."
    window.update_check_button.click()
    worker = window._workers[-1]
    assert isinstance(worker, main_window.Worker)
    wait_for_worker(qapp, worker)

    assert engine.force_values == [True]
    assert window.update_status.text().startswith("Update available")
    assert "Checking GitHub Releases" not in window.update_status.text()
    assert window.update_notes.toPlainText() == "Integration-test release notes"


def test_update_check_failure_uses_real_qt_worker_error_signal(window, qapp, monkeypatch):
    class FailingUpdateEngine:
        def __init__(self):
            self.allow_unsigned = False
            self.force_values = []

        def check(self, force=False):
            self.force_values.append(force)
            raise RuntimeError("simulated GitHub failure")

    engine = FailingUpdateEngine()
    monkeypatch.setattr(window, "_update_engine_instance", lambda: engine)

    window.update_check_button.click()
    worker = window._workers[-1]
    assert isinstance(worker, main_window.Worker)
    wait_for_worker(qapp, worker)

    assert engine.force_values == [True]
    assert window.update_status.text() == (
        "Update check failed: simulated GitHub failure. The application keeps working normally."
    )
