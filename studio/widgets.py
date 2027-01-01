"""Native Qt widgets and hand-drawn vector artwork."""

import math
import random
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

LIME = "#bcf96c"
INK = "#12151a"
MUTED = "#969ba6"
EDGE = "#303238"
CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
NO = Qt.PenStyle.NoPen


def font(size=13, weight=500, mono=False):
    f = QFont("Consolas" if mono else "Segoe UI")
    f.setPixelSize(size)
    f.setWeight(QFont.Weight(weight))
    return f


STYLE = """
QWidget { color:#eeeef1; font-family:"Segoe UI";font-size:13px; }
QMainWindow, QDialog, QMessageBox {background:#111216;}
QFrame#pane {background:#1b1c21; border:1px solid #303138; border-radius:12px;}
QFrame#bar {background:#191a1f;border-bottom:1px solid #303138;}
QFrame#sub {background:#131419;border:1px solid #303138;border-radius:8px;}
QLabel {background:transparent;}
QLabel[muted="true"] {color:#989da9;}
QToolTip {color:#f3f4f6; background:#282931;border:1px solid #494b58;padding:6px;}
QPushButton {background:#282a31;border:1px solid #3a3b42;border-radius:7px; padding:6px 12px;font-weight:600;}
QPushButton:hover {background:#343740;border-color:#50525f;}
QPushButton:pressed {background:#16191f;}
QPushButton:disabled {background:#212228;color:#696d78;border-color:#292b32;}
QPushButton#primary {background:#bcf96c;border:1px solid #bcf96c;color:#111914;font-weight:700;}
QPushButton#primary:hover {background:#d2ff92;}
QPushButton#primary:pressed {background:#94dc42;}
QPushButton#primary:disabled {background:#363e31;border-color:#363e31;color:#88947e;}
QPushButton#flat {border:1px solid transparent; background:transparent;padding:4px;}
QPushButton#flat:hover {background:#303139;}
QPushButton#flat:checked {background:#33363f;color:#bcf96c;}
QPushButton#tab {background:transparent;color:#9da1af;border:none;border-radius:6px;padding:5px 8px;}
QPushButton#tab:hover {color:#f6f7fa;}
QPushButton#tab:checked {background:#34363f;color:white;}
QPushButton#ghost {background:#252f22;color:#bcf96c;border-color:#435637;}
QPushButton#ghost:hover {background:#34482c;}
QPushButton#ghost:disabled {color:#828a80;background:#232825;border-color:#303932;}
QComboBox, QSpinBox,QDoubleSpinBox {color:#f1f1f3;background:#121318; border:1px solid #383a42; border-radius:6px; padding:4px 6px;}
QComboBox {padding:6px 10px;}
QComboBox:hover,QSpinBox:hover,QDoubleSpinBox:hover {border-color:#5a5c68;}
QComboBox:focus,QSpinBox:focus,QDoubleSpinBox:focus {border-color:#98bf61;}
QComboBox QAbstractItemView {background:#22232b;border:1px solid #3a3c45;selection-background-color:#393c45;selection-color:white;outline:none;padding:5px;}
QSlider::groove:horizontal {height:4px;background:#383942;border-radius:2px;}
QSlider::sub-page:horizontal {background:#a4d964;border-radius:2px;}
QSlider::handle:horizontal {background:#d2ff94;width:12px;margin:-4px 0;border-radius:6px;}
QSlider::handle:horizontal:hover {background:white;}
QScrollArea {border:none;background:transparent;}
QScrollBar:vertical {background:transparent;width:6px;margin:0;}
QScrollBar::handle:vertical {background:#484b56;min-height:32px;border-radius:3px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QProgressBar {background:#363740;border:none;border-radius:2px;}
QProgressBar::chunk {background:#bcf96c;border-radius:2px;}
QMenu {background:#23242a; border:1px solid #43464e; padding:5px;}
QMenu::item {padding:7px 20px;}
QMenu::item:selected {background:#383b44;}
"""

PATHS = {
    "open": "M3 19V5H10L12 8H21V11 M3 19L6 11H22L19 19Z",
    "save": "M4 3H16L21 8V21H4Z M8 3V10H16V3 M8 21V15H16V21",
    "export": "M12 16V3M6 9L12 3L18 9M4 14V20H20V14",
    "play": "M6 3L21 12L6 21Z",
    "pause": "M6 4H10V20H6ZM14 4H18V20H14Z",
    "back": "M5 5V19M19 5L8 12L19 19Z",
    "next": "M19 5V19M5 5L16 12L5 19Z",
    "undo": "M9 5L3 11L9 17M3 11H14C19 11 21 14 21 19",
    "redo": "M15 5L21 11L15 17M21 11H10C5 11 3 14 3 19",
    "copy": "M9 9H21V21H9ZM5 15H3V3H15V5",
    "delete": "M3 6H21M9 6V3H15V6M6 6L7 21H17L18 6M10 10V17M14 10V17",
    "plus": "M5 12H19M12 5V19",
    "minus": "M5 12H19",
    "eye": "M2 12Q12 -3 22 12Q12 27 2 12ZM9 12A3 3 0 1 1 15 12A3 3 0 1 1 9 12",
    "off": "M3 3L21 21M5 8L2 12Q8 21 16 18M9 5Q17 4 22 12L19 16",
    "sound": "M3 9H7L12 5V19L7 15H3ZM16 9Q19 12 16 15M19 6Q24 12 19 18",
    "mute": "M3 9H7L12 5V19L7 15H3ZM16 10L21 15M16 15L21 10",
    "fit": "M3 4V20M21 4V20M10 8L6 12L10 16M14 8L18 12L14 16",
    "close": "M6 6L18 18M18 6L6 18",
    "preview": "M3 6H17V18H3ZM17 10L22 7V17L17 14M8 9L13 12L8 15Z",
    "reset": "M3 11A9 9 0 1 1 5 18M3 4V11H10",
    "film": "M3 4H21V20H3ZM7 4V20M17 4V20M3 9H7M3 15H7M17 9H21M17 15H21",
    "wave": "M3 10V14M7 6V18M12 2V22M17 8V16M21 10V14",
    "fx": "M3 17L10 4H18L11 17ZM15 20L20 11",
    "check": "M4 12L10 18L20 6",
    "help": "M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12M9 9A3 3 0 1 1 14 11L12 13V14M12 17V17.2",
    "settings": "M3 6H8M12 6H21M3 17H14M18 17H21M8 3H12V9H8ZM14 14H18V20H14Z",
    "0": "M2 6H14L11 10H22M2 14H10L7 18H20",
    "1": "M3 6L9 12L3 18M10 6L16 12L10 18M17 6L23 12L17 18",
    "2": "M3 4H10V11H3ZM14 3H20V9H14ZM6 15H12V21H6ZM16 13H21V18H16Z",
    "3": "M3 16Q9 0 15 8T22 7M3 21Q9 5 15 13T22 12",
    "4": "M2 5H22V19H2ZM5 12A3 3 0 1 1 11 12A3 3 0 1 1 5 12M13 12A3 3 0 1 1 19 12A3 3 0 1 1 13 12M8 15H16",
    "5": "M2 5H17M9 9H22M3 13H13M15 13H20M8 17H22M2 20H13",
}


def icon(key, color="#d7dbe3"):
    fill = color if key in ["play", "pause"] else "none"
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{PATHS[key]}" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="{fill}"/></svg>'
    pix = QPixmap(60, 60)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    ico = QIcon(pix)
    return ico


def logo(size=64):
    img = QImage(str(Path(__file__).with_name("icon.png")))
    if img.isNull():
        raise RuntimeError("Missing icon.png")
    return img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def box(parent=None, v=False, margin=0, space=8):
    b = QVBoxLayout(parent) if v else QHBoxLayout(parent)
    b.setContentsMargins(margin, margin, margin, margin)
    b.setSpacing(space)
    return b


def frame(name="pane"):
    f = QFrame()
    f.setObjectName(name)
    return f


def label(text="", size=13, color="#edeef1", weight=500, mono=False):
    x = QLabel(text)
    x.setTextFormat(Qt.PlainText)
    family = "Consolas" if mono else "Segoe UI"
    x.setStyleSheet(f'font-family:"{family}";font-size:{size}px;font-weight:{weight};color:{color};')
    return x


def btn(text="", symbol="", tip="", style="", height=34):
    x = QPushButton(text)
    x.setFocusPolicy(Qt.NoFocus)
    if style:
        x.setObjectName(style)
    if symbol:
        x.setIcon(icon(symbol, INK if style == "primary" else LIME if style == "ghost" else "#d2d5dd"))
        x.setIconSize(QSize(17, 17))
    if tip:
        x.setToolTip(tip)
        x.setAccessibleName(tip)
    if not text:
        x.setFixedWidth(height)
    x.setFixedHeight(height)
    return x


class Slider(QSlider):
    def wheelEvent(self, e):
        e.ignore()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            ratio = (e.position().x() - 6) / max(1, self.width() - 12)
            self.setValue(round(self.minimum() + (self.maximum() - self.minimum()) * ratio))
        super().mousePressEvent(e)


class Number(QSpinBox):
    def wheelEvent(self, e):
        e.ignore()


class Position(QDoubleSpinBox):
    def __init__(self):
        super().__init__()
        self.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.setDecimals(3)
        self.setAlignment(CENTER)
        self.setSuffix(" с")
        self.setFixedHeight(31)
        self.setKeyboardTracking(False)
        self.setStyleSheet("font-family:Consolas; font-size:14px;")

    def wheelEvent(self, e):
        e.ignore()


class Monitor(QWidget):
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.img = QImage()
        self.status = ""
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(250, 110)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Воспроизведение или пауза   ·   Пробел")

    def video(self, vf):
        if vf.isValid() and self.isVisible():
            self.img = vf.toImage()
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#090a0d"))
        if not self.img.isNull():
            size = self.img.size().scaled(self.size(), Qt.KeepAspectRatio)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(
                QRectF(
                    (self.width() - size.width()) / 2,
                    (self.height() - size.height()) / 2,
                    size.width(),
                    size.height(),
                ),
                self.img,
            )
        if self.status:
            p.setFont(font(14))
            card = QRectF(self.width() / 2 - 137, self.height() / 2 - 19, 274, 38)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(NO)
            p.setBrush(QColor(13, 15, 19, 213))
            p.drawRoundedRect(card, 8, 8)
            p.setPen(QColor("#edf2f5"))
            p.drawText(card, CENTER, self.status)
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class Landing(QWidget):
    def __init__(self):
        super().__init__()
        self.hover = False
        self.setMinimumSize(560, 430)
        outer = box(self, True, 0, 8)
        outer.addStretch(5)
        self.title = label("Перетащи видео сюда", 34, "#f5f6f7", 700)
        outer.addWidget(self.title, 0, CENTER)
        outer.addWidget(
            label("Отметь участки на таймлайне и настрой сбои картинки и звука.", 15, "#abb0bb"), 0, CENTER
        )
        outer.addSpacing(19)
        actions = box(space=12)
        actions.addStretch()
        self.open = btn("  Выбрать видео", "open", "Ctrl + O", "primary", 44)
        self.open.setFixedWidth(180)
        self.project = btn("  Открыть проект", "film", "Файл .nmosh", "", 44)
        self.project.setFixedWidth(180)
        actions.addWidget(self.open)
        actions.addWidget(self.project)
        actions.addStretch()
        outer.addLayout(actions)
        outer.addSpacing(10)
        outer.addWidget(label("MP4    MOV    MKV    WEBM    AVI", 12, MUTED, 500, True), 0, CENTER)
        outer.addStretch(3)

    def paintEvent(self, e):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, w - 2, h - 2)
        p.setPen(QPen(QColor(LIME if self.hover else "#33353b"), 1.4))
        p.setBrush(QColor("#16171c"))
        p.drawRoundedRect(r, 16, 16)
        p.setClipRect(2, 2, w - 4, h - 4)
        y = self.title.y() - 83
        for x in range(35, w - 12, 26):
            for j in range(26, h - 8, 26):
                if abs(x - w / 2) > 270 or j < y + 43 or j > h - 110:
                    p.fillRect(x, j, 1, 1, QColor("#383942"))
        # A fragmented phosphor waveform, generated at the actual window size.
        rng = random.Random(44)
        grad = QLinearGradient(0, 0, w, 0)
        for t, color in [
            (0, "#191b20"),
            (0.13, "#445443"),
            (0.34, "#a0e666"),
            (0.52, "#d7ff8d"),
            (0.7, "#aad98d"),
            (0.85, "#776f9a"),
            (1, "#191b20"),
        ]:
            grad.setColorAt(t, QColor(color))
        p.setPen(NO)
        p.setBrush(grad)
        amp = min(73, max(34, y * 0.73))
        for x in range(2, w - 2, 4):
            t = x / w
            glow = 0.04 + sum(
                a * math.exp(-(((t - k) / s) ** 2))
                for k, s, a in [
                    (0.22, 0.04, 0.32),
                    (0.34, 0.036, 0.68),
                    (0.42, 0.027, 0.38),
                    (0.54, 0.048, 0.96),
                    (0.66, 0.031, 0.42),
                    (0.76, 0.035, 0.28),
                ]
            )
            a = glow * amp * rng.uniform(0.36, 1.15)
            p.drawRect(QRectF(x, y - a, 2.1, 2 * a))
        for j in range(46):
            a = rng.uniform(-0.7, 0.7)
            x = rng.choice([0.34, 0.54, 0.66]) * w + rng.uniform(-0.04, 0.04) * w
            p.setOpacity(rng.uniform(0.2, 0.8))
            p.drawRect(QRectF(x, y + amp * a, rng.uniform(6, 68), rng.uniform(1, 3)))
        p.setOpacity(1)
        p.setFont(font(12, 500, True))
        p.setPen(QColor("#9a9eab"))
        p.drawText(QRectF(23, h - 52, w - 46, 30), LEFT, "01    ВИДЕО")
        p.drawText(QRectF(0, h - 52, w, 30), CENTER, "02    УЧАСТКИ")
        p.drawText(QRectF(23, h - 52, w - 46, 30), RIGHT, "03    ЭКСПОРТ")
        p.end()
