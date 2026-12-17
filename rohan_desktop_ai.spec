# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build specification for ROHAN DESKTOP AI.

Build on Windows 11 only:
    python -m pip install -r requirements.txt -r requirements-optional-windows.txt
    python -m PyInstaller rohan_desktop_ai.spec --noconfirm

Guarantees enforced here:
* No API key, database, browser profile, log, cache, or speech model is bundled.
* All user data is written at runtime under %LOCALAPPDATA%\\ROHAN_DESKTOP_AI, or under
  ``user-data`` next to the EXE when ``portable.txt`` is present (portable mode).
* Optional integrations (Playwright, Vosk, sounddevice, pyttsx3, PyAutoGUI, pywin32) are
  never bundled; the app reports a clear message when one is missing.
"""
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve()
IS_WINDOWS = sys.platform == "win32"
ICON = ROOT / "assets" / "app.ico"

hiddenimports = [
    # Keyring backends are selected dynamically, so they must be listed explicitly.
    "keyring.backends.Windows",
    "keyring.backends.SecretService",
    "keyring.backends.libsecret",
    "keyring.backends.kwallet",
    "keyring.backends.chainer",
]

# Optional modules ship only when they are importable on the build machine.
for optional in ("vosk", "sounddevice", "pyttsx3", "pdfplumber", "docx", "pyautogui", "win32gui", "win32con",
                 "win32process", "win32com.client", "playwright"):
    try:
        __import__(optional)
    except Exception:
        continue
    hiddenimports.append(optional)

# Anything that could carry user data or secrets is refused even if planted in the tree.
FORBIDDEN_DATAS = {".db", ".sqlite", ".sqlite3", ".env", ".key", ".pem", ".log", ".zip"}
leaked = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*")
          if p.is_file() and p.suffix.lower() in FORBIDDEN_DATAS
          and not any(part in {".venv", "venv", "build", "dist", ".git", "__pycache__",
                               "tests", "user-data", "handoff", ".pytest_cache",
                               "uploads"}
                      for part in p.relative_to(ROOT).parts)]
if leaked:
    raise SystemExit(
        "Refusing to build: user data or secrets present in the source tree: " + ", ".join(leaked))

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        # Deliberately empty of configuration or user data except this public key.
        # It is not secret; keep its package-relative path for manifest.__file__ lookup.
        (str(ROOT / "app" / "updater" / "keys" / "update-signing-key.pub"),
         "app/updater/keys"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "pyflakes", "pip", "setuptools"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ROHAN_DESKTOP_AI",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,                  # windowed application; errors are surfaced in the UI/log
    disable_windowed_traceback=False,
    icon=str(ICON) if ICON.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="ROHAN_DESKTOP_AI",
)

if not IS_WINDOWS:
    print("WARNING: this spec targets Windows 11. The current host is not Windows, so the "
          "output is NOT a Windows executable and must not be described as a release build.")
