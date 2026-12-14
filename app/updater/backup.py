"""Backup before an update, and restore if the new version fails its health check.

Nothing here deletes user data. A backup is a copy of the SQLite database, its WAL/SHM sidecars,
and the small ``config/`` and ``update-cache.json`` files. Credentials are never included: they
live in the OS vault and are untouched by any update.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

BACKUP_PREFIX = "pre-update-"


class BackupError(RuntimeError):
    pass


@dataclass
class BackupResult:
    path: Path
    size: int
    database_ok: bool
    created_at: str

    def describe(self) -> str:
        state = "verified" if self.database_ok else "created (integrity check inconclusive)"
        return f"{self.path.name} ({self.size:,} bytes, {state})"


def _utc_stamp() -> str:
    """Second resolution plus microseconds: two backups in one second must both survive."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")


def database_path(data_root: Path) -> Path:
    return Path(data_root) / "database" / "app.db"


def _integrity_check(db_file: Path) -> bool:
    try:
        with sqlite3.connect(f"file:{db_file}?mode=ro", uri=True) as conn:
            row = conn.execute("PRAGMA integrity_check").fetchone()
        return bool(row) and str(row[0]).lower() == "ok"
    except sqlite3.Error:
        return False


def create_pre_update_backup(data_root: Path, version_from: str = "",
                             destination: Path | None = None) -> BackupResult:
    """Zip the local data that an update must preserve. Returns where it went."""
    root = Path(data_root)
    stamp = _utc_stamp()
    target = Path(destination) if destination else (
        root / "database" / "backups" / f"{BACKUP_PREFIX}{stamp}.zip")
    target.parent.mkdir(parents=True, exist_ok=True)
    db_file = database_path(root)
    if not db_file.is_file():
        raise BackupError("No local database found to back up.")

    db_ok = _integrity_check(db_file)
    metadata = {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "version_from": version_from,
        "database_integrity": "ok" if db_ok else "unknown",
        "files": [],
    }
    temporary = target.with_suffix(".zip.part")
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in ("database/app.db", "database/app.db-wal", "database/app.db-shm"):
                source = root / name
                if source.is_file():
                    archive.write(source, name)
                    metadata["files"].append(name)
            config_dir = root / "config"
            if config_dir.is_dir():
                for item in sorted(config_dir.rglob("*")):
                    if item.is_file():
                        relative = item.relative_to(root).as_posix()
                        archive.write(item, relative)
                        metadata["files"].append(relative)
            cache_file = root / "update-cache.json"
            if cache_file.is_file():
                archive.writestr("update-cache.json", cache_file.read_bytes())
                metadata["files"].append("update-cache.json")
            archive.writestr("backup-metadata.json", json.dumps(metadata, indent=2))
        temporary.replace(target)
    except (OSError, zipfile.BadZipFile) as exc:
        _unlink(temporary)
        raise BackupError(f"Could not create the pre-update backup: {type(exc).__name__}") from None
    return BackupResult(target, target.stat().st_size, db_ok, metadata["created_at"])


def restore_backup(backup_path: Path, data_root: Path) -> list[str]:
    """Copy the backed-up database back. Never deletes anything outside the backup's file list."""
    backup_path, root = Path(backup_path), Path(data_root)
    if not backup_path.is_file():
        raise BackupError("The backup file is missing.")
    restored: list[str] = []
    try:
        with zipfile.ZipFile(backup_path) as archive:
            names = archive.namelist()
            if any(".." in n or n.startswith("/") for n in names):
                raise BackupError("Backup contains an unsafe path; restore refused.")
            # The live database is fenced off before its files are replaced.
            wal = root / "database" / "app.db-wal"
            if wal.is_file():
                try:
                    with sqlite3.connect(database_path(root)) as conn:
                        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except sqlite3.Error:
                    pass
            for name in names:
                if name in ("backup-metadata.json",) or name.endswith("-shm"):
                    continue
                if not (name.startswith("database/") or name.startswith("config/")
                        or name == "update-cache.json"):
                    continue
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as source, target.open("wb") as sink:
                    shutil.copyfileobj(source, sink)
                restored.append(name)
    except (OSError, zipfile.BadZipFile) as exc:
        raise BackupError(f"Restore failed: {type(exc).__name__}") from None
    if "database/app.db" not in restored:
        raise BackupError("Backup did not contain a database to restore.")
    return restored


def prune_backups(backup_dir: Path, keep: int = 5) -> list[Path]:
    """Keep the newest ``keep`` pre-update backups. Returns the ones removed."""
    directory = Path(backup_dir)
    if not directory.is_dir():
        return []
    files = sorted((p for p in directory.glob(f"{BACKUP_PREFIX}*.zip")),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    removed = []
    for stale in files[keep:]:
        try:
            stale.unlink()
            removed.append(stale)
        except OSError:
            pass
    return removed


def newest_backup(backup_dir: Path) -> Path | None:
    directory = Path(backup_dir)
    if not directory.is_dir():
        return None
    files = sorted(directory.glob(f"{BACKUP_PREFIX}*.zip"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def wait_for_stable(path: Path, seconds: float = 0.2) -> bool:
    """Cheap helper used by tests and the helper to avoid reading a half-written file."""
    first = path.stat().st_size if path.is_file() else -1
    time.sleep(seconds)
    second = path.stat().st_size if path.is_file() else -2
    return first == second
