"""Look and feel: palette, style sheet, fonts, the app mark and a small set of line icons.

Everything visual is drawn in code, so the application ships no image or font files.  The layout
follows the calm chat-first pattern (dark surface, serif greeting, one rounded input box, chat list
on the left).  The mark is this app's own -- a chat bubble holding a pointer, which is what the app
does: it talks, and it can use the computer with your approval.
"""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap, QPolygonF, QTransform

BG = "#1c1c1b"
SURFACE = "#2b2b29"
SURFACE_HI = "#363633"
FIELD = "#232322"
LINE = "#3b3b38"
TEXT = "#ece9e1"
MUTED = "#a3a099"
FAINT = "#74726c"
ACCENT = "#d97757"
ACCENT_HI = "#e68b6b"
DANGER = "#e5675c"
DANGER_BG = "#3a2422"
AVATAR = "#b5532f"

SIDEBAR_WIDTH = 268
COLUMN_WIDTH = 720  # width of the input box and of the reading column

UI_FAMILIES = ["Segoe UI", "Nirmala UI", "Noto Sans Bengali", "Noto Sans", "Helvetica Neue", "Arial"]
SERIF_FAMILIES = ["Georgia", "Cambria", "Noto Serif", "DejaVu Serif", "Times New Roman"]


def ui_font(pixels: int = 14, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont()
    font.setFamilies(UI_FAMILIES)
    font.setPixelSize(pixels)
    font.setWeight(weight)
    return font


def serif_font(pixels: int = 34) -> QFont:
    font = QFont()
    font.setFamilies(SERIF_FAMILIES)
    font.setPixelSize(pixels)
    font.setWeight(QFont.Weight.Normal)
    return font


# --------------------------------------------------------------------------------------------
# Icons: 24x24 grid, round line caps.  Each function draws with the painter's pen already set.
# --------------------------------------------------------------------------------------------
def _pen(color: str, width: float = 1.8) -> QPen:
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _poly(p: QPainter, *points, close: bool = False) -> None:
    path = QPainterPath(QPointF(*points[0]))
    for point in points[1:]:
        path.lineTo(QPointF(*point))
    if close:
        path.closeSubpath()
    p.drawPath(path)


def _plus(p, c):
    _poly(p, (12, 5), (12, 19))
    _poly(p, (5, 12), (19, 12))


def _search(p, c):
    p.drawEllipse(QPointF(10.8, 10.8), 6.3, 6.3)
    _poly(p, (15.6, 15.6), (20, 20))


def _chevron_down(p, c):
    _poly(p, (6.5, 9.5), (12, 15), (17.5, 9.5))


def _arrow_up(p, c):
    _poly(p, (12, 19), (12, 5.5))
    _poly(p, (5.8, 11.2), (12, 5), (18.2, 11.2))


def _arrow_left(p, c):
    _poly(p, (19, 12), (5.5, 12))
    _poly(p, (11.5, 6), (5.5, 12), (11.5, 18))


def _sidebar(p, c):
    p.drawRoundedRect(QRectF(3.5, 4.5, 17, 15), 3.5, 3.5)
    _poly(p, (9.5, 4.5), (9.5, 19.5))


def _mic(p, c):
    p.drawRoundedRect(QRectF(9, 3, 6, 11), 3, 3)
    arc = QPainterPath(QPointF(5.5, 11))
    arc.arcTo(QRectF(5.5, 4.5, 13, 13), 180, 180)
    p.drawPath(arc)
    _poly(p, (12, 17.5), (12, 21))


def _stop(p, c):
    p.setBrush(QColor(c))
    p.drawRoundedRect(QRectF(7, 7, 10, 10), 2.2, 2.2)


def _gear(p, c):
    body = QPainterPath()
    body.addEllipse(QPointF(12, 12), 6.4, 6.4)
    for k in range(8):
        tooth = QPainterPath()
        tooth.addRoundedRect(QRectF(10.3, 2.7, 3.4, 4.6), 1.1, 1.1)
        turn = QTransform().translate(12, 12).rotate(45 * k).translate(-12, -12)
        body = body.united(turn.map(tooth))
    p.drawPath(body)
    p.drawEllipse(QPointF(12, 12), 2.6, 2.6)


def _trash(p, c):
    _poly(p, (4.5, 7), (19.5, 7))
    _poly(p, (9.2, 7), (9.2, 4.5), (14.8, 4.5), (14.8, 7))
    _poly(p, (6.5, 7), (7.4, 19.5), (16.6, 19.5), (17.5, 7))
    _poly(p, (10.2, 10.5), (10.2, 16))
    _poly(p, (13.8, 10.5), (13.8, 16))


def _pencil(p, c):
    _poly(p, (4.5, 19.5), (5.3, 15), (15.6, 4.7), (19.3, 8.4), (9, 18.7), close=True)
    _poly(p, (13.2, 7.1), (16.9, 10.8))


def _speaker(p, c):
    _poly(p, (4, 9.8), (8, 9.8), (12.5, 6), (12.5, 18), (8, 14.2), (4, 14.2), close=True)
    p.drawArc(QRectF(10, 8, 7, 8), -50 * 16, 100 * 16)
    p.drawArc(QRectF(8.5, 5, 12, 14), -50 * 16, 100 * 16)


def _copy(p, c):
    p.drawRoundedRect(QRectF(9, 9, 10.5, 10.5), 2.5, 2.5)
    back = QPainterPath(QPointF(8.5, 15))
    back.lineTo(7, 15)
    back.quadTo(4.5, 15, 4.5, 12.5)
    back.lineTo(4.5, 7)
    back.quadTo(4.5, 4.5, 7, 4.5)
    back.lineTo(12.5, 4.5)
    back.quadTo(15, 4.5, 15, 7)
    back.lineTo(15, 8.5)
    p.drawPath(back)


def _chat(p, c):
    p.drawRoundedRect(QRectF(3.5, 4, 17, 12.5), 4, 4)
    _poly(p, (8.5, 16.5), (8.5, 20.5), (13, 16.5))


def _monitor(p, c):
    p.drawRoundedRect(QRectF(3, 4.5, 18, 12), 2.5, 2.5)
    _poly(p, (8.5, 20), (15.5, 20))
    _poly(p, (12, 16.5), (12, 20))


def _octagon(p, c):
    points = [(12 + 9.4 * math.cos(math.radians(22.5 + 45 * k)), 12 + 9.4 * math.sin(math.radians(22.5 + 45 * k)))
              for k in range(8)]
    _poly(p, *points, close=True)
    _poly(p, (12, 7.5), (12, 12.5))
    _poly(p, (12, 15.8), (12, 16.2))


def _ring(p, c):
    p.drawEllipse(QPointF(12, 12), 4.2, 4.2)


def _plus_circle(p, c):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(c))
    p.drawEllipse(QPointF(12, 12), 10, 10)
    p.setPen(_pen(BG, 2))
    _poly(p, (12, 7.5), (12, 16.5))
    _poly(p, (7.5, 12), (16.5, 12))


_DRAW = {
    "plus": _plus, "search": _search, "chevron_down": _chevron_down, "arrow_up": _arrow_up,
    "arrow_left": _arrow_left, "sidebar": _sidebar, "mic": _mic, "stop": _stop, "gear": _gear,
    "trash": _trash, "pencil": _pencil, "speaker": _speaker, "copy": _copy, "chat": _chat,
    "monitor": _monitor, "octagon": _octagon, "ring": _ring, "plus_circle": _plus_circle,
}


def _pixmap(name: str, color: str, size: int) -> QPixmap:
    ratio = 2  # drawn at 2x so the icon stays crisp on scaled displays
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 24, size / 24)
    painter.setPen(_pen(color))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    _DRAW[name](painter, color)
    painter.end()
    return pixmap


@lru_cache(maxsize=None)
def icon(name: str, color: str = MUTED, size: int = 20) -> QIcon:
    return QIcon(_pixmap(name, color, size))


# --------------------------------------------------------------------------------------------
# App mark: a chat bubble holding a pointer.
# --------------------------------------------------------------------------------------------
def logo_pixmap(size: int = 44) -> QPixmap:
    ratio = 2
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 100, size / 100)
    bubble = QPainterPath()
    bubble.addRoundedRect(QRectF(6, 8, 88, 68), 24, 24)
    tail = QPainterPath(QPointF(24, 70))
    tail.lineTo(18, 94)
    tail.lineTo(48, 74)
    tail.closeSubpath()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(ACCENT))
    painter.drawPath(bubble.united(tail))
    pointer = QPolygonF([QPointF(x, y) for x, y in
                         ((35, 24), (35, 58), (44.5, 50), (52, 67), (60, 63.5), (52.5, 47), (65, 47))])
    outline = QPen(QColor(BG))
    outline.setWidthF(3)
    outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(outline)
    painter.setBrush(QColor(BG))
    painter.drawPolygon(pointer)
    painter.end()
    return pixmap


def app_icon() -> QIcon:
    icon_ = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon_.addPixmap(logo_pixmap(size))
    return icon_


# --------------------------------------------------------------------------------------------
# Style sheet.  Only colours, borders and spacing live here; fonts are set in code because a
# style-sheet font rule would override widget.setFont().
# --------------------------------------------------------------------------------------------
_QSS = """
QWidget { color: @TEXT@; }
QMainWindow, QDialog, QMessageBox, QInputDialog { background: @BG@; }
QWidget#shell, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget { background: @BG@; }
QLabel { background: transparent; }
QToolTip { background: @SURFACE_HI@; color: @TEXT@; border: 1px solid @LINE@; padding: 5px 8px; }
QFrame#divider { background: @LINE@; border: 0; }

QPushButton { background: @SURFACE@; border: 1px solid @LINE@; border-radius: 8px; padding: 8px 14px; }
QPushButton:hover { background: @SURFACE_HI@; }
QPushButton:pressed { background: @LINE@; }
QPushButton:disabled { color: @FAINT@; background: @FIELD@; }
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QListWidget, QSpinBox {
    background: @FIELD@; border: 1px solid @LINE@; border-radius: 8px; padding: 8px;
    selection-background-color: @ACCENT@; selection-color: #1b1b1a; }
QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QListWidget:focus { border-color: @FAINT@; }
QListWidget { padding: 6px; outline: 0; }
QListWidget::item { padding: 9px 10px; border-radius: 6px; }
QListWidget::item:hover { background: @SURFACE@; }
QListWidget::item:selected { background: @SURFACE_HI@; color: @TEXT@; }
QComboBox QAbstractItemView { background: @SURFACE@; border: 1px solid @LINE@; selection-background-color: @SURFACE_HI@; outline: 0; padding: 4px; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid @FAINT@; background: @FIELD@; }
QCheckBox::indicator:checked { background: @ACCENT@; border-color: @ACCENT@; }
QMenu { background: @SURFACE@; border: 1px solid @LINE@; padding: 6px; }
QMenu::item { padding: 8px 28px 8px 12px; border-radius: 6px; }
QMenu::item:selected { background: @SURFACE_HI@; }
QMenu::separator { height: 1px; background: @LINE@; margin: 6px 8px; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 2px 2px 2px 0; }
QScrollBar::handle:vertical { background: #3d3d3a; border-radius: 4px; min-height: 36px; margin: 0 2px; }
QScrollBar::handle:vertical:hover { background: #55554f; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 0 2px 2px 2px; }
QScrollBar::handle:horizontal { background: #3d3d3a; border-radius: 4px; min-width: 36px; margin: 2px 0; }
QScrollBar::handle:horizontal:hover { background: #55554f; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QFrame#sidebar { background: @BG@; }
QPushButton#newChat { background: @SURFACE@; border: 0; border-radius: 10px; padding: 9px 12px; text-align: left; }
QPushButton#newChat:hover { background: @SURFACE_HI@; }
QPushButton#navItem { background: transparent; border: 0; border-radius: 10px; padding: 9px 12px; text-align: left; }
QPushButton#navItem:hover { background: @SURFACE@; }
QLineEdit#sidebarSearch { background: transparent; border: 0; border-radius: 10px; padding: 9px 12px 9px 4px; }
QLineEdit#sidebarSearch:hover, QLineEdit#sidebarSearch:focus { background: @SURFACE@; }
QLabel#sectionLabel { color: @MUTED@; padding: 6px 12px 2px 12px; }
QLabel#emptyLabel { color: @FAINT@; padding: 8px 12px; }
QListWidget#chatList, QListWidget#settingsNav { background: transparent; border: 0; padding: 0; outline: 0; }
QListWidget#chatList::item, QListWidget#settingsNav::item { padding: 9px 12px; border-radius: 10px; margin: 1px 0; }
QListWidget#chatList::item:hover, QListWidget#settingsNav::item:hover { background: @SURFACE@; }
QListWidget#chatList::item:selected, QListWidget#settingsNav::item:selected { background: @SURFACE_HI@; }
QPushButton#stopBtn { background: transparent; border: 1px solid @LINE@; border-radius: 10px; color: @MUTED@; padding: 8px 12px; text-align: left; }
QPushButton#stopBtn:hover { background: @DANGER_BG@; border-color: @DANGER@; color: @DANGER@; }
QFrame#profile { background: transparent; border-radius: 10px; }
QFrame#profile:hover { background: @SURFACE@; }
QLabel#avatar { background: @AVATAR@; color: #ffffff; border-radius: 15px; }
QLabel#settingsTitle, QLabel#pageTitle, QLabel#greeting { color: @TEXT@; }

QToolButton#iconBtn, QToolButton#msgAction { background: transparent; border: 0; border-radius: 10px; }
QToolButton#iconBtn:hover, QToolButton#msgAction:hover { background: @SURFACE_HI@; }
QToolButton#iconBtn[active="true"] { background: @DANGER_BG@; }
QToolButton#sendBtn { background: @ACCENT@; border: 0; border-radius: 10px; }
QToolButton#sendBtn:hover { background: @ACCENT_HI@; }
QToolButton#sendBtn:disabled { background: @LINE@; }
QToolButton#chip { background: transparent; border: 0; border-radius: 10px; padding: 6px 26px 6px 10px; color: @MUTED@; }
QToolButton#chip[plain="true"] { padding-right: 10px; }
QToolButton#chip:hover { background: @SURFACE@; color: @TEXT@; }
QToolButton#chip::menu-indicator { image: none; width: 0; }

QFrame#composer { background: @SURFACE@; border: 1px solid @LINE@; border-radius: 18px; }
QFrame#composer[focused="true"] { border: 1px solid #5f5e58; }
QPlainTextEdit#composerEdit { background: transparent; border: 0; padding: 0; }
QScrollArea#attachmentsScroll { background: transparent; border: 0; }
QToolButton#attachmentChip { background: @FIELD@; border: 1px solid @LINE@; border-radius: 9px; color: @MUTED@; padding: 3px 8px; }
QToolButton#attachmentChip:hover { background: @SURFACE_HI@; color: @TEXT@; border-color: @FAINT@; }
QFrame#banner { background: transparent; border: 1px solid @LINE@; border-radius: 14px; }
QPushButton#bannerBtn { background: @SURFACE_HI@; border: 0; border-radius: 8px; padding: 7px 14px; }
QPushButton#bannerBtn:hover { background: @LINE@; }
QLabel#privacy { color: @FAINT@; }
QLabel#chatStatus { color: @MUTED@; }
QLabel#chatTitle { color: @TEXT@; }

QFrame#userBubble { background: @SURFACE@; border-radius: 18px; }
QFrame#errorNote { background: @DANGER_BG@; border-radius: 12px; }
QLabel#errorText { color: #f2b8b1; }
QLabel#note, QLabel#thinking { color: @MUTED@; }
QTextBrowser#assistantText { background: transparent; border: 0; padding: 0; selection-background-color: @ACCENT@; selection-color: #1b1b1a; }
QFrame#toast { background: @SURFACE_HI@; border: 1px solid @LINE@; border-radius: 14px; }
QFrame#modelPopover { background: @SURFACE@; border: 1px solid @LINE@; border-radius: 12px; }
QScrollArea#modelRowsScroll { background: transparent; border: 0; }
QLabel#modelPopoverTitle { color: @TEXT@; }
QLabel#modelPopoverStatus { color: @MUTED@; padding: 2px 4px; }
QPushButton#modelRow { background: transparent; border: 1px solid transparent; border-radius: 8px; color: @TEXT@; padding: 8px 10px; text-align: left; }
QPushButton#modelRow:hover { background: @SURFACE_HI@; border-color: @LINE@; }
QPushButton#modelRow:checked { background: @FIELD@; border-color: @ACCENT@; }
QFrame#voiceDependencyCard { background: @DANGER_BG@; border: 1px solid @LINE@; border-radius: 12px; }
QProgressBar#voiceInstallProgress { background: @FIELD@; border: 1px solid @LINE@; border-radius: 5px; height: 8px; text-align: center; }
QProgressBar#voiceInstallProgress::chunk { background: @ACCENT@; border-radius: 4px; }
"""

_TOKENS = {"BG": BG, "SURFACE": SURFACE, "SURFACE_HI": SURFACE_HI, "FIELD": FIELD, "LINE": LINE, "TEXT": TEXT,
           "MUTED": MUTED, "FAINT": FAINT, "ACCENT": ACCENT, "ACCENT_HI": ACCENT_HI, "DANGER": DANGER,
           "DANGER_BG": DANGER_BG, "AVATAR": AVATAR}


def stylesheet() -> str:
    css = _QSS
    for name, value in _TOKENS.items():
        css = css.replace(f"@{name}@", value)
    return css


def _palette() -> QPalette:
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: BG, QPalette.ColorRole.WindowText: TEXT, QPalette.ColorRole.Base: FIELD,
        QPalette.ColorRole.AlternateBase: SURFACE, QPalette.ColorRole.Text: TEXT, QPalette.ColorRole.Button: SURFACE,
        QPalette.ColorRole.ButtonText: TEXT, QPalette.ColorRole.ToolTipBase: SURFACE_HI,
        QPalette.ColorRole.ToolTipText: TEXT, QPalette.ColorRole.Highlight: ACCENT,
        QPalette.ColorRole.HighlightedText: "#1b1b1a", QPalette.ColorRole.PlaceholderText: "#8a8780",
        QPalette.ColorRole.Link: ACCENT,
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(FAINT))
    return palette


def install(app) -> None:
    """Apply the theme to the whole application (idempotent)."""
    if app is None or app.property("rohanThemeInstalled"):
        return
    app.setStyle("Fusion")
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):  # Qt 6.8+: a dark title bar on Windows, whatever the system theme
        hints.setColorScheme(Qt.ColorScheme.Dark)
    app.setPalette(_palette())
    app.setFont(ui_font(15))
    app.setStyleSheet(stylesheet())
    app.setProperty("rohanThemeInstalled", True)
