"""Edge autoscroll for native Qt rubber-band selection in both editors."""
from PySide6.QtCore import QObject, QTimer, QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QGraphicsView

class SelectionEdgeScroll(QObject):
    def __init__(self, view, left=0, top=0):
        super().__init__(view)
        self.view = view
        self.left, self.top = left, top
        self.pos = None
        self.active = False
        self.timer = QTimer(self, interval=25)
        self.timer.timeout.connect(self.tick)
        view.viewport().installEventFilter(self)

    def begin(self, event):
        self.end()
        v = self.view
        if (event.button() == Qt.LeftButton and
                v.dragMode() == QGraphicsView.RubberBandDrag and
                v.scene().mouseGrabberItem() is None and
                event.pos().x() >= self.left and event.pos().y() >= self.top):
            self.active = True
            self.modifiers = event.modifiers()

    def move(self, event):
        if not self.active:
            return
        if not event.buttons() & Qt.LeftButton:
            self.end()
            return
        self.pos = event.pos()
        self.modifiers = event.modifiers()
        if not self.timer.isActive():
            self.timer.start()

    def end(self):
        self.active = False
        self.pos = None
        self.timer.stop()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Hide, QEvent.UngrabMouse, QEvent.WindowDeactivate):
            self.end()
        return False

    @staticmethod
    def delta(coord, lower, upper):
        edge = min(28, max(8, (upper-lower)//4))
        if coord < lower + edge:
            return -min(54, max(2, (lower+edge-coord)//2))
        if coord > upper - edge:
            return min(54, max(2, (coord-upper+edge)//2))
        return 0

    def tick(self):
        v = self.view
        if not self.active or v.dragMode() != QGraphicsView.RubberBandDrag:
            self.end()
            return
        if self.pos is None:
            return
        rect = v.viewport().rect()
        dx = self.delta(self.pos.x(), self.left, rect.right())
        dy = self.delta(self.pos.y(), self.top, rect.bottom())
        h, vert = v.horizontalScrollBar(), v.verticalScrollBar()
        before = (h.value(), vert.value())
        h.setValue(before[0] + dx)
        vert.setValue(before[1] + dy)
        if before != (h.value(), vert.value()):
            # Native Qt retains the original scene anchor and its modifier
            # semantics; replay movement at the stationary viewport pointer.
            event = QMouseEvent(QEvent.MouseMove, QPointF(self.pos),
                QPointF(v.viewport().mapToGlobal(self.pos)), Qt.NoButton,
                Qt.LeftButton, self.modifiers)
            QGraphicsView.mouseMoveEvent(v, event)
