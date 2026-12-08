"""Medición de audio de las salidas reales del render, no animaciones ficticias.

En el render se extraen reducciones PCM de cada bus pos-fader y del
máster pos-limitador. Se calcula RMS/peak estéreo cada ~40 ms para
reproducirlos sincronizados con la posición de escucha del proyecto.
"""
from __future__ import annotations
from array import array
from pathlib import Path
import json
import math
import os
import sys
import wave
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor,QPainter,QFont
from PySide6.QtWidgets import QWidget


def analyze_pcm(path,frame_ms=40):
    """Valores normalizados [rmsL,rmsR,peakL,peakR] sin cargar todo el WAV."""
    values=[]
    with wave.open(str(path),"rb") as reader:
        channels=reader.getnchannels()
        if reader.getsampwidth()!=2 or channels!=2:
            raise ValueError("El bus de medición debe ser PCM estéreo de 16 bits")
        block=max(1,int(reader.getframerate()*frame_ms/1000))
        max_frames=reader.getframerate()*60*60
        frames_read=0
        while frames_read<max_frames:
            data=reader.readframes(block)
            if not data:break
            frames=len(data)//(2*channels)
            if frames==0:break
            samples=array("h")
            samples.frombytes(data)
            if sys.byteorder!="little":samples.byteswap()
            l=samples[0::2];r=samples[1::2]
            def rms(xs):
                if not xs:return (0.,0.)
                total=sum(int(x)*int(x) for x in xs)
                return (math.sqrt(total/len(xs))/32768.,
                        max(abs(x) for x in xs)/32768.)
            lr,lp=rms(l);rr,rp=rms(r)
            values.append([round(lr,5),round(rr,5),
                           round(lp,5),round(rp,5)])
            frames_read+=frames
    return values


def levels_at(frames,seconds,frame_ms=40):
    if not frames:return (0.,0.,0.,0.)
    index=max(0,min(len(frames)-1,int(max(0,seconds)*1000/frame_ms)))
    return tuple(float(v) for v in frames[index])


def make_meter_json(destination,buses,track_titles):
    """buses: track-id -> fichero PCM, incl. clave __master__."""
    result={"version":1,"frame_ms":40,"tracks":{}}
    for key,path in buses.items():
        result["tracks"][key]=analyze_pcm(path)
    result["track_names"]=track_titles
    destination=Path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    part=destination.with_suffix(destination.suffix+".part")
    part.write_text(json.dumps(result,separators=(",",":")),encoding="utf8")
    os.replace(part,destination)
    return result


from studio_vu_unified import Ballistics,db_fraction,draw_stereo

class LevelMeter(QWidget):
    """VU L/R del Compositor: geometría original, patrón Monitor único."""
    def __init__(self,parent=None,master=False):
        super().__init__(parent)
        self.master=master
        self.levels=(0.,0.,0.,0.)
        self._ballistics=Ballistics(2)
        self.setObjectName("composerMasterMeter" if master else "composerTrackMeter")
        self.setMinimumWidth(45 if not master else 125)
        self.setMaximumWidth(64 if not master else 156)
        self.setFixedHeight(34 if master else 24)
        self.setToolTip("RMS/pico PCM real L/R · diseño y balística Monitor / Grabación · −60..0 dBFS")
    def setLevels(self,values):
        parsed=tuple(max(0.,min(1.5,float(v))) for v in values)
        if parsed!=self.levels:
            self.levels=parsed
            self._ballistics.feed(parsed[:2],parsed[2:])
            self.update()
    @staticmethod
    def db_to_fraction(value):return db_fraction(value)
    def paintEvent(self,event):
        painter=QPainter(self)
        draw_stereo(painter,self.rect(),self._ballistics.shown,
                    self._ballistics.held,("L","R"),True)
        painter.end()

class CompactInwardStereoMeter(__import__("PySide6").QtWidgets.QWidget):
    """One-row counterpart of Results L/R inward VU with held peaks.

    Same 60 dBFS mapping, same left/right orientation and peak memory as
    Results, but fitted into the already-approved transport height.
    """
    def __init__(self,parent=None):
        super().__init__(parent)
        self.rms=[0.,0.]
        self.peak=[0.,0.]
        self.held=[0.,0.]
        self.setFixedHeight(45)
        self.setMinimumWidth(164)
        self.setSizePolicy(
            __import__("PySide6").QtWidgets.QSizePolicy.Expanding,
            __import__("PySide6").QtWidgets.QSizePolicy.Fixed)
    def reset_peaks(self):
        self.held=[0.,0.]
        self.peak=[0.,0.]
        self.update()
    def set_levels(self,left,right,peak_l=None,peak_r=None):
        from results_transport_ui import InwardStereoPeakMeter as R
        self.rms=[R._safe(left),R._safe(right)]
        self.peak=[R._safe(left if peak_l is None else peak_l),
                   R._safe(right if peak_r is None else peak_r)]
        self.held=[max(self.held[n],self.peak[n]) for n in (0,1)]
        self.update()
    def mousePressEvent(self,event):
        from PySide6.QtCore import Qt
        if event.button()==Qt.LeftButton:self.reset_peaks()
        else:super().mousePressEvent(event)
    def paintEvent(self,event):
        from PySide6.QtCore import QRectF,Qt,QPointF
        from PySide6.QtGui import QPainter,QColor,QBrush,QPen,QFont
        from results_transport_ui import InwardStereoPeakMeter as R
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,True)
        w,h=self.width(),self.height()
        p.setPen(QPen(QColor("#2a6687"),1))
        p.setBrush(QColor("#06192d"))
        p.drawRoundedRect(QRectF(.5,.5,w-1,h-1),5,5)
        p.setPen(QColor("#a5d8ed"));p.setFont(QFont("Menlo",7,QFont.DemiBold))
        p.drawText(QRectF(2,1,w-4,12),Qt.AlignCenter,"VU ESTÉREO · PICO / MÁX.")
        center=w/2.
        margin=13.
        gap=13.
        cells=17
        available=max(17.,center-margin-gap/2.)
        cellgap=1.1
        cellwidth=max(.8,(available-(cells-1)*cellgap)/cells)
        for channel in (0,1):
            amount=R._ratio(max(self.rms[channel],self.peak[channel]))
            held=R._ratio(self.held[channel])
            count=min(cells,max(0,__import__("math").ceil(cells*amount)))
            origin=margin if channel==0 else w-margin-cellwidth
            direction=1 if channel==0 else -1
            p.setPen(Qt.NoPen)
            for cell in range(cells):
                x=origin+direction*cell*(cellwidth+cellgap)
                color=("#30deb3" if cell<11 else "#efcf58" if cell<15
                       else "#ff5878") if cell<count else "#1c394d"
                p.setBrush(QColor(color))
                p.drawRoundedRect(QRectF(x,17,cellwidth,12),.9,.9)
            if held>.001:
                at=min(cells-1,max(0,__import__("math").ceil(cells*held)-1))
                xx=origin+direction*at*(cellwidth+cellgap)+cellwidth/2.
                p.setPen(QPen(QColor("#f2fdff"),2))
                p.drawLine(QPointF(xx,15),QPointF(xx,31))
            p.setPen(QColor("#8debe1"));p.setFont(QFont("Menlo",8))
            p.drawText(QRectF(0 if channel==0 else w-12,16,12,14),
                       Qt.AlignCenter,"L" if channel==0 else "R")
            p.setPen(QColor("#b4ddf0"));p.setFont(QFont("Menlo",7))
            rect=(QRectF(12,31,available,12) if channel==0 else
                  QRectF(center+gap/2.,31,available,12))
            p.drawText(rect,Qt.AlignLeft if channel==0 else Qt.AlignRight,
                       "PICO "+R._db(self.held[channel])+" dBFS")
        p.setPen(QPen(QColor("#49849b"),1))
        p.drawLine(QPointF(center,16),QPointF(center,30))
        p.end()
