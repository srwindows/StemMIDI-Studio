"""Barras fijas del Compositor: regla de compases y bucle A-B.

Ambas se dibujan FUERA de QGraphicsView: el scroll vertical jamás
puede desplazarlas. La coordenada de tiempo se toma del viewport
horizontal del arreglo, evitando un segundo reloj independiente.
"""
import math
from PySide6.QtCore import Qt, QPoint, QRectF
from PySide6.QtGui import QColor, QBrush, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget, QSizePolicy

LEFT=16
RULER_HEIGHT=34  # antes 17 px
LOOP_HEIGHT=30   # antes 15 px
BARS_HEIGHT=RULER_HEIGHT+LOOP_HEIGHT


class ComposerPinnedBars(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner=owner
        self.setObjectName("composerPinnedTimeBars")
        self.setFixedHeight(BARS_HEIGHT)
        self.setMinimumWidth(80)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setToolTip(
            "Regla superior: clic para colocar la guía; barra inferior:"
            " arrastra A, B o el intervalo completo para ajustar el bucle."
        )

    def _view_x(self,beat):
        scene_x=LEFT+beat*self.owner.pixels_per_beat
        return float(self.owner.timeline.mapFromScene(
            QPoint(round(scene_x),0)).x())

    def _beat_at(self,x):
        scene_x=self.owner.timeline.mapToScene(QPoint(round(x),0)).x()
        return max(0.,(scene_x-LEFT)/self.owner.pixels_per_beat)

    def paintEvent(self,event):
        w=self.width()
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,True)
        p.fillRect(0,0,w,RULER_HEIGHT,QColor("#122b42"))
        p.fillRect(0,RULER_HEIGHT,w,LOOP_HEIGHT,QColor("#09253a"))
        p.setPen(QPen(QColor("#4e819e"),1.))
        p.drawLine(0,RULER_HEIGHT-1,w,RULER_HEIGHT-1)
        p.drawLine(0,BARS_HEIGHT-1,w,BARS_HEIGHT-1)

        pixels=self.owner.pixels_per_beat
        step=4
        while step*pixels<48:step*=2
        left_beat=self._beat_at(0)
        right_beat=self._beat_at(w)
        start=max(0,int(math.floor(left_beat/step))*step)
        stop=int(math.ceil(right_beat/step))*step+step
        p.setFont(QFont("Menlo",9,QFont.DemiBold))
        # Regla de compases: compases reales, sincronizados con scroll X.
        for beat in range(start,stop+1,step):
            x=self._view_x(beat)
            if not -40<=x<=w+5:continue
            p.setPen(QPen(QColor("#6ac5e4"),1.))
            p.drawLine(round(x),RULER_HEIGHT-15,round(x),RULER_HEIGHT-1)
            p.setPen(QColor("#d0f1ff"))
            p.drawText(int(x+4),15,str(beat//4+1))
            if pixels>=12:
                p.setPen(QPen(QColor("#355f7a"),1.))
                for b in range(1,4):
                    subx=self._view_x(beat+b)
                    if 0<=subx<=w:
                        p.drawLine(round(subx),RULER_HEIGHT-8,
                                   round(subx),RULER_HEIGHT-1)
        # Segunda escala siempre visible BAJO la selección del bucle.
        # Los números son de compás real, sincronizados con el scroll X.
        p.save()
        p.setClipRect(0,RULER_HEIGHT,w,LOOP_HEIGHT)
        lower_top=RULER_HEIGHT
        minor_step=1 if pixels>=8 else step
        first=max(0,int(math.floor(left_beat/minor_step))*minor_step)
        last=int(math.ceil(right_beat))+2
        p.setFont(QFont("Menlo",8,QFont.Medium))
        for beat in range(first,last+1,minor_step):
            x=self._view_x(beat)
            if x < -15 or x > w+15:continue
            major=(beat%4)==0
            p.setPen(QPen(QColor(160,190,208,165 if major else 75),
                          1.0 if major else .7))
            p.drawLine(round(x),lower_top+2,round(x),
                       lower_top+(12 if major else 7))
            if major and (pixels>=12 or minor_step==step):
                p.setPen(QColor("#e2e8dc"))
                p.drawText(int(x+4),lower_top+23,str(beat//4+1))
            elif pixels>=41:
                p.setPen(QColor("#b9c6ce"))
                p.drawText(int(x+3),lower_top+22,str((beat%4)+1))
        p.restore()

        state=self.owner.loop_state()
        x0=self._view_x(state["start"])
        x1=self._view_x(state["end"])
        active=bool(state["enabled"])
        top=RULER_HEIGHT+2
        height=LOOP_HEIGHT-4
        p.save()
        p.setClipRect(0,RULER_HEIGHT,w,LOOP_HEIGHT)
        # Naranja melocotón SUAVE, realmente transparente: la escala
        # inferior no desaparece tras el intervalo seleccionado.
        orange=QColor(248,176,110,81 if active else 37)
        p.setBrush(QBrush(orange))
        p.setPen(QPen(QColor(255,199,148,190 if active else 105),1.3))
        if x1>=0 and x0<=w:
            clipped_l=max(-4.,x0)
            clipped_r=min(float(w+4),x1)
            p.drawRoundedRect(QRectF(clipped_l,top,
                    max(1.,clipped_r-clipped_l),height),4.,4.)
        for x,label in ((x0,"A"),(x1,"B")):
            if -10<=x<=w+10:
                p.setBrush(QBrush(QColor("#f9bf8b" if active else "#d0a081")))
                p.setPen(QPen(QColor("#ffe3bf"),1.3))
                p.drawRoundedRect(QRectF(x-6,top-1,12,height+2),2.,2.)
                p.setPen(QColor("#4b2a18"))
                p.setFont(QFont("Menlo",9,QFont.Bold))
                p.drawText(QRectF(x-6,top-1,12,height+2),
                           Qt.AlignCenter,label)
        p.restore()
        # Guía anclada al tiempo musical, no al scroll vertical.
        guide_x=self._view_x(self.owner.playhead_beat)
        if 0<=guide_x<=w:
            p.setPen(QPen(QColor("#ffe27a"),2.))
            p.drawLine(round(guide_x),2,round(guide_x),BARS_HEIGHT-2)
        p.end()

    def mousePressEvent(self,event):
        if event.button()!=Qt.LeftButton:
            return super().mousePressEvent(event)
        beat=self._beat_at(event.position().x())
        if event.position().y()<RULER_HEIGHT:
            self.owner.set_playhead(beat)
            self.update()
            event.accept()
            return
        state=self.owner.loop_state()
        x=float(event.position().x())
        x0=self._view_x(state["start"])
        x1=self._view_x(state["end"])
        if abs(x-x0)<=12 and abs(x-x1)<=12:
            kind="start" if abs(x-x0)<=abs(x-x1) else "end"
        elif abs(x-x0)<=12:
            kind="start"
        elif abs(x-x1)<=12:
            kind="end"
        elif x0<x<x1:
            kind="move"
        else:
            kind="new"
        self.owner._loop_drag_kind=kind
        self.owner._loop_drag_anchor=beat
        self.owner._loop_drag_base=(state["start"],state["end"])
        if kind=="new":
            start=self.owner.snap_beat(beat)
            self.owner.set_loop_range(start,start+.25,commit=False)
        event.accept()

    def mouseMoveEvent(self,event):
        kind=self.owner._loop_drag_kind
        if kind is None:
            return super().mouseMoveEvent(event)
        beat=self._beat_at(event.position().x())
        start,end=self.owner._loop_drag_base
        if kind=="start":
            self.owner.set_loop_range(min(beat,end-.25),end,commit=False)
        elif kind=="end":
            self.owner.set_loop_range(start,max(start+.25,beat),commit=False)
        elif kind=="move":
            offset=self.owner.snap_beat(beat-self.owner._loop_drag_anchor)
            offset=max(-start,offset)
            self.owner.set_loop_range(start+offset,end+offset,commit=False)
        else:
            self.owner.set_loop_range(
                min(self.owner._loop_drag_anchor,beat),
                max(self.owner._loop_drag_anchor,beat),commit=False)
        event.accept()

    def mouseReleaseEvent(self,event):
        if self.owner._loop_drag_kind is not None:
            self.owner._loop_drag_kind=None
            self.owner.commit_loop()
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self,event):
        point=self.owner.timeline.mapToScene(
            QPoint(round(event.pos().x()),0))
        menu=self.owner.build_timeline_menu(point)
        menu.exec(event.globalPos())
        event.accept()
