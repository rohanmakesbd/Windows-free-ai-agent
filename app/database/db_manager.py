import sqlite3
from contextlib import contextmanager, closing
from pathlib import Path
from datetime import datetime, timezone
from threading import RLock
from app.utils.paths import data_dir

SCHEMA = '''
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_providers (name TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0, model TEXT, last_test TEXT);
CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, title TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, details TEXT);
CREATE TABLE IF NOT EXISTS permission_logs (id INTEGER PRIMARY KEY, action TEXT NOT NULL, decision TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS conversation_history (id INTEGER PRIMARY KEY, role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS usage_statistics (provider TEXT PRIMARY KEY, requests INTEGER NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0);
'''
class Database:
    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "database" / "app.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock=RLock()
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(SCHEMA)
            version=conn.execute("PRAGMA user_version").fetchone()[0]
            usage_columns={row[1] for row in conn.execute("PRAGMA table_info(usage_statistics)")}
            task_columns={row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
            if "reported_tokens" not in usage_columns:conn.execute("ALTER TABLE usage_statistics ADD COLUMN reported_tokens INTEGER NOT NULL DEFAULT 0")
            if "estimated_tokens" not in usage_columns:conn.execute("ALTER TABLE usage_statistics ADD COLUMN estimated_tokens INTEGER NOT NULL DEFAULT 0")
            if "updated_at" not in task_columns:
                conn.execute("ALTER TABLE tasks ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''")
                conn.execute("UPDATE tasks SET updated_at=created_at WHERE updated_at=''")
            if version < 2:
                conn.execute("UPDATE usage_statistics SET reported_tokens=tokens WHERE reported_tokens=0")
                conn.execute("PRAGMA user_version=2")
    @contextmanager
    def connect(self):
        with self._lock:
            conn=sqlite3.connect(self.path,timeout=10)
            conn.row_factory=sqlite3.Row
            conn.execute("PRAGMA busy_timeout=10000")
            conn.execute("PRAGMA synchronous=NORMAL")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
    def setting(self, key: str, default: str = "") -> str:
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row[0] if row else default
    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
    def log_permission(self, action: str, decision: str) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO permission_logs(action,decision) VALUES(?,?)", (action[:300], decision[:30]))
    def add_message(self, role: str, content: str) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO conversation_history(role,content) VALUES(?,?)", (role, content))
    def messages(self, limit: int = 40):
        with self.connect() as db:
            rows = db.execute("SELECT role,content FROM conversation_history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in reversed(rows)]
    def create_task(self, task_id: str, title: str, status: str) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO tasks(id,title,status) VALUES(?,?,?)", (task_id,title,status))
    def update_task(self, task_id: str, status: str, details: str = "") -> None:
        with self.connect() as db:
            db.execute("UPDATE tasks SET status=?,details=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (status,details[:1000],task_id))
    def tasks(self, limit: int = 100):
        with self.connect() as db:
            rows=db.execute("SELECT id,title,status,created_at,updated_at,details FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    def clear_history(self) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM conversation_history")
    def record_usage(self, provider: str, prompt_tokens: int | None = None, completion_tokens: int | None = None, estimated_tokens: int = 0, reported_total: int | None = None) -> None:
        reported=max(0,int(reported_total)) if reported_total is not None else max(0,int(prompt_tokens or 0))+max(0,int(completion_tokens or 0)) if prompt_tokens is not None or completion_tokens is not None else 0
        estimated=max(0,int(estimated_tokens))
        with self.connect() as db:
            db.execute("INSERT INTO usage_statistics(provider,requests,tokens,reported_tokens,estimated_tokens) VALUES(?,1,?,?,?) ON CONFLICT(provider) DO UPDATE SET requests=requests+1,tokens=tokens+excluded.tokens,reported_tokens=reported_tokens+excluded.reported_tokens,estimated_tokens=estimated_tokens+excluded.estimated_tokens", (provider,reported,reported,estimated))
    def usage(self):
        with self.connect() as db: rows=db.execute("SELECT provider,requests,reported_tokens,estimated_tokens FROM usage_statistics ORDER BY provider").fetchall()
        return [dict(r) for r in rows]
    def clear_tasks(self) -> None:
        with self.connect() as db: db.execute("DELETE FROM tasks")
    def clear_permission_logs(self) -> None:
        with self.connect() as db: db.execute("DELETE FROM permission_logs")
    def backup(self, destination: Path | None = None) -> Path:
        """Create a consistent local SQLite backup using SQLite's online backup API."""
        if destination is None:
            directory=self.path.parent/"backups"; directory.mkdir(parents=True,exist_ok=True)
            destination=directory/f"app-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.db"
        destination=Path(destination); destination.parent.mkdir(parents=True,exist_ok=True)
        if destination.resolve()==self.path.resolve(): raise ValueError("Backup destination must differ from active database")
        if destination.exists():raise FileExistsError("Refusing to overwrite an existing backup file")
        with self.connect() as source, closing(sqlite3.connect(destination)) as target: source.backup(target)
        return destination
    @staticmethod
    def _validate_backup(path: Path) -> None:
        with closing(sqlite3.connect(path)) as check:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok": raise ValueError("Backup failed SQLite integrity check")
            tables={row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required={"settings","api_providers","tasks","permission_logs","conversation_history","usage_statistics"}
            if not required.issubset(tables): raise ValueError("File is not a compatible ROHAN DESKTOP AI database backup")
            if check.execute("PRAGMA user_version").fetchone()[0] not in (0,1,2): raise ValueError("Backup schema version is not supported")
    def restore(self, source: Path) -> None:
        """Restore only a valid SQLite backup. Caller must obtain explicit user approval."""
        with self._lock:self._restore_locked(source)
    def _restore_locked(self,source: Path) -> None:
        source=Path(source).resolve()
        if source==self.path.resolve(): raise ValueError("Cannot restore database from itself")
        if not source.is_file(): raise FileNotFoundError("Backup file does not exist")
        self._validate_backup(source)
        self.backup()
        temp=self.path.with_suffix(self.path.suffix+".restore.tmp")
        try:
            with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(temp)) as dst: src.backup(dst)
            migrated=Database(temp)
            with migrated.connect() as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                conn.execute("PRAGMA journal_mode=DELETE")
            del migrated
            self._validate_backup(temp)
            with self.connect() as current:current.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            for suffix in ("-wal","-shm","-journal"):
                sidecar=Path(str(temp)+suffix)
                if sidecar.exists():sidecar.unlink()
            temp.replace(self.path)
            with self.connect() as restored:restored.execute("PRAGMA journal_mode=WAL")
        finally:
            if temp.exists(): temp.unlink()
