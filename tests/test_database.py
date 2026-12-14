from app.database.db_manager import Database

def test_local_settings_history_permissions(tmp_path):
 db=Database(tmp_path/"test.db"); db.set_setting("theme","dark"); assert db.setting("theme")=="dark"
 db.add_message("user","hello"); assert db.messages()[0]["content"]=="hello"
 db.log_permission("delete", "rejected")
 db.record_usage("Groq",5,7); db.record_usage("Groq",2,1); db.record_usage("Cerebras",estimated_tokens=13); db.record_usage("OpenRouter",reported_total=21)
 rows={row['provider']:row for row in db.usage()}
 assert rows['Groq']=={"provider":"Groq","requests":2,"reported_tokens":15,"estimated_tokens":0}
 assert rows['Cerebras']['reported_tokens']==0 and rows['Cerebras']['estimated_tokens']==13
 assert rows['OpenRouter']['reported_tokens']==21
 db.clear_history(); assert db.messages()==[]
 with db.connect() as conn: assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower()=="wal"
 reopened=Database(db.path); assert reopened.setting("theme")=="dark"

def test_backup_restore_integrity_and_pre_restore_snapshot(tmp_path):
 db=Database(tmp_path/"live.db"); db.set_setting("state","before")
 backup=db.backup(tmp_path/"backups"/"before.db")
 db.set_setting("state","after"); db.restore(backup)
 assert db.setting("state")=="before"
 assert list((tmp_path/"backups").glob("app-*.db"))

def test_reject_invalid_or_self_restore_without_changing_database(tmp_path):
 import pytest
 db=Database(tmp_path/"live.db"); db.set_setting('important','keep')
 with pytest.raises(ValueError): db.restore(db.path)
 bad=tmp_path/"bad.db"; bad.write_text("not a database")
 with pytest.raises(Exception): db.restore(bad)
 blank=tmp_path/"blank.db"
 import sqlite3
 with sqlite3.connect(blank):pass
 with pytest.raises(ValueError,match='compatible'): db.restore(blank)
 assert db.setting('important')=='keep'
