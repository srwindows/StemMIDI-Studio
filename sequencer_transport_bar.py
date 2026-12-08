"""Compact transport inspired by the supplied design, using actual sequencer state."""
from __future__ import annotations
import math,time,bisect,os
try:import psutil
except ImportError:psutil=None

def _process_resources(proc):
    # macOS libproc exposes actual process I/O and physical footprint,
    # the same categories used by Activity Monitor. No polling subprocesses.
    import sys
    if sys.platform=="darwin":
        try:
            import ctypes as c
            class RUsageV2(c.Structure):
                _fields_=[("uuid",c.c_uint8*16),("counters",c.c_uint64*18)]
            lib=c.CDLL("/usr/lib/libproc.dylib",use_errno=True)
            get=lib.proc_pid_rusage;get.argtypes=(c.c_int,c.c_int,c.c_void_p);get.restype=c.c_int
            info=RUsageV2()
            if get(os.getpid(),2,c.byref(info))==0:
                v=info.counters
                return int(v[7]),(int(v[16]),int(v[17]))
        except (OSError,AttributeError,ValueError):pass
    if proc is None:return None,None
    try:footprint=proc.memory_info().rss
    except (OSError,psutil.Error):footprint=None
    try:
        io=proc.io_counters();counts=(io.read_bytes,io.write_bytes)
    except (OSError,AttributeError,psutil.Error):counts=None
    return footprint,counts

def _io_rate(current,previous,dt):
    if current is None or previous is None or dt<=0:return None
    return tuple(max(0,a-b)/dt/1e6 for a,b in zip(current,previous))

def _disk_scale(rate):
    # MB/s, not percentage of a disk's capacity or guessed bandwidth.
    return next((float(x) for x in (1,10,100,1000,10000) if rate<=x),max(10000.,rate))

from PySide6.QtCore import Qt,QRectF,QSize,QSignalBlocker,QTimer
from PySide6.QtGui import QPainter,QColor,QPen,QFont,QPixmap,QIcon,QPolygonF
from PySide6.QtWidgets import QWidget,QFrame,QHBoxLayout,QVBoxLayout,QGridLayout,QLabel,QPushButton,QDoubleSpinBox,QSlider,QMenu,QSizePolicy,QMessageBox
from studio_vu_unified import Ballistics,db_fraction

def icon(kind,color):
    from PySide6.QtCore import QPointF
    im=QPixmap(30,30);im.fill(Qt.transparent);p=QPainter(im);p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color));p.setPen(Qt.NoPen)
    def triangle(x,y,w,h,right=True):
        p.drawPolygon(QPolygonF([QPointF(x,y),QPointF(x+w,y+h/2),QPointF(x,y+h)] if right else [QPointF(x+w,y),QPointF(x,y+h/2),QPointF(x+w,y+h)]))
    if kind=="play":triangle(8,5,17,20)
    elif kind=="stop":p.drawRoundedRect(QRectF(7,7,16,16),1,1)
    elif kind=="rec":p.drawEllipse(QRectF(6,6,18,18))
    elif kind=="pause":
        p.drawRect(QRectF(7,6,6,18));p.drawRect(QRectF(17,6,6,18))
    elif kind in ("rew","ff","start","end"):
        right=kind in ("ff","end")
        if kind in ("start","end"):
            triangle(9,6,14,18,right);p.drawRect(QRectF(23 if right else 4,6,3,18))
        else:triangle(3,7,12,16,right);triangle(15,7,12,16,right)
    elif kind=="loop":
        p.setBrush(Qt.NoBrush);p.setPen(QPen(QColor(color),3,Qt.SolidLine,Qt.RoundCap))
        p.drawArc(QRectF(5,5,20,20),30*16,145*16);p.drawArc(QRectF(5,5,20,20),210*16,145*16)
        p.setPen(Qt.NoPen);p.setBrush(QColor(color));triangle(17,2,8,8,True);triangle(4,20,8,8,False)
    elif kind in ("fit","fit_tracks"):
        for y in (6,13,20):
            for x in ((4,12,20) if kind=="fit" else (4,)):
                p.drawRoundedRect(QRectF(x,y,6 if kind=="fit" else 22,4),.6,.6)
    elif kind=="split":
        p.drawRect(QRectF(4,7,10,16));p.drawRect(QRectF(17,7,9,16))
        p.setPen(QPen(QColor(color),1,Qt.DashLine));p.drawLine(15,2,15,28)
    elif kind=="metro":
        p.drawPolygon(QPolygonF([QPointF(6,25),QPointF(13,5),QPointF(18,5),QPointF(24,25)]))
        p.setPen(QPen(QColor("#15212a"),2));p.drawLine(15,22,23,6)
    p.end();return QIcon(im)

class LoadBar(QWidget):
    def __init__(self,color,parent=None):
        super().__init__(parent);self.color=color;self.value=0.;self.setMinimumWidth(80);self.setFixedHeight(9)
    def set_value(self,value):
        value=max(0,min(1,float(value)))
        if value!=self.value:self.value=value;self.update()
    def paintEvent(self,_):
        p=QPainter(self);w=self.width()/24
        for i in range(24):
            lit=i<round(self.value*24)
            color=self.color if i<18 else ("#d1a852" if i<22 else "#d46b53")
            p.fillRect(QRectF(i*w,1,max(1,w-1.3),self.height()-2),QColor(color if lit else "#293b4a"))
        p.end()

class VerticalVU(QWidget):
    """Instantaneous block peak plus independent peak-hold marker."""
    def __init__(self,parent=None):
        super().__init__(parent);self.setFixedSize(79,120);self._ballistics=Ballistics()
        self.peaks=[0.,0.];self.held=[0.,0.];self._hold_until=[0.,0.];self._updated=time.monotonic()
        self.setToolTip("Picos PCM posmáster · línea blanca: máximo retenido hasta reiniciar; clic para reiniciar")
    def set_levels(self,l,r,lp,rp,peak_window=None):
        self._ballistics.feed((l,r),(lp,rp));self.peaks=list(self._ballistics.raw_peak)
        now=time.monotonic();dt=max(0.,now-self._updated);self._updated=now
        for i,v in enumerate(peak_window or self.peaks):
            self.held[i]=max(self.held[i],v)
        self.update()
    def silence(self):
        if any(self.peaks):self.peaks=[0.,0.];self.update()
    def reset(self):
        self.peaks=[0.,0.];self.held=[0.,0.];self._hold_until=[0.,0.];self.update()
    def mousePressEvent(self,event):
        self.held=list(self.peaks);self._hold_until=[0.,0.];self.update()
    def paintEvent(self,_):
        p=QPainter(self);p.setFont(QFont("Sans Serif",8))
        top=16;length=82
        for c,name in enumerate(("L","R")):
            x=3+c*22;p.setPen(QColor("#bdcad9"));p.drawText(QRectF(x,0,18,15),Qt.AlignCenter,name)
            level=db_fraction(self.peaks[c]);n=24
            for i in range(n):
                db=-60+60*(i+1)/n; color="#44ff9b" if db<=-12 else ("#e6f45a" if db<=-3 else "#ff4d68")
                p.fillRect(QRectF(x,top+length-(i+1)*length/n,18,length/n-.8),QColor(color if i<math.ceil(level*n) else "#26343a"))
            if self.held[c]>=.001:
                y=top+length*(1-db_fraction(self.held[c]))
                p.fillRect(QRectF(x-1,y,20,2),QColor("#ffffff"))
            db=20*math.log10(self.held[c]) if self.held[c]>0 else -math.inf
            p.setPen(QColor("#bdcad9"));p.drawText(QRectF(x-2,103,23,15),Qt.AlignCenter,f"{db:.0f}" if math.isfinite(db) else "−∞")
        p.setPen(QColor("#9aaec3"))
        for db in (0,-12,-24,-36,-48,-60):
            y=top+length*(-db/60);p.drawLine(44,round(y),47,round(y));p.drawText(QRectF(48,y-6,30,12),Qt.AlignLeft|Qt.AlignVCenter,str(db))
        p.end()

def line(parent=None):
    w=QFrame(parent);w.setFrameShape(QFrame.VLine);w.setStyleSheet("color:#414c5b");return w
def label(text,name="small"):
    w=QLabel(text);w.setObjectName(name);return w
def compact_button(text,fn,tip):
    b=QPushButton(text);b.setObjectName("seqMini");b.setToolTip(tip);b.clicked.connect(lambda _=False:fn());return b

class SequencerTransportBar(QFrame):
    def __init__(self,e,a,loop_range,quantize):
        super().__init__(e);self.e=e;self.a=a;self.setObjectName("seqTransport");self.setMinimumHeight(143)
        self._tap=[];self._cpu_avg=None;self._disk_avg=None;self._in_count=0;self._out_count=0;self._last_input="—";self._last_cpu=(time.monotonic(),time.process_time());self._input_at=-100.;self._output_at=-100.;self._event_rev=None;self._event_ticks=[];self._prior_tick=None
        self.setStyleSheet("""
        QFrame#seqTransport {background:#071f41;border:1px solid #328edb;border-radius:7px;}
        QFrame#seqBlue {background:#041a35;border:2px solid #267abb;border-radius:7px;}
        QLabel#small {color:#9cddf8;font:11px 'Sans Serif';background:transparent;}
        QLabel#digit {color:#6ff8f0;font:20px 'Menlo';background:transparent;}
        QLabel#timecode {color:#8affed;font:30px 'Menlo';background:transparent;}
        QLabel#readout {color:#9fe9ff;font:12px 'Sans Serif';background:transparent;}
        QLabel#status {color:#70c8ee;font:10px 'Sans Serif';background:transparent;}
        QPushButton#seqMini {background:#144a82;color:#d9e5f3;border:1px solid #408dd8;border-radius:4px;min-height:21px;padding:2px 4px;font-size:11px;}
        QPushButton#seqMini:hover {background:#1766a8;} QPushButton#seqMini:checked {background:#235c51;border-color:#59d59b;}
        QDoubleSpinBox {background:#14263c;color:#bbddff;border:1px solid #445c74;border-radius:4px;font:17px 'Menlo';padding:1px;}
        QComboBox {background:#153e70;color:#d6e3f1;border:1px solid #3c87c9;border-radius:3px;padding:2px;}
        """)
        row=QHBoxLayout(self);row.setContentsMargins(9,7,9,7);row.setSpacing(9)
        left=QVBoxLayout();left.setSpacing(3)
        top=QHBoxLayout();top.setSpacing(4);top.addStretch()
        
        top.addWidget(compact_button("◷",lambda:e.seek_tick(0),"Volver al inicio"))
        left.addLayout(top)
        controls=QHBoxLayout();controls.setSpacing(4)
        self.buttons={}
        for kind,b,text,color,tip in [
            ("rew",e.rewind,"ATRÁS","#d4dde9","Retroceder un pulso"),("ff",e.forward,"AVANZAR","#d4dde9","Avanzar un pulso"),
            ("rec",e.rec,"GRAB.","#ef7270","Grabar MIDI en pista activa"),("play",e.play_roll,"PLAY","#62d984","Reproducir o reanudar"),
            ("stop",e.stop_roll,"STOP","#ad82e7","Detener en la posición actual"),("loop",None,"BUCLE","#b4c3d5","Activar/desactivar la región seleccionada en la banda superior de la regla")]:
            if b is None:
                b=QPushButton();b.setCheckable(True);b.setChecked(e.loop_toggle.isChecked());b.toggled.connect(e.loop_toggle.setChecked);e.loop_toggle.toggled.connect(b.setChecked)
            b.setIcon(icon(kind,color));b.setIconSize(QSize(28,28));b.setText("");b.setToolTip(tip);b.setFixedSize(42,43)
            b.setStyleSheet(f"QPushButton {{background:#113c6b;border:2px solid {color if kind in ('rec','play','stop') else '#3478b8'};border-radius:5px;}} QPushButton:hover {{background:#1663a1;}} QPushButton:pressed,QPushButton:checked {{background:#1986a6;}} QPushButton:disabled {{background:#142e4c;}}")
            column=QVBoxLayout();column.setSpacing(2);column.addWidget(b);caption=label(text);caption.setAlignment(Qt.AlignCenter);caption.setStyleSheet(f"color:{color};font-size:10px;");column.addWidget(caption)
            controls.addLayout(column);self.buttons[kind]=b
        left.addLayout(controls)
        nav=QHBoxLayout();nav.setSpacing(4)
        for kind,b,tip in [("start",e.to_start,"Inicio"),("pause",e.pause_roll,"Pausa"),("end",e.to_end,"Final")]:
            b.setText("");b.setIcon(icon(kind,"#cad8e8"));b.setIconSize(QSize(17,17));b.setFixedSize(31,24);b.setToolTip(tip);b.setObjectName("seqMini");nav.addWidget(b)
        e.transport_state.setObjectName("status");e.transport_state.setMaximumWidth(140);nav.addWidget(e.transport_state,1);left.addLayout(nav)
        row.addLayout(left)
        blue=QFrame();blue.setObjectName("seqBlue");grid=QGridLayout(blue);grid.setContentsMargins(10,5,10,5);grid.setHorizontalSpacing(8);grid.setVerticalSpacing(2)
        self.timecode=label("00:00:00:00","timecode");self.timecode.setToolTip("Horas:minutos:segundos:fotogramas (25 fps)");grid.addWidget(self.timecode,0,0,1,4)
        self.bpm=QDoubleSpinBox();self.bpm.setRange(3.58,60000000);self.bpm.setDecimals(2);self.bpm.setSingleStep(.1);self.bpm.setValue(e.tempo_bpm.value());self.bpm.setButtonSymbols(QDoubleSpinBox.NoButtons);self.bpm.setFixedWidth(88);self.bpm.setToolTip("Tempo BPM editable. Intro para aplicar.")
        self.bpm.editingFinished.connect(self.apply_bpm);grid.addWidget(self.bpm,0,4)
        grid.addWidget(compact_button("TAP",self.tap,"Calcular BPM pulsando al ritmo"),0,5)
        self.position=[]
        for i,caption in enumerate(("Compás","Pulso","Div.","Ticks")):
            grid.addWidget(label(caption),1,i);v=label(("001","01","01","000")[i],"digit");grid.addWidget(v,2,i);self.position.append(v)
        self.meter=label("4/4","digit");grid.addWidget(self.meter,2,4);grid.addWidget(label("BPM / Métrica"),1,4,1,2)
        self.key=label("Tonalidad —","readout");self.chord=label("Acorde —","readout");grid.addWidget(self.key,3,0,1,3);grid.addWidget(self.chord,3,3,1,3)
        self.cpu=LoadBar("#62b4e7");self.disk=LoadBar("#6dd18a");self.memory=LoadBar("#b5a2ff")
        self._resource_process=psutil.Process() if psutil else None;self._disk_sample=None;self._app_disk_sample=None;self._resource_sample_at=None
        if psutil:psutil.cpu_percent(interval=None)
        self.cpu_label=label("CPU —");self.cpu_label.setMinimumWidth(140);grid.addWidget(self.cpu_label,4,0);grid.addWidget(self.cpu,4,1,1,3)
        self.disk_label=label("Disco —");grid.addWidget(self.disk_label,5,0);grid.addWidget(self.disk,5,1,1,3)
        self.memory_label=label("RAM —");grid.addWidget(self.memory_label,6,0);grid.addWidget(self.memory,6,1,1,3)
        self.locators=compact_button("L 001.01 / R 001.01",loop_range,"Editar localizadores del bucle");grid.addWidget(self.locators,4,4,1,2)
        self.rate=label("48.0 kHz","readout");grid.addWidget(self.rate,5,4,1,2)
        self.disk_io=label("App E/S —","status");grid.addWidget(self.disk_io,6,4,1,2)
        blue.setMinimumWidth(365);row.addWidget(blue,1)
        metro=QVBoxLayout();metro.setSpacing(4)
        metro.addWidget(label("Metrónomo  /  BPM"))
        ml=QHBoxLayout();ml.setSpacing(4)
        self.metro=QPushButton();self.metro.setObjectName("seqMini");self.metro.setIcon(icon("metro","#69d99d"));self.metro.setIconSize(QSize(17,17));self.metro.setCheckable(True);self.metro.setFixedSize(39,25);self.metro.toggled.connect(e.metronome.setChecked);e.metronome.toggled.connect(self.metro.setChecked);self.metro.setChecked(e.metronome.isChecked());ml.addWidget(self.metro)
        self.tempo_slider=QSlider(Qt.Horizontal);self.tempo_slider.setRange(35,300);self.tempo_slider.setValue(120);self.tempo_slider.setFixedWidth(77)
        self.tempo_slider.setToolTip("Ajustar BPM del MIDI conservando notas y relaciones del mapa de tempo")
        self.tempo_slider.valueChanged.connect(self._tempo_slide);self.tempo_slider.sliderReleased.connect(self._tempo_commit)
        ml.addWidget(self.tempo_slider);metro.addLayout(ml)
        self._tempo_pending=QTimer(self);self._tempo_pending.setSingleShot(True);self._tempo_pending.setInterval(220);self._tempo_pending.timeout.connect(self._tempo_commit)
        vol=QHBoxLayout();vol.setSpacing(3);vol.addWidget(label("Clic"))
        self.click_volume=QSlider(Qt.Horizontal);self.click_volume.setRange(0,100);self.click_volume.setValue(round(e._click_volume*100));self.click_volume.setFixedWidth(65);self.click_volume.setToolTip("Volumen del metrónomo, independiente del BPM");self.click_volume.valueChanged.connect(e.set_click_volume);vol.addWidget(self.click_volume);metro.addLayout(vol)
        metro.addWidget(label("Monitor MIDI"))
        lamps=QHBoxLayout();lamps.setSpacing(5)
        self.input_lamp=compact_button("IN",self.input_menu,"Seleccionar y comprobar entrada MIDI");self.output_lamp=compact_button("OUT",self.output_menu,"Consultar eventos enviados al sintetizador interno")
        for lamp,tip in ((self.input_lamp,"Actividad real del puerto MIDI de entrada"),(self.output_lamp,"Actividad MIDI interna o salida física seleccionada")):
            lamp.setFixedSize(47,25);lamp.setToolTip(tip+" · clic para consultar");lamps.addWidget(lamp)
        metro.addLayout(lamps)
        aux=QHBoxLayout();aux.setSpacing(3)
        self.panic_button=compact_button("Pánico",e.panic_midi,"Silenciar todas las notas y detener MIDI interno y externo")
        self.tempo_map_button=compact_button("Mapa BPM",e.edit_tempo_map,"Editar gráficamente el mapa de tempo")
        aux.addWidget(self.panic_button);aux.addWidget(self.tempo_map_button);metro.addLayout(aux);metro.addStretch();row.addLayout(metro);row.addWidget(line())
        edit=QVBoxLayout();edit.setSpacing(3);gl=QHBoxLayout();gl.addWidget(label("Rejilla"));e.grid.setFixedWidth(85);e.grid.setToolTip("Rejilla de edición: división para arrastrar, desplazar y cuantizar. Amplía el zoom horizontal para ver las subdivisiones. Sin ajuste: movimiento libre.");gl.addWidget(e.grid);edit.addLayout(gl)
        buttons=QGridLayout();buttons.setSpacing(3)
        for index,(glyph,fn,tip) in enumerate([
            ("fit",a.fit,"Ver toda la canción"),("◀",lambda:a.move(-max(1,e.quant_ticks)),"Desplazar segmentos seleccionados una división a la izquierda (un tick sin rejilla)"),
            ("fit_tracks",a.fit_tracks,"Encajar altura de pistas"),("▶",lambda:a.move(max(1,e.quant_ticks)),"Desplazar segmentos seleccionados una división a la derecha (un tick sin rejilla)"),
            ("Q",quantize,"Cuantizar selección o pista"),("split",a.split,"Dividir segmento seleccionado en el cabezal")]):
            b=compact_button(glyph,fn,tip);b.setAccessibleName(tip);b.setFixedSize(47,23)
            if glyph in ("fit","fit_tracks","split"):b.setIcon(icon(glyph,"#d4dde9"));b.setIconSize(QSize(18,18));b.setText("")
            buttons.addWidget(b,index//2,index%2)
            if index==0:self.fit_button=b
            elif index==1:self.nudge_left=b
            elif index==2:self.fit_tracks_button=b
            elif index==3:self.nudge_right=b
            elif index==4:self.quant_button=b
            else:self.split_button=b
        edit.addLayout(buttons);self.latency=label("Latencia —","status");edit.addWidget(self.latency)
        self.audio_diag=compact_button("CLIP 0 · BÚF 0",self.reset_diagnostics,"Bloques saturados antes del limitador · pérdidas de búfer de audio. Clic para reiniciar.")
        self.audio_diag.setFixedHeight(20);edit.addWidget(self.audio_diag);row.addLayout(edit);row.addWidget(line())
        self.vu=VerticalVU();e.sequence_meter=self.vu;row.addWidget(self.vu)
        master=QVBoxLayout();master.setSpacing(1);master.addWidget(label("Máster"),0,Qt.AlignHCenter);e.master_value.setAlignment(Qt.AlignCenter);master.addWidget(e.master_value);master.addWidget(e.master,0,Qt.AlignHCenter);row.addLayout(master)
        self._meter_style();self.refresh(0,0,0,False,1,1,4,4,480,0,120., "—","—")
        self._timer=QTimer(self);self._timer.setInterval(100);self._timer.timeout.connect(self.resources);self._timer.start()
    def _tempo_slide(self,value):
        if not self.e.midi:return
        with QSignalBlocker(self.bpm):self.bpm.setValue(value)
        if not self.tempo_slider.isSliderDown():self._tempo_pending.start()
    def _tempo_commit(self):
        self._tempo_pending.stop()
        self.apply_bpm()
    def apply_bpm(self):
        if not self.e.midi:return
        target=self.bpm.value()
        self.bpm.lineEdit().setModified(False)
        self.e.set_transport_bpm(target)
        self.e.update_playhead()
    def reset_document(self):
        self._tempo_pending.stop();self.bpm.lineEdit().setModified(False);self._out_count=0;self._prior_tick=None;self._event_rev=None;self.vu.reset()
    def input_menu(self):
        menu=QMenu(self);name=self.e.in_device.currentText() or "Sin puerto"
        menu.addAction("Entrada: "+name).setEnabled(False)
        menu.addAction(f"Eventos recibidos: {self._in_count} · {self._last_input}").setEnabled(False)
        menu.addSeparator()
        for i in range(self.e.in_device.count()):
            action=menu.addAction(self.e.in_device.itemText(i));action.setCheckable(True);action.setChecked(i==self.e.in_device.currentIndex())
            action.triggered.connect(lambda checked=False,j=i:self.e.in_device.setCurrentIndex(j))
        menu.addAction("Actualizar entradas",self.e._refresh_inputs)
        menu.exec(self.input_lamp.mapToGlobal(self.input_lamp.rect().bottomLeft()))
    def output_menu(self):
        import mido
        output=self.e.live.audio.output;menu=QMenu(self)
        audio=self.e.live.audio
        menu.addAction("Destino: "+(output.name+" · solo MIDI" if audio.external_only else "SoundFont interno"+(" + "+output.name if output.name else ""))).setEnabled(False)
        menu.addAction(f"Eventos internos: {self.e.live.audio._internal_count}  ·  externos: {output.count}").setEnabled(False)
        menu.addSeparator()
        action=menu.addAction("Solo sintetizador interno");action.setCheckable(True);action.setChecked(not output.name);action.triggered.connect(lambda:self.e.select_output(""))
        try:ports=mido.get_output_names()
        except Exception:ports=[]
        if ports:
            menu.addSeparator();menu.addAction("SOLO MIDI EXTERNO (sin SoundFont)").setEnabled(False)
            for name in ports:
                action=menu.addAction(name);action.setCheckable(True);action.setChecked(output.name==name and audio.external_only)
                action.triggered.connect(lambda checked=False,n=name:self.e.select_output(n,True))
            both=menu.addMenu("SoundFont + MIDI externo (opcional)")
            for name in ports:
                action=both.addAction(name);action.setCheckable(True);action.setChecked(output.name==name and not audio.external_only)
                action.triggered.connect(lambda checked=False,n=name:self.e.select_output(n,False))
        if output.error:menu.addAction("Error: "+output.error).setEnabled(False)
        menu.addSeparator();menu.addAction("Pánico MIDI",self.e.panic_midi)
        menu.exec(self.output_lamp.mapToGlobal(self.output_lamp.rect().bottomLeft()))
    def reset_diagnostics(self):
        audio=self.e.live.audio
        with audio._lock:audio._clip_count=0;audio._underruns=0
        self.resources()
    def tap(self):
        now=time.monotonic()
        if self._tap and now-self._tap[-1]>2:self._tap=[]
        self._tap=(self._tap+[now])[-6:]
        if len(self._tap)>1:
            bpm=60*(len(self._tap)-1)/(self._tap[-1]-self._tap[0])
            self.bpm.setValue(max(35,min(300,bpm)));self.apply_bpm()
    def _meter_style(self):
        for lamp,stamp,color in ((self.input_lamp,self._input_at,"#72ed9d"),(self.output_lamp,self._output_at,"#ff8585")):
            on=time.monotonic()-stamp<.22
            if lamp.property("active")==on:continue
            lamp.setProperty("active",on)
            lamp.setStyleSheet(f"background:{'#25473a' if on and lamp is self.input_lamp else '#522f39' if on else '#2a323d'};border:1px solid {color if on else '#495767'};border-radius:4px;color:{color if on else '#82909d'};font-weight:bold;")
    def midi_input(self,message=None):
        self._input_at=time.monotonic();self._in_count+=1
        if message is not None:self._last_input=str(getattr(message,"type",message))
        self._meter_style()
    def resources(self):
        now=time.monotonic();cpu=time.process_time();last,prev=self._last_cpu;dt=now-last
        audio=self.e.live.audio if self.e.live else None
        if dt>=1.0:
            self._last_cpu=(now,cpu)
            process_cpu=max(0,(cpu-prev)/dt)*100
            try:
                if psutil:
                    current=psutil.cpu_percent(interval=None)
                    self.cpu.set_value(current/100)
                    self.cpu_label.setText(f"CPU {current:.1f}% · App {process_cpu:.1f}%")
                    self.cpu.setToolTip(f"Sistema: {current:.1f}% de todos los núcleos. App: {process_cpu:.1f}% de un núcleo (puede superar 100%); {process_cpu/max(1,os.cpu_count() or 1):.1f}% de la capacidad total.")
                    self.cpu_label.setToolTip(self.cpu.toolTip())
                    mem=psutil.virtual_memory();self.memory.set_value(mem.percent/100)
                    footprint,app_counts=_process_resources(self._resource_process)
                    app_mem=f"{footprint/1e6:.0f} MB" if footprint is not None else "—"
                    self.memory_label.setText(f"RAM {mem.percent:.1f}% · App {app_mem}")
                    self.memory.setToolTip(f"RAM usada del sistema (excluye memoria disponible): {(mem.total-mem.available)/2**30:.1f} / {mem.total/2**30:.1f} GiB · memoria física de StemMIDI: {app_mem}")
                    self.memory_label.setToolTip(self.memory.toolTip())
                    io=psutil.disk_io_counters()
                    totals=(io.read_bytes,io.write_bytes) if io else None
                    elapsed=now-self._resource_sample_at if self._resource_sample_at is not None else 0.
                    rates=_io_rate(totals,self._disk_sample,elapsed)
                    app_rates=_io_rate(app_counts,self._app_disk_sample,elapsed)
                    self._disk_sample=totals;self._app_disk_sample=app_counts;self._resource_sample_at=now
                    if rates is not None:
                        rd,wr=rates;rate=rd+wr;scale=_disk_scale(rate)
                        self.disk.set_value(rate/scale)
                        self.disk_label.setText(f"Disco {rate:.2f}/{scale:g} MB/s")
                        self.disk.setToolTip(f"Actividad de todos los discos: lectura {rd:.3f} MB/s · escritura {wr:.3f} MB/s. Escala lineal automática: 0–{scale:g} MB/s; no indica espacio ocupado.")
                        self.disk_label.setToolTip(self.disk.toolTip())
                    else:
                        self.disk.set_value(0);self.disk_label.setText("Disco —")
                    if app_rates is not None:
                        rd,wr=app_rates
                        self.disk_io.setText(f"App E/S {rd+wr:.2f} MB/s")
                        self.disk_io.setToolTip(f"Proceso StemMIDI: lectura {rd:.3f} MB/s · escritura {wr:.3f} MB/s. No incluye otros procesos ni capacidad del disco.")
                    else:self.disk_io.setText("App E/S —")
                else:
                    self.cpu.set_value(process_cpu/100/max(1,os.cpu_count() or 1));self.cpu_label.setText(f"CPU app {process_cpu:.1f}%")
                    self.cpu.setToolTip("CPU del proceso: porcentaje de un núcleo")
            except (OSError,RuntimeError,ValueError,psutil.Error if psutil else OSError):pass
        if audio:
            stream=audio._stream;lat=getattr(stream,"latency",None) if stream else None
            if isinstance(lat,(float,int)):self.latency.setText(f"Latencia {lat*1000:.1f} ms")
            else:self.latency.setText("Latencia —")
            self.rate.setText("Solo MIDI · sin PCM" if audio.external_only else f"{getattr(audio,'_sample_rate',48000)/1000:.1f} kHz")
            self.vu.setToolTip("Salida MIDI externa: no hay audio de retorno para medir" if audio.external_only else "Picos PCM posmáster · línea blanca: máximo durante reproducción; clic para reiniciar")
            clips=audio.clip_count;lost=audio.underruns
            self.audio_diag.setText(f"CLIP {clips} · BÚF {lost}")
            self.audio_diag.setStyleSheet("color:#ff737b;font-weight:bold;" if clips or lost else "")
            count=audio.output.count if audio.output.name else audio._internal_count
            if count!=getattr(self,"_last_native_count",0):
                self._last_native_count=count;self._output_at=now
            self._out_count=count
        self._meter_style()
        self._button_state(self._prior_tick is not None)
    def refresh(self,ms,duration,tick,playing,bar,beat,num,den,unit,origin,bpm,chord,key):
        frames=max(0,int(ms*25/1000));seconds,frame=divmod(frames,25);minutes,sec=divmod(seconds,60);hours,minute=divmod(minutes,60)
        self.timecode.setText(f"{hours:02}:{minute:02}:{sec:02}:{frame:02}")
        within=max(0,(tick-origin)%max(1,unit));div=max(1,self.e.ticks_per_beat//4)
        for widget,text in zip(self.position,(f"{bar:03}",f"{beat:02}",f"{within//div+1:02}",f"{within%div:03}")):widget.setText(text)
        if not (self.bpm.hasFocus() and self.bpm.lineEdit().isModified()) and not self.tempo_slider.isSliderDown() and not self._tempo_pending.isActive():
            with QSignalBlocker(self.bpm):self.bpm.setValue(bpm)
            with QSignalBlocker(self.tempo_slider):self.tempo_slider.setValue(round(bpm))
        self.meter.setText(f"{num}/{den}");self.key.setText("Tonalidad "+str(key));self.chord.setText("Acorde "+str(chord))
        self.refresh_locators()
        self._prior_tick=tick if playing else None
        self._button_state(playing)
        self._meter_style()
    def refresh_locators(self):
        left=self.e.meter_position(self.e.loop_start_tick) if self.e.midi else (1,1,4,4)
        right=self.e.meter_position(self.e.loop_end_tick) if self.e.midi else (1,1,4,4)
        self.locators.setText(f"L {left[0]:03}.{left[1]:02} / R {right[0]:03}.{right[1]:02}")
    def _button_state(self,playing):
        recording=getattr(self.e,"_recording",False)
        if recording:
            self.e.pause_roll.setEnabled(True);self.buttons["play"].setEnabled(True)
        else:
            present=bool(self.e.midi)
            playable=present and any(t["notes"] for t in self.e.tracks)
            self.buttons["play"].setEnabled(bool(playable))
            self.buttons["rew"].setEnabled(bool(present));self.buttons["ff"].setEnabled(bool(present))
            self.e.to_start.setEnabled(bool(present));self.e.to_end.setEnabled(bool(present))
            self.e.pause_roll.setEnabled(bool(self.e.live and self.e.live.running and not self.e.live.audio._waiting))
            self.buttons["loop"].setEnabled(bool(present));self.locators.setEnabled(bool(present))
            self.bpm.setEnabled(bool(present));self.tempo_slider.setEnabled(bool(present));self.tempo_map_button.setEnabled(bool(present))
            present=bool(self.e.midi);self.e.grid.setEnabled(present)
            self.fit_button.setEnabled(present);self.fit_tracks_button.setEnabled(present)
            chosen=self.a.chosen()
            editable=self.e._editable()
            self.nudge_left.setEnabled(bool(editable and chosen and min(r[2] for r in chosen)>0))
            self.nudge_right.setEnabled(bool(editable and chosen))
            self.split_button.setEnabled(bool(editable and any(r[2]<self.a.play_tick<r[3] for r in chosen)))
            self.quant_button.setEnabled(bool(editable and self.e.quant_ticks and (chosen or self.e.current_notes)))
        for kind,active in (("play",playing and not getattr(self.e,"_recording",False)),("rec",getattr(self.e,"_recording",False)),("loop",self.e.loop_toggle.isChecked())):
            b=self.buttons[kind]
            if b.property("active")==active:continue
            b.setProperty("active",active)
            # Selected state independent from momentary pressed; no text overflow.
            color={"play":"#62d984","rec":"#ef7270","loop":"#b4c3d5"}[kind]
            b.setStyleSheet(f"QPushButton {{background:{'#294b40' if active and kind=='play' else '#66383e' if active and kind=='rec' else '#4c596c' if active else '#113c6b'};border:2px solid {color if kind!='loop' or active else '#3478b8'};border-radius:5px;}} QPushButton:hover {{background:#1663a1;}} QPushButton:disabled {{background:#142e4c;}}")
        for kind in ("play","rec","stop","rew","ff"):
            if self.buttons[kind].text():self.buttons[kind].setText("")
