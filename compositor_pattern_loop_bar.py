"""Regla A–B real para la preescucha de patrones 16/32/64."""
from __future__ import annotations
import math
from PySide6.QtCore import Qt,QRectF,Signal
from PySide6.QtGui import QColor,QPainter,QPen,QBrush,QFont
from PySide6.QtWidgets import QWidget,QSizePolicy

class PatternLoopBar(QWidget):
    boundsChanged=Signal(int,int)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.steps=16
        self.begin=0
        self.end=16
        self.current=None
        self._drag=None
        self.setFixedHeight(43)
        self.setMinimumWidth(180)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setToolTip("Arrastra A y B para elegir los pasos de la preescucha")

    def set_steps(self,n,reset=False):
        previous=self.steps
        self.steps=int(n)
        if reset or self.end==previous:
            self.end=self.steps
        else:self.end=min(self.steps,max(1,self.end))
        self.begin=min(self.begin,self.end-1)
        self.update()

    def set_progress(self,step):
        self.current=float(step) if step is not None else None
        self.update()

    def _x(self,step):
        return 16+step/max(1,self.steps)*(self.width()-32)

    def _step(self,x):
        return max(0,min(self.steps,round(
            (float(x)-16)/max(1,self.width()-32)*self.steps)))

    def set_bounds(self,begin,end):
        begin=max(0,min(self.steps-1,int(begin)))
        end=max(begin+1,min(self.steps,int(end)))
        changed=(begin,end)!=(self.begin,self.end)
        self.begin,self.end=begin,end
        self.update()
        if changed:self.boundsChanged.emit(begin,end)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,True)
        p.fillRect(self.rect(),QColor("#0e2b3e"))
        a=self._x(self.begin);b=self._x(self.end)
        p.setPen(QPen(QColor("#709fb3"),1))
        p.drawLine(16,19,self.width()-16,19)
        for s in range(self.steps+1):
            x=self._x(s)
            major=s%4==0
            p.setPen(QPen(QColor("#5d8a9f" if major else "#315a70"),1))
            p.drawLine(round(x),19,round(x),12 if major else 16)
            if major and s<self.steps:
                p.setPen(QColor("#bfd9e8"))
                p.setFont(QFont("Menlo",8))
                p.drawText(int(x+1),36,str(s+1))
        p.setPen(QPen(QColor("#fcd6a4"),1.1))
        p.setBrush(QBrush(QColor(239,163,99,89)))
        p.drawRoundedRect(QRectF(a,9,max(1,b-a),19),3,3)
        for x,t in ((a,"A"),(b,"B")):
            p.setPen(QPen(QColor("#ffe0b8"),1))
            p.setBrush(QBrush(QColor("#e8a86b")))
            p.drawRoundedRect(QRectF(x-8,5,16,28),3,3)
            p.setPen(QColor("#32251e"))
            p.setFont(QFont("Menlo",10,QFont.Bold))
            p.drawText(QRectF(x-8,5,16,28),Qt.AlignCenter,t)
        if self.current is not None:
            x=self._x(self.current)
            p.setPen(QPen(QColor("#b0f7ee"),2))
            p.drawLine(round(x),3,round(x),40)
        p.end()

    def mousePressEvent(self,e):
        if e.button()!=Qt.LeftButton:return super().mousePressEvent(e)
        x=e.position().x()
        a=self._x(self.begin);b=self._x(self.end)
        self._drag=("begin" if abs(x-a)<=abs(x-b) else "end")
        self._apply(x)
        e.accept()

    def mouseMoveEvent(self,e):
        if self._drag:
            self._apply(e.position().x())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self,e):
        if self._drag:
            self._apply(e.position().x())
            self._drag=None
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def _apply(self,x):
        step=self._step(x)
        if self._drag=="begin":
            self.set_bounds(min(step,self.end-1),self.end)
        elif self._drag=="end":
            self.set_bounds(self.begin,max(self.begin+1,step))
