"""Chats: the sidebar's list of conversations and the schema-3 migration that creates it."""
import sqlite3

from app.database.db_manager import Database


def test_messages_are_kept_per_conversation_and_newest_chat_comes_first(tmp_path):
    db = Database(tmp_path / "chats.db")
    first = db.create_conversation("Homework help")
    second = db.create_conversation("Open Notepad")
    db.add_message("user", "2 + 2?", first)
    db.add_message("assistant", "4", first)
    db.add_message("user", "hello", second)
    assert [m["content"] for m in db.messages(conversation_id=first)] == ["2 + 2?", "4"]
    assert [m["content"] for m in db.messages(conversation_id=second)] == ["hello"]
    with db.connect() as conn:  # make the order depend on activity, not on creation time
        conn.execute("UPDATE conversations SET updated_at='2000-01-01 00:00:00' WHERE id=?", (second,))
    assert [c["id"] for c in db.conversations()] == [first, second]


def test_titles_are_one_line_and_short():
    assert Database.conversation_title("  hello\n\nworld  ") == "hello world"
    long_title = Database.conversation_title("x" * 200)
    assert len(long_title) == 48 and long_title.endswith("\u2026")
    assert Database.conversation_title("   ") == "New chat"


def test_search_rename_and_delete(tmp_path):
    db = Database(tmp_path / "chats.db")
    keep = db.create_conversation("Bangla poem")
    gone = db.create_conversation("100% done_task")
    db.add_message("user", "x", gone)
    assert [c["id"] for c in db.conversations("POEM")] == [keep]
    assert [c["id"] for c in db.conversations("100%")] == [gone]   # % and _ are literal, not wildcards
    assert db.conversations("1_0") == []
    db.rename_conversation(keep, "  A   better title ")
    assert db.conversations("better")[0]["title"] == "A better title"
    db.delete_conversation(gone)
    assert [c["id"] for c in db.conversations()] == [keep]
    assert db.messages(conversation_id=gone) == []


def test_clear_history_removes_every_chat(tmp_path):
    db = Database(tmp_path / "chats.db")
    chat = db.create_conversation("temporary")
    db.add_message("user", "hi", chat)
    db.clear_history()
    assert db.conversations() == [] and db.messages() == []


def test_old_flat_history_becomes_one_chat_named_after_the_first_question(tmp_path):
    path = tmp_path / "v2.db"
    with sqlite3.connect(path) as legacy:
        legacy.executescript('''
            CREATE TABLE conversation_history(id INTEGER PRIMARY KEY, role TEXT NOT NULL, content TEXT NOT NULL,
                                              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            INSERT INTO conversation_history(role,content,created_at) VALUES('user','What is a volcano?','2026-01-01 10:00:00');
            INSERT INTO conversation_history(role,content,created_at) VALUES('assistant','A mountain that erupts.','2026-01-01 10:01:00');
            PRAGMA user_version=2;
        ''')
    db = Database(path)
    (chat,) = db.conversations()
    assert chat["title"] == "What is a volcano?"
    assert (chat["created_at"], chat["updated_at"]) == ("2026-01-01 10:00:00", "2026-01-01 10:01:00")
    assert [m["role"] for m in db.messages(conversation_id=chat["id"])] == ["user", "assistant"]
    with sqlite3.connect(path) as check:
        assert check.execute("PRAGMA user_version").fetchone()[0] == 3
    again = Database(path)  # reopening must not duplicate the adopted chat
    assert len(again.conversations()) == 1


def test_a_backup_with_chats_can_be_restored(tmp_path):
    live = Database(tmp_path / "live.db")
    chat = live.create_conversation("kept")
    live.add_message("user", "remember me", chat)
    backup = live.backup(tmp_path / "backups" / "with-chats.db")
    live.clear_history()
    live.restore(backup)
    assert [c["title"] for c in live.conversations()] == ["kept"]
    assert live.messages(conversation_id=chat)[0]["content"] == "remember me"


def test_a_single_chat_can_be_looked_up_and_a_deleted_one_is_gone(tmp_path):
    db = Database(tmp_path / "chats.db")
    chat = db.create_conversation("Look me up")
    assert db.conversation(chat)["title"] == "Look me up"
    db.delete_conversation(chat)
    assert db.conversation(chat) is None
