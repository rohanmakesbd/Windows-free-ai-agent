"""Windows window control bound to an approval-time identity.

Every action carries the exact HWND, process ID, and title the user reviewed. Those three
values are re-checked immediately before acting, so a stale or recycled handle is refused.
Closing posts WM_CLOSE and then *observes* the window; it never claims a window closed.
"""
from dataclasses import dataclass
import sys
import time


class WindowActionError(RuntimeError):
    """The requested window action was refused or could not be completed."""


class WindowIdentityError(WindowActionError):
    """The window no longer matches the identity approved by the user."""


@dataclass(frozen=True)
class WindowIdentity:
    handle: int
    process_id: int
    title: str

    def __post_init__(self):
        if isinstance(self.handle, bool) or not isinstance(self.handle, int) or self.handle <= 0:
            raise ValueError("Window handle must be a positive integer")
        if isinstance(self.process_id, bool) or not isinstance(self.process_id, int) or self.process_id < 0:
            raise ValueError("Window process ID must be a non-negative integer")
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValueError("Window title must be non-empty text")

    def describe(self):
        return f"{self.title!r} (PID {self.process_id}, HWND {self.handle})"


@dataclass(frozen=True)
class WindowInfo:
    handle: int
    title: str
    process_id: int

    def identity(self):
        return WindowIdentity(int(self.handle), int(self.process_id), self.title)


@dataclass(frozen=True)
class CloseRequestResult:
    """Outcome of a graceful close *request*.

    ``still_open`` is an observation made a short time after posting WM_CLOSE. A window can
    remain open because it is prompting to save, or because it ignored the request.
    """

    identity: WindowIdentity
    posted: bool
    still_open: bool
    observed_title: str

    def describe(self):
        if self.posted and not self.still_open:
            return "Close request posted and the window is no longer present. The application closed it gracefully."
        if self.posted and self.still_open:
            return "Close request posted; the window is still open and may be prompting to save. This is not confirmation that it closed."
        return "Close request was not delivered; the window was not closed."


class WindowManager:
    """Thin pywin32 wrapper. All mutations require a complete :class:`WindowIdentity`."""

    def __init__(self, settle_seconds=0.6):
        self.settle_seconds = max(0.0, min(float(settle_seconds), 3.0))

    # ------------------------------------------------------------------ platform
    def _api(self):
        if sys.platform != "win32":
            raise WindowActionError("Window management requires Windows")
        try:
            import win32con
            import win32gui
            import win32process
        except ImportError as exc:
            raise WindowActionError("Install optional pywin32 to enable Windows window management") from exc
        return win32gui, win32con, win32process

    def _describe(self, gui, proc, hwnd):
        try:
            title = gui.GetWindowText(hwnd).strip()
        except Exception as exc:  # pragma: no cover - platform specific
            raise WindowActionError("The window could not be read; it may have closed") from exc
        try:
            process_id = int(proc.GetWindowThreadProcessId(hwnd)[1])
        except Exception:
            process_id = 0
        return WindowInfo(int(hwnd), title[:300], process_id)

    # ------------------------------------------------------------------ read-only
    def list_windows(self):
        gui, _, proc = self._api()
        windows = []

        def collect(hwnd, _):
            if not gui.IsWindowVisible(hwnd):
                return
            window = self._describe(gui, proc, hwnd)
            if window.title:
                windows.append(window)

        gui.EnumWindows(collect, None)
        return windows[:500]

    def active_window(self):
        gui, _, proc = self._api()
        hwnd = gui.GetForegroundWindow()
        if not hwnd:
            return None
        window = self._describe(gui, proc, hwnd)
        return window if window.title else None

    # -------------------------------------------------------------- identity gate
    @staticmethod
    def _coerce(target, expected_process_id=None, expected_title=None):
        if isinstance(target, WindowIdentity):
            if expected_process_id is not None or expected_title is not None:
                raise WindowIdentityError("Pass a window identity or separate fields, not both")
            return target
        if isinstance(target, WindowInfo):
            if expected_process_id is not None or expected_title is not None:
                raise WindowIdentityError("Pass a window identity or separate fields, not both")
            return target.identity()
        if expected_process_id is None or expected_title is None:
            raise WindowIdentityError(
                "A window action needs the approved handle, process ID, and title together")
        try:
            return WindowIdentity(int(target), int(expected_process_id), str(expected_title))
        except (TypeError, ValueError) as exc:
            raise WindowIdentityError("Window identity is invalid") from exc

    def verify(self, identity):
        """Confirm the window still exists, is visible, and matches the approved identity."""
        identity = self._coerce(identity)
        gui, _, proc = self._api()
        try:
            if not gui.IsWindow(identity.handle):
                raise WindowIdentityError("The approved window no longer exists (stale handle)")
            if not gui.IsWindowVisible(identity.handle):
                raise WindowIdentityError("The approved window is no longer visible")
        except WindowIdentityError:
            raise
        except Exception as exc:  # pragma: no cover - platform specific
            raise WindowActionError("The window state could not be read") from exc
        current = self._describe(gui, proc, identity.handle)
        if current.process_id != identity.process_id:
            raise WindowIdentityError(
                "The approved handle now belongs to a different process (recycled handle); refusing to act")
        if current.title != identity.title:
            raise WindowIdentityError("The window title changed after approval; refusing to act")
        return current

    # ------------------------------------------------------------------ mutations
    def focus(self, target, expected_process_id=None, expected_title=None):
        """Focus the approved window and confirm it actually became foreground."""
        identity = self._coerce(target, expected_process_id, expected_title)
        self.verify(identity)
        gui, con, _ = self._api()
        try:
            gui.ShowWindow(identity.handle, con.SW_RESTORE)
            if not gui.SetForegroundWindow(identity.handle):
                raise WindowActionError("Windows denied the foreground focus change; no input was sent")
        except WindowActionError:
            raise
        except Exception as exc:  # pragma: no cover - platform specific
            raise WindowActionError("Focusing the approved window failed; no input was sent") from exc
        if not self.wait_until_foreground(identity):
            raise WindowActionError(
                "The approved window did not become the foreground window; no input was sent")
        return identity.title

    def wait_until_foreground(self, identity, timeout=None):
        """Poll until the approved window is foreground, or the bounded wait expires."""
        identity = self._coerce(identity)
        gui, _, proc = self._api()
        deadline = time.monotonic() + (self.settle_seconds if timeout is None else max(0.0, float(timeout)))
        while True:
            try:
                foreground = gui.GetForegroundWindow()
            except Exception:  # pragma: no cover - platform specific
                foreground = 0
            if foreground and int(foreground) == identity.handle:
                current = self._describe(gui, proc, identity.handle)
                if current.process_id != identity.process_id or current.title != identity.title:
                    raise WindowIdentityError("Foreground window no longer matches the approval")
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)

    def focus_and_confirm(self, target, expected_process_id=None, expected_title=None):
        identity = self._coerce(target, expected_process_id, expected_title)
        self.focus(identity)
        if not self.wait_until_foreground(identity):
            raise WindowActionError("Foreground window changed after focus; no input was sent")
        return identity

    def request_close(self, target, expected_process_id=None, expected_title=None, verify_timeout=None):
        """Post WM_CLOSE to the approved window and observe the result.

        Never terminates a process. The returned result records whether the window is *still
        present*, which is the only honest conclusion available to the app.
        """
        identity = self._coerce(target, expected_process_id, expected_title)
        self.verify(identity)
        gui, con, proc = self._api()
        try:
            posted = bool(gui.PostMessage(identity.handle, con.WM_CLOSE, 0, 0))
        except Exception as exc:  # pragma: no cover - platform specific
            raise WindowActionError(
                "The close request could not be delivered; the window was not closed") from exc
        if not posted:
            raise WindowActionError(
                "Windows rejected the close request (PostMessage failed); the window was not closed")
        still_open, observed_title = self._observe(identity, proc, gui, verify_timeout)
        return CloseRequestResult(identity, True, still_open, observed_title)

    def _observe(self, identity, proc, gui, timeout=None):
        deadline = time.monotonic() + (self.settle_seconds if timeout is None else max(0.0, float(timeout)))
        while True:
            try:
                exists = bool(gui.IsWindow(identity.handle))
            except Exception:  # pragma: no cover - platform specific
                exists = False
            if not exists:
                return False, ""
            current = self._describe(gui, proc, identity.handle)
            # A recycled handle means the original window is gone.
            if current.process_id != identity.process_id:
                return False, ""
            if time.monotonic() >= deadline:
                return True, current.title
            time.sleep(0.05)
