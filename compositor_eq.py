"""EQ exclusiva de la salida ESTÉREO MÁSTER del Compositor.

No afecta a pistas individuales ni a otros módulos del programa.
Los seis controles Blender 3D producen cambios audibles en tiempo real.
"""
from __future__ import annotations
from pathlib import Path
from copy import deepcopy
from math import radians,cos,sin,log10,isfinite,sqrt
from PySide6.QtCore import Qt,QRectF,QPointF,QSignalBlocker
from PySide6.QtGui import QColor,QPainter,QPen,QBrush,QPixmap,QFont
from PySide6.QtWidgets import (QWidget,QDial,QLabel,QPushButton,QGridLayout,
 QVBoxLayout,QHBoxLayout,QSizePolicy,QFrame)
from studio_paths import resource_root

DEFAULT_EQ={"enabled":False,"gain":0.,"frequency":1000.,
            "q":1.,"low":0.,"mid":0.,"high":0.}
RANGES={
 "gain":(-18.,18.,"dB"),
 "frequency":(40.,16000.,"Hz"),
 "q":(.3,12.,""),
 "low":(-12.,12.,"dB"),
 "mid":(-12.,12.,"dB"),
 "high":(-12.,12.,"dB"),
}
def normalise_eq(eq):
    if not isinstance(eq,dict):
        raise ValueError("EQ: se esperaba un objeto")
    out=deepcopy(DEFAULT_EQ)
    out["enabled"]=bool(eq.get("enabled",False))
    for key,(low,high,_) in RANGES.items():
        try:value=float(eq.get(key,out[key]))
        except (TypeError,ValueError) as exc:
            raise ValueError("EQ: valor inválido para "+key) from exc
        if not isfinite(value):raise ValueError("EQ: valor no finito")
        out[key]=round(max(low,min(high,value)),3)
    return out

def eq_ffmpeg_chain(eq):
    eq=normalise_eq(eq or DEFAULT_EQ)
    if not eq["enabled"]:return ""
    effects=[]
    if abs(eq["low"])>.01:
        effects.append(f"bass=g={eq['low']:.3f}:f=140:width_type=o:width=2")
    if abs(eq["mid"])>.01:
        effects.append("equalizer=f=%.2f:width_type=q:width=%.3f:g=%.3f"%(
            eq["frequency"],eq["q"],eq["mid"]))
    if abs(eq["high"])>.01:
        effects.append(f"treble=g={eq['high']:.3f}:f=6500:width_type=o:width=2")
    if abs(eq["gain"])>.01:
        effects.append("volume=%.3fdB"%eq["gain"])
    return (",".join(effects)+",") if effects else ""

def asset_path(name):
    """Resolve original Blender renders in source and frozen macOS bundles.

    In PyInstaller, _MEIPASS points at Contents/Frameworks while Blender
    resources reside in Contents/Resources; both locations are supported.
    """
    import sys
    roots=[Path(resource_root(__file__))/"compositor_3d"]
    executable=Path(sys.executable).absolute()
    if executable.parent.name=="MacOS" and executable.parent.parent.name=="Contents":
        roots.append(executable.parent.parent/"Resources"/"compositor_3d")
    roots.append(Path(__file__).resolve().parent/"assets"/"compositor_3d")
    for root in roots:
        candidate=root/name
        if candidate.is_file():
            if __import__("os").environ.get("STEMMIDI_DEBUG_3D_ASSETS"):
                print("COMPOSITOR_3D_ASSET",name,str(candidate),flush=True)
            return str(candidate)
    if __import__("os").environ.get("STEMMIDI_DEBUG_3D_ASSETS"):
        print("COMPOSITOR_3D_ASSET_MISSING",name,
              [str(x/name) for x in roots],flush=True)
    return ""

class Blender3DButton(QPushButton):
    """Pulsador Blender 3D con estado real; distinto de un botón plano CSS."""
    def __init__(self,label,parent=None):
        super().__init__(label,parent)
        self.image=QPixmap(asset_path("button_front_3d.png"))
        self.setFixedHeight(32)
        self.setMinimumWidth(76)
        self.setObjectName("composerBlender3DButton")
    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing,True)
        dest=QRectF(self.rect())
        if not self.image.isNull():
            painter.drawPixmap(self.rect(),self.image)
        else:
            painter.setBrush(QColor("#235575"))
            painter.setPen(QPen(QColor("#8bdbff"),2))
            painter.drawRoundedRect(dest.adjusted(2,2,-2,-2),7,7)
        if self.isChecked():
            painter.setBrush(QColor("#12f2d4"))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QRectF(self.width()-12,6,5,5))
        painter.setPen(QColor("#b6f8ff") if self.isEnabled()
                       else QColor("#8496a5"))
        painter.setFont(QFont("Sans Serif",11,QFont.DemiBold))
        painter.drawText(dest.adjusted(3,2,-3,-2),Qt.AlignCenter,self.text())
        if self.isDown():
            painter.fillRect(dest.adjusted(3,3,-3,-3),QColor(4,16,28,60))
        painter.end()


class BlenderDial(QDial):
    """Control real de EQ con imagen 3D renderizada en Blender Debian."""
    def __init__(self,key,parent=None):
        super().__init__(parent)
        self.key=key
        low,high,_=RANGES[key]
        self.setObjectName("composerEQ_"+key)
        self.setRange(0,1000)
        self.setNotchesVisible(False)
        self.setWrapping(False)
        # Frontal 3D knob: 68x68 keeps the label and numeric readout separate
        # at the real 1365-pixel screen, instead of clipping/overlapping.
        self.setFixedSize(158,158)
        self.setToolTip(key+" · giro con escala luminosa, mueve o usa rueda")
        self.image=QPixmap(asset_path("eq_knob_3d.png"))
        self.sprite=QPixmap(asset_path("knob_front_3d_atlas.png"))
        self.sprite_frames=17
        self.sprite_columns=4
        self.sprite_width=208
        self.sprite_height=208
        self.setToolTip(key+" (rueda / arrastre): EQ no destructiva de la pista seleccionada")
        self.setAccessibleName(key+" · mando EQ 3D")
    def value_eq(self):
        low,high,_=RANGES[self.key]
        t=self.value()/1000.
        if self.key=="frequency":
            return low*((high/low)**t)
        return low+(high-low)*t
    def set_eq(self,value):
        low,high,_=RANGES[self.key]
        if self.key=="frequency":
            from math import log
            fraction=log(max(low,value)/low)/log(high/low)
        else:
            fraction=(value-low)/(high-low)
        with QSignalBlocker(self):
            self.setValue(round(max(0,min(1,fraction))*1000))
    def paintEvent(self,event):
        # Hardware-rendered 3D dial plus a live calibrated neon halo.
        # Blender owns the knob shape; Qt only illuminates the 270° scale
        # in real time from the actual QDial value.
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,True)
        width,height=float(self.width()),float(self.height())
        cx,cy=width/2.,height/2.
        fraction=max(0.,min(1.,self.value()/1000.))
        active=self.isEnabled()
        from math import ceil
        def point(angle,radius):
            theta=radians(angle)
            return QPointF(cx+radius*sin(theta),cy-radius*cos(theta))
        divisions=64
        # Background calibration rim, full scale always visible.
        for i in range(divisions):
            angle=-135+270*i/divisions
            a,b=point(angle,67),point(angle+270/divisions*.86,67)
            p.setPen(QPen(QColor(25,76,103,180),5,
                          Qt.SolidLine,Qt.RoundCap))
            p.drawLine(a,b)
        # 3-layer cyan light moving *with* the knob position.
        for i in range(max(0,ceil(divisions*fraction))):
            angle=-135+270*i/divisions
            a,b=point(angle,67),point(angle+270/divisions*.9,67)
            for thickness,alpha in ((16,22),(10,66),(4.5,220)):
                p.setPen(QPen(QColor(15,239,255,alpha if active else alpha//5),
                              thickness,Qt.SolidLine,Qt.RoundCap))
                p.drawLine(a,b)
        for i in range(11):
            angle=-135+27*i
            a=point(angle,72)
            b=point(angle,80 if i%5==0 else 76)
            p.setPen(QPen(QColor("#a4edff" if i%5==0
                                  else "#437f9d"),1.4))
            p.drawLine(a,b)
        # Accurate lower/mid/upper tick labels, including bipolar gain.
        lo,hi,_=RANGES[self.key]
        if self.key=="frequency":
            legends=("40","800","16k")
        elif self.key=="q":
            legends=("0.3","6.2","12")
        else:
            legends=(f"{lo:+.0f}","0",f"{hi:+.0f}")
        p.setFont(QFont("Menlo",8,QFont.DemiBold))
        p.setPen(QColor("#b3eefa"))
        for fraction_label,label in ((0,legends[0]),
                                    (.5,legends[1]),(1,legends[2])):
            center=point(-135+270*fraction_label,88)
            p.drawText(QRectF(center.x()-17,center.y()-7,34,14),
                       Qt.AlignCenter,label)
        if not self.sprite.isNull():
            # Scale hardware geometry *without distortion*, keeping the
            # illuminated scale outside the three-dimensional metal.
            index=round(self.value()*(self.sprite_frames-1)/1000.)
            x=(index%self.sprite_columns)*self.sprite_width
            y=(index//self.sprite_columns)*self.sprite_height
            frame=self.sprite.copy(x,y,self.sprite_width,self.sprite_height)
            size=min(width,height)*.69
            dest=QRectF(cx-size/2.,cy-size/2.,size,size)
            p.drawPixmap(dest,frame,QRectF(frame.rect()))
        elif not self.image.isNull():
            size=min(width,height)*.69
            p.drawPixmap(QRectF(cx-size/2.,cy-size/2.,size,size),
                         self.image,QRectF(self.image.rect()))
        else:
            p.setBrush(QColor("#22506a"))
            p.setPen(QPen(QColor("#a4e8ff"),3))
            p.drawEllipse(QRectF(cx-50,cy-50,100,100))
        # A luminous marker exactly follows the current EQ setting.
        dot=point(-135+270*fraction,67)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(26,236,255,65 if active else 20))
        p.drawEllipse(dot,8,8)
        p.setBrush(QColor("#e4ffff" if active else "#527d91"))
        p.drawEllipse(dot,3.1,3.1)
        if not active:
            p.fillRect(self.rect(),QColor(1,9,20,38))
        p.end()


class Analog3DVU(QWidget):
    """Blender perspective face + live calibrated needle and held peak."""
    def __init__(self,channel,parent=None):
        super().__init__(parent)
        self.channel=channel
        self.level=0.
        self.peak=0.
        self.held=0.
        self.face=QPixmap(asset_path("analog_vu_face_3d.png"))
        self.sprite=QPixmap(asset_path("vu_neon_front_3d_atlas.png"))
        self.sprite_frames=17
        self.sprite_columns=4
        self.sprite_width=480
        self.sprite_height=260
        self.setMinimumSize(295,195)
        self.setFixedHeight(218)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.setToolTip("VU 3D: pico PCM real de salida máster estéreo con memoria de pico")
    def set_levels(self,rms,peak):
        self.level=max(0.,min(1.5,max(float(rms),float(peak))))
        self.peak=max(0.,min(1.5,float(peak)))
        self.held=max(self.held,self.peak)
        self.update()
    def clear_peak(self):
        self.held=0.
        self.update()
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:self.clear_peak()
        else:super().mousePressEvent(event)
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing,True)
        box=self.rect()
        db=20*log10(max(self.level,1e-6))
        ratio=max(0.,min(1.,(db+30.)/33.))
        if not self.sprite.isNull():
            # A genuine Blender-rendered metallic needle moves with PCM
            # peak. Each frame has physically re-rendered 3D lighting.
            index=round(ratio*(self.sprite_frames-1))
            x=(index%self.sprite_columns)*self.sprite_width
            y=(index//self.sprite_columns)*self.sprite_height
            frame=self.sprite.copy(x,y,self.sprite_width,self.sprite_height)
            visible=frame.scaled(box.size(),Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation)
            p.drawPixmap((box.width()-visible.width())//2,
                         (box.height()-visible.height())//2,visible)
        elif not self.face.isNull():
            p.drawPixmap(box,self.face)
        else:
            p.setBrush(QColor("#173346"))
            p.setPen(QColor("#6bc6e7"))
            p.drawRoundedRect(box.adjusted(1,1,-1,-1),7,7)
        if self.sprite.isNull():
            # Backward-compatible fallback only when 3D assets are absent.
            angle=radians(145-110*ratio)
            center=QPointF(box.width()*.5,box.height()*.86)
            tip=QPointF(center.x()+cos(angle)*box.width()*.31,
                        center.y()-sin(angle)*box.height()*.57)
            p.setPen(QPen(QColor("#ef6a4c"),2,Qt.SolidLine,Qt.RoundCap))
            p.drawLine(center,tip)
        # La memoria de pico sigue almacenada; no sobreponer texto encima
        # de la carátula vintage que el usuario ha aprobado como referencia.
        p.end()

class ComposerEQ(QWidget):
    def __init__(self,composer,parent=None):
        super().__init__(parent)
        self.composer=composer
        self.track_id=None
        self._initialised=False
        self._refreshing=False
        self.setObjectName("composerEQModule")
        box=QVBoxLayout(self)
        box.setContentsMargins(8,5,8,5)
        box.setSpacing(5)
        header=QHBoxLayout()
        self.name_label=QLabel("SALIDA MÁSTER ESTÉREO")
        self.name_label.setToolTip("EQ global: actúa sobre la suma de TODAS las pistas audio y MIDI")
        header.addWidget(self.name_label,1)
        self.enabled=Blender3DButton("EQ OFF",self)
        self.enabled.setCheckable(True)
        self.enabled.setToolTip("Activar o desactivar procesamiento real de EQ")
        self.enabled.toggled.connect(self.set_enabled)
        header.addWidget(self.enabled)
        self.reset=Blender3DButton("Reset",self)
        self.reset.clicked.connect(self.reset_eq)
        header.addWidget(self.reset)
        box.addLayout(header)
        self.dials={}
        grid=QGridLayout();grid.setContentsMargins(0,0,0,0)
        grid.setHorizontalSpacing(3);grid.setVerticalSpacing(5)
        grid.setRowMinimumHeight(0,198)
        grid.setRowMinimumHeight(1,198)
        captions={"gain":"Ganancia","frequency":"Frecuencia","q":"Q",
                  "low":"Low","mid":"Mid","high":"High"}
        for i,key in enumerate(RANGES):
            cell=QVBoxLayout();cell.setSpacing(0)
            caption=QLabel(captions[key]);caption.setAlignment(Qt.AlignCenter)
            caption.setFixedHeight(16)
            knob=BlenderDial(key,self)
            val=QLabel("0");val.setAlignment(Qt.AlignCenter)
            val.setFixedHeight(17)
            val.setObjectName("composerEqValue_"+key)
            self.dials[key]=(knob,val)
            knob.valueChanged.connect(lambda value,k=key:self._update_label(k))
            knob.valueChanged.connect(self._preview_eq_live)
            knob.sliderReleased.connect(self.commit_eq)
            cell.addWidget(caption)
            cell.addWidget(knob,0,Qt.AlignHCenter)
            cell.addWidget(val)
            grid.addLayout(cell,i//3,i%3)
        box.addLayout(grid)
        self.analog=(Analog3DVU(0,self),Analog3DVU(1,self))
        # Both analog units are mounted into one stereo black-metal rack,
        # as on the supplied reference photograph, not two floating stamps.
        rack=QWidget(self)
        rack.setObjectName("composerAnalogStereoArea")
        rack.setStyleSheet("background:transparent;border:0;")
        duo=QHBoxLayout(rack)
        duo.setContentsMargins(0,0,0,0)
        duo.setSpacing(8)
        for channel,meter in zip(("L · IZQUIERDA","R · DERECHA"),self.analog):
            v=QVBoxLayout();v.setSpacing(1)
            title=QLabel(channel);title.setAlignment(Qt.AlignCenter)
            title.setStyleSheet("color:#80f3ff;font-size:11px;font-weight:bold;")
            v.addWidget(title)
            v.addWidget(meter)
            duo.addLayout(v,1)
        box.addWidget(rack,0,Qt.AlignTop)
        # Keep the neon VUs directly below the dials. Any additional
        # height in a floating window belongs *below* the hardware, not
        # as a blank band splitting both sections.
        box.addStretch(1)
        self.load_master(None,False)
    def _update_label(self,key):
        dial,label=self.dials[key]
        value=dial.value_eq()
        if key=="frequency":label.setText(f"{value:.0f} Hz")
        elif key=="q":label.setText(f"{value:.2f}")
        else:label.setText(f"{value:+.1f} dB")
    def load_master(self,eq=None,project_open=False):
        """Module 04 is usable with *no track selected*.

        EQ and both analog VUs always represent the stereo master bus.
        """
        from copy import deepcopy
        from compositor_eq import DEFAULT_EQ,normalise_eq
        values=normalise_eq(eq or DEFAULT_EQ)
        self._refreshing=True
        self._initialised=True
        self.track_id="__master__" if project_open else None
        self.name_label.setText(
            "EQ · SALIDA MÁSTER ESTÉREO" if project_open
            else "EQ MÁSTER · Abre un proyecto")
        with QSignalBlocker(self.enabled):
            self.enabled.setChecked(values["enabled"])
        self.enabled.setText("EQ ON" if values["enabled"] else "EQ OFF")
        for key,(dial,_) in self.dials.items():
            dial.set_eq(values[key])
            dial.setEnabled(project_open)
            self._update_label(key)
        self.enabled.setEnabled(project_open)
        self.reset.setEnabled(project_open)
        for analog in self.analog:
            analog.set_levels(0,0)
            analog.clear_peak()
        self._refreshing=False

    def _preview_eq_live(self,*_):
        # Respond as the user turns a knob; persist on sliderReleased.
        if self._refreshing or self.track_id!="__master__":
            return
        live=getattr(self.composer,"_live_audio",None)
        if live is not None:
            live.set_master_eq(self.values())

    def values(self):
        out={"enabled":self.enabled.isChecked()}
        out.update({k:dial.value_eq() for k,(dial,_) in self.dials.items()})
        return normalise_eq(out)
    def set_enabled(self,value):
        self.enabled.setText("EQ ON" if value else "EQ OFF")
        self._preview_eq_live()
        self.commit_eq()

    def commit_eq(self):
        if self._refreshing or self.track_id!="__master__":
            return
        try:
            values=self.values()
            self.composer.session.update_master_eq(values)
            live=getattr(self.composer,"_live_audio",None)
            if live is not None:live.set_master_eq(values)
            self.composer._render_ready_signature=None
            self.composer.status.setText(
                "EQ máster: "+("ACTIVADA" if values["enabled"] else "DESACTIVADA")+
                " · afecta solo a salida estéreo")
        except (OSError,ValueError) as ex:
            self.composer.status.setText("EQ máster: "+str(ex))

    def reset_eq(self):
        if self.track_id!="__master__":return
        self._refreshing=True
        for key,(dial,_) in self.dials.items():
            dial.set_eq(DEFAULT_EQ[key])
            self._update_label(key)
        with QSignalBlocker(self.enabled):
            self.enabled.setChecked(False)
        self.enabled.setText("EQ OFF")
        self._refreshing=False
        self.commit_eq()

    def set_audio_levels(self,frames):
        left,right,peak_l,peak_r=frames
        for meter,r,p in zip(self.analog,(left,right),(peak_l,peak_r)):
            meter.set_levels(r,p)
