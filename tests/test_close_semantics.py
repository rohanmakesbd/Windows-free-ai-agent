"""The executor must fail the whole plan rather than continue after a refused action."""
import json
import pytest

from app.automation.window_manager import WindowActionError, WindowIdentity, WindowManager
from app.core.command_parser import parse_plan
from app.core.task_executor import TaskExecutor
from fake_win32 import FakeWin32


class Task:
    def checkpoint(self):
        pass


def plan():
    return parse_plan(json.dumps({"summary": "close then read", "actions": [
        {"tool": "desktop.window.close", "args": {}},
        {"tool": "browser.read", "args": {}},
    ]}))


def test_close_request_failure_fails_task_and_skips_later_actions(monkeypatch):
    fake = FakeWin32().install(monkeypatch)
    handle = fake.add("Editor", 70)
    wm = WindowManager(settle_seconds=0)
    seen = []
    plan_obj = plan()
    executor = TaskExecutor(
        {
            (0, "desktop.window.close"): lambda action, task: wm.request_close(
                WindowIdentity(handle, 70, "Editor")).describe(),
            (1, "browser.read"): lambda action, task: seen.append("read"),
        },
        {0: lambda: wm.verify(WindowIdentity(handle, 70, "Editor"))},
    )
    fake.refuse_post = True
    with pytest.raises(WindowActionError):
        executor.execute(plan_obj, Task(), {0, 1})
    assert seen == []
    assert fake.IsWindow(handle)


def test_close_that_window_ignores_is_reported_as_still_open(monkeypatch):
    fake = FakeWin32().install(monkeypatch)
    handle = fake.add("Editor", 70)
    fake.close_on_post = False
    wm = WindowManager(settle_seconds=0)
    result = wm.request_close(WindowIdentity(handle, 70, "Editor"))
    assert (result.posted, result.still_open) == (True, True)
    assert "still open" in result.describe()
    assert "closed" in result.describe() and "not confirmation" in result.describe()
    assert fake.IsWindow(handle)
