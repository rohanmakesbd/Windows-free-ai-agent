import sqlite3
import shutil
import pytest
from app.database.db_manager import Database

def test_v1_usage_schema_migrates_and_preserves_data(tmp_path):
 path=tmp_path/'legacy.db'
 with sqlite3.connect(path) as db:
  db.executescript('''
   CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
   CREATE TABLE api_providers(name TEXT PRIMARY KEY,enabled INTEGER DEFAULT 0,model TEXT,last_test TEXT);
   CREATE TABLE tasks(id INTEGER PRIMARY KEY,title TEXT,status TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP,details TEXT);
   INSERT INTO tasks(id,title,status,details) VALUES(1,'legacy task','completed','done');
   CREATE TABLE permission_logs(id INTEGER PRIMARY KEY,action TEXT,decision TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
   CREATE TABLE conversation_history(id INTEGER PRIMARY KEY,role TEXT,content TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
   CREATE TABLE usage_statistics(provider TEXT PRIMARY KEY,requests INTEGER NOT NULL DEFAULT 0,tokens INTEGER NOT NULL DEFAULT 0);
   INSERT INTO usage_statistics(provider,requests,tokens) VALUES('Groq',3,42);
   PRAGMA user_version=1;
  ''')
 legacy=tmp_path/'legacy-backup.db'; shutil.copy2(path,legacy)
 migrated=Database(path)
 assert migrated.usage()==[{'provider':'Groq','requests':3,'reported_tokens':42,'estimated_tokens':0}]
 assert migrated.tasks()[0]['updated_at']==migrated.tasks()[0]['created_at']
 with sqlite3.connect(path) as db: assert db.execute('PRAGMA user_version').fetchone()[0]==3
 live=Database(tmp_path/'restore-target.db'); live.restore(legacy)
 assert live.usage()==[{'provider':'Groq','requests':3,'reported_tokens':42,'estimated_tokens':0}]
 assert live.tasks()[0]['updated_at']==live.tasks()[0]['created_at']

def test_failed_restore_migration_keeps_live_db_and_backup(tmp_path):
 live=Database(tmp_path/'live.db'); live.set_setting('preserve','yes')
 malformed=tmp_path/'malformed.db'
 with sqlite3.connect(malformed) as db:
  db.executescript('''
   CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT);
   CREATE TABLE api_providers(name TEXT PRIMARY KEY);
   CREATE TABLE tasks(id INTEGER PRIMARY KEY,title TEXT,status TEXT,details TEXT);
   CREATE TABLE permission_logs(id INTEGER PRIMARY KEY,action TEXT,decision TEXT);
   CREATE TABLE conversation_history(id INTEGER PRIMARY KEY,role TEXT,content TEXT);
   CREATE TABLE usage_statistics(provider TEXT PRIMARY KEY,requests INTEGER,tokens INTEGER);
   PRAGMA user_version=1;
  ''')
 with pytest.raises(sqlite3.OperationalError):live.restore(malformed)
 assert live.setting('preserve')=='yes'
 assert list((tmp_path/'backups').glob('app-*.db'))
 assert not live.path.with_suffix('.db.restore.tmp').exists()
