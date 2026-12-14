"""Detect how the application is running, and apply updates differently for each mode.

The distinction matters because the two modes have completely different blast radius:

``source``  Python running from a project folder. Only tracked source files are replaced. The
            virtual environment, the user data directory, backups, and anything untracked are
            left exactly as they are. No privileged operation, no helper process.

``exe``     A frozen PyInstaller build. The running executable is locked by Windows, so a separate
            helper process waits for the app to exit, swaps the program files, and relaunches.
            User data lives outside the install directory and is never part of the swap.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from app.updater.staging import StagedUpdate, StagingError

# Directories that a source update may touch. Anything else is user territory.
SOURCE_OWNED_ROOTS = (
    "app/", "docs/", "scripts/", "assets/", "tests/",
)
SOURCE_OWNED_FILES = (
    "main.py", "README.md", "PROGRESS.md", "CHANGELOG.md", "requirements.txt",
    "requirements-dev.txt", "requirements-optional-windows.txt",
    "requirements-optional-voice.txt", "rohan_desktop_ai.spec", "LICENSE",
)
# Never written by an update, even if a malicious package asks.
PROTECTED_PARTS = (
    ".venv", "venv", ".git", "user-data", "__pycache__", "node_modules", "uploads",
    "dist", "build", "handoff", "validation-reports",
)


class ApplyError(RuntimeError):
    """The update could not be applied. The caller must roll back."""


@dataclass
class ApplyResult:
    mode: str
    installed_version: str
    written: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    reverted: list[str] = field(default_factory=list)
    needs_restart: bool = False
    helper_command: list[str] = field(default_factory=list)

    def summary(self) -> str:
        if self.mode == "exe":
            return (f"{len(self.written)} program files prepared for version "
                    f"{self.installed_version}; a helper will finish the swap after restart.")
        return (f"{len(self.written)} source files updated to {self.installed_version}"
                + (f", {len(self.reverted)} reverted" if self.reverted else ""))


def running_mode() -> str:
    """``exe`` when frozen by PyInstaller, otherwise ``source``."""
    if getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS"):
        return "exe"
    return "source"


def install_root() -> Path:
    """Directory the update replaces: the app folder (EXE) or the project root (source)."""
    if running_mode() == "exe":
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def is_protected(relative: str) -> bool:
    """True when a package path must never be written by an update."""
    parts = [p for p in Path(relative).as_posix().split("/") if p]
    if not parts:
        return True
    if any(part.lower() in PROTECTED_PARTS for part in parts):
        return True
    first = parts[0].lower()
    if first.endswith((".db", ".sqlite", ".log", ".pem", ".key")):
        return True
    return Path(relative).suffix.lower() in (".db", ".sqlite", ".db-wal", ".db-shm", ".log")


def is_source_owned(relative: str) -> bool:
    """True when a source-mode package is allowed to write this path."""
    posix = Path(relative).as_posix().lstrip("./")
    return posix.startswith(SOURCE_OWNED_ROOTS) or posix in SOURCE_OWNED_FILES


def _atomic_write(target: Path, data: bytes) -> None:
    temporary = target.with_suffix(target.suffix + ".new")
    temporary.parent.mkdir(parents=True, exist_ok=True)
    with temporary.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target)


def apply_source_update(staged: StagedUpdate, project_root: Path) -> ApplyResult:
    """Replace owned source files, keeping a byte-for-byte copy of what was overwritten."""
    root = Path(project_root).resolve()
    result = ApplyResult("source", staged.version)
    rollback_dir = root / ".update-rollback"
    written: list[tuple[Path, Path | None]] = []  # (target, saved-copy-or-None)

    try:
        for relative, _digest in sorted(staged.files.items()):
            if is_protected(relative):
                result.skipped.append(relative)
                continue
            if not is_source_owned(relative):
                result.skipped.append(relative)
                continue
            source = staged.root / relative
            target = (root / relative).resolve()
            if not str(target).startswith(str(root) + os.sep):
                raise ApplyError(f"Refusing to write outside the project: {relative}")
            saved = None
            if target.is_file():
                saved = rollback_dir / relative
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, saved)
            elif target.exists():
                raise ApplyError(f"Refusing to replace a non-file: {relative}")
            _atomic_write(target, source.read_bytes())
            written.append((target, saved))
            result.written.append(relative)
    except (OSError, ApplyError) as exc:
        for target, saved in reversed(written):
            try:
                if saved is not None:
                    shutil.copy2(saved, target)
                    result.reverted.append(target.relative_to(root).as_posix())
                elif target.is_file():
                    target.unlink()
                    result.reverted.append(target.relative_to(root).as_posix())
            except OSError:
                pass
        shutil.rmtree(rollback_dir, ignore_errors=True)
        if isinstance(exc, ApplyError):
            raise
        raise ApplyError(f"Source update failed ({type(exc).__name__}); changes reverted.") from None

    shutil.rmtree(rollback_dir, ignore_errors=True)
    result.needs_restart = True
    return result


def plan_exe_update(staged: StagedUpdate, install_dir: Path, data_root: Path,
                    backup_path: Path) -> list[str]:
    """Build the helper command. The helper is a sibling script or the frozen helper binary."""
    directory = Path(install_dir).resolve()
    helper_script = Path(__file__).resolve().parent / "helper.py"
    if running_mode() == "exe":
        candidate = directory / "ROHAN_UPDATE_HELPER.exe"
        if candidate.is_file():
            return [str(candidate), str(staged.root.parent), str(directory),
                    str(data_root), str(backup_path)]
    return [sys.executable, str(helper_script), str(staged.root.parent), str(directory),
            str(data_root), str(backup_path)]


def apply_exe_update(staged: StagedUpdate, install_dir: Path) -> ApplyResult:
    """Copy program files into a staging area beside the install, leaving the swap to the helper.

    Nothing in the live install directory is modified here. Windows holds a lock on the running
    executable, so the actual replacement happens after this process exits.
    """
    directory = Path(install_dir).resolve()
    result = ApplyResult("exe", staged.version, needs_restart=True)
    prepared = directory / ".update-incoming"
    if prepared.exists():
        shutil.rmtree(prepared, ignore_errors=True)
    try:
        for relative in sorted(staged.files):
            if is_protected(relative):
                result.skipped.append(relative)
                continue
            source = staged.root / relative
            target = (prepared / relative).resolve()
            if not str(target).startswith(str(prepared.resolve()) + os.sep):
                raise ApplyError(f"Refusing to prepare outside the install: {relative}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            result.written.append(relative)
    except (OSError, ApplyError) as exc:
        shutil.rmtree(prepared, ignore_errors=True)
        if isinstance(exc, ApplyError):
            raise
        raise ApplyError(
            f"Could not prepare the EXE update ({type(exc).__name__}). "
            "The installation was not modified.") from None
    if not result.written:
        shutil.rmtree(prepared, ignore_errors=True)
        raise ApplyError("The package contained no program files for an EXE update.")
    return result


def write_pending_update(data_root: Path, payload: dict) -> Path:
    """Record the update intent so the helper and the next launch can find it."""
    path = Path(data_root) / "updates" / "pending.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def read_pending_update(data_root: Path) -> dict | None:
    path = Path(data_root) / "updates" / "pending.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def clear_pending_update(data_root: Path) -> None:
    try:
        (Path(data_root) / "updates" / "pending.json").unlink()
    except OSError:
        pass


def installed_version(project_root: Path | None = None) -> str:
    """Read APP_VERSION from the installed tree, not from the copy already imported.

    After a source update the freshly written ``app/version.py`` is the installed truth; the
    module in memory still holds the old constant until the process restarts.
    """
    import ast

    root = Path(project_root) if project_root else install_root()
    version_file = root / "app" / "version.py"
    try:
        tree = ast.parse(version_file.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return ""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "APP_VERSION":
                    value = getattr(node.value, "value", None)
                    if isinstance(value, str):
                        return value
    return ""


def health_check(expected_version: str, data_root: Path,
                 project_root: Path | None = None,
                 check_version: bool = True) -> tuple[bool, str]:
    """Post-update sanity check: installed version matches and local data still opens.

    ``check_version=False`` is used for EXE mode, where the program files are only swapped after
    the app exits; the helper performs the version check after the swap.
    """
    from app.database.db_manager import Database
    from app.updater.backup import database_path

    if check_version:
        found = installed_version(project_root)
        if not found:
            return False, "Could not read the installed version after the update."
        if found != expected_version:
            return False, (f"Installed version is {found} but {expected_version} was expected.")
    db_file = database_path(data_root)
    if db_file.is_file():
        try:
            database = Database(db_file)
            with database.connect() as conn:
                conn.execute("SELECT 1 FROM settings LIMIT 1").fetchone()
        except Exception:
            return False, "The local database could not be opened after the update."
    return True, "Health check passed; local data opens and the installed version matches."


__all__ = [
    "ApplyError", "ApplyResult", "StagingError", "apply_exe_update", "apply_source_update",
    "clear_pending_update", "health_check", "install_root", "is_protected", "is_source_owned",
    "installed_version", "plan_exe_update", "read_pending_update", "running_mode",
    "write_pending_update",
]
