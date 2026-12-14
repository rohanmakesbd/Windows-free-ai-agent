"""Deterministic stand-in for the pywin32 window API used only by offline tests.

Mimics the behaviours that matter for safety: stale handles, recycled handles, title changes,
foreground refusal, and PostMessage failure. It is not a Windows implementation.
"""
import sys
import types


class FakeWin32:
    def __init__(self):
        # handle -> [title, pid]
        self.windows = {}
        self.foreground = 0
        self.refuse_foreground = False
        self.refuse_post = False
        self.close_on_post = True
        self.silent_activate = False  # SetForegroundWindow returns True without changing foreground
        self.calls = []
        self._next_handle = 100

    # ---------------------------------------------------------------- helpers
    def add(self, title, pid, visible=True, handle=None):
        handle = handle if handle is not None else self._next_handle
        self._next_handle = max(self._next_handle, handle) + 1
        self.windows[handle] = [title, pid]
        return handle

    def remove(self, handle):
        self.windows.pop(handle, None)

    def retitle(self, handle, title):
        self.windows[handle][0] = title

    def repid(self, handle, pid):
        self.windows[handle][1] = pid

    def foreground_handle(self, handle):
        self.foreground = handle

    # ------------------------------------------------------------- pywin32 API
    def IsWindow(self, handle):
        return handle in self.windows

    def IsWindowVisible(self, handle):
        return handle in self.windows

    def GetWindowText(self, handle):
        if handle not in self.windows:
            raise RuntimeError("invalid window handle")
        return self.windows[handle][0]

    def GetWindowThreadProcessId(self, handle):
        if handle not in self.windows:
            raise RuntimeError("invalid window handle")
        return (1, self.windows[handle][1])

    def EnumWindows(self, callback, extra):
        for handle in list(self.windows):
            callback(handle, extra)

    def GetForegroundWindow(self):
        return self.foreground if self.foreground in self.windows else 0

    def ShowWindow(self, handle, command):
        self.calls.append(("ShowWindow", handle, command))

    def SetForegroundWindow(self, handle):
        self.calls.append(("SetForegroundWindow", handle))
        if self.refuse_foreground or handle not in self.windows:
            return False
        if not self.silent_activate:
            self.foreground = handle
        return True

    def PostMessage(self, handle, message, wparam, lparam):
        self.calls.append(("PostMessage", handle, message))
        if self.refuse_post or handle not in self.windows:
            return False
        if self.close_on_post:
            self.remove(handle)
        return True

    # ---------------------------------------------------------------- install
    def install(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "win32")
        gui = types.SimpleNamespace(
            IsWindow=self.IsWindow,
            IsWindowVisible=self.IsWindowVisible,
            GetWindowText=self.GetWindowText,
            GetWindowThreadProcessId=self.GetWindowThreadProcessId,
            EnumWindows=self.EnumWindows,
            GetForegroundWindow=self.GetForegroundWindow,
            ShowWindow=self.ShowWindow,
            SetForegroundWindow=self.SetForegroundWindow,
            PostMessage=self.PostMessage,
        )
        con = types.SimpleNamespace(SW_RESTORE=9, WM_CLOSE=16)
        proc = types.SimpleNamespace(GetWindowThreadProcessId=self.GetWindowThreadProcessId)
        monkeypatch.setitem(sys.modules, "win32gui", gui)
        monkeypatch.setitem(sys.modules, "win32con", con)
        monkeypatch.setitem(sys.modules, "win32process", proc)
        return self
