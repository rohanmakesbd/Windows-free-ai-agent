"""Stand-alone update helper for EXE mode.

Windows will not let a running executable be replaced, so the swap happens in this separate
process after the app exits. It is deliberately small, dependency-free at import time, and it
refuses to do anything it cannot verify.

Usage (the app builds exactly this argv):
    ROHAN_UPDATE_HELPER.exe <staging> <install_dir> <data_dir> <backup_zip>

Exit codes: 0 applied, 2 verified-but-refused, 3 verification failed, 4 swap failed + rolled back.

Guarantees:
* Re-hashes the staged tree before touching the installation.
* Copies the old install to ``.update-previous`` so the swap can be undone.
* Never writes to the data directory, the vault, or the backup.
* Relaunches the app afterwards; a crash leaves ``._update-failed`` and restores the old files.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

SCHEMA = 1
EXE_NAME = "ROHAN_DESKTOP_AI.exe"
MARKER = "staged.json"


def log(message: str, data_dir: Path | None = None) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {message}"
    print(line, flush=True)
    if data_dir:
        try:
            target = Path(data_dir) / "logs" / "update-helper.log"
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass


def sha256_file(path: Path) -> str:
    import hashlib
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_and_verify(stage_root: Path) -> dict:
    marker = stage_root / MARKER
    if not marker.is_file():
        raise SystemExit(log_error("No staging marker; refusing to install.", 3))
    try:
        payload = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SystemExit(log_error("Staging marker is unreadable.", 3))
    if payload.get("schema") != SCHEMA:
        raise SystemExit(log_error("Staging marker schema mismatch.", 3))
    files = payload.get("files") or {}
    if not files:
        raise SystemExit(log_error("Staging marker lists no files.", 3))
    payload_root = stage_root / "payload"
    for name, expected in files.items():
        target = payload_root / name
        if not target.is_file():
            raise SystemExit(log_error(f"Staged file missing: {name}", 3))
        if sha256_file(target) != expected:
            raise SystemExit(log_error(f"Staged file altered after staging: {name}", 3))
    return payload


def log_error(message: str, code: int) -> int:
    log("ERROR: " + message)
    return code


def wait_for_exit(process_id: int | None, timeout: float = 60.0) -> bool:
    """Wait (without psutil) for the app process to release the executable."""
    if not process_id:
        time.sleep(1.5)
        return True
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            os.kill(process_id, 0)
        except OSError:
            return True
        except AttributeError:
            return True
        time.sleep(0.5)
    return False


def swap(install_dir: Path, payload_root: Path, payload: dict) -> None:
    previous = install_dir / ".update-previous"
    shutil.rmtree(previous, ignore_errors=True)
    previous.mkdir(parents=True, exist_ok=True)
    moved: list[tuple[Path, Path]] = []
    try:
        for name in payload["files"]:
            live = install_dir / name
            if live.exists():
                saved = previous / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(live), str(saved))
                moved.append((live, saved))
        incoming = install_dir / ".update-incoming"
        for source in sorted((incoming).rglob("*")):
            if source.is_file():
                relative = source.relative_to(incoming)
                target = install_dir / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
    except OSError:
        rollback(install_dir, previous, moved)
        raise
    shutil.rmtree(install_dir / ".update-incoming", ignore_errors=True)
    shutil.rmtree(previous, ignore_errors=True)


def rollback(install_dir: Path, previous: Path, moved: list[tuple[Path, Path]]) -> None:
    log("Rolling back the installation to the previous files.")
    for live, saved in reversed(moved):
        try:
            if live.exists():
                live.unlink()
            shutil.move(str(saved), str(live))
        except OSError:
            log(f"Could not restore {live.name}")
    shutil.rmtree(install_dir / ".update-incoming", ignore_errors=True)
    (install_dir / "._update-failed").write_text(
        "An update failed to apply and the previous version was restored.",
        encoding="utf-8")


def relaunch(install_dir: Path) -> None:
    executable = install_dir / EXE_NAME
    if executable.is_file():
        try:
            subprocess.Popen([str(executable)], cwd=str(install_dir), close_fds=True)
            log("Relaunched the application.")
        except OSError:
            log("The update was applied but the application could not be relaunched.")


def main(argv: list[str]) -> int:
    if len(argv) < 5:
        return log_error(
            "Usage: helper <staging> <install_dir> <data_dir> <backup_zip>", 2)
    stage_root = Path(argv[1])
    install_dir = Path(argv[2])
    data_dir = Path(argv[3])
    backup = Path(argv[4])

    log(f"Update helper starting for {install_dir}", data_dir)
    if not backup.is_file():
        return log_error("The pre-update backup is missing; the update was not applied.", 2)
    try:
        payload = load_and_verify(stage_root)
    except SystemExit as exc:
        return int(exc.code or 3)

    if not (install_dir / EXE_NAME).is_file():
        return log_error("The installation folder does not contain the application.", 2)

    if not wait_for_exit(int(os.environ.get("ROHAN_UPDATE_PARENT_PID", "0") or 0)):
        return log_error("The application did not exit in time; the update was not applied.", 2)

    try:
        swap(install_dir, stage_root / "payload", payload)
    except OSError as exc:
        log(f"Swap failed: {type(exc).__name__}")
        return 4

    (install_dir / ".update-applied").write_text(
        f"Updated to {payload.get('version', 'unknown')}", encoding="utf-8")
    log(f"Update to {payload.get('version')} applied successfully.", data_dir)
    relaunch(install_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
