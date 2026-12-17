"""Behaviour of the chat-first shell: sidebar, chats, settings navigation, composer and language.

``ShellMixin`` is mixed into ``MainWindow``, which owns the database, the background workers and
the older settings pages.  Everything here talks to the widgets in ``app.ui.components``.
"""
from __future__ import annotations

import getpass
import json
from datetime import datetime

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QInputDialog, QListWidgetItem, QMenu, QMessageBox,
                               QScrollArea, QStackedWidget, QWidget)

from app.core.file_attachments import FileAttachment, build_attachment_prompt, extract_files
from app.providers.catalog import CONFIGS
from app.ui import strings, theme
from app.ui.components import ModelSwitcherPopover, Toast
from app.ui.theme import icon

NAV_KEY = Qt.ItemDataRole.UserRole   # every settings list item stores its page name here
CHAT_PAGE = "AI Chat"                # the chat screen is page 1 of the stack, hidden from the settings list
DEFAULT_SETTINGS_PAGE = "History & Settings"
NARROW_WIDTH = 760                   # below this the sidebar folds away to leave room for the chat


class ShellMixin:
    # ------------------------------------------------------------------ text
    def t(self, key: str, **values) -> str:
        return strings.tr(self.lang, key, **values)

    # ---------------------------------------------------------- construction
    def assemble_shell(self) -> None:
        central = QWidget()
        central.setObjectName("shell")
        self.setCentralWidget(central)
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.left_stack = QStackedWidget()          # [sidebar | settings list]; a child, not the window
        self.left_stack.setFixedWidth(theme.SIDEBAR_WIDTH)
        self.left_stack.addWidget(self.sidebar)
        self.left_stack.addWidget(self.settings_nav)
        self.left_divider = QFrame()
        self.left_divider.setObjectName("divider")
        self.left_divider.setFixedWidth(1)
        row.addWidget(self.left_stack)
        row.addWidget(self.left_divider)
        row.addWidget(self.pages, 1)
        self.toast = Toast(central)
        self._sidebar_open = True
        self._narrow = None
        self._last_settings_key = DEFAULT_SETTINGS_PAGE
        QShortcut(QKeySequence("Escape"), self, activated=self._escape)

    def add_page(self, name: str, page: QWidget) -> None:
        item = QListWidgetItem(strings.nav_label(self.lang, name))
        item.setData(NAV_KEY, name)
        self.nav.addItem(item)
        if name == CHAT_PAGE:
            item.setHidden(True)
            self.pages.addWidget(page)
        else:
            self.pages.addWidget(self._scrolling(page))

    @staticmethod
    def _scrolling(page: QWidget) -> QScrollArea:
        """Settings pages scroll and keep a comfortable reading width instead of stretching edge to edge."""
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(36, 28, 36, 28)
        page.setMaximumWidth(760)
        layout = page.layout()
        if layout is not None and not any(layout.stretch(i) for i in range(layout.count())):
            layout.addStretch(1)   # short pages keep their natural spacing instead of spreading out
        row.addStretch(1)
        row.addWidget(page, 100)
        row.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(holder)
        return area

    def finish_shell(self) -> None:
        page = self.chat_page
        side = self.sidebar
        side.toggle_requested.connect(self.toggle_sidebar)
        page.toggle.clicked.connect(self.toggle_sidebar)
        side.new_chat_requested.connect(self.new_chat)
        side.settings_requested.connect(lambda: self.open_settings())
        side.emergency_requested.connect(self.emergency_stop)
        side.chat_selected.connect(self.open_conversation)
        side.chat_menu_requested.connect(self.chat_menu)
        side.search.textChanged.connect(lambda _text: self.refresh_chat_list())
        self.settings_nav.back_requested.connect(self.close_settings)
        self.nav.currentRowChanged.connect(self._remember_settings_page)
        page.composer.edit.submitted.connect(self.submit_composer)
        page.composer.send.clicked.connect(self.submit_composer)
        page.composer.plus_clicked.connect(self.show_mode_menu)
        page.composer.mic_clicked.connect(self.toggle_listening)
        page.composer.attachment_remove_requested.connect(self.remove_attachment)
        page.banner_button.clicked.connect(self.open_key_settings)
        page.model_chip.clicked.connect(self.show_model_popover)
        page.transcript.speak_requested.connect(self.speak_text)
        self._provider_menu = QMenu(self)
        self._mode_menu = QMenu(self)
        self._model_popover = ModelSwitcherPopover(self)
        self._model_popover.model_selected.connect(self.switch_session_model)
        page.provider_chip.setMenu(self._provider_menu)
        page.mode_chip.setMenu(self._mode_menu)
        self.nav.setCurrentRow(self.nav_row(CHAT_PAGE))
        self.apply_language()
        self.new_chat()

    # --------------------------------------------------------- notifications
    def notify(self, text: str, timeout: int = 8000) -> None:
        self.toast.show_text(text, timeout or 8000)

    # ------------------------------------------------------------ navigation
    def nav_row(self, key: str) -> int:
        for row in range(self.nav.count()):
            if self.nav.item(row).data(NAV_KEY) == key:
                return row
        raise KeyError(key)

    def current_settings_key(self):
        item = self.nav.currentItem()
        return item.data(NAV_KEY) if item is not None else None

    def _remember_settings_page(self, row: int) -> None:
        item = self.nav.item(row)
        if item is not None and item.data(NAV_KEY) != CHAT_PAGE:
            self._last_settings_key = item.data(NAV_KEY)

    def settings_open(self) -> bool:
        return self.left_stack.currentIndex() == 1

    def open_settings(self, key: str | None = None) -> None:
        self.left_stack.setCurrentIndex(1)
        self._apply_sidebar_state()
        self.nav.setCurrentRow(self.nav_row(key or self._last_settings_key))

    def close_settings(self) -> None:
        self.left_stack.setCurrentIndex(0)
        self.nav.setCurrentRow(self.nav_row(CHAT_PAGE))
        self._apply_sidebar_state()
        self.chat_input.setFocus()

    def open_key_settings(self) -> None:
        name = self.db.setting("default_provider", "Groq")
        if hasattr(self, "provider") and name in CONFIGS:
            self.provider.setCurrentText(name)
        self.open_settings("API Manager")

    def _escape(self) -> None:
        if self.settings_open():
            self.close_settings()

    def toggle_sidebar(self) -> None:
        self._sidebar_open = not self._sidebar_open
        self._apply_sidebar_state()

    def _apply_sidebar_state(self) -> None:
        visible = self._sidebar_open or self.settings_open()   # Settings always needs its left column
        self.left_stack.setVisible(visible)
        self.left_divider.setVisible(visible)
        self.chat_page.toggle.setVisible(not visible)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not hasattr(self, "toast"):
            return
        narrow = self.width() < NARROW_WIDTH
        if narrow != self._narrow:
            self._narrow = narrow
            self._sidebar_open = not narrow
            self._apply_sidebar_state()
        self.toast.reposition()

    # ----------------------------------------------------------------- chats
    def display_name(self) -> str:
        saved = self.db.setting("user_name", "").strip()
        if saved:
            return saved
        try:
            return strings.guess_name(getpass.getuser())
        except Exception:
            return ""

    def refresh_greeting(self) -> None:
        self.chat_page.set_greeting(strings.greeting(datetime.now().hour, self.display_name(), self.lang))

    def refresh_profile(self) -> None:
        self.sidebar.set_profile(self.display_name() or self.t("guest"))

    def refresh_chat_list(self) -> None:
        query = self.sidebar.search_text
        empty = self.t("no_matches") if query.strip() else self.t("no_chats")
        self.sidebar.set_chats(self.db.conversations(query), self.current_conversation_id, empty)

    def new_chat(self, stay_in_settings: bool = False) -> None:
        # A pending approval belongs to one conversation and one session. Starting a new chat
        # must make it impossible for a later affirmative message to replay that action.
        if hasattr(self, "_pending_action"):
            self._pending_action = None
        if hasattr(self, "_pending_actions"):
            self._pending_actions.clear()
        self.current_conversation_id = None
        self.clear_attachments()
        self.transcript.clear()
        self.set_compose_mode("chat")
        self.chat_page.show_home()
        self.refresh_greeting()
        self.refresh_chat_list()
        self.refresh_chat_chrome()
        if self.settings_open() and not stay_in_settings:
            self.close_settings()
        self.chat_input.setFocus()

    def open_conversation(self, conversation_id: int) -> None:
        if getattr(self, "_pending_action", None) is not None and self._pending_action.get("conversation_id") != conversation_id:
            self._pending_action = None
            if hasattr(self, "_pending_actions"):
                self._pending_actions.clear()
        chat = self.db.conversation(conversation_id)
        if chat is None:
            self.refresh_chat_list()
            return
        self.current_conversation_id = conversation_id
        self.transcript.clear()
        for message in self.db.messages(limit=5000, conversation_id=conversation_id):
            if message["role"] == "user":
                self.transcript.add_user(message["content"])
            else:
                self.transcript.add_assistant(message["content"])
        self.chat_page.show_conversation(chat["title"])
        if self._chat_busy and self._pending_conversation == conversation_id:
            self.transcript.show_thinking(self.t("thinking", provider=self._pending_provider))
        self.refresh_chat_list()
        self.transcript.scroll_to_end()
        self.chat_input.setFocus()

    def ensure_conversation(self, first_text: str) -> int:
        """The open chat's id; the first message of a new chat creates it and names it."""
        if self.current_conversation_id is None:
            self.current_conversation_id = self.db.create_conversation(first_text)
            self.chat_page.show_conversation(self.db.conversation(self.current_conversation_id)["title"])
        return self.current_conversation_id

    def chat_menu(self, conversation_id: int, position: QPoint) -> None:
        chat = self.db.conversation(conversation_id)
        if chat is None:
            return
        menu = QMenu(self)
        rename = menu.addAction(icon("pencil", theme.MUTED, 18), self.t("rename"))
        delete = menu.addAction(icon("trash", theme.DANGER, 18), self.t("delete"))
        chosen = menu.exec(position)
        if chosen is rename:
            title, accepted = QInputDialog.getText(self, self.t("rename_title"), self.t("rename_prompt"), text=chat["title"])
            if accepted and title.strip():
                self.db.rename_conversation(conversation_id, title)
                if conversation_id == self.current_conversation_id:
                    self.chat_page.title.setText(self.db.conversation(conversation_id)["title"])
                self.refresh_chat_list()
        elif chosen is delete:
            answer = QMessageBox.question(self, self.t("delete_title"), self.t("delete_text", title=chat["title"]),
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer == QMessageBox.StandardButton.Yes:
                self.db.delete_conversation(conversation_id)
                if conversation_id == self.current_conversation_id:
                    self.new_chat()
                else:
                    self.refresh_chat_list()

    # -------------------------------------------------------------- composer
    def submit_composer(self) -> None:
        text = self.chat_input.text().strip()
        if text and getattr(self, "_pending_action", None) is not None:
            # Approval/cancellation is resolved locally before this text can become a new AI
            # instruction.  An unrelated message clears stale state and falls through normally.
            if self.consume_pending_approval(text):
                self.chat_input.clear()
                return
        if self.compose_mode == "action":
            self.plan_command()
        else:
            self.send_chat()

    def set_compose_mode(self, mode: str) -> None:
        self.compose_mode = mode
        self.chat_page.set_mode(mode, self.t, self._listening)
        self._fill_mode_menu()

    def _fill_mode_menu(self) -> None:
        menu = self._mode_menu
        menu.clear()
        menu.setToolTipsVisible(True)
        for mode, label, hint, symbol in (("chat", "mode_chat", "mode_chat_hint", "chat"),
                                          ("action", "mode_action", "mode_action_hint", "monitor")):
            action = menu.addAction(icon(symbol, theme.TEXT, 18), self.t(label))
            action.setCheckable(True)
            action.setChecked(self.compose_mode == mode)
            action.setToolTip(self.t(hint))
            action.triggered.connect(lambda _checked=False, chosen=mode: self.set_compose_mode(chosen))

    def show_mode_menu(self) -> None:
        button = self.chat_page.composer.plus
        self._fill_mode_menu()
        self._mode_menu.addSeparator()
        attach = self._mode_menu.addAction(self.t("attach_file"))
        attach.triggered.connect(self.attach_files)
        self._mode_menu.exec(button.mapToGlobal(QPoint(0, -self._mode_menu.sizeHint().height() - 6)))

    # ------------------------------------------------------------ attachments
    def attach_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            self.t("attach_file_title"),
            "",
            self.t("attach_file_filter"),
        )
        if not paths:
            return
        self.chat_status.setText(self.t("reading_files"))
        self.start_worker(
            lambda: json.dumps(extract_files(paths), ensure_ascii=False),
            self.attachments_loaded,
            self.attachments_failed,
        )

    def attachments_loaded(self, payload: str) -> None:
        try:
            result = json.loads(payload)
            selected = [FileAttachment.from_dict(item) for item in result.get("attachments", [])]
            errors = [str(error) for error in result.get("errors", [])]
        except (TypeError, ValueError, KeyError) as exc:
            self.attachments_failed(f"Attachment result could not be read: {type(exc).__name__}: {exc}")
            return
        existing = {attachment.path for attachment in self._attachments}
        self._attachments.extend(attachment for attachment in selected if attachment.path not in existing)
        self.chat_page.composer.set_attachments(self._attachments)
        self.chat_status.setText("")
        if errors:
            self.notify(self.t("attachment_error", errors="\n".join(errors)), 12000)

    def attachments_failed(self, error: str) -> None:
        self.chat_status.setText("")
        self.notify(self.t("attachment_error", errors=str(error)), 12000)

    def remove_attachment(self, path: str) -> None:
        self._attachments = [attachment for attachment in self._attachments if attachment.path != path]
        self.chat_page.composer.set_attachments(self._attachments)

    def clear_attachments(self) -> None:
        self._attachments = []
        if hasattr(self, "chat_page"):
            self.chat_page.composer.set_attachments([])

    def prompt_with_attachments(self, text: str) -> str:
        return build_attachment_prompt(text, self._attachments)

    # ---------------------------------------------------------- model picker
    def active_model(self, provider: str | None = None) -> str:
        name = provider or self.db.setting("default_provider", "Groq")
        if name in self._session_models:
            return self._session_models[name]
        return self.db.setting("default_model", "") if name == self.db.setting("default_provider", "Groq") else ""

    def show_model_popover(self) -> None:
        provider = self.db.setting("default_provider", "Groq")
        if provider not in CONFIGS:
            provider = "Groq"
        self._model_popover_provider = provider
        self._model_popover.set_title(self.t("model_picker_title") + " · " + provider)
        self._model_popover.set_status(self.t("model_loading"))
        self._model_popover.clear_models()
        self._model_popover.show_above(self.chat_page.model_chip)
        cached = self._model_cache.get(provider)
        if cached is not None:
            self._show_model_catalog(cached, provider)
            return
        self.fetch_models(
            provider=provider,
            on_loaded=lambda catalog, selected_provider=provider: self._show_model_catalog(catalog, selected_provider),
            on_failed=lambda error, selected_provider=provider: self._model_fetch_failed(error, selected_provider),
        )

    def _show_model_catalog(self, catalog, provider: str) -> None:
        if not self._model_popover.isVisible():
            return
        if not catalog:
            self._model_popover.set_status(self.t("model_no_models"))
            self._model_popover.adjustSize()
            return
        self._model_popover.set_status("")
        self._model_popover.set_models(catalog, self.active_model(provider))
        self._model_popover.show_above(self.chat_page.model_chip)

    def _model_fetch_failed(self, error: str, provider: str) -> None:
        if self._model_popover.isVisible():
            self._model_popover.set_status(self.t("model_fetch_failed", error=error))
            self._model_popover.adjustSize()

    def switch_session_model(self, model: str) -> None:
        provider = getattr(self, "_model_popover_provider", None) or self.db.setting("default_provider", "Groq")
        self._session_models[provider] = model
        self._model_popover.close()
        self.refresh_chat_chrome()
        self.notify(self.t("model_switched", model=model), 4500)

    def refresh_chat_chrome(self) -> None:
        """Provider chip, model chip and the "add a key" banner follow the saved settings."""
        name = self.db.setting("default_provider", "Groq")
        name = name if name in CONFIGS else "Groq"
        page = self.chat_page
        page.provider_chip.setText(name)
        page.model_chip.setText(self.active_model(name) or self.t("default_model"))
        self._provider_menu.clear()
        for provider in CONFIGS:
            state = self.t("key_ok") if self._credential_exists(provider) else self.t("key_none")
            action = self._provider_menu.addAction(f"{provider} ({state})")
            action.setCheckable(True)
            action.setChecked(provider == name)
            action.triggered.connect(lambda _checked=False, chosen=provider: self._choose_provider(chosen))
        page.show_banner(not self._credential_exists(name), self.t("banner_no_key", provider=name))
        self._fill_mode_menu()

    def _choose_provider(self, provider: str) -> None:
        self.db.set_setting("default_provider", provider)
        self.refresh_chat_chrome()

    # ----------------------------------------------------------------- voice
    def set_listening(self, listening: bool) -> None:
        self._listening = bool(listening)
        self.chat_page.composer.set_listening(self._listening)
        self.chat_page.set_mode(self.compose_mode, self.t, self._listening)
        self.chat_page.composer.mic.setToolTip(self.t("mic_stop" if self._listening else "mic"))

    def toggle_listening(self) -> None:
        if self._listening:
            self.stop_listening()
        else:
            self.start_listening()

    def voice_failed(self, error: str) -> None:
        self.set_listening(False)
        self.voice_status.setText("Voice unavailable/error: " + error)
        self.chat_status.setText(self.t("voice_failed", error=error))

    # -------------------------------------------------------------- language
    def apply_language(self) -> None:
        self.lang = strings.language_code(self.db.setting("language", strings.DEFAULT_LANGUAGE_SETTING))
        self.sidebar.retranslate(self.t)
        self.settings_nav.retranslate(self.t)
        self.chat_page.retranslate(self.t)
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            item.setText(strings.nav_label(self.lang, item.data(NAV_KEY)))
        self.refresh_profile()
        self.refresh_greeting()
        self.refresh_chat_list()
        self.refresh_chat_chrome()
        if hasattr(self, "voice_install_button"):
            self.voice_install_button.setText(self.t("voice_install_button"))
            self.voice_install_details_toggle.setText(self.t("voice_install_hide_details" if self.voice_install_details_toggle.isChecked() else "voice_install_details"))
            self.refresh_voice_dependency_card()
        self.chat_page.set_mode(self.compose_mode, self.t, self._listening)
