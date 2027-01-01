import math

from model import COLORS, NAMES, clock
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget
from widgets import CENTER, LEFT, LIME, NO, font, icon


class Timeline(QWidget):
    seek = Signal(float)
    pick = Signal(int)
    edit = Signal()
    edited = Signal()
    create = Signal(float, float)
    zoomed = Signal()

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setMinimumHeight(155)
        self.setMaximumHeight(205)
        self.regions = []
        self.selected = -1
        self.duration = 1.0
        self.pos = 0.0
        self.fps = 30.0
        self.zoom = 1.0
        self.origin = 0.0
        self.thumbs = {}
        self.wave = None
        self.drag = None
        self.cursor_in = None
        self.icons = [icon(s, "#a8acb7") for s in ("film", "wave", "fx")]
        self.left = 90
        self.fx = 0
        self.has_audio = True

    def reset(self, media, regions):
        self.duration = media.duration
        self.fps = float(media.fps)
        self.has_audio = media.audio
        self.regions = regions
        self.thumbs = {}
        self.wave = None
        self.origin = self.pos = 0.0
        self.zoom = 1.0
        self.drag = None
        self.cursor_in = None
        self.update()

    @property
    def span(self):
        return self.duration / self.zoom

    @property
    def area(self):
        return self.width() - self.left - 14

    def x(self, time):
        return self.left + (time - self.origin) * self.area / self.span

    def seconds(self, x):
        return min(self.duration, max(0.0, self.origin + (x - self.left) * self.span / self.area))

    def snap(self, t):
        if abs(t - self.duration) < 0.5 / self.fps:
            return self.duration
        return min(self.duration, max(0, round(t * self.fps) / self.fps))

    def set_pos(self, t, follow=False):
        self.pos = t
        if follow and not self.origin <= t < self.origin + self.span:
            self.move_origin(t - 0.12 * self.span)
        self.update()

    def move_origin(self, left):
        self.origin = max(0, min(self.duration - self.span, left))
        self.update()

    def magnify(self, factor, anchor=None):
        p = self.pos if anchor is None else anchor
        if not self.origin <= p <= self.origin + self.span:
            p = self.origin + self.span / 2
        ratio = (p - self.origin) / self.span
        self.zoom = min(max(1, self.duration * 2), max(1.0, self.zoom * factor)) if factor else 1.0
        self.move_origin(p - self.span * ratio)
        self.zoomed.emit()

    def gap(self, t):
        lo, hi = 0.0, self.duration
        for c in self.regions:
            if c.end <= t:
                lo = c.end
            if c.start > t:
                hi = c.start
                break
        return lo, hi

    def hit(self, x):
        for i, c in enumerate(self.regions):
            a, b = self.x(c.start), self.x(c.end)
            if a - 2 <= x <= b + 2:
                side = min(8, (b - a) * 0.27)
                return i, ("start" if x < a + side else "end" if x > b - side else "move")
        return -1, "new"

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        x0, w, h = self.left, self.area, self.height()
        vtop = 29
        self.fx = h - 56
        vh = round((self.fx - vtop - 6) * 0.6)
        ah = self.fx - vtop - vh - 6
        atop = vtop + vh + 3
        p.setFont(font(11, 600))
        for i, (y, height, name) in enumerate(
            [(vtop, vh, "КАДРЫ"), (atop, ah, "ЗВУК"), (self.fx, 40, "ЭФФЕКТ")]
        ):
            p.setPen(NO)
            p.setBrush(QColor("#111318" if i != 1 else "#161c23"))
            p.drawRoundedRect(QRectF(x0, y, w, height), 5, 5)
            self.icons[i].paint(p, 10, int(y + height / 2 - 8), 16, 16)
            p.setPen(QColor("#a1a5b1"))
            p.drawText(QRectF(32, y, 55, height), LEFT, name)
        p.save()
        p.setClipRect(QRectF(x0, 0, w, h))
        p.setFont(font(11, 500, True))
        step = next(
            (
                v
                for v in [
                    0.025,
                    0.05,
                    0.1,
                    0.25,
                    0.5,
                    1,
                    2,
                    5,
                    10,
                    15,
                    30,
                    60,
                    120,
                    300,
                    600,
                    1200,
                    1800,
                    3600,
                    7200,
                    14400,
                    28800,
                    86400,
                ]
                if v * w / self.span >= 77
            ),
            86400,
        )
        unit = step / 5
        for i in range(math.floor(self.origin / unit), math.ceil((self.origin + self.span) / unit) + 1):
            t = i * unit
            x = self.x(t)
            p.setPen(QColor("#4a4b56"))
            p.drawLine(QPointF(x, 17 if i % 5 == 0 else 22), QPointF(x, 27))
            if i % 5 == 0:
                p.setPen(QColor("#a4a8b1"))
                text = clock(t, step < 1)
                if step < 1:
                    text = text[:-1] if step >= 0.05 else text
                if x + 5 + p.fontMetrics().horizontalAdvance(text) < x0 + w:
                    p.drawText(QRectF(x + 4, 2, 86, 18), LEFT, text)
        if self.thumbs:
            count = self.thumbs["count"]
            tw = max(1.0, vh * 16 / 9)
            x = float(x0)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            while x < x0 + w:
                idx = min(count - 1, int((self.seconds(x + tw / 2) / self.duration) * count))
                img = self.thumbs.get(idx)
                if img is not None:
                    sw = min(img.width(), img.height() * tw / vh)
                    sh = min(img.height(), img.width() * vh / tw)
                    p.drawImage(
                        QRectF(x, vtop, tw - 1, vh),
                        img,
                        QRectF((img.width() - sw) / 2, (img.height() - sh) / 2, sw, sh),
                    )
                x += tw
            p.fillRect(x0, vtop, w, vh, QColor(10, 12, 16, 34))
        mid = atop + ah / 2
        p.fillRect(QRectF(x0, mid, w, 1), QColor("#3c4657"))
        if self.wave is not None:
            p.setPen(QPen(QColor("#7aa5cb"), 1.4))
            length = len(self.wave)
            for x in range(x0 + 1, x0 + w, 2):
                start, stop = (int(self.seconds(k) / self.duration * length) for k in (x, x + 2))
                peak = self.wave[start : max(start + 1, stop)]
                mag = max(0.5, float(max(peak, default=0)) * (ah / 2 - 1))
                p.drawLine(QPointF(x, mid - mag), QPointF(x, mid + mag))
        elif not self.has_audio:
            p.setPen(QColor("#a4a9b5"))
            p.drawText(QRectF(x0, atop, w, ah), CENTER, "Нет аудиодорожки")
        y = self.fx
        if not self.regions:
            p.setPen(QColor("#9299a6"))
            p.setFont(font(13))
            p.drawText(QRectF(x0, y, w, 40), CENTER, "Протяни мышью по этой дорожке, чтобы добавить эффект")
        for i, c in enumerate(self.regions):
            a, b = self.x(c.start), self.x(c.end)
            if b < x0 or a > x0 + w:
                continue
            active = i == self.selected
            color = QColor(COLORS[c.style] if c.enabled else "#878890")
            fill = QColor(color)
            fill.setAlpha(63 if active else 27)
            p.setPen(QPen(color if active else color.darker(150), 1.6 if active else 1))
            p.setBrush(fill)
            rect = QRectF(a + 1, y + 1, max(1, b - a - 2), 38)
            p.drawRoundedRect(rect, 5, 5)
            p.save()
            p.setClipRect(rect, Qt.IntersectClip)
            p.setPen(color)
            p.setFont(font(12, 600))
            title = f"{i + 1:02}  {NAMES[c.style]}"
            if p.fontMetrics().horizontalAdvance(title) + 18 < b - a:
                p.drawText(QRectF(a + 10, y, b - a - 15, 40), LEFT, title)
            elif b - a >= 26:
                p.drawText(rect, CENTER, f"{i + 1:02}")
            elif b - a > 12:
                p.drawText(rect, CENTER, "·")
            if active and b - a > 12:
                for x in (a + 4, b - 4):
                    p.fillRect(QRectF(x - 1, y + 11, 2, 18), color)
            p.restore()
        if self.drag == "new":
            a, b = sorted([self.x(self.press_t), self.x(self.here)])
            p.setPen(QPen(QColor(LIME), 1))
            p.setBrush(QColor(192, 255, 90, 44))
            p.drawRoundedRect(QRectF(a, y, b - a, 39), 4, 4)
        if (
            self.selected >= 0
            and self.regions[self.selected].donor >= 0
            and self.regions[self.selected].style < 4
        ):
            donor = self.regions[self.selected]
            at = self.x(donor.donor)
            col = QColor(COLORS[donor.style])
            p.setPen(QPen(col, 1.8))
            p.drawLine(QPointF(at, vtop), QPointF(at, vtop + vh))
            p.fillRect(QRectF(at - 5, vtop, 10, 5), col)
        if self.cursor_in is not None:
            p.setPen(QPen(QColor(LIME), 1.5, Qt.DashLine))
            p.drawLine(QPointF(self.x(self.cursor_in), 0), QPointF(self.x(self.cursor_in), y + 39))
        p.restore()
        if x0 - 1 <= self.x(self.pos) <= x0 + w + 1:
            x = self.x(self.pos)
            p.setPen(QPen(QColor("#fbfbfb"), 1.4))
            p.drawLine(QPointF(x, 17), QPointF(x, y + 41))
            p.setPen(NO)
            p.setBrush(QColor("#fafafa"))
            p.drawPolygon(
                QPolygonF(
                    [
                        QPointF(x - 5, 6),
                        QPointF(x + 5, 6),
                        QPointF(x + 5, 15),
                        QPointF(x, 20),
                        QPointF(x - 5, 15),
                    ]
                )
            )
        if self.zoom > 1.001:
            p.setPen(NO)
            p.setBrush(QColor("#2b2d35"))
            p.drawRoundedRect(QRectF(x0, h - 10, w, 6), 3, 3)
            p.setBrush(QColor("#646978"))
            p.drawRoundedRect(
                QRectF(x0 + w * self.origin / self.duration, h - 10, max(6, w / self.zoom), 6), 3, 3
            )
        p.end()

    def mousePressEvent(self, e):
        x, y = e.position().toTuple()
        if x < self.left - 2 or e.button() != Qt.LeftButton:
            return
        self.setFocus()
        self.press_t = self.here = self.snap(self.seconds(x))
        self.press_x = x
        if y >= self.height() - 15 and self.zoom > 1:
            self.drag = "scroll"
            self.move_origin((x - self.left) / self.area * self.duration - self.span / 2)
        elif self.fx <= y < self.fx + 40:
            i, mode = self.hit(x)
            self.drag = mode
            if i >= 0:
                self.pick.emit(i)
                self.initial = self.regions[i].copy()
                self.dragging_clip = False
            else:
                self.bounds = self.gap(self.press_t)
            self.update()
        else:
            self.drag = "seek"
            self.seek.emit(self.here)

    def mouseMoveEvent(self, e):
        x, y = e.position().toTuple()
        t = self.snap(self.seconds(x))
        one = min(1 / self.fps, self.duration)
        if self.drag == "seek":
            self.seek.emit(t)
        elif self.drag == "scroll":
            self.move_origin((x - self.left) / self.area * self.duration - self.span / 2)
        elif self.drag == "new":
            lo, hi = self.bounds
            self.here = max(lo, min(hi, t))
        elif self.drag in ("move", "start", "end") and self.selected >= 0:
            if not self.dragging_clip:
                if abs(x - self.press_x) < 2:
                    return
                self.dragging_clip = True
                self.edit.emit()
            i = self.selected
            c = self.regions[i]
            lo = self.regions[i - 1].end if i else 0
            hi = self.regions[i + 1].start if i + 1 < len(self.regions) else self.duration
            if self.drag == "move":
                dur = self.initial.end - self.initial.start
                a = self.snap(self.initial.start + t - self.press_t)
                c.start = max(lo, min(hi - dur, a))
                c.end = min(hi, c.start + dur)
            elif self.drag == "start":
                c.start = max(lo, min(t, c.end - one))
            else:
                c.end = min(hi, max(t, c.start + one))
            self.edited.emit()
        else:
            cursor = Qt.PointingHandCursor
            if self.fx <= y <= self.fx + 40:
                i, mode = self.hit(x)
                cursor = (
                    Qt.SizeHorCursor
                    if mode in ("start", "end")
                    else Qt.SizeAllCursor
                    if i >= 0
                    else Qt.CrossCursor
                )
            self.setCursor(cursor)
        self.update()

    def mouseReleaseEvent(self, e):
        if self.drag == "new":
            a, b = sorted([self.press_t, self.here])
            if abs(e.position().x() - self.press_x) < 4:
                self.seek.emit(a)
            elif b - a >= min(self.duration, 1 / self.fps) - 1e-6:
                self.create.emit(a, b)
        self.drag = None
        self.update()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.magnify(1.35 if e.angleDelta().y() > 0 else 1 / 1.35, self.seconds(e.position().x()))
        elif self.zoom > 1:
            self.move_origin(
                self.origin - (e.angleDelta().y() + e.angleDelta().x()) / 120 * self.span * 0.12
            )
        else:
            self.seek.emit(self.snap(self.pos + (-1 if e.angleDelta().y() > 0 else 1) / self.fps))
        e.accept()
