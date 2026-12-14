"""Approval-time window identities must reach execution and be re-verified there."""
import json

import pytest

from app.automation.window_manager import WindowIdentity, WindowIdentityError, WindowInfo, WindowManager
from app.core.command_parser import parse_plan
from app.core.task_executor import TaskExecutionError, TaskExecutor
from app.core.window_binding import (
    WindowBindingError,
    as_window_identity,
    bind_window_actions,
)
from fake_win32 import FakeWin32


class Task:
    def checkpoint(self):
        pass


def plan_with(*actions):
    return parse_plan(json.dumps({"summary": "window plan", "actions": list(actions)}))


def test_as_window_identity_accepts_info_identity_and_tuple():
    info = WindowInfo(7, "Editor", 70)
    assert as_window_identity(info) == WindowIdentity(7, 70, "Editor")
    assert as_window_identity((7, "Editor", 70)) == WindowIdentity(7, 70, "Editor")
    assert as_window_identity(WindowIdentity(7, 70, "Editor")).title == "Editor"
    for bad in [None, 7, (7, "Editor"), {"handle": 7}]:
        with pytest.raises(WindowBindingError):
            as_window_identity(bad)


def test_bind_refuses_unconfirmed_or_anonymous_windows():
    plan = plan_with({"tool": "desktop.window.close", "args": {}})
    with pytest.raises(WindowBindingError, match="No window was confirmed"):
        bind_window_actions(plan, lambda action, index: None)
    with pytest.raises(WindowBindingError, match="process identity"):
        bind_window_actions(plan, lambda action, index: WindowInfo(7, "Editor", 0))


def test_bind_covers_every_window_tool_only():
    plan = plan_with(
        {"tool": "desktop.shortcut", "args": {"name": "copy"}},
        {"tool": "browser.read", "args": {}},
        {"tool": "desktop.type_text", "args": {"text": "hello"}},
    )
    bindings = bind_window_actions(plan, lambda action, index: WindowInfo(10 + index, "W", 20))
    assert set(bindings) == {0, 2}
    assert bindings[0].identity.handle == 10 and bindings[2].identity.handle == 12


def test_executor_requires_a_bound_identity_for_window_actions():
    plan = plan_with({"tool": "desktop.window.focus", "args": {}})
    calls = []
    executor = TaskExecutor({(0, "desktop.window.focus"): lambda action, task: calls.append("ran")})
    with pytest.raises(TaskExecutionError, match="no approved window identity"):
        executor.execute(plan, Task(), {0})
    assert calls == []


def test_executor_refuses_when_live_window_no_longer_matches(monkeypatch):
    fake = FakeWin32().install(monkeypatch)
    handle = fake.add("Editor", 70)
    manager = WindowManager(settle_seconds=0)
    plan = plan_with({"tool": "desktop.window.close", "args": {}})
    bindings = bind_window_actions(plan, lambda action, index: WindowInfo(handle, "Editor", 70))
    calls = []
    preconditions = {i: (lambda b=b: manager.verify(b.identity)) for i, b in bindings.items()}
    executor = TaskExecutor(
        {(0, "desktop.window.close"): lambda action, task: calls.append("ran")}, preconditions)

    fake.repid(handle, 999)  # recycled between approval and execution
    with pytest.raises(WindowIdentityError):
        executor.execute(plan, Task(), {0})
    assert calls == []


def test_executor_runs_window_action_while_identity_holds(monkeypatch):
    fake = FakeWin32().install(monkeypatch)
    handle = fake.add("Editor", 70)
    manager = WindowManager(settle_seconds=0)
    plan = plan_with({"tool": "desktop.window.focus", "args": {}})
    bindings = bind_window_actions(plan, lambda action, index: WindowInfo(handle, "Editor", 70))
    seen = []
    preconditions = {i: (lambda b=b: manager.verify(b.identity)) for i, b in bindings.items()}
    executor = TaskExecutor(
        {(0, "desktop.window.focus"): lambda action, task: seen.append("ran") or "focused"},
        preconditions)
    assert executor.execute(plan, Task(), {0}) == "focused"
    assert seen == ["ran"]


def test_make_window_preconditions_verifies_each_bound_window(monkeypatch):
    from app.core.window_binding import make_window_preconditions
    fake = FakeWin32().install(monkeypatch)
    handle = fake.add("Editor", 70)
    manager = WindowManager(settle_seconds=0)
    plan = plan_with({"tool": "desktop.window.close", "args": {}},
                     {"tool": "browser.read", "args": {}})
    bindings = bind_window_actions(plan, lambda action, index: WindowInfo(handle, "Editor", 70))
    preconditions = make_window_preconditions(bindings, manager)
    assert set(preconditions) == {0}
    assert preconditions[0]() is True
    fake.retitle(handle, "Editor - modified")
    with pytest.raises(WindowIdentityError):
        preconditions[0]()
