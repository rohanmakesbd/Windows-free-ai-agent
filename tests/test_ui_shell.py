"""The chat-first window: sidebar, chats, settings navigation and the input box.

Skipped where Qt cannot load (for example a bare Linux image without OpenGL libraries).
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # pragma: no cover - depends on the machine
    pytest.skip(f"Qt is not available here: {exc}", allow_module_level=True)

from app.providers.catalog import CONFIGS

PAGES = ["Dashboard", "AI Chat", "API Manager", "Models", "Tasks", "Permissions", "Voice",
         "Desktop Control", "Browser", "Update Center", "History & Settings"]


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ROHAN_PORTABLE", raising=False)
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)   # keep window geometry out of the real registry
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "qsettings"))
    from app.ui import main_window
    monkeypatch.setattr(main_window.MainWindow, "_credential_exists", lambda self, name: False)
    win = main_window.MainWindow()
    win.resize(1100, 720)
    win.show()
    qapp.processEvents()
    yield win
    win.close()
    qapp.processEvents()


def keys(window):
    return [window.nav.item(i).data(Qt.ItemDataRole.UserRole) for i in range(window.nav.count())]


def test_every_page_is_still_there_and_the_chat_screen_is_hidden_from_the_settings_list(window):
    assert keys(window) == PAGES and window.pages.count() == 11
    assert window.nav.item(window.nav_row("AI Chat")).isHidden()
    assert all(not window.nav.item(i).isHidden() for i in range(window.nav.count()) if PAGES[i] != "AI Chat")
    assert window.pages.currentIndex() == window.nav_row("AI Chat") and not window.settings_open()


def test_the_home_screen_greets_by_name_and_hides_the_transcript(window):
    window.db.set_setting("user_name", "Rohan")
    window.refresh_greeting()
    assert window.chat_page.greeting.text().endswith(", Rohan")
    assert window.chat_page.transcript.isHidden() and not window.chat_page.hero.isHidden()


def test_the_first_message_creates_a_named_chat_that_the_sidebar_lists(window):
    chat = window.ensure_conversation("What is a volcano?")
    window.db.add_message("user", "What is a volcano?", chat)
    window.refresh_chat_list()
    assert window.sidebar.list.count() == 1 and window.sidebar.list.item(0).text() == "What is a volcano?"
    assert window.ensure_conversation("a second question") == chat            # same chat while it is open
    window.new_chat()
    assert window.current_conversation_id is None and window.chat_page.transcript.isHidden()
    assert window.sidebar.list.count() == 1                                    # the chat is kept
    window.open_conversation(chat)
    assert window.current_conversation_id == chat and not window.chat_page.transcript.isHidden()
    assert window.chat_page.title.text() == "What is a volcano?"


def test_search_filters_the_chat_list(window):
    window.db.create_conversation("Bangla poem")
    window.db.create_conversation("Open Notepad")
    window.refresh_chat_list()
    assert window.sidebar.list.count() == 2
    window.sidebar.search.setText("notepad")
    assert [window.sidebar.list.item(i).text() for i in range(window.sidebar.list.count())] == ["Open Notepad"]
    window.sidebar.search.setText("zzz")
    assert window.sidebar.list.count() == 0 and not window.sidebar.empty.isHidden()


def test_settings_replaces_the_sidebar_and_the_back_button_returns(window):
    window.open_settings("API Manager")
    assert window.settings_open() and window.current_settings_key() == "API Manager"
    assert window.pages.currentIndex() == window.nav_row("API Manager")
    window.open_settings("Update Center")
    assert window.pages.currentIndex() == window.nav_row("Update Center")
    window.close_settings()
    assert not window.settings_open() and window.pages.currentIndex() == window.nav_row("AI Chat")
    window.open_settings()                                                      # remembers the last page
    assert window.current_settings_key() == "Update Center"


def test_the_language_setting_retranslates_the_chat_screen(window):
    assert window.sidebar.new_btn.text() == "নতুন চ্যাট"
    window.db.set_setting("language", "English")
    window.apply_language()
    assert window.sidebar.new_btn.text() == "New chat" and window.nav.item(window.nav_row("Voice")).text() == "Voice"
    assert window.chat_input.placeholderText() == "How can I help you today?"


def test_computer_task_mode_changes_the_hint_and_a_new_chat_resets_it(window):
    window.set_compose_mode("action")
    assert "Notepad" in window.chat_input.placeholderText() and window.compose_mode == "action"
    window.new_chat()
    assert window.compose_mode == "chat"


def test_enter_submits_and_shift_enter_adds_a_line(window):
    sent = []
    window.chat_input.submitted.connect(lambda: sent.append(True))
    window.chat_input.setText("hello")
    QTest.keyClick(window.chat_input, Qt.Key.Key_Return)
    assert sent == [True] and window.chat_input.text() == "hello"
    QTest.keyClick(window.chat_input, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert window.chat_input.text() == "hello\n"


def test_sending_without_a_key_explains_why_and_keeps_the_text(window):
    window.chat_input.setText("hello")
    window.send_chat()
    assert window.chat_input.text() == "hello" and window.chat_status.text()
    assert window.current_conversation_id is None and window.db.conversations() == []
    assert not window.chat_page.banner.isHidden()


def test_a_late_reply_is_saved_in_its_own_chat(window):
    first, second = window.db.create_conversation("first"), window.db.create_conversation("second")
    window.open_conversation(second)
    window._chat_busy, window._pending_conversation = True, first
    window.chat_reply("late answer", None, None, "", first)
    assert [m["content"] for m in window.db.messages(conversation_id=first)] == ["late answer"]
    assert window.db.messages(conversation_id=second) == []
    assert window.transcript.last_assistant_text() == "" and window._chat_busy is False


def test_the_provider_chip_lists_every_provider_and_remembers_the_choice(window):
    names = list(CONFIGS)
    actions = window._provider_menu.actions()
    assert [a.text().split(" (")[0] for a in actions] == names
    actions[1].trigger()
    assert window.db.setting("default_provider", "") == names[1]
    assert window.chat_page.provider_chip.text() == names[1]


def test_a_narrow_window_folds_the_sidebar_away_and_a_wide_one_brings_it_back(window, qapp):
    window.resize(700, 600)
    qapp.processEvents()
    assert window.left_stack.isHidden() and not window.chat_page.toggle.isHidden()
    window.resize(1100, 720)
    qapp.processEvents()
    assert not window.left_stack.isHidden() and window.chat_page.toggle.isHidden()


def test_clearing_history_removes_every_chat_and_returns_home(window):
    chat = window.ensure_conversation("temporary")
    window.db.add_message("user", "temporary", chat)
    window.clear_chat()
    assert window.db.conversations() == [] and window.current_conversation_id is None
    assert window.sidebar.list.count() == 0


def test_replies_render_markdown_and_expose_the_text_for_reading_aloud(window):
    window.transcript.add_assistant("**Hello** there\n\n- one\n- two")
    assert window.transcript.last_assistant_text().startswith("**Hello**")
    view = window.transcript._selectables[-1]
    assert "Hello there" in view.toPlainText() and view.heightForWidth(400) > 20


# ---- the whole path: input box -> background worker -> database -> transcript -------------------
def wait_until(qapp, condition, timeout=5.0):
    import time
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        qapp.processEvents()
        QTest.qWait(10)
    assert condition(), "timed out waiting for the background worker"


class StubEngine:
    """Stands in for AIEngine so no network or credential vault is touched."""
    last_usage = {"available": False}
    response_received = True
    last_response_text = ""
    fail = False

    def __init__(self, credentials, provider, model=None):
        self.provider = provider

    def chat(self, messages):
        if self.fail:
            raise RuntimeError("boom")
        return "Stub reply to: " + messages[-1]["content"]

    def plan(self, command):
        import types
        return types.SimpleNamespace(to_dict=lambda: {"summary": "Nothing needed", "actions": []})


@pytest.fixture()
def stubbed(window, monkeypatch):
    from app.ui import main_window
    monkeypatch.setattr(StubEngine, "fail", False)
    monkeypatch.setattr(main_window, "AIEngine", StubEngine)
    monkeypatch.setattr(main_window, "CredentialManager", lambda: object())
    monkeypatch.setattr(main_window.MainWindow, "_credential_exists", lambda self, name: True)
    monkeypatch.setattr(main_window.QMessageBox, "information", staticmethod(lambda *args, **kwargs: None))
    return window


def test_a_chat_round_trip_stores_both_sides_in_a_new_named_chat(stubbed, qapp):
    window = stubbed
    window.chat_input.setText("হ্যালো")
    window.send_chat()
    assert window._chat_busy and window.chat_input.text() == "" and window.current_conversation_id is not None
    wait_until(qapp, lambda: not window._chat_busy)
    chat = window.current_conversation_id
    assert [(m["role"], m["content"]) for m in window.db.messages(conversation_id=chat)] == [
        ("user", "হ্যালো"), ("assistant", "Stub reply to: হ্যালো")]
    assert window.transcript.last_assistant_text() == "Stub reply to: হ্যালো"
    assert window.sidebar.list.item(0).text() == "হ্যালো"
    window.chat_input.setText("and again")                       # a second message stays in the same chat
    window.send_chat()
    wait_until(qapp, lambda: not window._chat_busy)
    assert window.current_conversation_id == chat and len(window.db.messages(conversation_id=chat)) == 4
    assert len(window.db.conversations()) == 1


def test_a_failed_request_shows_a_red_note_and_keeps_what_you_asked(stubbed, qapp, monkeypatch):
    from PySide6.QtWidgets import QLabel
    window = stubbed
    monkeypatch.setattr(StubEngine, "fail", True)
    window.chat_input.setText("will fail")
    window.send_chat()
    wait_until(qapp, lambda: not window._chat_busy)
    notes = [label.text() for label in window.transcript.findChildren(QLabel) if label.objectName() == "errorText"]
    assert notes and "boom" in notes[0]
    assert [m["role"] for m in window.db.messages(conversation_id=window.current_conversation_id)] == ["user"]
    assert window.chat_page.composer.edit.isEnabled()


def test_computer_task_mode_records_the_request_and_shows_the_proposal(stubbed, qapp):
    window = stubbed
    window.set_compose_mode("action")
    window.chat_input.setText("Notepad খুলুন")
    window.submit_composer()
    wait_until(qapp, lambda: window.transcript.last_assistant_text() != "")
    chat = window.current_conversation_id
    messages = window.db.messages(conversation_id=chat)
    assert [m["role"] for m in messages] == ["user", "assistant"] and messages[0]["content"] == "Notepad খুলুন"
    assert messages[1]["content"].endswith("Nothing needed") and window.chat_input.text() == ""
    assert window.db.conversations()[0]["title"] == "Notepad খুলুন"
