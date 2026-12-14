"""Window identity safety: stale HWND, recycled HWND, PID/title mismatch, focus, close requests."""
import pytest

from app.automation.window_manager import (
    CloseRequestResult,
    WindowActionError,
    WindowIdentity,
    WindowIdentityError,
    WindowInfo,
    WindowManager,
)
from fake_win32 import FakeWin32


def manager(monkeypatch, settle=0.0):
    fake = FakeWin32().install(monkeypatch)
    return fake, WindowManager(settle_seconds=settle)


def test_identity_requires_all_three_fields_and_valid_types():
    identity = WindowIdentity(12, 345, "Notepad")
    assert identity.describe() == "'Notepad' (PID 345, HWND 12)"
    for bad in [(0, 1, "t"), (-1, 1, "t"), (True, 1, "t"), ("12", 1, "t")]:
        with pytest.raises(ValueError):
            WindowIdentity(*bad)
    with pytest.raises(ValueError):
        WindowIdentity(12, -1, "t")
    with pytest.raises(ValueError):
        WindowIdentity(12, 1, "   ")
    info = WindowInfo(12, "Notepad", 345)
    assert info.identity() == identity


def test_list_and_active_window_report_titles_and_pids(monkeypatch):
    fake, wm = manager(monkeypatch)
    first = fake.add("Editor - notes", 101)
    second = fake.add("Browser", 102)
    fake.foreground_handle(second)
    assert [w.handle for w in wm.list_windows()] == [first, second]
    assert [w.process_id for w in wm.list_windows()] == [101, 102]
    assert wm.active_window().title == "Browser"
    fake.remove(second)
    assert wm.active_window() is None


def test_focus_requires_identity_and_confirms_foreground(monkeypatch):
    fake, wm = manager(monkeypatch)
    handle = fake.add("Browser", 102)
    identity = WindowIdentity(handle, 102, "Browser")
    assert wm.focus(identity) == "Browser"
    assert fake.foreground == handle
    # Handle-only focus is refused: there is no way to know which window is meant.
    with pytest.raises(WindowIdentityError):
        wm.focus(handle)
    with pytest.raises(WindowIdentityError):
        wm.focus(handle, 102, None)


def test_stale_handle_is_refused_before_acting(monkeypatch):
    fake, wm = manager(monkeypatch)
    handle = fake.add("Browser", 102)
    identity = WindowIdentity(handle, 102, "Browser")
    fake.remove(handle)
    with pytest.raises(WindowIdentityError, match="stale"):
        wm.focus(identity)
    with pytest.raises(WindowIdentityError, match="stale"):
        wm.request_close(identity)
    assert not [call for call in fake.calls if call[0] in ("SetForegroundWindow", "PostMessage")]


def test_recycled_handle_with_new_pid_is_refused(monkeypatch):
    fake, wm = manager(monkeypatch)
    handle = fake.add("Browser", 102)
    approved = WindowIdentity(handle, 102, "Browser")
    fake.repid(handle, 999)  # same numeric handle, different process
    with pytest.raises(WindowIdentityError, match="recycled|different process"):
        wm.request_close(approved)
    assert not [call for call in fake.calls if call[0] == "PostMessage"]


def test_pid_mismatch_is_refused(monkeypatch):
    fake, wm = manager(monkeypatch)
    handle = fake.add("Browser", 102)
    with pytest.raises(WindowIdentityError, match="different process"):
        wm.request_close(WindowIdentity(handle, 103, "Browser"))
    with pytest.raises(WindowIdentityError, match="different process"):
        wm.verify(WindowIdentity(handle, 0, "Browser"))


def test_title_mismatch_is_refused(monkeypatch):
    fake, wm = manager(monkeypatch)
    handle = fake.add("Browser", 102)
    fake.retitle(handle, "Browser - private")
    with pytest.raises(WindowIdentityError, match="title changed"):
        wm.focus(WindowIdentity(handle, 102, "Browser"))
    assert fake.foreground == 0


def test_failed_focus_raises_and_sends_no_input(monkeypatch):
    fake, wm = manager(monkeypatch, settle=0.05)
    handle = fake.add("Browser", 102)
    fake.refuse_foreground = True
    with pytest.raises(WindowActionError, match="no input was sent"):
        wm.focus(WindowIdentity(handle, 102, "Browser"))
    assert fake.foreground == 0
    assert not [call for call in fake.calls if call[0] == "SendInput"]


def test_focus_that_does_not_become_foreground_is_rejected(monkeypatch):
    fake, wm = manager(monkeypatch, settle=0.05)
    other = fake.add("Chat", 111)
    handle = fake.add("Browser", 102)
    fake.foreground_handle(other)
    # The OS accepts activation but keeps another window foreground (a real Windows behaviour).
    fake.silent_activate = True
    with pytest.raises(WindowActionError, match="did not become the foreground"):
        wm.focus(WindowIdentity(handle, 102, "Browser"))


def test_close_request_reports_observed_state_not_success(monkeypatch):
    fake, wm = manager(monkeypatch, settle=0.05)
    closing = fake.add("Browser", 102)
    refusing = fake.add("Editor", 103)
    result = wm.request_close(WindowIdentity(closing, 102, "Browser"))
    assert isinstance(result, CloseRequestResult)
    assert result.posted and not result.still_open
    assert "closed it gracefully" in result.describe()

    fake.close_on_post = False  # app ignored / is prompting to save
    result = wm.request_close(WindowIdentity(refusing, 103, "Editor"))
    assert result.posted and result.still_open
    assert "not confirmation" in result.describe()
    assert fake.IsWindow(refusing)  # never force-closed


def test_close_request_failure_raises_without_claiming_closure(monkeypatch):
    fake, wm = manager(monkeypatch)
    handle = fake.add("Browser", 102)
    fake.refuse_post = True
    with pytest.raises(WindowActionError, match="not closed"):
        wm.request_close(WindowIdentity(handle, 102, "Browser"))
    assert fake.IsWindow(handle)
    fake.refuse_post = False
    assert wm.request_close(WindowIdentity(handle, 102, "Browser")).posted is True


def test_close_of_recycled_window_after_approval_does_not_touch_new_process(monkeypatch):
    fake, wm = manager(monkeypatch)
    handle = fake.add("Browser", 102)
    identity = WindowIdentity(handle, 102, "Browser")
    fake.repid(handle, 204)
    fake.retitle(handle, "Unrelated app")
    with pytest.raises(WindowIdentityError):
        wm.request_close(identity)
    assert fake.IsWindow(handle)
    assert ("PostMessage", handle, 16) not in fake.calls


def test_window_api_fails_closed_off_windows(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    with pytest.raises(WindowActionError, match="requires Windows"):
        WindowManager().list_windows()
