"""Desktop input must be bound to an approved window and confirmed foreground before acting."""
import sys

import pytest

from app.automation.desktop import DesktopActionError, DesktopAutomation
from app.automation.window_manager import WindowIdentity, WindowManager
from fake_win32 import FakeWin32


class FakePyAutoGui:
    def __init__(self):
        self.FAILSAFE = False
        self.calls = []

    def size(self):
        return (800, 600)

    def position(self):
        return (120, 220)

    def click(self, x, y, button="left"):
        self.calls.append(("click", x, y, button))

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))

    def moveTo(self, x, y, duration=0.2):
        self.calls.append(("moveTo", x, y, duration))

    def keyUp(self, key):
        self.calls.append(("keyUp", key))


def setup(monkeypatch, settle=0.0):
    fake_win = FakeWin32().install(monkeypatch)
    gui = FakePyAutoGui()
    monkeypatch.setitem(sys.modules, "pyautogui", gui)
    wm = WindowManager(settle_seconds=settle)
    return fake_win, gui, DesktopAutomation(wm)


def test_click_focuses_and_confirms_before_clicking(monkeypatch):
    fake, gui, desktop = setup(monkeypatch)
    other = fake.add("Chat", 111)
    handle = fake.add("Browser", 102)
    fake.foreground_handle(other)
    identity = WindowIdentity(handle, 102, "Browser")
    message = desktop.click(10, 20, identity)
    assert ("click", 10, 20, "left") in gui.calls
    assert fake.foreground == handle
    assert "Browser" in message


def test_click_refused_when_focus_fails(monkeypatch):
    fake, gui, desktop = setup(monkeypatch)
    handle = fake.add("Browser", 102)
    identity = WindowIdentity(handle, 102, "Browser")
    fake.refuse_foreground = True
    with pytest.raises(DesktopActionError):
        desktop.click(10, 20, identity)
    assert gui.calls == []


def test_click_refused_when_another_window_stays_foreground(monkeypatch):
    fake, gui, desktop = setup(monkeypatch, settle=0.05)
    fake.add("Chat", 111)
    handle = fake.add("Browser", 102)
    fake.silent_activate = True
    with pytest.raises(DesktopActionError, match="not foreground|did not become the foreground"):
        desktop.click(10, 20, WindowIdentity(handle, 102, "Browser"))
    assert gui.calls == []


def test_click_bounds_and_identity_requirements(monkeypatch):
    fake, gui, desktop = setup(monkeypatch)
    handle = fake.add("Browser", 102)
    with pytest.raises(ValueError):
        desktop.click(900, 20, WindowIdentity(handle, 102, "Browser"))
    with pytest.raises(DesktopActionError):
        desktop.click(10, 20, handle)  # handle alone is not an identity
    with pytest.raises(ValueError):
        desktop.click(10, 20, WindowIdentity(handle, 102, "Browser"), button="back")
    assert gui.calls == []


def test_shortcut_allowlist_and_identity_binding(monkeypatch):
    fake, gui, desktop = setup(monkeypatch)
    handle = fake.add("Browser", 102)
    identity = WindowIdentity(handle, 102, "Browser")
    assert "save" in desktop.shortcut("save", identity)
    assert ("hotkey", ("ctrl", "s")) in gui.calls
    with pytest.raises(ValueError):
        desktop.shortcut("win+r", identity)
    with pytest.raises(DesktopActionError):
        desktop.shortcut("copy", handle)


def test_foreground_change_after_approval_sends_no_input(monkeypatch):
    fake, gui, desktop = setup(monkeypatch, settle=0.05)
    handle = fake.add("Browser", 102)
    identity = WindowIdentity(handle, 102, "Browser")
    fake.silent_activate = True  # focus can never be confirmed
    with pytest.raises(DesktopActionError):
        desktop.shortcut("copy", identity)
    assert gui.calls == []


def test_typing_requires_identity_bounds_and_foreground(monkeypatch):
    fake, gui, desktop = setup(monkeypatch)
    handle = fake.add("Notepad", 102)
    identity = WindowIdentity(handle, 102, "Notepad")
    sent = []
    monkeypatch.setattr(desktop, "_send_unicode", lambda text, target, task=None: sent.append((text, target)))
    assert "Notepad" in desktop.type_text("বাংলা test", identity)
    assert sent == [("বাংলা test", identity)]
    with pytest.raises(ValueError):
        desktop.type_text("x" * 501, identity)
    with pytest.raises(ValueError):
        desktop.type_text("", identity)
    with pytest.raises(DesktopActionError):
        desktop.type_text("hello", handle)


def test_switching_window_worker_rejects_non_windows(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    desktop = DesktopAutomation()
    with pytest.raises(DesktopActionError, match="Windows"):
        desktop._send_unicode("hello", WindowIdentity(1, 2, "x"))


def test_stop_releases_modifiers(monkeypatch):
    fake, gui, desktop = setup(monkeypatch)
    desktop._pyautogui = gui
    desktop.stop()
    assert ("keyUp", "ctrl") in gui.calls and ("keyUp", "winleft") in gui.calls


def test_screenshot_uses_pyautogui_and_returns_path(monkeypatch, tmp_path):
    fake, gui, desktop = setup(monkeypatch)

    class Image:
        def save(self, path):
            open(path, "wb").write(b"fake-image")

    gui.screenshot = lambda: Image()
    destination = tmp_path / "shot.png"
    assert desktop.screenshot(destination) == str(destination)
    assert destination.read_bytes() == b"fake-image"
