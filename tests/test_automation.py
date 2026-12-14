import sys
import types
from app.automation.desktop import DesktopAutomation

def test_desktop_helper_enables_pyautogui_failsafe(monkeypatch):
    module=types.SimpleNamespace(FAILSAFE=False)
    monkeypatch.setitem(sys.modules,'pyautogui',module)
    automation=DesktopAutomation()
    assert automation._load() is module
    assert module.FAILSAFE is True
