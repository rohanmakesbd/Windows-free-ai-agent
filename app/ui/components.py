"""Widgets of the chat-first interface.

No business logic lives here: ``MainWindow`` (via ``ShellMixin``) wires these widgets to the
database, the AI engine and the existing settings pages.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTextBrowser, QToolButton,
                               QVBoxLayout, QWidget)

from app.ui import theme
from app.ui.theme import icon

CENTER = Qt.AlignmentFlag.AlignCenter
HAND = Qt.CursorShape.PointingHandCursor
PLAIN = Qt.TextFormat.PlainText
SELECTABLE = Qt.TextInteractionFlag.TextSelectableByMouse


def repolish(widget: QWidget) -> None:
    """Re-apply the style sheet after a dynamic property changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def icon_button(name: str, tip: str = "", size: int = 20, box: int = 34, color: str = theme.MUTED,
                object_name: str = "iconBtn") -> QToolButton:
    button = QToolButton()
    button.setObjectName(object_name)
    button.setIcon(icon(name, color, size))
    button.setIconSize(QSize(size, size))
    button.setFixedSize(box, box)
    button.setToolTip(tip)
    button.setCursor(HAND)
    return button


class Chip(QToolButton):
    """Small borderless drop-down button, for example the AI service name under the input box."""

    def __init__(self, text: str = ""):
        super().__init__()
        self.setObjectName("chip")
        self.setText(text)
        self.setCursor(HAND)
        self.setFont(theme.ui_font(14))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._chevron = icon("chevron_down", theme.MUTED, 14)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.menu() is not None or bool(self.property("showChevron")):
            painter = QPainter(self)
            self._chevron.paint(painter, QRect(self.width() - 22, (self.height() - 14) // 2, 14, 14))


class WrapLabel(QLabel):
    """Word-wrapped label that asks for the width its text needs (up to a cap), not a narrow default."""

    def __init__(self, text: str = "", cap: int = 560):
        super().__init__(text)
        self.setWordWrap(True)
        self._cap = cap

    def set_cap(self, cap: int) -> None:
        self._cap = cap
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        if self.textFormat() == PLAIN:
            metrics = self.fontMetrics()
            width = max((metrics.horizontalAdvance(line) for line in self.text().splitlines()), default=0) + 6
            width = max(24, min(self._cap, width))
        else:
            width = self._cap
        return QSize(width, self.heightForWidth(width))


class GrowingTextEdit(QPlainTextEdit):
    """Multi-line input that grows with its text.  Enter sends, Shift+Enter adds a new line."""

    submitted = Signal()
    focus_changed = Signal(bool)

    def __init__(self, min_lines: int = 2, max_lines: int = 8):
        super().__init__()
        self._min, self._max = min_lines, max_lines
        self.setObjectName("composerEdit")
        self.setFont(theme.ui_font(17))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(2)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self._fit()

    def _fit(self, *_):
        lines = max(self._min, min(self._max, int(self.document().size().height())))
        self.setFixedHeight(lines * self.fontMetrics().lineSpacing() + 8)

    def showEvent(self, event):
        super().showEvent(event)
        self._fit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submitted.emit()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focus_changed.emit(True)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.focus_changed.emit(False)

    # QLineEdit-style helpers so the older code that read the input keeps working
    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:
        self.setPlainText(text)
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)


class Composer(QFrame):
    """The rounded input box: optional file chips, text, then actions underneath."""

    plus_clicked = Signal()
    mic_clicked = Signal()
    attachment_remove_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("composer")
        self._busy = False
        self._attachment_count = 0
        column = QVBoxLayout(self)
        column.setContentsMargins(18, 10, 12, 10)
        column.setSpacing(2)

        # A horizontal scroll area keeps a large multi-selection from making the composer grow
        # vertically, while the chips remain directly above the input as requested.
        self.attachments_scroll = QScrollArea()
        self.attachments_scroll.setObjectName("attachmentsScroll")
        self.attachments_scroll.setWidgetResizable(True)
        self.attachments_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.attachments_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.attachments_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.attachments_scroll.setFixedHeight(32)
        self.attachments_host = QWidget()
        self.attachments_row = QHBoxLayout(self.attachments_host)
        self.attachments_row.setContentsMargins(0, 0, 0, 0)
        self.attachments_row.setSpacing(5)
        self.attachments_row.addStretch(1)
        self.attachments_scroll.setWidget(self.attachments_host)
        self.attachments_scroll.setVisible(False)
        column.addWidget(self.attachments_scroll)

        self.edit = GrowingTextEdit()
        column.addWidget(self.edit)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.plus = icon_button("plus", size=22)
        self.mic = icon_button("mic")
        self.send = QToolButton()
        self.send.setObjectName("sendBtn")
        self.send.setIcon(icon("arrow_up", "#ffffff", 18))
        self.send.setIconSize(QSize(18, 18))
        self.send.setFixedSize(34, 34)
        self.send.setCursor(HAND)
        row.addWidget(self.plus)
        row.addStretch(1)
        row.addWidget(self.mic)
        row.addWidget(self.send)
        column.addLayout(row)
        self.plus.clicked.connect(self.plus_clicked)
        self.mic.clicked.connect(self.mic_clicked)
        self.edit.textChanged.connect(self._sync)
        self.edit.focus_changed.connect(self._focus)
        self._sync()

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._sync()

    def set_attachments(self, attachments) -> None:
        """Render small removable chips without importing attachment business logic here."""
        while self.attachments_row.count() > 1:
            item = self.attachments_row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._attachment_count = len(attachments)
        for attachment in attachments:
            path = str(getattr(attachment, "path", ""))
            name = str(getattr(attachment, "name", "")) or path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
            chip = QToolButton()
            chip.setObjectName("attachmentChip")
            chip.setText(f"{name}  ×")
            chip.setToolTip(path or name)
            chip.setCursor(HAND)
            chip.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            chip.clicked.connect(lambda _checked=False, selected=path: self.attachment_remove_requested.emit(selected))
            self.attachments_row.insertWidget(self.attachments_row.count() - 1, chip)
        self.attachments_scroll.setVisible(bool(attachments))
        self._sync()

    def _sync(self) -> None:
        ready = bool(self.edit.toPlainText().strip()) or self._attachment_count > 0
        self.send.setEnabled(ready and not self._busy)

    def _focus(self, focused: bool) -> None:
        self.setProperty("focused", focused)
        repolish(self)

    def set_listening(self, listening: bool) -> None:
        self.mic.setProperty("active", bool(listening))
        self.mic.setIcon(icon("stop", theme.DANGER, 18) if listening else icon("mic", theme.MUTED, 20))
        repolish(self.mic)


class BusySwitch:
    """Keeps the older ``plan_button.setEnabled(...)`` call sites working: disabled means busy."""

    def __init__(self, composer: Composer):
        self._composer = composer

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802 (Qt-style name on purpose)
        self._composer.set_busy(not enabled)


class ModelSwitcherPopover(QFrame):
    """A compact, keyboard-dismissable model picker anchored by the chat model chip."""

    model_selected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("modelPopover")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setFixedWidth(430)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(12, 12, 12, 12)
        self._layout.setSpacing(6)
        self.title = QLabel()
        self.title.setObjectName("modelPopoverTitle")
        self.title.setFont(theme.ui_font(15, QFont.Weight.Medium))
        self.title.setWordWrap(True)
        self.status = QLabel()
        self.status.setObjectName("modelPopoverStatus")
        self.status.setWordWrap(True)
        self._rows_host = QWidget()
        self._rows = QVBoxLayout(self._rows_host)
        self._rows.setContentsMargins(0, 2, 0, 0)
        self._rows.setSpacing(4)
        self._rows.addStretch(1)
        self._rows_scroll = QScrollArea()
        self._rows_scroll.setObjectName("modelRowsScroll")
        self._rows_scroll.setWidgetResizable(True)
        self._rows_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._rows_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._rows_scroll.setMaximumHeight(440)
        self._rows_scroll.setWidget(self._rows_host)
        self._layout.addWidget(self.title)
        self._layout.addWidget(self.status)
        self._layout.addWidget(self._rows_scroll)

    def set_title(self, text: str) -> None:
        self.title.setText(text)

    def set_status(self, text: str) -> None:
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def clear_models(self) -> None:
        while self._rows.count() > 1:
            item = self._rows.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()

    def set_models(self, models, active_model: str = "") -> None:
        self.clear_models()
        for model in models:
            model_id = str(model.get("id", "")) if isinstance(model, dict) else str(model)
            if not model_id:
                continue
            description = str(model.get("description", "সাধারণ কাজের জন্য")) if isinstance(model, dict) else "সাধারণ কাজের জন্য"
            limit = str(model.get("limit", "")) if isinstance(model, dict) else ""
            lines = [model_id, description]
            if limit:
                lines.append(limit)
            row = QPushButton("\n".join(lines))
            row.setObjectName("modelRow")
            row.setCursor(HAND)
            row.setFlat(True)
            row.setCheckable(True)
            row.setChecked(model_id == active_model)
            row.setMinimumHeight(58 if limit else 46)
            row.setToolTip(" · ".join(part for part in (description, limit) if part))
            row.clicked.connect(lambda _checked=False, chosen=model_id: self.model_selected.emit(chosen))
            self._rows.insertWidget(self._rows.count() - 1, row)
        self.adjustSize()

    def show_above(self, anchor: QWidget) -> None:
        self.adjustSize()
        point = anchor.mapToGlobal(QPoint(0, -self.height() - 8))
        screen = QApplication.screenAt(anchor.mapToGlobal(QPoint(anchor.width() // 2, 0)))
        if screen is not None:
            area = screen.availableGeometry()
            point.setX(max(area.left() + 8, min(point.x(), area.right() - self.width() - 8)))
            point.setY(max(area.top() + 8, point.y()))
        self.move(point)
        self.show()
        self.raise_()
        self.activateWindow()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)


class StatusLine(QLabel):
    """A quiet line of text under the input box; it takes no space while empty."""

    def __init__(self):
        super().__init__()
        self.setObjectName("chatStatus")
        self.setWordWrap(True)
        self.setFont(theme.ui_font(14))
        self.setVisible(False)

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self.setVisible(bool(text))


class MarkdownView(QTextBrowser):
    """Read-only rich text for the AI's replies.  It grows to fit its content, so the whole
    conversation scrolls as one page, and it never follows links found in a reply."""

    def __init__(self, text: str, plain: bool = False, cap: int = theme.COLUMN_WIDTH):
        super().__init__()
        self._cap = cap
        self.setObjectName("assistantText")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFont(theme.ui_font(16))
        self.document().setDocumentMargin(0)
        self.viewport().setAutoFillBackground(False)
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        if plain:
            self.setPlainText(text)
        else:
            self.setMarkdown(text)
        self._space_out()

    def _space_out(self) -> None:
        """Qt's Markdown import packs blocks tightly; give paragraphs, list items and code room to breathe."""
        document = self.document()
        block = document.begin()
        while block.isValid():
            fmt = block.blockFormat()
            code = fmt.nonBreakableLines()
            fmt.setLineHeight(135 if code else 150, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            fmt.setBottomMargin(4 if block.textList() is not None else 12)
            if code:
                fmt.setLeftMargin(12)
            cursor = QTextCursor(block)
            cursor.setBlockFormat(fmt)
            if code:
                cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
                tint = QTextCharFormat()
                tint.setForeground(QColor("#f0d9cc"))
                cursor.mergeCharFormat(tint)
            last = block
            block = block.next()
        if "last" in locals():  # no gap under the final block
            fmt = last.blockFormat()
            fmt.setBottomMargin(0)
            QTextCursor(last).setBlockFormat(fmt)

    def heightForWidth(self, width: int) -> int:
        self.document().setTextWidth(width)
        return int(self.document().size().height()) + 2

    def sizeHint(self) -> QSize:
        return QSize(self._cap, self.heightForWidth(self._cap))

    def minimumSizeHint(self) -> QSize:
        return QSize(40, 24)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.document().setTextWidth(self.viewport().width())


class Transcript(QScrollArea):
    """The conversation: your messages in bubbles, the AI's replies as plain text."""

    speak_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("transcript")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        outer = QHBoxLayout(holder)
        outer.setContentsMargins(24, 4, 24, 20)
        column = QWidget()
        column.setMaximumWidth(theme.COLUMN_WIDTH)
        self._rows = QVBoxLayout(column)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(20)
        self._rows.addStretch(1)  # keeps messages at the top; new ones are inserted before it
        outer.addStretch(1)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        self.setWidget(holder)
        self._assistant: list[str] = []
        self._selectables: list[QWidget] = []
        self._tips = ("Copy", "Read aloud")
        self._thinking: QLabel | None = None
        self._thinking_base = ""
        self._dots = 0
        self._follow = True
        self._timer = QTimer(self)
        self._timer.setInterval(450)
        self._timer.timeout.connect(self._animate)
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(lambda _low, high: bar.setValue(high) if self._follow else None)
        bar.valueChanged.connect(lambda value: setattr(self, "_follow", value >= bar.maximum() - 8))

    def set_tips(self, copy_tip: str, speak_tip: str) -> None:
        self._tips = (copy_tip, speak_tip)

    def _insert(self, item) -> None:
        index = self._rows.count() - 1
        if isinstance(item, QWidget):
            self._rows.insertWidget(index, item)
        else:
            self._rows.insertLayout(index, item)
        self._follow = True

    def add_user(self, text: str) -> None:
        label = WrapLabel(text, cap=520)
        label.setObjectName("userText")
        label.setTextFormat(PLAIN)
        label.setTextInteractionFlags(SELECTABLE)
        label.setFont(theme.ui_font(16))
        bubble = QFrame()
        bubble.setObjectName("userBubble")
        inner = QVBoxLayout(bubble)
        inner.setContentsMargins(16, 10, 16, 10)
        inner.addWidget(label)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        row.addWidget(bubble)
        self._selectables.append(label)
        self._insert(row)

    def add_assistant(self, text: str, plain: bool = False) -> None:
        view = MarkdownView(text, plain=plain)
        view.setSizePolicy(QSizePolicy.Policy.Expanding, view.sizePolicy().verticalPolicy())
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(2)
        copy = icon_button("copy", self._tips[0], 16, 28, theme.FAINT, "msgAction")
        speak = icon_button("speaker", self._tips[1], 16, 28, theme.FAINT, "msgAction")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(text))
        speak.clicked.connect(lambda: self.speak_requested.emit(text))
        actions.addWidget(copy)
        actions.addWidget(speak)
        actions.addStretch(1)
        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        box.addWidget(view)
        box.addLayout(actions)
        self._assistant.append(text)
        self._selectables.append(view)
        self._insert(box)

    def add_note(self, text: str, error: bool = False) -> None:
        label = WrapLabel(text, cap=theme.COLUMN_WIDTH)
        label.setTextFormat(PLAIN)
        label.setTextInteractionFlags(SELECTABLE)
        if error:
            label.setObjectName("errorText")
            frame = QFrame()
            frame.setObjectName("errorNote")
            inner = QVBoxLayout(frame)
            inner.setContentsMargins(14, 10, 14, 10)
            inner.addWidget(label)
            self._insert(frame)
        else:
            label.setObjectName("note")
            label.setAlignment(CENTER)
            self._insert(label)

    def show_thinking(self, text: str) -> None:
        self.hide_thinking()
        self._thinking_base = text
        self._thinking = QLabel(text)
        self._thinking.setObjectName("thinking")
        self._thinking.setFont(theme.ui_font(15))
        self._insert(self._thinking)
        self._timer.start()

    def hide_thinking(self) -> None:
        self._timer.stop()
        if self._thinking is not None:
            self._rows.removeWidget(self._thinking)
            self._thinking.deleteLater()
            self._thinking = None

    def _animate(self) -> None:
        if self._thinking is not None:
            self._dots = (self._dots + 1) % 4
            self._thinking.setText(self._thinking_base + "." * self._dots)

    def selected_text(self) -> str:
        for widget in self._selectables:
            if isinstance(widget, QLabel):
                if widget.hasSelectedText():
                    return widget.selectedText()
            elif widget.textCursor().hasSelection():
                return widget.textCursor().selectedText().replace("\u2029", "\n")
        return ""

    def last_assistant_text(self) -> str:
        return self._assistant[-1] if self._assistant else ""

    def scroll_to_end(self) -> None:
        self._follow = True
        QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(self.verticalScrollBar().maximum()))

    def clear(self) -> None:
        self.hide_thinking()
        while self._rows.count() > 1:
            self._discard(self._rows.takeAt(0))
        self._assistant.clear()
        self._selectables.clear()
        self._follow = True

    def _discard(self, item) -> None:
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
            return
        layout = item.layout()
        if layout is not None:
            while layout.count():
                self._discard(layout.takeAt(0))
            layout.deleteLater()


class ChatPage(QWidget):
    """Home screen (greeting + input box) and the open conversation, sharing one input box."""

    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.header = QWidget()
        self.header.setFixedHeight(54)
        head = QHBoxLayout(self.header)
        head.setContentsMargins(12, 10, 20, 0)
        head.setSpacing(6)
        self.toggle = icon_button("sidebar")
        self.title = QLabel()
        self.title.setObjectName("chatTitle")
        self.title.setFont(theme.ui_font(15, QFont.Weight.Medium))
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.toggle)
        head.addWidget(self.title, 1)
        outer.addWidget(self.header)

        self.top_spacer = QWidget()
        self.top_spacer.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        outer.addWidget(self.top_spacer, 4)

        self.hero = QWidget()
        hero = QHBoxLayout(self.hero)
        hero.setContentsMargins(24, 0, 24, 26)
        hero.setSpacing(14)
        self.logo = QLabel()
        self.logo.setPixmap(theme.logo_pixmap(46))
        self.greeting = WrapLabel("", cap=620)
        self.greeting.setObjectName("greeting")
        self.greeting.setTextFormat(PLAIN)
        self.greeting.setFont(theme.serif_font(38))
        hero.addStretch(1)
        hero.addWidget(self.logo)
        hero.addWidget(self.greeting)
        hero.addStretch(1)
        outer.addWidget(self.hero)

        self.transcript = Transcript()
        outer.addWidget(self.transcript, 100)

        self.dock = QWidget()
        dock = QHBoxLayout(self.dock)
        dock.setContentsMargins(24, 0, 24, 14)
        column = QWidget()
        column.setMaximumWidth(theme.COLUMN_WIDTH)
        box = QVBoxLayout(column)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)

        self.banner = QFrame()
        self.banner.setObjectName("banner")
        banner = QHBoxLayout(self.banner)
        banner.setContentsMargins(16, 10, 10, 10)
        banner.setSpacing(12)
        self.banner_text = WrapLabel("", cap=620)
        self.banner_text.setTextFormat(PLAIN)
        self.banner_button = QPushButton()
        self.banner_button.setObjectName("bannerBtn")
        self.banner_button.setCursor(HAND)
        banner.addWidget(self.banner_text, 1)
        banner.addWidget(self.banner_button)
        self.banner.setVisible(False)

        self.composer = Composer()
        chips = QHBoxLayout()
        chips.setContentsMargins(2, 0, 2, 0)
        chips.setSpacing(2)
        self.provider_chip = Chip()
        self.model_chip = Chip()
        self.model_chip.setProperty("plain", True)
        self.model_chip.setProperty("showChevron", True)
        self.mode_chip = Chip()
        chips.addWidget(self.provider_chip)
        chips.addStretch(1)
        chips.addWidget(self.model_chip)
        chips.addWidget(self.mode_chip)

        self.status = StatusLine()
        self.privacy = WrapLabel("", cap=620)
        self.privacy.setObjectName("privacy")
        self.privacy.setTextFormat(PLAIN)
        self.privacy.setAlignment(CENTER)
        self.privacy.setFont(theme.ui_font(13))

        box.addWidget(self.banner)
        box.addWidget(self.composer)
        box.addLayout(chips)
        box.addWidget(self.status)
        box.addWidget(self.privacy)
        dock.addStretch(1)
        dock.addWidget(column, 100)
        dock.addStretch(1)
        outer.addWidget(self.dock)

        self.bottom_spacer = QWidget()
        self.bottom_spacer.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        outer.addWidget(self.bottom_spacer, 5)
        self.show_home()

    def show_home(self) -> None:
        for widget in (self.top_spacer, self.hero, self.bottom_spacer):
            widget.setVisible(True)
        self.transcript.setVisible(False)
        self.title.setText("")

    def show_conversation(self, title: str) -> None:
        for widget in (self.top_spacer, self.hero, self.bottom_spacer):
            widget.setVisible(False)
        self.transcript.setVisible(True)
        self.title.setText(title)

    def set_greeting(self, text: str) -> None:
        self.greeting.setText(text)

    def show_banner(self, visible: bool, text: str = "") -> None:
        self.banner_text.setText(text)
        self.banner.setVisible(visible)

    def set_mode(self, mode: str, t, listening: bool = False) -> None:
        self.mode_chip.setText(t("mode_chat" if mode == "chat" else "mode_action"))
        if listening:
            hint = t("placeholder_listening")
        else:
            hint = t("placeholder_chat" if mode == "chat" else "placeholder_action")
        self.composer.edit.setPlaceholderText(hint)

    def retranslate(self, t) -> None:
        self.toggle.setToolTip(t("toggle_sidebar"))
        self.composer.plus.setToolTip(t("plus"))
        self.composer.mic.setToolTip(t("mic"))
        self.composer.send.setToolTip(t("send"))
        self.provider_chip.setToolTip(t("provider_tip"))
        self.model_chip.setToolTip(t("model_tip"))
        self.banner_button.setText(t("add_key"))
        self.privacy.setText(t("privacy"))
        self.transcript.set_tips(t("copy"), t("read_aloud"))


class ClickableFrame(QFrame):
    clicked = Signal()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class Sidebar(QFrame):
    """New chat, search, the list of chats, emergency stop and the profile / settings row."""

    toggle_requested = Signal()
    new_chat_requested = Signal()
    settings_requested = Signal()
    emergency_requested = Signal()
    chat_selected = Signal(int)
    chat_menu_requested = Signal(int, QPoint)

    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 10, 12, 12)
        column.setSpacing(4)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 6)
        self.toggle = icon_button("sidebar")
        self.toggle.clicked.connect(self.toggle_requested)
        top.addWidget(self.toggle)
        top.addStretch(1)
        column.addLayout(top)

        self.new_btn = QPushButton()
        self.new_btn.setObjectName("newChat")
        self.new_btn.setIcon(icon("plus_circle", theme.ACCENT, 22))
        self.new_btn.setIconSize(QSize(22, 22))
        self.new_btn.setCursor(HAND)
        self.new_btn.clicked.connect(self.new_chat_requested)
        column.addWidget(self.new_btn)

        self.search = QLineEdit()
        self.search.setObjectName("sidebarSearch")
        self.search.addAction(icon("search", theme.MUTED, 18), QLineEdit.ActionPosition.LeadingPosition)
        column.addWidget(self.search)

        self.header = QLabel()
        self.header.setObjectName("sectionLabel")
        self.header.setFont(theme.ui_font(13, QFont.Weight.Medium))
        column.addWidget(self.header)
        self.empty = QLabel()
        self.empty.setObjectName("emptyLabel")
        self.empty.setWordWrap(True)
        column.addWidget(self.empty)

        self.list = QListWidget()
        self.list.setObjectName("chatList")
        self.list.setIconSize(QSize(12, 12))
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.itemClicked.connect(lambda item: self.chat_selected.emit(item.data(Qt.ItemDataRole.UserRole)))
        self.list.customContextMenuRequested.connect(self._context_menu)
        column.addWidget(self.list, 1)

        self.stop_btn = QPushButton()
        self.stop_btn.setObjectName("stopBtn")
        self.stop_btn.setIcon(icon("octagon", theme.MUTED, 18))
        self.stop_btn.setIconSize(QSize(18, 18))
        self.stop_btn.setCursor(HAND)
        self.stop_btn.clicked.connect(self.emergency_requested)
        column.addWidget(self.stop_btn)

        self.profile = ClickableFrame()
        self.profile.setObjectName("profile")
        self.profile.setCursor(HAND)
        self.profile.clicked.connect(self.settings_requested)
        row = QHBoxLayout(self.profile)
        row.setContentsMargins(8, 8, 10, 8)
        row.setSpacing(10)
        self.avatar = QLabel()
        self.avatar.setObjectName("avatar")
        self.avatar.setFixedSize(30, 30)
        self.avatar.setAlignment(CENTER)
        self.avatar.setFont(theme.ui_font(14, QFont.Weight.DemiBold))
        self.profile_name = QLabel()
        self.profile_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.gear = QLabel()
        self.gear.setPixmap(icon("gear", theme.MUTED, 18).pixmap(18, 18))
        row.addWidget(self.avatar)
        row.addWidget(self.profile_name, 1)
        row.addWidget(self.gear)
        column.addWidget(self.profile)

    @property
    def search_text(self) -> str:
        return self.search.text()

    def set_profile(self, name: str) -> None:
        self.profile_name.setText(name)
        self.avatar.setText(name[:1].upper() if name else "?")

    def set_chats(self, chats, current_id, empty_text: str) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        ring = icon("ring", theme.FAINT, 12)
        for chat in chats:
            item = QListWidgetItem(ring, chat["title"])
            item.setData(Qt.ItemDataRole.UserRole, chat["id"])
            item.setToolTip(chat["title"])
            self.list.addItem(item)
            if chat["id"] == current_id:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self.empty.setText(empty_text)
        self.empty.setVisible(not chats)

    def _context_menu(self, position) -> None:
        item = self.list.itemAt(position)
        if item is not None:
            self.chat_menu_requested.emit(item.data(Qt.ItemDataRole.UserRole), self.list.viewport().mapToGlobal(position))

    def retranslate(self, t) -> None:
        self.toggle.setToolTip(t("toggle_sidebar"))
        self.new_btn.setText(t("new_chat"))
        self.search.setPlaceholderText(t("search_chats"))
        self.header.setText(t("chats"))
        self.stop_btn.setText(t("emergency_stop"))
        self.stop_btn.setToolTip(t("emergency_tip"))
        self.profile.setToolTip(t("settings"))


class SettingsNav(QFrame):
    """Left column shown instead of the sidebar while Settings is open."""

    back_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 10, 12, 12)
        column.setSpacing(6)
        self.back = QPushButton()
        self.back.setObjectName("navItem")
        self.back.setIcon(icon("arrow_left", theme.TEXT, 18))
        self.back.setIconSize(QSize(18, 18))
        self.back.setCursor(HAND)
        self.back.clicked.connect(self.back_requested)
        self.title = QLabel()
        self.title.setObjectName("settingsTitle")
        self.title.setFont(theme.serif_font(26))
        self.title.setContentsMargins(12, 8, 12, 8)
        self.nav = QListWidget()
        self.nav.setObjectName("settingsNav")
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        column.addWidget(self.back)
        column.addWidget(self.title)
        column.addWidget(self.nav, 1)

    def retranslate(self, t) -> None:
        self.back.setText(t("back"))
        self.title.setText(t("settings_title"))


class Toast(QFrame):
    """A small message that floats above the bottom of the window and fades after a few seconds."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toast")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        self.label = WrapLabel("", cap=520)
        self.label.setTextFormat(PLAIN)
        layout.addWidget(self.label)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_text(self, text: str, timeout_ms: int = 8000) -> None:
        parent = self.parentWidget()
        self.label.set_cap(max(160, min(520, (parent.width() if parent else 520) - 96)))
        self.label.setText(text)
        self.resize(self.sizeHint())
        self.reposition()
        self.show()
        self.raise_()
        self._timer.start(timeout_ms)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 28)
