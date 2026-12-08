"""Transporte de preescucha MIDI independiente, estilo neón de StemMIDI."""
from __future__ import annotations
import math
from PySide6.QtCore import Qt,QSignalBlocker
from PySide6.QtGui import QColor,QPainter,QPen,QFont,QBrush
from PySide6.QtWidgets import (QFrame,QHBoxLayout,QVBoxLayout,QLabel,
                                QPushButton,QCheckBox,QSlider,QSizePolicy)

class NeonStereoMeter(QFrame):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setObjectName("patternNeonStereoMeter")
        self.setMinimumWidth(155)
        self.setMaximumWidth(280)
        self.setFixedHeight(38)
        self.setToolTip("Pico real de salida estéreo; indicador de pico retenido")
        self.values=[0.,0.]
        self.holds=[0.,0.]

    def update_levels(self,levels):
        l,r,pl,pr=levels
        self.values=[max(0.,float(l),float(pl)),max(0.,float(r),float(pr))]
        self.holds=[
            max(float(pl),self.holds[0]*.96),
            max(float(pr),self.holds[1]*.96)] if any(levels) else [0.,0.]
        self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(),QColor("#071928"))
        center=self.width()/2
        gap=13
        span=max(26,(self.width()-54)/2)
        left_start=24
        right_start=self.width()-24
        p.setFont(QFont("Menlo",8,QFont.Bold))
        p.setPen(QColor("#b1effa"))
        p.drawText(2,14,"L")
        p.drawText(self.width()-10,14,"R")
        p.setPen(QPen(QColor("#3f8fba"),1))
        p.drawLine(int(center),5,int(center),34)
        # Simétricos, hacia el centro, con retención de picos por canal.
        for channel in (0,1):
            rms=self.values[channel]
            peak=self.holds[channel]
            frac=max(0.,min(1.,(20*math.log10(max(.00002,rms))+60)/60))
            hold=max(0.,min(1.,(20*math.log10(max(.00002,peak))+60)/60))
            for row in (0,1):
                y=5+row*14
                for i in range(23):
                    v=i/23
                    active=v<frac
                    color=("#48ebbb" if v<.74 else
                           "#53bfff" if v<.90 else "#e78bff")
                    if channel==0:
                        x=left_start+i*span/23
                    else:
                        x=right_start-(i+1)*span/23
                    p.fillRect(int(x),y,max(2,int(span/23)-1),10,
                        QColor(color if active else "#19324c"))
                if hold>0:
                    p.setPen(QPen(QColor("#fff1da"),1.3))
                    x=(left_start+hold*span if channel==0 else
                       right_start-hold*span)
                    p.drawLine(int(x),y,int(x),y+10)
        p.end()

class PatternNeonTransport(QFrame):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setObjectName("patternNeonTransport")
        self.setStyleSheet("""
         QFrame#patternNeonTransport{background:#081a30;
             border:1px solid #45baf4;border-radius:7px;}
         QFrame#patternNeonTransport QPushButton{
             background:#123358;color:#b9faff;border:1px solid #47c8ed;
             border-radius:5px;font-size:17px;font-weight:700;
             padding:0px 1px;min-height:27px;max-height:27px;}
         QFrame#patternNeonTransport QPushButton:hover{
             color:white;background:#235d87;border:1px solid #b282ff;}
         QFrame#patternNeonTransport QPushButton:checked{
             background:#176770;color:#caffdf;border:1px solid #38ffca;}
         QFrame#patternNeonTransport QLabel#patternDigitalReadout{
             background:#071327;color:#6fffd4;
             border:1px solid #2988ab;border-radius:4px;
             font:700 12px Menlo;padding:2px 4px;}
         QFrame#patternNeonTransport QLabel#patternSmallText{
             color:#8feaff;border:none;background:transparent;font-size:10px;}
         QFrame#patternNeonTransport QCheckBox{
             color:#d5b8ff;font-size:11px;spacing:3px;font-weight:700;}
         QFrame#patternNeonTransport QSlider::groove:horizontal{
             height:6px;border-radius:3px;background:#173753;}
         QFrame#patternNeonTransport QSlider::handle:horizontal{
             width:13px;margin:-5px 0;border-radius:6px;
             background:#55ffde;border:1px solid #a8fff0;}
         QFrame#patternNeonTransport QSlider::sub-page:horizontal{
             background:#398bd2;border-radius:3px;}
        """)
        root=QVBoxLayout(self)
        root.setContentsMargins(7,5,7,5)
        root.setSpacing(4)
        row=QHBoxLayout()
        row.setContentsMargins(0,0,0,0)
        row.setSpacing(5)
        root.addLayout(row)
        def button(label,name,helptext):
            b=QPushButton(label,self)
            b.setObjectName(name)
            b.setFixedSize(34,29)
            b.setToolTip(helptext)
            row.addWidget(b)
            return b
        self.begin=button("⏮","patternTransportBack","Volver al inicio A")
        self.play=button("▶","patternTransportPlay","Reproducir/preescuchar patrón")
        self.pause=button("Ⅱ","patternTransportPause","Pausar o continuar")
        self.stop=button("■","patternTransportStop","Detener patrón")
        self.finish=button("⏭","patternTransportNext","Avanzar al final B")
        self.loop=QCheckBox("Bucle",self)
        self.loop.setChecked(True)
        self.loop.setToolTip("Reproducción circular A–B sin reiniciar el audio")
        row.addWidget(self.loop)
        row.addStretch(1)
        def label(text,width):
            result=QLabel(text,self)
            result.setObjectName("patternDigitalReadout")
            result.setStyleSheet(
                "QLabel{background:#071327;color:#62ffdf;"
                "border:1px solid #3288c1;border-radius:4px;"
                "font:700 12px Menlo;padding:2px 4px;}")
            result.setMinimumWidth(width)
            result.setAlignment(Qt.AlignCenter)
            row.addWidget(result)
            return result
        self.beat_display=label("001·01·000",104)
        self.time_display=label("00:00.000",98)
        self.meter=NeonStereoMeter(self)
        row.addWidget(self.meter,1)
        self.seek=QSlider(Qt.Horizontal,self)
        self.seek.setObjectName("patternTransportSeek")
        self.seek.setStyleSheet(
            "QSlider::groove:horizontal{height:7px;border-radius:3px;"
            "background:#16426b;}"
            "QSlider::sub-page:horizontal{background:#4ac1fb;"
            "border-radius:3px;}"
            "QSlider::handle:horizontal{width:14px;margin:-5px 0;"
            "border-radius:6px;background:#5bffdd;"
            "border:1px solid #b9fffc;}")
        self.seek.setRange(0,1000)
        self.seek.setValue(0)
        self.seek.setToolTip("Buscar posición de reproducción dentro del bucle A–B")
        root.addWidget(self.seek)
        self._max_steps=16

    def set_steps(self,steps):
        self._max_steps=max(1,int(steps))

    def tick(self,player,bpm,begin,end):
        if not player.playing:
            self.meter.update_levels((0.,0.,0.,0.))
            self.pause.setChecked(False)
            return
        pos=max(float(begin),min(float(end),
                        player.progress_step()))
        bar=int(pos//16)+1
        beat=int((pos%16)//4)+1
        tick=int((pos%4)*120)
        self.beat_display.setText(f"{bar:03d}·{beat:02d}·{tick:03d}")
        elapsed=pos*15./max(1.,float(bpm))
        self.time_display.setText(
            f"{int(elapsed//60):02d}:{int(elapsed%60):02d}.{int(elapsed*1000)%1000:03d}")
        with QSignalBlocker(self.seek):
            self.seek.setValue(max(0,min(1000,
               round(1000*(pos-begin)/max(1,end-begin)))))
        self.meter.update_levels(player.levels())
        self.pause.setText("▶" if player.paused else "Ⅱ")

    def reset_displays(self):
        self.beat_display.setText("001·01·000")
        self.time_display.setText("00:00.000")
        with QSignalBlocker(self.seek):
            self.seek.setValue(0)
        self.meter.update_levels((0.,0.,0.,0.))
