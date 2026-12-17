"""Discover installed common applications and launch only explicit allowlist items.

The model can request an application label, never an executable path.  Discovery is deliberately
limited to a fixed catalogue of common applications and platform-owned installation locations;
anything returned by discovery still needs the user's confirmation before it enters the local
``alias -> executable path`` allowlist.
"""
from dataclasses import dataclass
from pathlib import Path
import os
import shutil
import subprocess
import sys


@dataclass(frozen=True)
class InstalledApplication:
    name: str
    executable: Path


# The keys are intentionally small and boring.  They are labels, not paths supplied by the
# model.  Keeping this catalogue explicit is what makes auto-discovery safe on every platform.
_COMMON_APPS = {
    "chrome": {
        "label": "Chrome",
        "aliases": {"chrome", "google chrome"},
        "windows": (
            r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe",
            r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe",
            r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
        ),
        "macos": ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",),
        "linux": ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"),
    },
    "edge": {
        "label": "Microsoft Edge",
        "aliases": {"edge", "microsoft edge"},
        "windows": (
            r"%PROGRAMFILES%\Microsoft\Edge\Application\msedge.exe",
            r"%PROGRAMFILES(X86)%\Microsoft\Edge\Application\msedge.exe",
            r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe",
        ),
        "macos": ("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",),
        "linux": ("microsoft-edge", "microsoft-edge-stable"),
    },
    "firefox": {
        "label": "Firefox",
        "aliases": {"firefox", "mozilla firefox"},
        "windows": (
            r"%PROGRAMFILES%\Mozilla Firefox\firefox.exe",
            r"%PROGRAMFILES(X86)%\Mozilla Firefox\firefox.exe",
        ),
        "macos": ("/Applications/Firefox.app/Contents/MacOS/firefox",),
        "linux": ("firefox",),
    },
    "vscode": {
        "label": "Visual Studio Code",
        "aliases": {"code", "vscode", "visual studio code"},
        "windows": (
            r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
            r"%PROGRAMFILES%\Microsoft VS Code\Code.exe",
        ),
        "macos": ("/Applications/Visual Studio Code.app/Contents/MacOS/Electron",),
        "linux": ("code",),
    },
    "notepad": {
        "label": "Notepad",
        "aliases": {"notepad"},
        "windows": (
            r"%WINDIR%\System32\notepad.exe",
            r"%WINDIR%\notepad.exe",
        ),
        "macos": (),
        "linux": (),
    },
    "spotify": {
        "label": "Spotify",
        "aliases": {"spotify"},
        "windows": (
            r"%APPDATA%\Spotify\Spotify.exe",
            r"%LOCALAPPDATA%\Microsoft\WindowsApps\Spotify.exe",
        ),
        "macos": ("/Applications/Spotify.app/Contents/MacOS/Spotify",),
        "linux": ("spotify",),
    },
    "discord": {
        "label": "Discord",
        "aliases": {"discord"},
        "windows": (r"%LOCALAPPDATA%\Discord\Update.exe",),
        "macos": ("/Applications/Discord.app/Contents/MacOS/Discord",),
        "linux": ("discord",),
    },
    "terminal": {
        "label": "Terminal",
        "aliases": {"terminal", "windows terminal", "command prompt"},
        "windows": (
            r"%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe",
            r"%WINDIR%\System32\cmd.exe",
        ),
        "macos": ("/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal",),
        "linux": ("x-terminal-emulator", "gnome-terminal", "konsole"),
    },
}


class ApplicationLauncher:
    REGISTRY_KEYS = (
        r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
        r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
    )

    def __init__(self, allowed=None):
        self.allowed = {
            str(k): Path(v).expanduser().resolve()
            for k, v in (allowed or {}).items()
            if isinstance(k, str) and isinstance(v, (str, os.PathLike))
        }

    @staticmethod
    def _require_windows():
        if sys.platform != "win32":
            raise RuntimeError("This desktop window operation requires Windows")

    @staticmethod
    def _platform_key() -> str:
        if sys.platform == "win32":
            return "windows"
        if sys.platform == "darwin":
            return "macos"
        if sys.platform.startswith("linux"):
            return "linux"
        return ""

    @staticmethod
    def _normalise_label(value: str) -> str:
        return " ".join(str(value or "").casefold().strip().split())

    @classmethod
    def common_app_key(cls, name: str) -> str | None:
        """Return a catalogue key only for a recognizable common application label."""
        normalised = cls._normalise_label(name)
        for key, metadata in _COMMON_APPS.items():
            if normalised in metadata["aliases"]:
                return key
        return None

    @staticmethod
    def _icon_executable(value):
        if not isinstance(value, str) or not value.strip():
            return None
        value = value.strip()
        if value.startswith('"'):
            end = value.find('"', 1)
            value = value[1:end] if end > 1 else value.strip('"')
        elif "," in value:
            value = value.rsplit(",", 1)[0].strip()
        path = Path(os.path.expandvars(value))
        return path if path.suffix.casefold() == ".exe" and path.is_file() else None

    @staticmethod
    def _path_is_file(value: str | os.PathLike) -> bool:
        try:
            return Path(value).expanduser().is_file()
        except (OSError, TypeError, ValueError):
            return False

    @classmethod
    def _catalogue_candidates(cls, key: str):
        metadata = _COMMON_APPS[key]
        platform_key = cls._platform_key()
        for candidate in metadata.get(platform_key, ()):
            # Windows entries use environment variables; no model text is interpolated here.
            expanded = os.path.expandvars(os.path.expanduser(candidate))
            path = Path(expanded)
            if platform_key == "windows" and not path.is_absolute():
                continue
            if platform_key in {"linux", "macos"} and "/" not in candidate:
                resolved = shutil.which(candidate)
                if resolved:
                    yield Path(resolved).resolve()
            elif cls._path_is_file(path) and (platform_key == "windows" or os.access(path, os.X_OK)):
                yield path.resolve()

    @classmethod
    def _matches_common(cls, app: InstalledApplication, key: str) -> bool:
        return cls.common_app_key(app.name) == key

    def detect_common(self, name: str) -> InstalledApplication | None:
        """Find one executable for a fixed common-app label without granting permission.

        This method never treats ``name`` as a path or command.  Windows registry/Start Menu
        discovery is consulted first, then the catalogue's fixed platform locations.  A missing
        result is normal and lets the UI offer its Desktop Control settings deep-link.
        """
        key = self.common_app_key(name)
        if key is None:
            return None
        if self._platform_key() == "windows":
            for app in self.detect_installed():
                if self._matches_common(app, key):
                    return app
        for path in self._catalogue_candidates(key):
            return InstalledApplication(_COMMON_APPS[key]["label"], path)
        return None

    def detect_installed(self):
        """Discover executable entries on Windows, macOS, or Linux.

        The Windows registry and Start Menu retain the previous behaviour.  Unix discovery is
        intentionally catalogue-based instead of scanning arbitrary directories.
        """
        platform_key = self._platform_key()
        if platform_key == "windows":
            found = {}
            try:
                import winreg
            except ImportError:
                return []
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for base in self.REGISTRY_KEYS:
                    try:
                        with winreg.OpenKey(hive, base) as root:
                            count = winreg.QueryInfoKey(root)[0]
                            for index in range(min(count, 5000)):
                                try:
                                    with winreg.OpenKey(root, winreg.EnumKey(root, index)) as entry:
                                        name = winreg.QueryValueEx(entry, "DisplayName")[0]
                                        icon = winreg.QueryValueEx(entry, "DisplayIcon")[0]
                                        executable = self._icon_executable(icon)
                                        if isinstance(name, str) and executable:
                                            found.setdefault(
                                                (name.casefold(), str(executable).casefold()),
                                                InstalledApplication(name, executable.resolve()),
                                            )
                                except (OSError, ValueError):
                                    continue
                    except OSError:
                        continue
            found.update({
                (app.name.casefold(), str(app.executable).casefold()): app
                for app in self._start_menu_apps()
            })
            return sorted(found.values(), key=lambda app: app.name.casefold())

        found = {}
        for key, metadata in _COMMON_APPS.items():
            for path in self._catalogue_candidates(key):
                found.setdefault((metadata["label"].casefold(), str(path).casefold()),
                                 InstalledApplication(metadata["label"], path))
        return sorted(found.values(), key=lambda app: app.name.casefold())

    def _start_menu_apps(self):
        if self._platform_key() != "windows":
            return []
        found = []
        try:
            import win32com.client
        except ImportError:
            return found
        folders = [
            Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
            Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
        ]
        shell = win32com.client.Dispatch("WScript.Shell")
        scanned = 0
        for folder in folders:
            if not folder.is_dir():
                continue
            for shortcut in folder.rglob("*.lnk"):
                scanned += 1
                if scanned > 5000:
                    return found
                try:
                    link = shell.CreateShortcut(str(shortcut))
                    path = Path(os.path.expandvars(link.TargetPath)).resolve()
                    if path.suffix.casefold() == ".exe" and path.is_file():
                        found.append(InstalledApplication(shortcut.stem, path))
                except Exception:
                    continue
        return found

    @staticmethod
    def _valid_allowlist_path(path: Path) -> bool:
        if not path.is_file():
            return False
        if sys.platform == "win32":
            return path.suffix.casefold() == ".exe"
        # On macOS the stored path is the executable inside an .app bundle.  Linux applications
        # have no required extension.  The executable bit is part of the allowlist validation;
        # no arguments or shell syntax are accepted.
        return os.access(path, os.X_OK)

    def allow(self, name, executable):
        path = Path(executable).expanduser().resolve()
        if not self._valid_allowlist_path(path):
            if sys.platform == "win32":
                raise ValueError("Allowlist accepts only an existing executable file")
            raise ValueError("Allowlist accepts only an existing application executable")
        if (not isinstance(name, str) or not name.strip() or len(name) > 100
                or any(ch in name for ch in "\\/:\n\r\t")):
            raise ValueError("Application alias is invalid")
        self.allowed[name] = path

    def remove(self, name):
        self.allowed.pop(name, None)

    def list_allowed(self):
        return dict(self.allowed)

    def launch(self, name):
        if name not in self.allowed:
            raise PermissionError("Application is not in the user-approved launch allowlist")
        path = self.allowed[name]
        if not self._valid_allowlist_path(path):
            raise FileNotFoundError("Allowlisted application executable no longer exists")
        kwargs = {
            "shell": False,
            "close_fds": True,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = (
                getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            )
        return subprocess.Popen([str(path)], **kwargs)


__all__ = ["ApplicationLauncher", "InstalledApplication"]
