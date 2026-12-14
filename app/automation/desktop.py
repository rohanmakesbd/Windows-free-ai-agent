"""Opt-in Windows desktop input.

Every operation is bound to an approval-time :class:`WindowIdentity` and refuses to act when
the foreground window, process, or title differs at execution time. Input is never sent to an
unverified target; there is no free-form keyboard/mouse choreography.
"""
import sys

from app.automation.window_manager import WindowActionError, WindowIdentity, WindowManager

SHORTCUTS = {
    "copy": ("ctrl", "c"),
    "paste": ("ctrl", "v"),
    "save": ("ctrl", "s"),
    "select_all": ("ctrl", "a"),
    "undo": ("ctrl", "z"),
    "redo": ("ctrl", "y"),
    "switch_window": ("alt", "tab"),
    "close_tab": ("ctrl", "w"),
}

MAX_TYPED_TEXT = 500


class DesktopActionError(RuntimeError):
    """Desktop input was refused or could not be delivered."""


class DesktopAutomation:
    def __init__(self, window_manager=None):
        self._pyautogui = None
        self.windows = window_manager or WindowManager()

    # ---------------------------------------------------------------- dependencies
    def _load(self):
        if self._pyautogui is None:
            try:
                import pyautogui
            except ImportError as exc:
                raise DesktopActionError("Install optional pyautogui to enable desktop control") from exc
            pyautogui.FAILSAFE = True
            self._pyautogui = pyautogui
        return self._pyautogui

    @staticmethod
    def _identity(target, expected_process_id=None, expected_title=None):
        if isinstance(target, WindowIdentity):
            return target
        if expected_process_id is None or expected_title is None:
            raise DesktopActionError("Desktop input requires the approved window handle, process ID, and title")
        return WindowIdentity(int(target), int(expected_process_id), str(expected_title))

    def _focus_verified(self, target, expected_process_id=None, expected_title=None):
        identity = self._identity(target, expected_process_id, expected_title)
        if identity.process_id == 0:
            raise DesktopActionError("The approved window has no process identity; refusing to send input")
        try:
            self.windows.verify(identity)
            self.windows.focus(identity)
        except WindowActionError as exc:
            # Identity or focus failure: surface as a desktop refusal, never as a partial action.
            raise DesktopActionError(f"No input was sent: {exc}") from exc
        if not self.windows.wait_until_foreground(identity):
            raise DesktopActionError("The approved window is not foreground; no input was sent")
        return identity

    # ------------------------------------------------------------------- read-only
    def screen_size(self):
        return tuple(map(int, self._load().size()))

    def pointer_position(self):
        return tuple(map(int, self._load().position()))

    def screenshot(self, destination):
        image = self._load().screenshot()
        image.save(str(destination))
        return str(destination)

    # ------------------------------------------------------------------ mouse input
    def _screen_point(self, x, y, pyautogui):
        try:
            x, y = int(x), int(y)
        except (TypeError, ValueError):
            raise ValueError("Mouse coordinates must be integers") from None
        width, height = pyautogui.size()
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError("Mouse coordinates are outside the desktop bounds")
        return x, y

    def move_mouse(self, x, y, duration=0.2):
        pyautogui = self._load()
        x, y = self._screen_point(x, y, pyautogui)
        pyautogui.moveTo(x, y, duration=max(0.0, min(float(duration), 1.0)))
        return x, y

    def click(self, x, y, target, expected_process_id=None, expected_title=None, button="left"):
        """Click one approved point only while the approved window is confirmed foreground."""
        if button not in ("left", "right", "middle"):
            raise ValueError("Unsupported mouse button")
        pyautogui = self._load()
        x, y = self._screen_point(x, y, pyautogui)
        identity = self._focus_verified(target, expected_process_id, expected_title)
        try:
            self.windows.verify(identity)
        except WindowActionError as exc:
            raise DesktopActionError(f"Click cancelled: {exc}") from exc
        if not self.windows.wait_until_foreground(identity, timeout=0):
            raise DesktopActionError("The approved window lost focus before the click; click cancelled")
        pyautogui.click(x, y, button=button)
        return f"Clicked approved screen point ({x},{y}) with {identity.describe()} foreground."

    # --------------------------------------------------------------- keyboard input
    def shortcut(self, name, target, expected_process_id=None, expected_title=None):
        keys = SHORTCUTS.get(name)
        if not keys:
            raise ValueError("Shortcut is not in the built-in safe list")
        identity = self._focus_verified(target, expected_process_id, expected_title)
        self._load().hotkey(*keys)
        return f"Sent approved shortcut {name} to {identity.describe()}."

    def type_text(self, text, target, task=None, expected_process_id=None, expected_title=None):
        if not isinstance(text, str) or not 1 <= len(text) <= MAX_TYPED_TEXT:
            raise ValueError(f"Typed text must be 1-{MAX_TYPED_TEXT} characters")
        identity = self._focus_verified(target, expected_process_id, expected_title)
        self._load()
        self._send_unicode(text, identity, task)
        return f"Typed approved text into {identity.describe()}."

    def _send_unicode(self, text, target, task=None, expected_process_id=None, expected_title=None):
        identity = self._identity(target, expected_process_id, expected_title)
        if sys.platform != "win32":
            raise DesktopActionError("Unicode desktop typing requires Windows SendInput")
        import ctypes
        from ctypes import wintypes

        ULONG_PTR = ctypes.c_size_t

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR),
            ]

        class INPUTUNION(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", INPUTUNION)]

        KEYEVENTF_UNICODE = 0x0004
        KEYEVENTF_KEYUP = 0x0002
        INPUT_KEYBOARD = 1

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        send = user32.SendInput
        send.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
        send.restype = wintypes.UINT

        raw = text.encode("utf-16-le")
        units = [raw[i] | (raw[i + 1] << 8) for i in range(0, len(raw), 2)]
        for offset in range(0, len(units), 24):
            if task:
                task.checkpoint()
            # Re-check identity between chunks so a focus change aborts the remainder.
            try:
                self.windows.verify(identity)
            except WindowActionError as exc:
                raise DesktopActionError(f"Typing stopped: {exc}") from exc
            if not self.windows.wait_until_foreground(identity, timeout=0):
                raise DesktopActionError("Typing stopped because the target window lost foreground")
            part = units[offset:offset + 24]
            inputs = (INPUT * (len(part) * 2))()
            for index, unit in enumerate(part):
                inputs[2 * index] = INPUT(INPUT_KEYBOARD, KEYBDINPUT(0, unit, KEYEVENTF_UNICODE, 0, 0))
                inputs[2 * index + 1] = INPUT(
                    INPUT_KEYBOARD, KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0)
                )
            sent = send(len(inputs), inputs, ctypes.sizeof(INPUT))
            if sent != len(inputs):
                raise DesktopActionError(
                    "Windows rejected the Unicode input (possibly an elevated target window)")

    # ------------------------------------------------------------------------ stop
    @staticmethod
    def _release_modifiers(pyautogui):
        for key in ("ctrl", "alt", "shift", "winleft"):
            try:
                pyautogui.keyUp(key)
            except Exception:
                pass

    def stop(self):
        if self._pyautogui:
            self._release_modifiers(self._pyautogui)
