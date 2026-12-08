"""Transporte de Resultados: controles reales, pantalla, VU L/R enfrentados.

Es una vista del PreviewPlayer existente, no un motor de audio nuevo.
El medidor consume el RMS y los picos del PCM decodificado por playback_vu.
No crea niveles, ni cambia rutas, formatos, dispositivo o archivos originales.
"""
from __future__ import annotations
import math
from pathlib import Path

from PySide6.QtCore import Qt,QTimer,QRectF,QPointF
from PySide6.QtGui import (
    QColor,QPainter,QPen,QBrush,QLinearGradient,QFont,QPainterPath
)
from PySide6.QtWidgets import (
    QWidget,QPushButton,QFrame,QLabel,QVBoxLayout,QHBoxLayout,QSizePolicy
)


class ConsoleTransportButton(QPushButton):
    """Icono vectorial Play/Pause/Stop con pulsación y foco accesibles."""
    def __init__(self,kind,tooltip,parent=None):
        super().__init__("",parent)
        self.kind=kind
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setObjectName("resultsTransport"+kind.title())
        self.setFixedSize(39,37)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing,True)
        rect=QRectF(self.rect()).adjusted(1,1,-1,-1)
        pressed=self.isDown()
        hot=self.underMouse() or self.hasFocus()
        grad=QLinearGradient(0,rect.top(),0,rect.bottom())
        if pressed:
            grad.setColorAt(0,QColor("#12446b"));grad.setColorAt(1,QColor("#081b31"))
        else:
            grad.setColorAt(0,QColor("#195783") if hot else QColor("#144466"))
            grad.setColorAt(1,QColor("#07192e"))
        p.setPen(QPen(QColor("#5bdaff") if hot else QColor("#388eba"),1.2))
        p.setBrush(grad);p.drawRoundedRect(rect,8,8)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#63f6dd") if self.kind=="play" else QColor("#daf7ff"))
        cx=rect.center().x();cy=rect.center().y()
        if self.kind=="play":
            path=QPainterPath()
            path.moveTo(cx-5.2,cy-8)
            path.lineTo(cx+7.5,cy)
            path.lineTo(cx-5.2,cy+8)
            path.closeSubpath();p.drawPath(path)
        elif self.kind=="pause":
            p.drawRoundedRect(QRectF(cx-7,cy-8,5,16),1,1)
            p.drawRoundedRect(QRectF(cx+2,cy-8,5,16),1,1)
        elif self.kind=="settings":
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#daf7ff"),2.4))
            p.drawEllipse(QRectF(cx-5.5,cy-5.5,11,11))
            for i in range(8):
                theta=math.pi*i/4
                dx,dy=math.cos(theta),math.sin(theta)
                p.drawLine(QPointF(cx+dx*7,cy+dy*7),
                           QPointF(cx+dx*10,cy+dy*10))
        else:
            p.drawRoundedRect(QRectF(cx-7,cy-7,14,14),1.5,1.5)
        p.end()


class InwardStereoPeakMeter(QWidget):
    """Dos canales horizontales de fuera hacia el centro con memoria de picos.

    RMS actual + pico transitorio del PCM real. El pico retenido es el
    máximo de la pista desde que se cargó o se restableció manualmente.
    """
    def __init__(self,parent=None):
        super().__init__(parent)
        self.rms=[0.,0.]
        self.peak=[0.,0.]
        self.held=[0.,0.]
        self.setObjectName("resultsStereoInwardVU")
        self.setMinimumSize(290,72)
        self.setMaximumSize(680,85)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.setToolTip("Pico PCM actual y máximo retenido en dBFS: L y R avanzan hacia el centro. "
                        "Las marcas blancas retienen el pico máximo de la pista. "
                        "Pulsa sobre el vúmetro para reiniciar los picos.")

    @staticmethod
    def _safe(value):
        try:
            f=float(value)
            return max(0.,min(1.5,f)) if math.isfinite(f) else 0.
        except (ValueError,TypeError):
            return 0.

    @staticmethod
    def _ratio(value):
        return max(0.,min(1.,(20*math.log10(max(value,1e-8))+60.)/60.))

    @staticmethod
    def _db(value):
        if value<1e-7:return "−∞"
        return "%+.1f"%(20*math.log10(value))

    def reset_peaks(self):
        self.held=[0.,0.]
        self.peak=[0.,0.]
        self.update()

    def set_levels(self,left,right,peak_l=None,peak_r=None):
        self.rms=[self._safe(left),self._safe(right)]
        self.peak=[self._safe(left if peak_l is None else peak_l),
                   self._safe(right if peak_r is None else peak_r)]
        self.held=[max(self.held[i],self.peak[i]) for i in (0,1)]
        self.update()

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.reset_peaks()
            event.accept()
        else:super().mousePressEvent(event)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,True)
        w=self.width();h=self.height()
        p.setPen(QPen(QColor("#2a6687"),1))
        p.setBrush(QColor("#06192d"))
        p.drawRoundedRect(QRectF(.5,.5,w-1,h-1),8,8)
        p.setFont(QFont("Menlo",9,QFont.DemiBold))
        p.setPen(QColor("#a5d8ed"))
        p.drawText(QRectF(10,5,w-20,16),Qt.AlignCenter,
                   "VU ESTÉREO  ·  PICO ACTUAL / MÁXIMO  ·  0 dBFS")
        center=w/2.
        margin=26.
        inner_gap=24.
        available=max(64.,center-margin-inner_gap/2.)
        cells=28
        cell_gap=2.
        cell_w=max(.9,(available-(cells-1)*cell_gap)/cells)
        top=31.
        hh=15.
        for ch,(rms,held) in enumerate(zip(self.rms,self.held)):
            visible=self._ratio(max(rms,self.peak[ch]))
            peak=self._ratio(held)
            n=min(cells,max(0,math.ceil(cells*visible)))
            origin=margin if ch==0 else w-margin-cell_w
            p.setPen(Qt.NoPen)
            for i in range(cells):
                x=origin+i*(cell_w+cell_gap)*(1 if ch==0 else -1)
                if i<n:
                    color=("#36e8b3" if i<18 else
                           "#eecf57" if i<25 else "#fb5b72")
                else:
                    color="#183748"
                p.setBrush(QColor(color))
                p.drawRoundedRect(QRectF(x,top,cell_w,hh),1.5,1.5)
            if peak>0.001:
                marker=min(cells-1,max(0,math.ceil(cells*peak)-1))
                xx=origin+marker*(cell_w+cell_gap)*(1 if ch==0 else -1)
                p.setPen(QPen(QColor("#f4faff"),2))
                p.drawLine(QPointF(xx+cell_w/2.,top-3),
                           QPointF(xx+cell_w/2.,top+hh+3))
            p.setFont(QFont("Sans",10,QFont.DemiBold))
            p.setPen(QColor("#77eddf"))
            p.drawText(QRectF(2 if ch==0 else w-23,top-2,23,hh+4),
                       Qt.AlignCenter,"L" if ch==0 else "R")
            p.setFont(QFont("Menlo",9,QFont.Medium))
            p.setPen(QColor("#bad9eb"))
            text=("L  PICO "+self._db(held)+" dBFS" if ch==0
                  else "R  PICO "+self._db(held)+" dBFS")
            label_rect=(QRectF(margin,h-25,available,20) if ch==0 else
                        QRectF(center+inner_gap/2.,h-25,available,20))
            p.drawText(label_rect,
                       Qt.AlignLeft|Qt.AlignVCenter if ch==0 else
                       Qt.AlignRight|Qt.AlignVCenter,text)
        p.setPen(QPen(QColor("#426e86"),1))
        p.drawLine(QPointF(center,top-4),QPointF(center,top+hh+4))
        p.end()


class ResultsTransportConsole(QFrame):
    """Mismo player Qt; botones y lectura son un frontend especializado."""
    def __init__(self,preview,parent=None):
        super().__init__(parent)
        self.preview=preview
        self.setObjectName("resultsTransportConsole")
        # Qt style sheets can give a 0px sizeHint to nested QFrames.
        # Reserve height for digital display + controls + complete stereo VU.
        self.setMinimumSize(690,201)
        self.setMaximumSize(820,215)
        self.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
        self.setStyleSheet("""
          QFrame#resultsTransportConsole {
              background:#071b33;border:1px solid #2b83ac;border-radius:9px;
          }
          QLabel#resultsDigitalTrack {color:#a6f6e7;font-size:13px;font-weight:700;}
          QLabel#resultsDigitalMetadata {color:#87c8dd;font-size:11px;}
          QLabel#resultsDigitalClock {
              color:#69f6e2;background:#041323;border:1px solid #2c7895;
              border-radius:6px;padding:5px;font:700 16px Menlo;
          }
          QSlider#resultsSeekSlider::groove:horizontal {
              border:1px solid #28789c;height:7px;background:#113d5e;
              border-radius:3px;
          }
          QSlider#resultsSeekSlider::sub-page:horizontal {
              background:#38dcca;border-radius:3px;
          }
          QSlider#resultsSeekSlider::handle:horizontal {
              background:#d4fcff;border:1px solid #45b8d3;
              width:14px;margin:-5px 0;border-radius:7px;
          }
        """)
        lay=QVBoxLayout(self)
        lay.setContentsMargins(12,9,12,9)
        lay.setSpacing(7)

        display=QFrame(self)
        display.setObjectName("resultsDigitalDisplay")
        display.setMinimumHeight(58)
        display.setMaximumHeight(68)
        display.setStyleSheet(
            "QFrame#resultsDigitalDisplay{background:#041526;"
            "border:1px solid #235b84;border-radius:6px;}")
        display_row=QHBoxLayout(display)
        display_row.setContentsMargins(9,7,9,7)
        labels=QVBoxLayout();labels.setSpacing(3)
        self.track=QLabel("Selecciona un resultado para escuchar")
        self.track.setObjectName("resultsDigitalTrack")
        self.track.setTextFormat(Qt.PlainText)
        self.track.setMaximumWidth(515)
        labels.addWidget(self.track)
        self.metadata=QLabel("ARCHIVO  —   FORMATO  —   CANALES  —")
        self.metadata.setObjectName("resultsDigitalMetadata")
        labels.addWidget(self.metadata)
        self.state=QLabel("DETENIDO · DISPOSITIVO PREDETERMINADO")
        self.state.setObjectName("resultsDigitalMetadata")
        self.state.setTextFormat(Qt.PlainText)
        labels.addWidget(self.state)
        display_row.addLayout(labels,1)
        self.clock=QLabel("00:00 / 00:00")
        self.clock.setObjectName("resultsDigitalClock")
        self.clock.setAlignment(Qt.AlignCenter)
        self.clock.setMinimumSize(205,42)
        display_row.addWidget(self.clock)
        lay.addWidget(display)

        transport=QHBoxLayout()
        transport.setSpacing(7)
        transport.addStretch(1)
        self.play_button=ConsoleTransportButton("play","Reproducir o continuar",self)
        self.pause_button=ConsoleTransportButton("pause","Pausar sin volver al principio",self)
        self.stop_button=ConsoleTransportButton("stop","Detener y volver al inicio",self)
        transport.addWidget(self.play_button)
        transport.addWidget(self.pause_button)
        transport.addWidget(self.stop_button)
        transport.addSpacing(9)
        # Mover el deslizador ACTUAL, conservando sus señales de seeking.
        self.seek_slider=preview.slider
        source=preview.layout().itemAt(2).layout()
        source.removeWidget(self.seek_slider)
        self.seek_slider.setParent(self)
        self.seek_slider.setObjectName("resultsSeekSlider")
        self.seek_slider.setMinimumWidth(165)
        self.seek_slider.setMaximumWidth(370)
        self.seek_slider.setFixedHeight(27)
        self.seek_slider.setToolTip(
            "Barra de progreso interactiva: arrastra para avanzar o retroceder.")
        transport.addWidget(self.seek_slider,2)
        transport.addSpacing(7)
        self.settings_button=ConsoleTransportButton(
            "settings","Ajustes de volumen, velocidad y salida de audio",self)
        self.settings_button.clicked.connect(preview._open_compact_settings)
        transport.addWidget(self.settings_button)
        transport.addStretch(1)
        lay.addLayout(transport)

        self.meter=InwardStereoPeakMeter(self)
        self.meter.setMinimumHeight(60)
        self.meter.setMaximumHeight(66)
        # Reemplazar sólo el widget de dibujo, manteniendo el analizador PCM.
        measured=preview._measured_vu
        old_meter=measured.meter
        preview.layout().removeWidget(old_meter)
        old_meter.hide()
        old_meter.deleteLater()
        measured.meter=self.meter
        meter_row=QHBoxLayout()
        meter_row.addStretch(1)
        self.meter.setMinimumWidth(540)
        meter_row.addWidget(self.meter,1)
        meter_row.addStretch(1)
        lay.addLayout(meter_row)

        self.play_button.clicked.connect(self._play)
        self.pause_button.clicked.connect(self._pause)
        self.stop_button.clicked.connect(preview.stop)
        preview.fileLoaded.connect(self._on_file)
        preview.playStateChanged.connect(lambda _:self.sync())
        self._timer=QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.sync)
        self._timer.start()
        self.sync()

    def _play(self):
        p=self.preview
        if not p._qt_active and p._play_process is None or p._paused:
            p.play_pause()

    def _pause(self):
        p=self.preview
        if (p._qt_active or p._play_process is not None) and not p._paused:
            p.play_pause()

    def _on_file(self,filename):
        self.meter.reset_peaks()
        self.sync()

    def sync(self):
        p=self.preview
        name=p.current_file
        file=Path(name).name if name else "Selecciona un resultado para escuchar"
        # No cortar información del nombre real: Qt ofrece tooltip completo.
        self.track.setText(file if len(file)<=72 else file[:66]+"…")
        self.track.setToolTip(name or "")
        metadata=p.detail.text() if name else "SIN ARCHIVO"
        channel_count=getattr(p,"_channel_count",0)
        channel=("ESTÉREO" if channel_count>=2 else
                 "MONO" if channel_count==1 else "SIN CANALES")
        self.metadata.setText(metadata+"   ·   "+channel+"   ·   "+p.speed.currentText())
        active=p._qt_active or p._play_process is not None
        playing=active and not p._paused
        state="REPRODUCIENDO" if playing else "PAUSADO" if active else "DETENIDO"
        output=p.device_choice.currentText() or "Salida predeterminada"
        self.state.setText(state+"  ·  "+output)
        self.clock.setText(p.clock.text())
        self.play_button.setEnabled(bool(name) and not playing)
        self.pause_button.setEnabled(bool(name) and playing)
        self.stop_button.setEnabled(bool(name))
