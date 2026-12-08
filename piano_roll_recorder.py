"""Piano Roll only: CoreMIDI recording, metronome and non-destructive numbered rolls."""
from __future__ import annotations
import copy
import json
import math
import tempfile
import time
import threading
import wave
from pathlib import Path

import mido
from PySide6.QtCore import QObject, Qt, Signal, Slot, QTimer, QThread, QMetaObject, QUrl, QEvent, QPoint
from PySide6.QtGui import QIcon, QPainter, QPixmap, QPen, QColor, QBrush
from PySide6.QtMultimedia import QSoundEffect
from PySide6.QtWidgets import (
    QWidget, QFrame, QHBoxLayout, QVBoxLayout, QGridLayout, QMenu,
    QLabel, QPushButton, QMessageBox, QSizePolicy, QInputDialog
)

from piano_roll import export_file

PITCH_NAMES=("Do","Do♯","Re","Mi♭","Mi","Fa","Fa♯","Sol","La♭","La","Si♭","Si")
QUALITIES=(
    ((0,4,7,11),"maj7"),((0,4,7,10),"7"),((0,3,7,10),"m7"),
    ((0,3,6,10),"m7♭5"),((0,3,6,9),"dim7"),
    ((0,4,7),"mayor"),((0,3,7),"menor"),((0,3,6),"disminuido"),
    ((0,4,8),"aumentado"),((0,5,7),"sus4"),((0,2,7),"sus2"))
METERS=((4,4),(3,4),(2,4),(2,2),(6,8),(9,8),(12,8),
        (5,4),(5,8),(7,8),(7,4),(3,8),(2,8),(1,8),(4,8),
        (11,8),(13,8),(15,8),(1,4),(1,2))

def chord_name(pitches):
    unique=set(int(p)%12 for p in pitches)
    if len(unique)<3:return ""
    for root in sorted(unique):
        for shape,quality in QUALITIES:
            if len(unique)==len(shape) and unique=={(root+x)%12 for x in shape}:
                return PITCH_NAMES[root]+" "+quality
    return " / ".join(PITCH_NAMES[x] for x in sorted(unique))

def note_name(pitch):
    return PITCH_NAMES[pitch%12]+str(pitch//12-1)

def meter_from_editor(editor):
    for track in editor.tracks:
        for tick,msg in track.get("other",()):
            if msg.type=="time_signature" and tick==0:
                return (int(msg.numerator),int(msg.denominator))
    return 4,4

def icon(kind):
    image=QPixmap(19,19);image.fill(Qt.transparent)
    p=QPainter(image);p.setRenderHint(QPainter.Antialiasing)
    if kind=="rec":
        p.setBrush(QColor("#f33f49"));p.setPen(QPen(QColor("#fff0ef"),1))
        p.drawEllipse(3,3,13,13)
    else:
        p.setPen(QPen(QColor("#a5efff"),1.6))
        p.setBrush(QColor("#2d8bb9"))
        from PySide6.QtGui import QPolygon
        p.drawPolygon(QPolygon([QPoint(5,17),QPoint(9,6),QPoint(15,6),QPoint(17,17)]))
        p.drawLine(10,8,6,2);p.drawEllipse(4,1,3,3)
    p.end()
    return QIcon(image)

class _MetronomeAudio(QObject):
    """Dedicated multimedia worker: a QSoundEffect.play call takes ~90ms
    on this Mac, which MUST NEVER freeze the piano-roll GUI at each beat."""
    @Slot()
    def setup(self):
        self.effects=[]
        for path,volume in zip(self.paths,(.22,.35)):
            effect=QSoundEffect(self)
            effect.setSource(QUrl.fromLocalFile(str(path)))
            effect.setVolume(volume)
            self.effects.append(effect)

    def __init__(self,paths):
        super().__init__()
        self.paths=tuple(paths)
        self.effects=[]

    @Slot(bool)
    def trigger(self,accent):
        if not self.effects:return
        effect=self.effects[1 if accent else 0]
        if effect.status()==QSoundEffect.Ready:
            effect.stop()
            effect.play()

    @Slot()
    def shutdown(self):
        for effect in self.effects:
            effect.stop()
            effect.deleteLater()
        self.effects=[]

class PianoRollMidiRecorder(QObject):
    midi_received=Signal(object,float)
    metronome_tick=Signal(bool)
    midi_startup_scan_finished=Signal(int,object,object,object)
    def __init__(self,tab):
        super().__init__(tab.piano)
        self.tab=tab
        self.editor=tab.piano
        self.lane=tab.expression_editor
        self.canvas=self.lane.canvas
        self.midi_received.connect(self.receive)
        self._port=None
        self._port_name=None
        self._desired_input=tab.main.config.get("midi_input")
        self._startup_scan_serial=0
        self._startup_scan_closed=False
        self._midi_available_names=[]
        self.midi_startup_scan_finished.connect(
            self._accept_midi_startup_scan,Qt.QueuedConnection)
        self.pressed={}
        self.pending={}
        self.note_count=0
        self.phase="idle"
        self.count_in=1
        self.meter=meter_from_editor(self.editor)
        self.use_metronome=True
        self._start_clock=0.
        self._record_clock=0.
        self._next_beat=0
        self._saved_undo=False
        self.last_note="—"
        self._roll_switch=False
        self.rolls=[]
        self.active_roll=None
        self._roll_serial=0
        self._project_root=None
        self._cache=tempfile.TemporaryDirectory(prefix="stemmidi_metronome_")
        self._beeps=[]
        self._setup_metronome()
        self._build_controls()
        self._build_roll_buttons()
        self.canvas.installEventFilter(self)
        self.tab.splitter.splitterMoved.connect(lambda *_:self.align_controls())
        self.editor.stop_roll.clicked.connect(self.stop_recording)
        self.editor.midiOpened.connect(self.file_opened)
        self._event_refresh_timer=QTimer(self)
        self._event_refresh_timer.setSingleShot(True)
        self._event_refresh_timer.timeout.connect(self._flush_recorded_events)
        self.clock=QTimer(self)
        self.clock.setTimerType(Qt.PreciseTimer)
        self.clock.setInterval(15)
        self.clock.timeout.connect(self.tick)
        self.clock.start()
        QTimer.singleShot(0,self.align_controls)
        QTimer.singleShot(0,self._async_startup_midi_input)
        if self.editor.midi is not None:
            QTimer.singleShot(0,lambda:self.file_opened(str(self.editor.current_path)))

    def _setup_metronome(self):
        for accent in (False,True):
            path=Path(self._cache.name)/("accent.wav" if accent else "beat.wav")
            hz=1450 if accent else 900
            samples=bytearray()
            for sample in range(3087):
                sec=sample/44100
                env=math.exp(-sec*65)*min(1,sec*600)
                val=int(11000*env*math.sin(math.tau*hz*sec))
                samples.extend(val.to_bytes(2,"little",signed=True))
            with wave.open(str(path),"wb") as f:
                f.setnchannels(1);f.setsampwidth(2);f.setframerate(44100)
                f.writeframes(samples)
            self._beeps.append(path)
        # No arrancar hilos ni reservar CoreAudio al abrir el programa.
        # Solo se crea el trabajador cuando suena el primer clic.
        self._metronome_thread=None
        self._metronome_audio=None

    def _ensure_metronome_audio(self):
        if self._metronome_thread is not None:
            return
        thread=QThread(self)
        audio=_MetronomeAudio(self._beeps)
        audio.moveToThread(thread)
        thread.started.connect(audio.setup)
        self.metronome_tick.connect(audio.trigger,Qt.QueuedConnection)
        thread.finished.connect(audio.deleteLater)
        self._metronome_thread=thread
        self._metronome_audio=audio
        thread.start()

    def _build_controls(self):
        area=QFrame(self.canvas)
        area.setObjectName("pianoRollMidiRecorder")
        area.setStyleSheet("""
          QFrame#pianoRollMidiRecorder{background:#0b2b44;border:1px solid #408cb6;
                                     border-radius:4px;}
          QFrame#pianoRollMidiRecorder QPushButton{
              background:#155878;color:#e5f9ff;border:1px solid #3c96b8;
              border-radius:3px;font-size:9px;padding:0px 1px;min-height:22px;}
          QFrame#pianoRollMidiRecorder QPushButton:checked{
              background:#b22b36;color:white;border:1px solid #ff8891;}
          QFrame#pianoRollMidiRecorder QLabel{
              background:#061522;color:#d8fff5;font-size:10px;
              font-family:monospace;border-radius:3px;padding:1px 3px;}
        """)
        box=QVBoxLayout(area);box.setContentsMargins(2,2,2,2);box.setSpacing(2)
        actions=QHBoxLayout();actions.setContentsMargins(0,0,0,0);actions.setSpacing(2)
        self.rec=QPushButton("REC",area);self.rec.setIcon(icon("rec"))
        self.rec.setObjectName("pianoRollMidiRecorderRec")
        self.rec.setCheckable(True)
        self.rec.setToolTip("Grabar notas del teclado MIDI. Botón derecho: claqueta de 1 a 8 compases.")
        self.rec.clicked.connect(self.toggle_record)
        self.rec.setContextMenuPolicy(Qt.CustomContextMenu)
        self.rec.customContextMenuRequested.connect(self.rec_menu)
        actions.addWidget(self.rec,1)
        self.new=QPushButton("Nuevo rollo",area)
        self.new.setObjectName("pianoRollNewRollo")
        self.new.setToolTip("Nuevo rollo vacío, sin sustituir ni borrar los anteriores")
        self.new.clicked.connect(self.new_roll)
        actions.addWidget(self.new,2)
        self.meter_button=QPushButton("Compases",area)
        self.meter_button.setObjectName("pianoRollMeterSelector")
        self.meter_button.setToolTip("Numerador y denominador del compás de este rollo")
        self.meter_button.clicked.connect(self.meter_menu)
        actions.addWidget(self.meter_button,2)
        self.click_button=QPushButton("",area)
        self.click_button.setIcon(icon("metro"))
        self.click_button.setCheckable(True)
        self.click_button.setChecked(True)
        self.click_button.setToolTip("Activar/desactivar metrónomo según TEMPO MIDI")
        self.click_button.setObjectName("pianoRollMetronomeToggle")
        self.click_button.toggled.connect(self.toggle_metronome)
        actions.addWidget(self.click_button,1)
        box.addLayout(actions)
        self.display=QLabel(area)
        self.display.setObjectName("pianoRollMidiRecorderDisplay")
        self.display.setWordWrap(True);self.display.setMinimumHeight(52)
        self.display.setAlignment(Qt.AlignLeft|Qt.AlignVCenter)
        box.addWidget(self.display,1)
        self.controls=area
        self.align_controls()
        area.show();area.raise_()
        self._show_display()

    def _build_roll_buttons(self):
        sidebar=self.tab._roll_soundfont_frame
        lay=sidebar.layout()
        title=QLabel("ROLLOS DEL PROYECTO",sidebar)
        title.setObjectName("pianoRollProjectRollsTitle")
        title.setToolTip("Clic para abrir; botón derecho para borrar un rollo.")
        title.setWordWrap(False)
        title.setStyleSheet("font-size:11px;color:#86e5ff;font-weight:700;")
        lay.addWidget(title)
        holder=QWidget(sidebar)
        grid=QGridLayout(holder);grid.setContentsMargins(0,0,0,0);grid.setSpacing(3)
        grid.setAlignment(Qt.AlignLeft|Qt.AlignTop)
        grid.setColumnStretch(5,1)
        lay.addWidget(holder)
        self.roll_holder=holder
        self.roll_grid=grid
        self._refresh_roll_buttons()

    def eventFilter(self,obj,event):
        if obj is self.canvas and event.type() in (QEvent.Resize,QEvent.Move,QEvent.Show):
            QTimer.singleShot(0,self.align_controls)
        return False

    def align_controls(self):
        if not hasattr(self,"controls"):return
        # Only the genuinely unused gutter to the right of Properties,
        # Duration and Curves; the graph still begins at the exact piano
        # grid left edge, so there is no overpainting of MIDI events.
        edge=int(self.canvas._origin()+106)
        width=max(0,min(274,edge-105))
        self.controls.setGeometry(103,1,width,89)
        self.controls.setVisible(width>=155)

    def bpm(self):
        controller=getattr(self.editor,"_professional_tempo_controller",None)
        if controller is not None:return max(35,int(controller.spin.value()))
        return max(35,round(self.editor.current_bpm()))

    def beats_per_bar(self):
        num,den=self.meter
        return num*4/den

    def beat_seconds(self):
        # BPM expresses quarter-note tempo. Beat unit of the displayed
        # meter is the denominator: 7/8 clicks seven eighths per bar.
        return (60/self.bpm())*(4/self.meter[1])

    def bar_seconds(self):
        return self.meter[0]*self.beat_seconds()

    def _show_display(self,headline=None):
        midi=self._port_name or "Sin entrada MIDI"
        prefix=(midi.replace("FANTOM-06 07 08","FANTOM")[:22])
        if self.phase=="count":
            remain=max(0,self._record_clock-time.monotonic())
            bar=1+int(max(0,self.count_in*self.bar_seconds()-remain)/
                      max(.001,self.bar_seconds()))
            state=f"CLAQUETA {min(self.count_in,bar)}/{self.count_in}"
        elif self.phase=="record":
            elapsed=max(0.,time.monotonic()-self._record_clock)
            bar=1+int(elapsed/max(.001,self.bar_seconds()))
            state=f"REC  •  Compás {bar}  · {self.note_count} notas"
        else:
            state=f"LISTO · {self.meter[0]}/{self.meter[1]} · {self.bpm()} BPM"
        notes=sorted({p for (_ch,p) in self.pressed})
        names=" ".join(note_name(p) for p in notes[-4:]) or self.last_note
        chord=chord_name(notes)
        self.display.setText(f"{prefix} | {state}\n{headline or ('Nota '+names+'   '+chord if chord else 'Nota '+names)}")

    def toggle_metronome(self,on):
        self.use_metronome=bool(on)
        self.click_button.setToolTip("Metrónomo "+("activado" if on else "desactivado"))
        self._show_display()

    def beep(self,accent=False):
        # CoreAudio se inicializa bajo demanda; nunca al abrir el programa.
        # Qt entrega el clic al worker sin bloquear el cursor del rollo.
        self._ensure_metronome_audio()
        self.metronome_tick.emit(bool(accent))

    def _async_startup_midi_input(self):
        """CoreMIDI discovery/open must not block Qt on startup.

        RtMidi initial enumeration can take >700 ms on macOS. Read and
        open the selected port on a daemon worker, then publish atomically
        on the GUI thread. No MIDI device or permission prompt required.
        """
        if self._startup_scan_closed:return
        self._startup_scan_serial+=1
        serial=self._startup_scan_serial
        desired=self._desired_input
        active=self._port_name
        def discover():
            try:
                names=mido.get_input_names()
            except (OSError,RuntimeError,ImportError):
                names=[]
            preferred=next((name for name in names
                if "FANTOM" in name.upper()
                and "DAW CTRL" not in name.upper()
                and "MIDI IN" not in name.upper()),None)
            if desired == "":
                selected=None
            elif desired is not None:
                selected=desired if desired in names else None
            else:
                selected=(active if active in names else
                          preferred or (names[0] if names else None))
            opened=None
            error=""
            if selected:
                try:
                    opened=mido.open_input(selected,callback=self._on_midi_thread)
                except (OSError,RuntimeError,ImportError) as exc:
                    error=str(exc)[:90]
            try:
                self.midi_startup_scan_finished.emit(
                    serial,list(names),selected,(opened,error))
            except RuntimeError:
                if opened is not None:opened.close()
        threading.Thread(target=discover,daemon=True,
                         name="StemMIDI-CoreMIDI-discovery").start()

    @Slot(int,object,object,object)
    def _accept_midi_startup_scan(self,serial,names,selected,result):
        opened,error=result
        if self._startup_scan_closed or serial!=self._startup_scan_serial:
            if opened is not None:
                try:opened.close()
                except (OSError,RuntimeError):pass
            return
        self._midi_available_names=list(names)
        if self._port is not None and self._port is not opened:
            try:self._port.close()
            except (OSError,RuntimeError):pass
        self._port=opened
        self._port_name=selected if opened is not None else None
        if error:
            self.last_note="Error MIDI: "+error[:40]
        elif self._desired_input and self._desired_input not in names:
            self.last_note="Entrada MIDI desconectada"
        self._show_display()

    def refresh_input(self,requested=None):
        """Explicit user-requested rescan; invalidate pending startup result."""
        self._startup_scan_serial+=1
        if requested is not None:
            self._desired_input=requested
        try:names=mido.get_input_names()
        except (OSError,RuntimeError,ImportError):
            names=[]
        self._midi_available_names=list(names)
        preferred=next((name for name in names
              if "FANTOM" in name.upper() and "DAW CTRL" not in name.upper()
              and "MIDI IN" not in name.upper()),None)
        if self._desired_input == "":
            target=None
        elif self._desired_input is not None:
            target=self._desired_input if self._desired_input in names else None
        else:
            target=(self._port_name if self._port_name in names else
                    preferred or (names[0] if names else None))
        if target==self._port_name and self._port is not None:return names
        if self._port is not None:
            try:self._port.close()
            except (OSError,RuntimeError):pass
            self._port=None
        self._port_name=None
        if target:
            try:
                self._port=mido.open_input(target,callback=self._on_midi_thread)
                self._port_name=target
            except (OSError,RuntimeError,ImportError) as exc:
                self.last_note=f"Error MIDI: {str(exc)[:40]}"
        if self._desired_input and self._desired_input not in names:
            self.last_note="Entrada MIDI desconectada"
        self._show_display()
        return names

    def select_input(self,name):
        """Use the same persistent input in REC and Preferences."""
        self.refresh_input(name)
        if name and self._port is None:
            return False
        from studio_shell import persist_midi_ports
        persist_midi_ports(self.tab.main,name,
            self.tab.main.config.get("midi_output"))
        return True

    def _on_midi_thread(self,msg):
        if not msg.is_meta:
            self.midi_received.emit(msg.copy(time=0),time.monotonic())

    def rec_menu(self,point):
        menu=QMenu(self.rec)
        counts=menu.addMenu("Compases de claqueta antes de REC")
        a=counts.addAction("Sin claqueta · grabar inmediatamente")
        a.setCheckable(True);a.setChecked(self.count_in==0)
        a.triggered.connect(lambda:self.set_count_in(0))
        for bars in range(1,9):
            a=counts.addAction(f"{bars} compás" if bars==1 else f"{bars} compases")
            a.setCheckable(True);a.setChecked(bars==self.count_in)
            a.triggered.connect(lambda _,b=bars:self.set_count_in(b))
        menu.addSeparator()
        inputs=menu.addMenu("Entrada MIDI")
        for name in self.refresh_input():
            a=inputs.addAction(name);a.setCheckable(True)
            a.setChecked(name==self._port_name)
            a.triggered.connect(lambda _,n=name:self.select_input(n))
        inputs.addSeparator()
        inputs.addAction("Buscar dispositivos",self.refresh_input)
        inputs.addAction("Desactivar entrada MIDI",lambda:self.select_input(""))
        menu.exec(self.rec.mapToGlobal(point))

    def set_count_in(self,bars):
        self.count_in=max(0,min(8,int(bars)))
        self.rec.setToolTip(f"REC · claqueta {self.count_in} compases")
        self._show_display()

    def meter_menu(self):
        menu=QMenu(self.meter_button)
        common=menu.addMenu("Compases habituales")
        for n,d in METERS:
            a=common.addAction(f"{n}/{d}")
            a.setCheckable(True);a.setChecked(self.meter==(n,d))
            a.triggered.connect(lambda _,nn=n,dd=d:self.set_meter(nn,dd))
        others=menu.addMenu("Otros compases")
        for denominator in (1,2,4,8,16,32,64):
            sub=others.addMenu(f"Denominador {denominator}")
            for numerator in range(1,17):
                a=sub.addAction(f"{numerator}/{denominator}")
                a.triggered.connect(
                   lambda _,n=numerator,den=denominator:self.set_meter(n,den))
        menu.addSeparator()
        menu.addAction("Numerador personalizado (1–64)…",self.custom_meter)
        menu.exec(self.meter_button.mapToGlobal(
            QPoint(0,self.meter_button.height())))

    def custom_meter(self):
        num,okay=QInputDialog.getInt(self.editor,"Compás","Numerador",self.meter[0],1,64,1)
        if not okay:return
        options=["1","2","4","8","16","32","64"]
        den,okay=QInputDialog.getItem(self.editor,"Compás","Denominador",
                      options,options.index(str(self.meter[1])),False)
        if okay:self.set_meter(num,int(den))

    def set_meter(self,num,den):
        if self.phase!="idle":
            self._show_display("Detén la grabación antes de cambiar compás")
            return False
        num=int(num);den=int(den)
        if not 1<=num<=64 or den not in (1,2,4,8,16,32,64):return False
        if self.editor.midi is None:
            self.meter=num,den
            self._show_display()
            return True
        if self.meter==(num,den):return True
        e=self.editor
        e.snapshot()
        # Time signature belongs to the song-wide meta track at tick 0.
        # Do not change or delete any notes/controllers.
        track=e.tracks[0]
        track["other"]=[(tick,msg) for tick,msg in track["other"]
           if not (tick==0 and msg.type=="time_signature")]
        track["other"].append((0,mido.MetaMessage("time_signature",
                 numerator=num,denominator=den,time=0)))
        track["other"].sort(key=lambda pair:pair[0])
        self.meter=(num,den)
        e.redraw()
        self._show_display(f"Compás {num}/{den} aplicado · Deshacer disponible")
        return True

    def _base_dir(self):
        project=getattr(self.tab.main,"project_dir",None)
        if project:
            from project_layout import module_dir
            return Path(module_dir(project,"piano_roll"))/"Rollos_grabados"
        return Path.home()/"Music"/"StemMIDI Studio"/"Rollos_grabados"

    def _ensure_store(self):
        base=self._base_dir()
        if self._project_root==base:return base
        base.mkdir(parents=True,exist_ok=True)
        self._project_root=base
        self.rolls=[]
        self.active_roll=None
        self._roll_serial=0
        path=base/"rollos.json"
        if path.is_file():
            try:
                data=json.loads(path.read_text(encoding="utf-8"))
                for item in data.get("rolls",()):
                    file=(base/item["filename"]).resolve()
                    if base.resolve() not in file.parents or not file.is_file():
                        continue
                    item={"number":int(item["number"]),
                          "source":str(item.get("source","")),
                          "filename":file.name,
                          "name":str(item.get("name",f"Rollo {item['number']}")),
                          "sf2":str(item.get("sf2",""))}
                    self.rolls.append(item)
                    self._roll_serial=max(self._roll_serial,item["number"])
            except (OSError,ValueError,KeyError,TypeError):
                # No invalid manifest may delete or overwrite MIDI files.
                pass
        self._refresh_roll_buttons()
        return base

    def _manifest(self):
        base=self._project_root
        if base is None:return
        obj={"version":1,"rolls":self.rolls}
        tmp=base/"rollos.json.tmp"
        tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
        tmp.replace(base/"rollos.json")

    def _add_roll(self,name,source,*,file=None):
        base=self._ensure_store()
        self._roll_serial+=1
        serial=self._roll_serial
        destination=(base/f"Rollo_{serial:04d}.mid") if file is None else Path(file)
        item={"number":serial,"filename":destination.name,
              "source":str(source or ""),"name":name,
              "sf2":str(getattr(self.tab,"roll_sf2",None).currentData() or "")
                  if hasattr(self.tab,"roll_sf2") else ""}
        self.rolls.append(item)
        self._manifest()
        self._refresh_roll_buttons()
        return item

    def _refresh_roll_buttons(self):
        if not hasattr(self,"roll_grid"):return
        grid=self.roll_grid
        while grid.count():
            slot=grid.takeAt(0)
            widget=slot.widget()
            if widget:widget.deleteLater()
        for index,item in enumerate(self.rolls):
            number=item["number"]
            button=QPushButton(str(number),self.roll_holder)
            button.setObjectName(f"pianoRollSession{number}")
            button.setFixedWidth(34)
            button.setToolTip(
                f"Rollo {number} · {item['name']}\n"
                "Clic: abrir · clic derecho: eliminar con confirmación")
            button.setCheckable(True)
            button.setChecked(number==self.active_roll)
            button.setStyleSheet(
                "QPushButton{min-height:23px;font-weight:bold;"
                "background:#144b72;color:#e8ffff;border:1px solid #3d87a9;}"
                "QPushButton:checked{background:#19a9b6;color:#031b30;}"
            )
            button.clicked.connect(lambda _,n=number:self.switch_roll(n))
            button.setContextMenuPolicy(Qt.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pt,b=button,n=number:self.delete_menu(n,b,pt))
            grid.addWidget(button,index//5,index%5)

    def _find_roll(self,number):
        return next((item for item in self.rolls
                     if item["number"]==number),None)

    def _backing(self,item):
        return self._project_root/item["filename"]

    def _save_active(self):
        if self._roll_switch or self.editor.midi is None:
            return True
        if self.active_roll is None:return True
        item=self._find_roll(self.active_roll)
        if item is None:return True
        try:
            export_file(self.editor.midi,self.editor.tracks,self._backing(item))
            self._manifest()
            return True
        except (OSError,ValueError,TypeError) as exc:
            QMessageBox.warning(self.editor,"Guardar rollo",
                "No se puede conservar el rollo actual: "+str(exc))
            return False

    def file_opened(self,path):
        if self._roll_switch or not self.editor.midi:
            return
        if not path:return
        base=self._ensure_store()
        opened=Path(path).resolve()
        existing=next((item for item in self.rolls
            if opened==self._backing(item) or
            (item["source"] and opened==Path(item["source"]).resolve())),None)
        if existing is not None:
            self.active_roll=existing["number"]
        else:
            title=opened.stem
            item=self._add_roll(title,str(opened))
            self.active_roll=item["number"]
            # Source MIDI is NEVER modified. A separate working copy is
            # created immediately to protect the user's originals.
            export_file(self.editor.midi,self.editor.tracks,self._backing(item))
        self.meter=meter_from_editor(self.editor)
        self._refresh_roll_buttons()
        self._show_display()

    def new_roll(self):
        if self.phase!="idle":self.stop_recording()
        if not self._save_active():return False
        base=self._ensure_store()
        bpm=self.bpm()
        num,den=self.meter
        # Capture the *currently selected* SF2/program BEFORE opening an
        # empty MIDI, which would otherwise reset the selector to piano 0.
        choice=(self.tab.roll_instrument.currentData()
                if hasattr(self.tab,"roll_instrument") else None)
        if not isinstance(choice,tuple) or len(choice)!=2:
            choice=(0,0)  # FluidR3 GM Acoustic Grand
        bank,program=map(int,choice)
        channel=9 if bank==128 else 0
        item=self._add_roll("Grabación nueva", "")
        path=self._backing(item)
        midi=mido.MidiFile(type=1,ticks_per_beat=(
            self.editor.ticks_per_beat if self.editor.midi else 480))
        tr=mido.MidiTrack()
        tr.extend([
           mido.MetaMessage("track_name",name=f"Rollo {item['number']}"),
           mido.MetaMessage("time_signature",numerator=num,denominator=den),
           mido.MetaMessage("set_tempo",tempo=mido.bpm2tempo(bpm))])
        if bank not in (0,128):
            tr.extend((
                mido.Message("control_change",channel=channel,control=0,
                             value=min(127,bank//128)),
                mido.Message("control_change",channel=channel,control=32,
                             value=bank%128)))
        tr.append(mido.Message("program_change",channel=channel,
                               program=program))
        tr.append(mido.MetaMessage("end_of_track"))
        midi.tracks.append(tr)
        try:midi.save(str(path))
        except (OSError,ValueError) as exc:
            self.rolls.remove(item);self._manifest()
            self._show_display("No se pudo crear el rollo: "+str(exc)[:30])
            return False
        return self.switch_roll(item["number"])

    def switch_roll(self,number):
        item=self._find_roll(number)
        if item is None:return False
        if number==self.active_roll and self.editor.current_path and (
            Path(self.editor.current_path).resolve()==self._backing(item)):
            self._refresh_roll_buttons();return True
        if self.phase!="idle":self.stop_recording()
        if self.active_roll is not None and number!=self.active_roll:
            if not self._save_active():return False
        path=self._backing(item)
        if not path.is_file():
            QMessageBox.warning(self.editor,"Rollo inexistente",str(path))
            return False
        # This is an explicit, non-destructive roll switch; all working
        # copies were saved first, so suppress a redundant discard dialog.
        self._roll_switch=True
        old_dirty=self.editor.dirty
        self.editor.dirty=False
        try:
            if not self.editor.open_midi(path):
                self.editor.dirty=old_dirty
                return False
        finally:self._roll_switch=False
        self.active_roll=number
        self.meter=meter_from_editor(self.editor)
        self._restore_roll_soundfont(item)
        self._refresh_roll_buttons()
        self._show_display(f"Rollo {number} · {item['name'][:22]}")
        return True

    def _restore_roll_soundfont(self,item):
        target=item.get("sf2") or ""
        combo=getattr(self.tab,"roll_sf2",None)
        if not target or combo is None or not Path(target).is_file():
            return
        pos=combo.findData(target)
        if pos<0:
            combo.addItem(Path(target).stem,target)
            pos=combo.findData(target)
        combo.setCurrentIndex(pos)
        self.tab._sync_roll_selected_track()

    def remember_soundfont(self,path):
        item=self._find_roll(self.active_roll)
        if item is None:return
        if item.get("sf2","")!=str(path):
            item["sf2"]=str(path)
            self._manifest()

    def delete_menu(self,number,button,pos):
        menu=QMenu(button)
        menu.addAction(
           f"Eliminar rollo {number}…",
           lambda:self.delete_roll(number))
        menu.exec(button.mapToGlobal(pos))

    def delete_roll(self,number):
        item=self._find_roll(number)
        if item is None:return False
        answer=QMessageBox.question(
           self.editor,"Eliminar rollo",
           f"¿Eliminar definitivamente el rollo {number} ({item['name']})?\n"
           "No se eliminará el archivo MIDI original ni ningún otro rollo.",
           QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
        if answer!=QMessageBox.Yes:return False
        if self.phase!="idle":self.stop_recording()
        if number!=self.active_roll and not self._save_active():return False
        was_active=number==self.active_roll
        self.rolls.remove(item)
        self._manifest()
        path=self._backing(item)
        try:path.unlink(missing_ok=True)
        except OSError:pass
        if was_active:
            self.active_roll=None
            if self.rolls:
                self.switch_roll(self.rolls[-1]["number"])
            else:
                self.new_roll()
        self._refresh_roll_buttons()
        return True

    def toggle_record(self):
        if self.phase!="idle":
            self.stop_recording()
            return
        if self.editor.midi is None:
            if not self.new_roll():
                self.rec.setChecked(False);return
        self.refresh_input()
        if self._port is None:
            self.rec.setChecked(False)
            self._show_display("Sin teclado MIDI. Clic derecho REC → Entrada MIDI")
            return
        # The recorder owns the timeline; stop any existing playback first.
        self.editor.preview_stop()
        self._prepare_recording_view()
        self._saved_undo=False
        self.note_count=0
        self.pending.clear()
        self._start_clock=time.monotonic()
        self._record_clock=self._start_clock+self.count_in*self.bar_seconds()
        self._next_beat=0
        self.phase="count"
        self.rec.setChecked(True)
        if self.count_in==0:self._begin_record()
        self._show_display()

    def _prepare_recording_view(self):
        """Always start a usable 4-8 bar edit view, not a tiny fit-all."""
        e=self.editor
        e._fit_entire_midi=False
        e._fit_view_locked=False
        e._resume_follow_on_play()
        usable=max(250,e.view.viewport().width()-110)
        scale=max(32.,min(62.,usable/18.))
        if e.beat_px<28:
            e.set_beat_zoom(scale,redraw=False)
        e._live_seek_tick=0
        e.redraw()
        e.view.horizontalScrollBar().setValue(0)
        e.update_playhead()

    def _advance_record_cursor(self,when=None):
        """Drive playhead and scrolling by monotonic time without notes."""
        if self.phase!="record":return
        e=self.editor
        tick=self._event_tick(time.monotonic() if when is None else when)
        e._live_seek_tick=tick
        # Grow the editable scene before the cursor reaches the right edge;
        # redraw only every several bars, not every 15 ms.
        scene_x=e.tick_x(tick)
        if scene_x+e.view.viewport().width()*.7>e.scene.sceneRect().right():
            # Extending sceneRect does NOT reconstruct notes and re-emit
            # notesChanged; the 60Hz editor timer owns playhead paint.
            from PySide6.QtCore import QRectF
            old=e.scene.sceneRect()
            e.scene.setSceneRect(QRectF(old.left(),old.top(),
                max(old.width(),scene_x+e.view.viewport().width()*1.6),
                old.height()))
            e.view.setSceneRect(e.scene.sceneRect())

    def _begin_record(self):
        self.phase="record"
        self._next_beat=max(self._next_beat,self.count_in*self.meter[0])
        self._advance_record_cursor()
        self._show_display("Grabación MIDI activa")

    def _event_tick(self,when):
        return max(0,round((when-self._record_clock)*self.bpm()
                           *self.editor.ticks_per_beat/60))

    def _begin_undo(self):
        if not self._saved_undo:
            self.editor.snapshot()
            self._saved_undo=True

    def receive(self,msg,when):
        # Delivered from RtMidi's native callback to the GUI thread.
        # Do not lose notes landing inside the last 15 ms of the count-in
        # while the visual Qt timer is still awaiting its next frame.
        if self.phase=="count" and when>=self._record_clock:
            self._begin_record()
        typ=msg.type
        if typ=="note_on" and msg.velocity>0:
            self.pressed[(msg.channel,msg.note)]=when
            self.last_note=note_name(msg.note)
        elif typ=="note_off" or (typ=="note_on" and msg.velocity==0):
            self.pressed.pop((msg.channel,msg.note),None)
        if self.phase=="record" and when>=self._record_clock:
            tick=self._event_tick(when)
            track=self.editor.tracks[self.editor.track_index]
            # New single-track rolls have one selected program/channel.
            # Incoming keyboard channel is only a transport detail.
            roll=self._find_roll(self.active_roll)
            dedicated=(roll is not None and not roll.get("source") and
                       len(self.editor.tracks)==1)
            ch=(track.get("channels",[msg.channel])[0]
                if dedicated and track.get("channels") else msg.channel)
            if typ=="note_on" and msg.velocity>0:
                self.pending.setdefault((msg.channel,msg.note),[]).append(
                    (tick,int(msg.velocity)))
            elif typ=="note_off" or (typ=="note_on" and msg.velocity==0):
                queue=self.pending.get((msg.channel,msg.note),[])
                if queue:
                    started,vel=queue.pop(0)
                    self._begin_undo()
                    track["notes"].append({
                        "start":started,"end":max(started+1,tick),
                        "pitch":msg.note,"velocity":vel,"channel":ch})
                    track["channels"]=sorted(set(track.get("channels",()))
                                         |{ch})
                    self.note_count+=1
                    self._draw_recorded_note(track["notes"][-1],
                                              len(track["notes"])-1)
            elif typ in ("control_change","pitchwheel","aftertouch","polytouch",
                         "program_change"):
                self._begin_undo()
                track["other"].append((tick,msg.copy(
                    channel=ch,time=0) if dedicated and hasattr(msg,"channel")
                    else msg.copy(time=0)))
                if hasattr(msg,"channel"):
                    track["channels"]=sorted(set(track.get("channels",()))
                                         |{ch})
                self._queue_recorded_event_refresh()
        self._show_display()

    def _draw_recorded_note(self,note,index):
        """Append only the new NoteBox; full scene clears freeze the roll."""
        e=self.editor
        if not e.midi or e._playhead is None:
            e.redraw()
            return
        if (note["pitch"]<e._display_low or note["pitch"]>e._display_high):
            e.redraw()
            return
        from PySide6.QtCore import QRectF
        from piano_roll import NoteBox,NOTE_COLOR
        item=NoteBox(e,index,QRectF(
            e.tick_x(note["start"]),
            e.pitch_y(note["pitch"])+e.note_offset(),
            max(2.5,e.delta_x(note["end"]-note["start"])),
            e.note_height()),NOTE_COLOR)
        e.scene.addItem(item)
        e.dirty=True

    def _queue_recorded_event_refresh(self):
        # Continuous CC, pitchwheel and aftertouch can arrive hundreds
        # of times per second. Only refresh their visible event lane
        # occasionally, without resetting the musical clock.
        if not self._event_refresh_timer.isActive():
            self._event_refresh_timer.start(120)

    def _flush_recorded_events(self):
        if self.phase=="record":
            self.editor.redraw()

    def tick(self):
        if self.phase=="idle":
            return
        now=time.monotonic()
        unit=self.beat_seconds()
        beat=math.floor(max(0.,(now-self._start_clock)/unit)+1e-8)
        while self._next_beat<=beat:
            current=self._next_beat
            in_count=(current<self.count_in*self.meter[0])
            if in_count or self.use_metronome:
                self.beep(current%self.meter[0]==0)
            self._next_beat+=1
        if self.phase=="count" and now>=self._record_clock:
            self._begin_record()
        if self.phase=="record":
            # Time-critical cursor painting belongs to the editor's own
            # 16ms timer, not to a second competing 15ms UI update.
            self._advance_record_cursor(now)
            if now-getattr(self,"_last_rec_display",0.)>=.12:
                self._last_rec_display=now
                self._show_display()

    def stop_recording(self,*_,save=True):
        if self.phase=="idle":return False
        now=time.monotonic()
        was_recording=self.phase=="record"
        if was_recording and self.pending:
            tick=self._event_tick(now)
            track=self.editor.tracks[self.editor.track_index]
            roll=self._find_roll(self.active_roll)
            dedicated=(roll is not None and not roll.get("source") and
                       len(self.editor.tracks)==1)
            destination_ch=(track["channels"][0]
                if dedicated and track.get("channels") else None)
            for (ch,pitch),entries in list(self.pending.items()):
                for started,vel in entries:
                    self._begin_undo()
                    track["notes"].append({
                        "start":started,"end":max(started+1,tick),
                        "pitch":pitch,"velocity":vel,
                        "channel":ch if destination_ch is None else destination_ch})
                    self.note_count+=1
        self.pending.clear()
        self._event_refresh_timer.stop()
        self.phase="idle"
        self.rec.setChecked(False)
        if self._saved_undo:
            self.editor.tracks[self.editor.track_index]["notes"].sort(
               key=lambda n:(n["start"],n["pitch"],n["end"]))
            self.editor.tracks[self.editor.track_index]["other"].sort(
               key=lambda it:it[0])
            self.editor.redraw()
            if save and not self._save_active():
                self._show_display("REC detenido · comprueba la escritura")
                return True
        # REC ends like the main Stop control: next Play starts at bar 1,
        # not at the silent end of the newly recorded timeline.
        self.editor._live_seek_tick=0
        self.editor.view.horizontalScrollBar().setValue(0)
        self.editor.update_playhead()
        self._show_display(
           f"Grabación terminada · {self.note_count} notas · Rollo {self.active_roll}")
        return True

    def close(self):
        self._startup_scan_closed=True
        self._startup_scan_serial+=1
        # El proyecto ya ha confirmado si hay que guardar o descartar.
        # No reescribir el MIDI temporal DESPUÉS del rollback de proyecto.
        discard=getattr(self.tab.main,"_exit_decision",None)=="discard"
        if self.phase!="idle":self.stop_recording(save=not discard)
        if not discard:
            self._save_active()
        if self._port is not None:
            self._port.close()
            self._port=None
        self.clock.stop()
        thread=getattr(self,"_metronome_thread",None)
        if thread is not None and thread.isRunning():
            self.metronome_tick.disconnect(self._metronome_audio.trigger)
            QMetaObject.invokeMethod(self._metronome_audio,"shutdown",
                                     Qt.BlockingQueuedConnection)
            thread.quit()
            thread.wait(2000)
        self._cache.cleanup()
