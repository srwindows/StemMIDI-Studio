"""VU estéreo vertical compacto con niveles PCM por canal y retención de pico."""
from __future__ import annotations
import math
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QFont, QPen
from PySide6.QtWidgets import QWidget, QSizePolicy


class GuitarVerticalStereoVU(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.left=0.;self.right=0.
        self.hold=[0.,0.]
        self.setFixedWidth(100)
        self.setMinimumHeight(80)
        self.setMaximumHeight(108)
        self.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Expanding)
        self.setToolTip("Vúmetro estéreo real: nivel instantáneo y picos L/R en dBFS")

    def set_levels(self,left,right):
        self.left=max(0.,float(left))
        self.right=max(0.,float(right))
        self.hold[0]=max(self.left,self.hold[0]*.988)
        self.hold[1]=max(self.right,self.hold[1]*.988)
        if not (self.left or self.right):self.hold=[0.,0.]
        self.update()

    @staticmethod
    def _level(value):
        return max(0.,min(1.,(20*math.log10(max(value,1e-8))+60)/60))

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(),QColor("#07182b"))
        p.setFont(QFont("Sans",9,QFont.DemiBold))
        p.setPen(QColor("#aed8e9"))
        p.drawText(0,0,self.width(),16,Qt.AlignCenter,"VU ESTÉREO")
        top=18
        bottom=self.height()-18
        height=max(12,bottom-top)
        for channel,amp in enumerate((self.left,self.right)):
            x=25+channel*39
            p.setPen(QPen(QColor("#386584"),1))
            p.setBrush(QColor("#10263d"))
            p.drawRoundedRect(QRectF(x,top,21,height),3,3)
            db=self._level(amp)
            h=max(0,int((height-4)*db))
            if h:
                color=QColor("#25caa8") if db<.80 else (QColor("#f4be55") if db<.95 else QColor("#f36564"))
                p.fillRect(x+3,bottom-2-h,15,h,color)
            if self.hold[channel]>0.001:
                y=bottom-2-int((height-4)*self._level(self.hold[channel]))
                p.setPen(QPen(QColor("#e9f9ff"),2))
                p.drawLine(x+1,y,x+20,y)
            p.setPen(QColor("#c7dbe8"))
            p.drawText(x,bottom+1,21,16,Qt.AlignCenter,"L" if channel==0 else "R")
        p.end()

class GuitarHorizontalStereoVU(QWidget):
    """Dos líneas horizontales de LED: nivel instantáneo y picos retenidos.

    Actualización exclusivamente con amplitud PCM del archivo en preescucha.
    Las dos entradas se pasan en amplitud lineal (0..1 o ligeramente superior).
    """
    def __init__(self,parent=None):
        super().__init__(parent)
        self.left=0.0
        self.right=0.0
        self.hold=[0.0,0.0]
        self.setMinimumSize(135,38)
        self.setMaximumHeight(46)
        self.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
        self.setToolTip(
            "Medidores horizontales L/R reales del audio seleccionado; "
            "picos retenidos, 0 dBFS máximo digital")

    def set_levels(self,left,right):
        import math
        self.left=max(0.0,float(left)) if math.isfinite(float(left)) else 0.0
        self.right=max(0.0,float(right)) if math.isfinite(float(right)) else 0.0
        self.hold[0]=max(self.left,self.hold[0]*.992)
        self.hold[1]=max(self.right,self.hold[1]*.992)
        if not (self.left or self.right):self.hold=[0.,0.]
        self.update()

    @staticmethod
    def _norm(amp):
        return max(0.0,min(1.0,(20*math.log10(max(amp,1.e-8))+60)/60))

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#1e6889"),1))
        p.setBrush(QColor("#061829"))
        p.drawRoundedRect(QRectF(.5,.5,self.width()-1,self.height()-1),5,5)
        x0=27.0
        usable=max(70.0,float(self.width())-35.0)
        rows=((self.left,self.hold[0],"L"),(self.right,self.hold[1],"R"))
        for i,(val,hold,label) in enumerate(rows):
            y=6.0+i*16.0
            p.setPen(QColor("#8bcde2"))
            p.setFont(QFont("Menlo",9,QFont.DemiBold))
            p.drawText(QRectF(6,y-1,17,13),Qt.AlignCenter,label)
            n=30
            gap=2.0
            led=(usable-(n-1)*gap)/n
            lit=math.ceil(self._norm(val)*n)
            for j in range(n):
                x=x0+j*(led+gap)
                base=(QColor("#20f2b7") if j<19 else
                      QColor("#e2cf4b") if j<26 else QColor("#ff586c"))
                if j>=lit:
                    base=QColor("#173544") if j<26 else QColor("#422c3e")
                p.setPen(Qt.NoPen)
                p.setBrush(base)
                p.drawRoundedRect(QRectF(x,y,led,9),1.4,1.4)
            peak=self._norm(hold)
            if peak>.001:
                line=x0+min(1.,peak)*usable
                p.setPen(QPen(QColor("#e8fbff"),1.8))
                p.drawLine(QPointF(line,y-1),QPointF(line,y+10))
        p.end()

