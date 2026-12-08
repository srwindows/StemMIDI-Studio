"""Barra compacta de bucle A-B para el transporte del mezclador Pro."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QBrush, QFont
from PySide6.QtWidgets import QWidget


class MixerLoopBar(QWidget):
    rangeChanged = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._duration = 0
        self._start = 0
        self._end = 0
        self._active = False
        self._drag = None
        self._start_drag = (0, 0)
        self._cursor_ms = 0
        self.setFixedHeight(25)
        self.setMinimumWidth(155)
        self.setToolTip(
            "Bucle A–B: arrastra cualquiera de los dos tiradores. "
            "Arrastra el segmento iluminado para desplazar el intervalo."
        )

    def set_duration(self, duration):
        duration = max(0, int(duration))
        if duration == self._duration:
            return
        was_full = self._end >= self._duration
        self._duration = duration
        if not duration:
            self._start = self._end = 0
        else:
            self._start = max(0, min(self._start, duration - 1))
            self._end = (duration if was_full or self._end <= 0
                         else max(self._start + 1, min(self._end, duration)))
        self.update()

    def set_range(self, start, end, emit=False):
        duration = self._duration
        if duration <= 0:
            return
        start = max(0, min(int(start), duration - 1))
        end = max(start + 1, min(int(end), duration))
        if (start, end) == (self._start, self._end):
            return
        self._start, self._end = start, end
        self.update()
        if emit:
            self.rangeChanged.emit(start, end)

    def set_active(self, active):
        self._active = bool(active)
        self.update()

    def set_cursor(self, millis):
        millis = max(0, int(millis))
        if abs(millis - self._cursor_ms) >= 16:
            self._cursor_ms = millis
            self.update()

    @property
    def range_ms(self):
        return self._start, self._end

    def _x(self, millis):
        return 9 + (self.width() - 18) * millis / max(1, self._duration)

    def _ms(self, x):
        return round(max(0., min(1., (x - 9) / max(1, self.width()-18))) *
                     self._duration)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        x0, x1 = self._x(self._start), self._x(self._end)
        y = 7
        p.setPen(QPen(QColor("#39718b"), 1))
        p.setBrush(QColor("#071925"))
        p.drawRoundedRect(QRectF(9,y,max(1,self.width()-18),11),4,4)
        if self._duration:
            color = QColor("#39e6d7" if self._active else "#2a819c")
            color.setAlpha(180)
            p.setBrush(color)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(x0,y,max(2,x1-x0),11),3,3)
            for marker_x, name in ((x0,"A"),(x1,"B")):
                p.setPen(QPen(QColor("#dffcff"),1))
                p.setBrush(QColor("#9ce9ff" if self._active else "#669db1"))
                p.drawRoundedRect(QRectF(marker_x-3,4,6,17),2,2)
            cursor = self._x(self._cursor_ms)
            p.setPen(QPen(QColor("#ffd878"),1.5))
            p.drawLine(int(cursor),2,int(cursor),23)
        p.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self._duration <= 1:
            return super().mousePressEvent(event)
        x = event.position().x()
        left, right = self._x(self._start), self._x(self._end)
        if abs(x-left) <= 9 and abs(x-right) <= 9:
            self._drag = "start" if abs(x-left) <= abs(x-right) else "end"
        elif abs(x-left) <= 9:
            self._drag = "start"
        elif abs(x-right) <= 9:
            self._drag = "end"
        elif left < x < right:
            self._drag = "move"
        else:
            self._drag = "start" if abs(x-left) <= abs(x-right) else "end"
        self._start_drag = (self._ms(x), self._start, self._end)
        self.grabMouse()
        event.accept()
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is None or self._duration <= 1:
            return super().mouseMoveEvent(event)
        v = self._ms(event.position().x())
        anchor, first, last = self._start_drag
        if self._drag == "start":
            self.set_range(min(v,last-1), last)
        elif self._drag == "end":
            self.set_range(first, max(first+1,v))
        else:
            offset = max(-first, min(self._duration-last, v-anchor))
            self.set_range(first+offset, last+offset)
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._drag:
            self._drag = None
            self.releaseMouse()
            self.rangeChanged.emit(self._start,self._end)
            event.accept()
        else:
            super().mouseReleaseEvent(event)
