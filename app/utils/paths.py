"""Per-user data location and portable mode.

Default (installed / normal run):
    Windows  %LOCALAPPDATA%\\ROHAN_DESKTOP_AI
    Other    ~/.local/share/ROHAN_DESKTOP_AI

Portable mode:
    Put a file named ``portable.txt`` next to the executable/project root, or set
    ROHAN_PORTABLE=1. Data then lives in ``<app folder>/user-data`` so the app can run from a
    USB stick. Credentials still go to the OS vault: a portable profile never weakens secrets.
"""
from pathlib import Path
import os

APP_DIR_NAME = "ROHAN_DESKTOP_AI"
PORTABLE_MARKER = "portable.txt"
_SUBDIRECTORIES = ("database/backups", "logs", "cache", "browser_profiles",
                   "voice_models", "temporary", "exports", "config")


def app_root() -> Path:
    """Folder containing the running application (works frozen and from source)."""
    import sys
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def is_portable() -> bool:
    flag = os.environ.get("ROHAN_PORTABLE", "").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False
    return (app_root() / PORTABLE_MARKER).is_file()


def data_dir() -> Path:
    """Return the per-user (or portable) data directory, creating its subfolders."""
    if is_portable():
        path = app_root() / "user-data"
    else:
        root = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share"))
        path = root / APP_DIR_NAME
    for name in _SUBDIRECTORIES:
        (path / name).mkdir(parents=True, exist_ok=True)
    return path


def describe_mode() -> str:
    return f"portable ({data_dir()})" if is_portable() else f"installed ({data_dir()})"
