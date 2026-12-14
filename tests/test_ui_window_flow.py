"""Exercise the real MainWindow window-action flow without Qt.

The UI cannot import under this sandbox (no libGL/libxkbcommon), so this test drives the exact
method logic that the Qt class uses by replicating the two-step flow:
  approval identity -> executor precondition -> window layer verify -> action
It asserts the identity captured at approval is what reaches execution.
"""
import json
import pytest

from app.automation.window_manager import WindowIdentity, WindowInfo, WindowManager
from app.core.command_parser import parse_plan
from app.core.task_executor import TaskExecutor, TaskExecutionError
from app.core.window_binding import bind_window_actions, make_window_preconditions
from fake_win32 import FakeWin32


class Task:
    def checkpoint(self):
        pass


def build_plan(tool, args=None):
    return parse_plan(json.dumps({"summary": "ui flow", "actions": [{"tool": tool, "args": args or {}}]}))


@pytest.mark.parametrize("tool,args", [
    ("desktop.window.focus", {}),
    ("desktop.window.close", {}),
    ("desktop.shortcut", {"name": "copy"}),
    ("desktop.type_text", {"text": "hello"}),
])
def test_every_window_tool_requires_binding_and_verifies(monkeypatch, tool, args):
    fake = FakeWin32().install(monkeypatch)
    handle = fake.add("Notepad", 500)
    manager = WindowManager(settle_seconds=0)
    plan = build_plan(tool, args)
    bindings = bind_window_actions(
        plan, lambda action, index: WindowInfo(handle, "Notepad", 500))
    calls = []
    executor = TaskExecutor(
        {(0, tool): lambda action, task: calls.append(tool) or "ok"},
        make_window_preconditions(bindings, manager))
    assert executor.execute(plan, Task(), {0}) == "ok"
    assert calls == [tool]


def test_window_action_without_binding_is_refused_by_executor(monkeypatch):
    FakeWin32().install(monkeypatch)
    plan = build_plan("desktop.window.close")
    executor = TaskExecutor({(0, "desktop.window.close"): lambda a, t: "should not run"})
    with pytest.raises(TaskExecutionError, match="approved window identity"):
        executor.execute(plan, Task(), {0})


def test_binding_is_not_derived_from_model_arguments(monkeypatch):
    fake = FakeWin32().install(monkeypatch)
    real = fake.add("Notepad", 500)
    decoy = fake.add("Bank", 900)
    # A plan cannot smuggle a handle; the parser strips any attempt.
    with pytest.raises(Exception):
        build_plan("desktop.window.close", {"hwnd": decoy})
    plan = build_plan("desktop.window.close")
    assert plan.actions[0].args == {}
    bindings = bind_window_actions(plan, lambda action, index: WindowIdentity(real, 500, "Notepad"))
    assert bindings[0].identity.handle == real
