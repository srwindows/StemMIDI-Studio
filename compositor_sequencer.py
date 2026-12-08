"""Secuenciador MIDI de pasos del Compositor: no incluye piano roll ni mezclador.

Crea o revisa patrones de notas/percusiones, los inserta en el arreglo existente
y delega reproducción y exportación a la canalización de StemMIDI.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from uuid import uuid4
from collections import Counter
import secrets
import json
import os
import tempfile
from datetime import datetime

import mido
from PySide6.QtCore import Qt, QSignalBlocker, QTimer
from compositor_pattern_audio import PatternAudioPlayer
from compositor_pattern_loop_bar import PatternLoopBar
from PySide6.QtGui import QColor,QKeySequence,QShortcut
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QSpinBox, QApplication,
    QCheckBox,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView, QSlider,
    QMessageBox, QAbstractItemView,
)

DRUMS = [("Bombo",36),("Caja",38),("Charles cerrado",42),
         ("Charles abierto",46),("Tom",45),("Palmas",39),
         ("Crash",49),("Ride",51),("Conga",63),("Maracas",70),
         ("Cencerro",56),("Claves",75)]
GM_DRUM_NAMES={
 35:"Bombo acústico",36:"Bombo",37:"Aro/cross-stick",38:"Caja",
 39:"Palmas",40:"Caja eléctrica",41:"Tom suelo grave",42:"Charles cerrado",
 43:"Tom suelo agudo",44:"Charles pedal",45:"Tom grave",46:"Charles abierto",
 47:"Tom medio grave",48:"Tom medio agudo",49:"Crash 1",50:"Tom agudo",
 51:"Ride 1",52:"Crash chino",53:"Campana ride",54:"Pandereta",
 55:"Splash",56:"Cencerro",57:"Crash 2",58:"Vibraslap",
 59:"Ride 2",60:"Bongo agudo",61:"Bongo grave",62:"Conga aguda sorda",
 63:"Conga aguda",64:"Conga grave",65:"Timbal agudo",66:"Timbal grave",
 67:"Agogó agudo",68:"Agogó grave",69:"Cabasa",70:"Maracas",
 71:"Silbato agudo",72:"Silbato grave",73:"Güiro corto",74:"Güiro largo",
 75:"Claves",76:"Woodblock agudo",77:"Woodblock grave",78:"Cuica sorda",
 79:"Cuica aguda",80:"Triángulo cerrado",81:"Triángulo abierto"
}
def drum_name(pitch):
    return GM_DRUM_NAMES.get(int(pitch),"Percusión GM "+str(pitch))
MELODY = [("Do4",60),("Re4",62),("Mi4",64),("Fa4",65),
          ("Sol4",67),("La4",69),("Si4",71),("Do5",72)]
STEPS = (16,32,64)
TICKS = 480
PER_STEP = TICKS//4


def make_midi(path, *, mode, bpm, program, notes, matrix, steps):
    """Convertir una cuadrícula de 1/16 a SMF tipo 0 con final de patrón fijo."""
    if mode not in ("Batería","Melodía") or steps not in STEPS:
        raise ValueError("Modo o longitud de patrón desconocidos")
    if not 1<=len(notes)<=64 or len(notes)!=len(matrix):
        raise ValueError("Las notas e instrumentos del patrón no coinciden")
    if any(len(row)!=steps for row in matrix):
        raise ValueError("El patrón no tiene el número de pasos seleccionado")
    mid=mido.MidiFile(type=0,ticks_per_beat=TICKS)
    track=mido.MidiTrack()
    mid.tracks.append(track)
    track.append(mido.MetaMessage("set_tempo",tempo=mido.bpm2tempo(bpm),time=0))
    channel=9 if mode=="Batería" else 0
    if channel!=9:
        track.append(mido.Message("program_change",program=program,channel=channel,time=0))
    events=[]
    for lane,pitch in enumerate(notes):
        for step,velocity in enumerate(matrix[lane]):
            if not velocity:continue
            start=step*PER_STEP
            # Se mantiene un pequeño espacio entre notas del mismo tono.
            end=min((step+1)*PER_STEP-5,steps*PER_STEP)
            events.append((start,1,int(pitch),int(velocity)))
            events.append((end,0,int(pitch),0))
    events.sort(key=lambda e:(e[0],e[1],e[2]))
    now=0
    for tick,on,pitch,velocity in events:
        track.append(mido.Message("note_on" if on else "note_off",
                    channel=channel,note=pitch,velocity=velocity,time=tick-now))
        now=tick
    track.append(mido.MetaMessage("end_of_track",time=steps*PER_STEP-now))
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".mid.part")
    mid.save(str(tmp))
    os.replace(tmp,path)


class StepSequencer(QWidget):
    def __init__(self, composer):
        super().__init__(composer)
        self.composer=composer
        self.editing_clip_id=None
        self.notes=[pitch for _,pitch in DRUMS]
        self.matrix=[[0]*16 for _ in self.notes]
        self._drum_ai_model=None
        self._drum_ai_styles=[]
        self._loading=False
        self._undo_states=[]
        self._redo_states=[]
        self._restoring_history=False
        self._pattern_job=None
        self._pattern_temp=tempfile.TemporaryDirectory(prefix="StemMIDI_pattern_preview_")
        self._pattern_player=PatternAudioPlayer()
        self._preview_requested=False
        self._last_pattern_preview=None
        self._loop_ticker=QTimer(self)
        self._loop_ticker.setInterval(33)
        self._loop_ticker.timeout.connect(self._tick_pattern)
        self._loop_ticker.start()
        self.setWindowTitle("StemMIDI · Secuenciador de pasos")
        self.setMinimumSize(0,0)
        self.setSizePolicy(__import__("PySide6").QtWidgets.QSizePolicy.Expanding,
                           __import__("PySide6").QtWidgets.QSizePolicy.Expanding)
        self.setStyleSheet("""
          StepSequencer{background:#08182e;color:#dbfaff;}
          StepSequencer QLabel{color:#c5eafa;}
          StepSequencer QCheckBox{color:#d4abfa;spacing:4px;font-weight:700;}
          StepSequencer QTableWidget{
            background:#08162d;color:#f0faff;border:1px solid #2872a8;
            gridline-color:#28537a;selection-background-color:#155c95;}
          StepSequencer QHeaderView::section,
          StepSequencer QTableCornerButton::section{
            background:#15365a;color:#bff6ff;
            padding:3px;border:1px solid #2773a1;}
          StepSequencer QComboBox,StepSequencer QSpinBox{
            background:#122a50;color:#f0ffff;
            border:1px solid #37b8e9;border-radius:4px;padding:3px;}
          StepSequencer QPushButton{
            background:#153c65;color:#e8f9ff;
            border:1px solid #3cbff0;border-radius:4px;padding:4px 7px;
            font-weight:700;}
          StepSequencer QPushButton:hover{
            background:#235a8a;border:1px solid #ac86ff;}
          StepSequencer QPushButton:disabled{
            color:#688da6;border-color:#284d66;}
          StepSequencer QPushButton#seqAdd{
            background:#11688d;color:#f0ffff;
            border:1px solid #55ffce;font-weight:800;}
        """)
        root=QVBoxLayout(self)
        root.setContentsMargins(9,8,9,7)
        root.setSpacing(5)
        toolbar=QHBoxLayout();toolbar.setSpacing(5)
        title=QLabel("03 · SECUENCIADOR MIDI")
        title.setStyleSheet("font-size:14px;font-weight:800;color:#7deaff")
        toolbar.addWidget(title)
        toolbar.addStretch(1)
        self.undo_btn=QPushButton("↶ Deshacer",self)
        self.undo_btn.setObjectName("patternUndo")
        self.undo_btn.setFixedWidth(101)
        self.undo_btn.setToolTip("Deshacer edición del patrón (⌘Z)")
        self.undo_btn.clicked.connect(self.undo)
        toolbar.addWidget(self.undo_btn)
        self.redo_btn=QPushButton("↷ Rehacer",self)
        self.redo_btn.setObjectName("patternRedo")
        self.redo_btn.setFixedWidth(101)
        self.redo_btn.setToolTip("Rehacer edición del patrón (⌘⇧Z)")
        self.redo_btn.clicked.connect(self.redo)
        toolbar.addWidget(self.redo_btn)
        root.addLayout(toolbar)
        for sequence,handler in ((QKeySequence.Undo,self.undo),
                                  (QKeySequence.Redo,self.redo)):
            shortcut=QShortcut(sequence,self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(handler)
        self._update_history()
        # Dos filas compactas: en módulo paralelo de ~300px todos los
        # selectores permanecen legibles y no se superponen.
        options=QVBoxLayout()
        options.setSpacing(2)
        root.addLayout(options)
        row_a=QHBoxLayout();row_a.setSpacing(3)
        options.addLayout(row_a)
        row_a.addWidget(QLabel("Tipo"))
        self.mode=QComboBox()
        self.mode.addItems(["Batería","Melodía"])
        self.mode.currentTextChanged.connect(self._mode_changed)
        self.mode.setMinimumWidth(82)
        row_a.addWidget(self.mode,0)
        row_a.addWidget(QLabel("Pasos"))
        self.length=QComboBox()
        for length in STEPS:self.length.addItem(str(length),length)
        self.length.currentIndexChanged.connect(self._resize_steps)
        self.length.setFixedWidth(53)
        row_a.addWidget(self.length)
        row_a.addStretch(1)
        row_b=QHBoxLayout();row_b.setSpacing(3)
        options.addLayout(row_b)
        row_b.addWidget(QLabel("GM"))
        self.program=QSpinBox()
        self.program.setRange(1,128)
        self.program.setValue(1)
        self.program.setFixedWidth(52)
        self.program.setEnabled(False)
        row_b.addWidget(self.program)
        row_b.addWidget(QLabel("Vel."))
        self.velocity=QSlider(Qt.Horizontal)
        self.velocity.setRange(1,127)
        self.velocity.setValue(96)
        self.velocity.setMaximumWidth(205)
        row_b.addWidget(self.velocity,0)
        self.velocity_label=QLabel("96")
        self.velocity.valueChanged.connect(
            lambda value:self.velocity_label.setText(str(value)))
        row_b.addWidget(self.velocity_label)
        row_b.addStretch(1)
        destination_row=QHBoxLayout()
        destination_row.setSpacing(4)
        options.addLayout(destination_row)
        destination_row.addWidget(QLabel("Pista MIDI destino"))
        self.destination=QComboBox()
        self.destination.setMinimumWidth(150)
        self.destination.setToolTip("Selecciona la pista MIDI que recibirá el nuevo patrón")
        self.destination.currentIndexChanged.connect(self._destination_changed)
        self.destination.setMaximumWidth(250)
        destination_row.addWidget(self.destination,0)
        destination_row.addStretch(1)
        self._build_drum_ai_row(options)
        self.bpm_label=QLabel(
            f"{composer.session.state['bpm']} BPM · cuadrícula 1/16")
        self.bpm_label.setToolTip("BPM del proyecto; cuadrícula MIDI 1/16")
        self.bpm_label.setVisible(False)
        help_text=QLabel("Clic = nota · Mayús = acento")
        help_text.setStyleSheet("color:#9cbed1")
        root.addWidget(help_text)
        self.table=QTableWidget(8,17)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.verticalHeader().setVisible(True)
        self.table.verticalHeader().setFixedWidth(74)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(23)
        self.table.setColumnWidth(0,75)
        self.table.cellClicked.connect(self._cell_clicked)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._clear_step_at)
        self.loop_bar=PatternLoopBar(self)
        self.loop_bar.boundsChanged.connect(self._loop_bounds_changed)
        root.addWidget(self.loop_bar,0)
        root.addWidget(self.table,1)
        self._rebuild()
        # Herramientas de sección musical: sobre el transporte, sin botones
        # sueltos debajo. Las secciones generan variaciones MIDI reales.
        section_line=QHBoxLayout();section_line.setSpacing(5)
        root.addLayout(section_line)
        section_line.addWidget(QLabel("Sección"))
        self.section=QComboBox(self)
        self.section.setObjectName("patternSectionType")
        self.section.setFixedWidth(120)
        for item in ("Normal","Intro","Estrofa","Estribillo",
                     "Puente","Variación","Salida"):
            self.section.addItem(item,item)
        section_line.addWidget(self.section)
        section_line.addWidget(QLabel("Generar"))
        self.section_buttons={}
        for label in ("Intro","Puente","Variación","Salida"):
            control=QPushButton(label,self)
            control.setObjectName("sectionGenerate"+label)
            control.setMaximumWidth(95)
            control.setToolTip("Generar sección "+label+
                " con el motor elegido y el estilo seleccionado")
            control.clicked.connect(
                lambda checked=False,part=label:self.generate_section(part))
            section_line.addWidget(control)
            self.section_buttons[label]=control
        section_line.addStretch(1)
        # Una única barra de operaciones alineada por función.
        action_line=QHBoxLayout();action_line.setSpacing(5)
        root.addLayout(action_line)
        self.new_btn=QPushButton("Nuevo",self)
        self.new_btn.setFixedWidth(75)
        self.new_btn.clicked.connect(self.new_pattern)
        action_line.addWidget(self.new_btn)
        self.clear_btn=QPushButton("Limpiar",self)
        self.clear_btn.setFixedWidth(80)
        self.clear_btn.clicked.connect(self.clear)
        action_line.addWidget(self.clear_btn)
        self.edit_btn=QPushButton("Editar clip",self)
        self.edit_btn.setFixedWidth(97)
        self.edit_btn.clicked.connect(self.load_selected)
        action_line.addWidget(self.edit_btn)
        self.save_btn=QPushButton("＋ Añadir a pista",self)
        self.save_btn.setObjectName("seqAdd")
        self.save_btn.setMinimumWidth(130)
        self.save_btn.setToolTip("Añadir el patrón como clip MIDI nuevo")
        self.save_btn.clicked.connect(self.commit)
        action_line.addWidget(self.save_btn)
        self.update_btn=QPushButton("Actualizar",self)
        self.update_btn.setToolTip("Guardar cambios en el clip MIDI abierto")
        self.update_btn.setEnabled(False)
        self.update_btn.setFixedWidth(103)
        self.update_btn.clicked.connect(
            lambda:self.commit(update_existing=True))
        action_line.addWidget(self.update_btn)
        action_line.addStretch(1)
        self.pattern_export=QPushButton("Exportar…",self)
        self.pattern_export.setObjectName("seqAdd")
        self.pattern_export.setMinimumWidth(101)
        self.pattern_export.clicked.connect(self.export_pattern)
        self.pattern_export.setToolTip(
            "Exportar a MIDI o audio con nombre y carpeta elegidos")
        action_line.addWidget(self.pattern_export)
        from pattern_neon_transport import PatternNeonTransport
        self.transport=PatternNeonTransport(self)
        self.transport.setObjectName("patternProfessionalTransport")
        root.addWidget(self.transport,0)
        self.audition_btn=self.transport.play
        self.audition_stop=self.transport.stop
        self.audition_loop=self.transport.loop
        self.loop_description=QLabel("A 1 · B 16",self)
        self.loop_description.setVisible(False)
        self.audition_btn.clicked.connect(self.preview_pattern)
        self.audition_stop.clicked.connect(self.stop_pattern)
        self.audition_loop.toggled.connect(self._pattern_player.set_repeat)
        self.transport.pause.clicked.connect(self._toggle_pause)
        self.transport.begin.clicked.connect(
            lambda:self._seek_preview(self.loop_bar.begin))
        self.transport.finish.clicked.connect(
            lambda:self._seek_preview(max(self.loop_bar.begin,
                                         self.loop_bar.end-0.001)))
        self.transport.seek.sliderReleased.connect(self._scrub_preview)
        self.status=QLabel("Preparado para secuenciar. Selecciona los pasos.")
        self.status.setObjectName("patternStatus")
        self.status.setStyleSheet("color:#7fe7ed;font-size:11px")
        root.addWidget(self.status)
        self.refresh_destinations(prefer_selected=True)
        self.load_selected(silent=True)

    def _history_snapshot(self):
        return (getattr(self,"_stable_mode",self.mode.currentText()),
                getattr(self,"_stable_steps",self.length.currentData()),
                self.program.value(),tuple(self.notes),
                tuple(tuple(row) for row in self.matrix),
                self.editing_clip_id)

    def _checkpoint(self):
        if self._loading or self._restoring_history:return
        state=self._history_snapshot()
        if not self._undo_states or self._undo_states[-1]!=state:
            self._undo_states.append(state)
            self._undo_states=self._undo_states[-60:]
        self._redo_states.clear()
        self._update_history()

    def _restore_history(self,state):
        mode,length,program,notes,matrix,clip=state
        self.stop_pattern()
        self._restoring_history=True
        self._loading=True
        try:
            with QSignalBlocker(self.mode),QSignalBlocker(self.length):
                self.mode.setCurrentText(mode)
                self.length.setCurrentIndex(self.length.findData(length))
            self.program.setValue(program)
            self.program.setEnabled(mode=="Melodía")
            self.notes=list(notes)
            self.matrix=[list(row) for row in matrix]
            self.editing_clip_id=clip
            self._set_drum_ai_enabled(mode=="Batería")
        finally:
            self._loading=False
            self._restoring_history=False
        self._rebuild()
        self._destination_changed()

    def _update_history(self):
        if hasattr(self,"undo_btn"):
            self.undo_btn.setEnabled(bool(self._undo_states))
            self.redo_btn.setEnabled(bool(self._redo_states))

    def undo(self):
        if not self._undo_states:return
        self._redo_states.append(self._history_snapshot())
        self._restore_history(self._undo_states.pop())
        self._update_history()
        self.status.setText("Deshecha la última edición del patrón")

    def redo(self):
        if not self._redo_states:return
        self._undo_states.append(self._history_snapshot())
        self._restore_history(self._redo_states.pop())
        self._update_history()
        self.status.setText("Rehecha la última edición del patrón")

    def _toggle_pause(self):
        if not self._pattern_player.playing:
            self.preview_pattern()
        elif self._pattern_player.paused:
            self._pattern_player.resume()
        else:
            self._pattern_player.pause()

    def _seek_preview(self,step):
        self._pattern_player.seek_step(step)
        self.transport.tick(self._pattern_player,
            self.composer.session.state["bpm"],
            self.loop_bar.begin,self.loop_bar.end)

    def _scrub_preview(self):
        step=self.loop_bar.begin+(
            (self.loop_bar.end-self.loop_bar.begin)*
            self.transport.seek.value()/1000.)
        self._seek_preview(step)

    def generate_section(self,section):
        self.section.setCurrentText(section)
        return self.generate_trained_drums()

    def _build_drum_ai_row(self,parent_layout):
        """Selector junto a cada etiqueta: motor idéntico al Piano Roll."""
        from drum_ai_generator import load_model,available_styles,training_summary
        from PySide6.QtWidgets import QCompleter
        ai_one=QHBoxLayout()
        ai_one.setSpacing(4)
        parent_layout.addLayout(ai_one)
        heading=QLabel("BATERÍA IA")
        heading.setStyleSheet("color:#86dfeb;font-weight:800")
        heading.setFixedWidth(107)
        ai_one.addWidget(heading,0)
        ai_one.addSpacing(8)
        style_title=QLabel("Estilo",self)
        style_title.setFixedWidth(36)
        ai_one.addWidget(style_title,0)
        self.drum_style=QComboBox(self)
        self.drum_style.setFixedWidth(145)
        self.drum_style.setMaxVisibleItems(25)
        ai_one.addWidget(self.drum_style,0)
        ai_one.addSpacing(4)
        preset_title=QLabel("Preset",self)
        preset_title.setFixedWidth(41)
        ai_one.addWidget(preset_title,0)
        self.drum_preset=QComboBox(self)
        self.drum_preset.setMinimumWidth(150)
        self.drum_preset.setMaximumWidth(270)
        self.drum_preset.setMaxVisibleItems(16)
        self.drum_preset.setEditable(True)
        self.drum_preset.setInsertPolicy(QComboBox.NoInsert)
        completer=self.drum_preset.completer()
        if completer is not None:
            completer.setCaseSensitivity(Qt.CaseInsensitive)
            completer.setFilterMode(Qt.MatchContains)
            completer.setCompletionMode(QCompleter.PopupCompletion)
        self.drum_preset.setToolTip(
            "Perfiles aprendidos: escribe parte del nombre para buscar")
        ai_one.addWidget(self.drum_preset,0)
        ai_one.addStretch(1)
        ai_two=QHBoxLayout()
        ai_two.setSpacing(4)
        parent_layout.addLayout(ai_two)
        ai_two.addWidget(QLabel("Motor"))
        self.drum_engine=QComboBox(self)
        self.drum_engine.setObjectName("composerDrumEngine")
        self.drum_engine.setFixedWidth(158)
        self.drum_engine.addItem("Clásico · estable","classic")
        from neural_drum_engine import available
        if available():
            self.drum_engine.addItem("Neuronal · experimental","neural")
        self.drum_engine.setToolTip(
            "Clásico: reglas y motivos GM estadísticos. "
            "Neuronal: modelo 119 KB que aprende variaciones entre compases. "
            "Estilos con menos de 30 compases de entrenamiento usan Clásico.")
        ai_two.addWidget(self.drum_engine)
        ai_two.addWidget(QLabel("Variación"))
        self.drum_variation=QSlider(Qt.Horizontal,self)
        self.drum_variation.setRange(0,100)
        self.drum_variation.setValue(30)
        self.drum_variation.setMaximumWidth(165)
        ai_two.addWidget(self.drum_variation,0)
        self.drum_variation_value=QLabel("30 %")
        self.drum_variation_value.setFixedWidth(36)
        self.drum_variation.valueChanged.connect(
            lambda v:self.drum_variation_value.setText(f"{v} %"))
        ai_two.addWidget(self.drum_variation_value)
        self.generate_drums_btn=QPushButton("Generar batería IA",self)
        self.generate_drums_btn.setObjectName("seqAdd")
        self.generate_drums_btn.setFixedWidth(158)
        self.generate_drums_btn.setToolTip(
            "Generar un patrón musical del motor del Piano Roll. "
            "No inserta clips hasta pulsar Añadir a pista MIDI.")
        self.generate_drums_btn.clicked.connect(self.generate_trained_drums)
        ai_two.addWidget(self.generate_drums_btn)
        self.drum_model_label=QLabel("Leyendo modelo…")
        self.drum_model_label.setStyleSheet("color:#91c7d9")
        self.drum_model_label.setToolTip("Número de presets y archivos de validación")
        ai_two.addWidget(self.drum_model_label,0)
        ai_two.addStretch(1)
        try:
            self._drum_ai_model=load_model()
            self._drum_ai_styles=available_styles(self._drum_ai_model)
            for style in self._drum_ai_styles:
                self.drum_style.addItem(style,style)
            self.drum_style.currentIndexChanged.connect(
                self._refresh_trained_presets)
            index=self.drum_style.findData("Rock")
            self.drum_style.setCurrentIndex(max(0,index))
            self._refresh_trained_presets()
            info=self._drum_ai_model["training"]
            self.drum_model_label.setText(
                f"{info['files_train']} presets · "
                f"{info['files_heldout']} val.")
            self.drum_model_label.setToolTip(training_summary(
                self._drum_ai_model))
        except (OSError,ValueError,KeyError) as exc:
            self.generate_drums_btn.setEnabled(False)
            self.drum_model_label.setText("IA no disponible")
            self.drum_model_label.setToolTip(str(exc))
        self._set_drum_ai_enabled(self.mode.currentText()=="Batería")

    def _set_drum_ai_enabled(self,enabled):
        for widget in (self.drum_style,self.drum_preset,
                       self.drum_variation,self.generate_drums_btn,
                       self.drum_engine):
            widget.setEnabled(enabled and self._drum_ai_model is not None)

    def _refresh_trained_presets(self,*_):
        if self._drum_ai_model is None:return
        from drum_ai_generator import available_patterns
        from drum_style_catalog import is_roland_aggregate
        style=self.drum_style.currentData()
        old=self.drum_preset.currentData()
        patterns=available_patterns(self._drum_ai_model,style)
        with QSignalBlocker(self.drum_preset):
            self.drum_preset.clear()
            self.drum_preset.addItem(
                "Perfil estadístico GM" if is_roland_aggregate(style)
                else "Aleatorio del estilo",None)
            for key,name in patterns:
                self.drum_preset.addItem(name,key)
            i=self.drum_preset.findData(old)
            if i>=0 and not is_roland_aggregate(style):
                self.drum_preset.setCurrentIndex(i)
            else:self.drum_preset.setCurrentIndex(0)
        self.drum_preset.setEnabled(
            self.mode.currentText()=="Batería" and
            not is_roland_aggregate(style))
        if hasattr(self,"status"):
            self.status.setText(
                f"IA · {style}: {len(patterns)} presets disponibles")

    def generate_trained_drums(self):
        """Mismo arranger y modelo que Piano Roll, proyección 16th-note."""
        if self._drum_ai_model is None:
            self.status.setText("No hay un modelo de batería cargado")
            return False
        if self.mode.currentText()!="Batería":
            self.status.setText("Selecciona Tipo: Batería para generar con IA")
            return False
        from drum_arranger_musical import generate_arrangement
        if self.drum_engine.currentData()=="neural":
            from neural_drum_engine import (
                generate_neural_arrangement as generate_arrangement)
        from genre_rhythm_trained import load as load_roland_priors
        length=int(self.length.currentData() or 16)
        style=self.drum_style.currentData()
        preset=self.drum_preset.currentData()
        variation=int(self.drum_variation.value())
        try:
            result=generate_arrangement(
                self._drum_ai_model,style,
                bars=length//16,ticks_per_beat=TICKS,start_tick=0,
                variation=variation,seed=secrets.randbits(32),
                pattern_id=preset,roland_profiles=load_roland_priors())
        except (KeyError,ValueError,TypeError) as exc:
            self.status.setText("IA no generada: "+str(exc)[:130])
            return False
        if not result:
            self.status.setText("IA no generó golpes en este estilo")
            return False
        from drum_section_engine import transform_notes
        result=transform_notes(result,section=self.section.currentText(),
            bars=length//16,ticks_per_beat=TICKS,start_tick=0,
            variation=variation,seed=secrets.randbits(32))
        if not result:
            self.status.setText("Sección sin golpes: usa otra semilla")
            return False
        # 35..81: guardamos TODAS las voces GM que produce, sin sustituir
        # p.ej. conga por tom ni perder ride, silbato o claves.
        hits=Counter(int(n["pitch"]) for n in result
                     if n.get("channel")==9 and 35<=int(n["pitch"])<=81)
        pitches=list(dict.fromkeys(
            [int(p) for _,p in DRUMS]+sorted(hits)))
        if len(pitches)>64:raise ValueError("Demasiadas voces GM")
        matrix=[[0]*length for _ in pitches]
        index={pitch:i for i,pitch in enumerate(pitches)}
        included=0
        for event in result:
            pitch=int(event["pitch"])
            if pitch not in index:continue
            step=int(round(float(event["start"])/PER_STEP))
            if 0<=step<length:
                row=index[pitch]
                matrix[row][step]=max(matrix[row][step],
                     max(1,min(127,int(event["velocity"]))))
                included+=1
        if not included:
            self.status.setText("Los golpes no coinciden con la cuadrícula")
            return False
        self._checkpoint()
        self.stop_pattern()
        self.notes=pitches
        self.matrix=matrix
        self.editing_clip_id=None
        self._rebuild()
        self._destination_changed()
        label=self.drum_engine.currentText()
        if self.drum_engine.currentData()=="neural":
            from neural_drum_engine import supported_style
            if not supported_style(self._drum_ai_model,style):
                label="Clásico · fallback (pocos datos de estilo)"
        self.status.setText(
            f"Motor {label} · {style} · {self.section.currentText()}: "
            f"{included} golpes, {length} pasos, {len(hits)} voces GM. "
            "Usa Preescucha o Añadir a pista.")
        return True

    def _pattern_snapshot(self):
        return {
            "mode":self.mode.currentText(),
            "bpm":int(self.composer.session.state["bpm"]),
            "program":self.program.value()-1,
            "notes":list(self.notes),
            "matrix":[list(row) for row in self.matrix],
            "steps":int(self.length.currentData() or 16),
        }

    def _pattern_can_run(self):
        if self._pattern_job is not None and self._pattern_job.isRunning():
            self.status.setText("Ya se está preparando un patrón; termina primero")
            return False
        if not any(any(row) for row in self.matrix):
            self.status.setText("Marca alguna nota antes de escuchar o exportar")
            return False
        return True

    def _loop_bounds_changed(self,begin,end):
        self.loop_description.setText(f"A {begin+1} · B {end}")
        if self._pattern_player.playing and self._last_pattern_preview:
            self._play_preview_file(self._last_pattern_preview)

    def _tick_pattern(self):
        if self._pattern_player.playing:
            self.loop_bar.set_progress(self._pattern_player.progress_step())
            self.transport.tick(self._pattern_player,
                self.composer.session.state["bpm"],
                self.loop_bar.begin,self.loop_bar.end)
        else:
            if self.loop_bar.current is not None:
                self.loop_bar.set_progress(None)
                if self._preview_requested:
                    self.status.setText("Preescucha completada")
                    self._preview_requested=False

    def _play_preview_file(self,path):
        # El propietario del audio debe ser único: parada del compositor,
        # nunca dos OutputStreams simultáneos en CoreAudio.
        try:
            self.composer.stop_play()
            self._pattern_player.play(
                path,bpm=self.composer.session.state["bpm"],
                begin=self.loop_bar.begin,end=self.loop_bar.end,
                repeat=self.audition_loop.isChecked())
            self.status.setText(
                f"▶ Patrón en bucle: {self.loop_bar.begin+1}–"
                f"{self.loop_bar.end} / {self.loop_bar.steps} pasos")
        except (ValueError,OSError,RuntimeError) as error:
            self._preview_requested=False
            self.status.setText("Preescucha: "+str(error)[:160])

    def stop_pattern(self):
        self._preview_requested=False
        self._pattern_player.stop()
        self.loop_bar.set_progress(None)
        self.transport.reset_displays()
        if not (self._pattern_job and self._pattern_job.isRunning()):
            self.status.setText("Preescucha detenida")

    def preview_pattern(self):
        if not self._pattern_can_run():
            return
        self.stop_pattern()
        self._preview_requested=True
        self._last_pattern_preview=None
        self._start_pattern_job(None)

    def export_pattern(self):
        if not self._pattern_can_run():
            return
        from compositor_pattern_export_dialog import PatternExportDialog
        home=(self.composer.session.project/"resultados"
              if self.composer.session.project else Path.home()/"Music")
        if not home.is_dir():
            if self.composer.session.project is not None:
                home.mkdir(parents=True,exist_ok=True)
            else:home=Path.home()
        default="Patron_"+datetime.now().strftime("%Y%m%d_%H%M%S")
        dialog=PatternExportDialog(folder=home,name=default,parent=self)
        if dialog.exec()!=dialog.Accepted:return
        self._start_pattern_job(dialog.target)

    def _start_pattern_job(self,target):
        from compositor_pattern_preview import PatternJob
        self.audition_btn.setEnabled(False)
        self.pattern_export.setEnabled(False)
        self.status.setText(
            "Sintetizando preescucha MIDI…" if target is None
            else "Exportando patrón a "+str(target.suffix).upper()+"…")
        self._pattern_job=PatternJob(
            self._pattern_snapshot(),
            target=target,
            preview_folder=self._pattern_temp.name,
            parent=self)
        self._pattern_job.done.connect(self._pattern_ready)
        self._pattern_job.finished.connect(self._pattern_finished)
        self._pattern_job.start()

    def _pattern_finished(self):
        self.audition_btn.setEnabled(True)
        self.pattern_export.setEnabled(True)

    def shutdown(self):
        """Detener audio y proceso externo antes de destruir la pestaña."""
        self._preview_requested=False
        self._pattern_player.stop()
        self._loop_ticker.stop()
        task=self._pattern_job
        if task is not None and task.isRunning():
            task.cancel()
            if not task.wait(4500):
                return False
        self._pattern_temp.cleanup()
        return True

    def _pattern_ready(self,path,error,is_preview):
        if error:
            self.status.setText("Error: "+error[:200])
            return
        if is_preview:
            if not self._preview_requested:
                return
            audio=Path(path)
            if not audio.is_file():
                self.status.setText("No se ha generado audio de preescucha")
                return
            self._last_pattern_preview=audio
            self._play_preview_file(audio)
        else:
            self.status.setText("Patrón exportado: "+Path(path).name)

    def refresh_destinations(self,prefer_selected=False):
        """Actualizar las pistas de destino sin perder las notas dibujadas."""
        previous=self.destination.currentData()
        selected=self.composer.selected_track()
        chosen=(selected["id"] if prefer_selected and selected is not None
                and selected["type"]=="midi" else previous)
        with QSignalBlocker(self.destination):
            self.destination.clear()
            for track in self.composer.session.state["tracks"]:
                if track["type"]=="midi":
                    self.destination.addItem(track["name"],track["id"])
            self.destination.addItem("＋ Nueva pista MIDI",None)
            index=self.destination.findData(chosen) if chosen else -1
            if index>=0:
                self.destination.setCurrentIndex(index)
            elif self.destination.count()>1:
                self.destination.setCurrentIndex(0)
            else:
                self.destination.setCurrentIndex(self.destination.count()-1)
        self._destination_changed()

    def _destination_changed(self,*_):
        """Nunca permitir que 'Actualizar' sobrescriba otro canal al cambiar destino."""
        valid=False
        if self.editing_clip_id:
            try:
                track,_=self.composer.session.clip(self.editing_clip_id)
                valid=(track["id"]==self.destination.currentData()
                       and track["type"]=="midi")
            except KeyError:
                self.editing_clip_id=None
        if hasattr(self,"update_btn"):
            self.update_btn.setEnabled(valid)

    def _mode_changed(self,mode):
        self.program.setEnabled(mode=="Melodía")
        if self._loading:return
        self._checkpoint()
        self.notes=[note for _,note in (DRUMS if mode=="Batería" else MELODY)]
        self.matrix=[[0]*(self.length.currentData() or 16)
                     for _ in self.notes]
        self._set_drum_ai_enabled(mode=="Batería")
        self._rebuild()

    def _resize_steps(self):
        if self._loading:return
        self._checkpoint()
        count=self.length.currentData() or 16
        self.matrix=[(row[:count]+[0]*count)[:count] for row in self.matrix]
        self._rebuild()

    def _rebuild(self):
        self._loading=True
        length=self.length.currentData() or 16
        self.loop_bar.set_steps(length)
        if hasattr(self,"transport"):self.transport.set_steps(length)
        if hasattr(self,"loop_description"):
            self.loop_description.setText(
                f"A {self.loop_bar.begin+1} · B {self.loop_bar.end}")
        self.table.setRowCount(len(self.notes))
        self.table.setColumnCount(length+1)
        self.table.setHorizontalHeaderLabels(["Nota"]+[str(x+1) for x in range(length)])
        self.table.horizontalHeader().setDefaultSectionSize(25)
        for col in range(length+1):
            self.table.setColumnWidth(col,49 if col==0 else 25)
        melodic=dict((p,name) for name,p in MELODY)
        for row,pitch_number in enumerate(self.notes):
            name=(drum_name(pitch_number) if self.mode.currentText()=="Batería"
                  else melodic.get(pitch_number,"Nota "+str(pitch_number)))
            self.table.setVerticalHeaderItem(row,QTableWidgetItem(name))
            pitch=QSpinBox(self.table)
            pitch.setRange(0,127)
            pitch.setValue(self.notes[row])
            pitch.setToolTip("Número de nota MIDI de esta fila")
            pitch.valueChanged.connect(lambda val,idx=row:self._note_changed(idx,val))
            self.table.setCellWidget(row,0,pitch)
            for step in range(length):
                cell=QTableWidgetItem()
                cell.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row,step+1,cell)
                self._paint_step(row,step)
        self._loading=False
        self._stable_mode=self.mode.currentText()
        self._stable_steps=self.length.currentData()

    def _paint_step(self,row,step):
        item=self.table.item(row,step+1)
        if item is None:return
        value=self.matrix[row][step]
        item.setText("●" if value else "·")
        item.setToolTip(f"Paso {step+1} · nota {self.notes[row]} · velocidad {value}")
        if value>=115:color="#a44bca"
        elif value:color="#168fba"
        else:color="#223749" if step%4==0 else "#152537"
        item.setBackground(QColor(color))
        item.setForeground(QColor("#ffffff" if value else "#557084"))

    def _note_changed(self,row,value):
        self.notes[row]=value
        item=self.table.verticalHeaderItem(row)
        if item is not None:
            item.setText(drum_name(value) if self.mode.currentText()=="Batería"
                         else "Nota "+str(value))

    def _cell_clicked(self,row,col):
        if col<1:return
        self._checkpoint()
        step=col-1
        old=self.matrix[row][step]
        self.matrix[row][step]=0 if old else (120 if QApplication.keyboardModifiers() & Qt.ShiftModifier else self.velocity.value())
        self._paint_step(row,step)

    def _clear_step_at(self,pos):
        index=self.table.indexAt(pos)
        if index.isValid() and index.column()>0:
            self._checkpoint()
            row,step=index.row(),index.column()-1
            self.matrix[row][step]=0
            self._paint_step(row,step)

    def clear(self):
        self._checkpoint()
        self.matrix=[[0]*(self.length.currentData() or 16) for _ in self.notes]
        self._rebuild()
        self.status.setText("Patrón vacío")

    def new_pattern(self):
        self._checkpoint()
        self.editing_clip_id=None
        self.update_btn.setEnabled(False)
        self.clear()
        self.status.setText("Nuevo patrón: se añadirá como otro clip")

    def load_selected(self,silent=False):
        clip_id=self.composer.selected_clip_id
        if not clip_id:
            if not silent:self.status.setText("Selecciona un clip de patrón MIDI para editar")
            return
        try:
            track,clip=self.composer.session.clip(clip_id)
        except KeyError:return
        ident=clip.get("step_pattern")
        if not ident or not isinstance(ident,str) or not ident.isalnum():
            if not silent:self.status.setText("Ese clip no procede del secuenciador de pasos")
            return
        file=self.composer.session.folder/"patrones"/(ident+".json")
        if not file.is_file():
            if not silent:self.status.setText("No se encuentra el patrón asociado")
            return
        data=json.loads(file.read_text(encoding="utf8"))
        length=data["steps"]
        if length not in STEPS:return
        if not silent:self._checkpoint()
        self._loading=True
        self.mode.setCurrentText(data["mode"])
        self.length.setCurrentIndex(STEPS.index(length))
        self.program.setValue(data.get("program",0)+1)
        self._loading=False
        self.program.setEnabled(data["mode"]=="Melodía")
        self.notes=list(data["notes"])
        self.matrix=[list(row) for row in data["matrix"]]
        self.editing_clip_id=clip_id
        self.refresh_destinations()
        index=self.destination.findData(track["id"])
        if index>=0:self.destination.setCurrentIndex(index)
        self._destination_changed()
        self._rebuild()
        self.status.setText("Editando patrón del clip seleccionado")

    def commit(self,update_existing=False):
        from compositor_session import probe
        session=self.composer.session
        if session.project is None:
            self.status.setText("Abre un proyecto antes de secuenciar")
            return
        if not any(any(row) for row in self.matrix):
            self.status.setText("Marca al menos un paso para crear el patrón")
            return
        if update_existing:
            if not self.editing_clip_id:
                self.status.setText("Selecciona un clip y pulsa Editar clip")
                return
            try:
                edited_track,_=session.clip(self.editing_clip_id)
            except KeyError:
                self.editing_clip_id=None
                self.update_btn.setEnabled(False)
                self.status.setText("Ese clip ya no existe")
                return
            if edited_track["id"]!=self.destination.currentData():
                self.status.setText("El clip editado pertenece a otra pista; usa Añadir a pista MIDI")
                return
        ident=uuid4().hex
        folder=session.folder/"patrones"
        folder.mkdir(parents=True,exist_ok=True)
        mode=self.mode.currentText()
        length=self.length.currentData()
        bpm=session.state["bpm"]
        midi_path=folder/(ident+".mid")
        json_path=folder/(ident+".json")
        try:
            make_midi(midi_path,mode=mode,bpm=bpm,
                      program=self.program.value()-1,notes=self.notes,
                      matrix=self.matrix,steps=length)
            data={"version":1,"mode":mode,"steps":length,"program":self.program.value()-1,
                  "notes":self.notes,"matrix":self.matrix}
            tmp=json_path.with_suffix(".json.part")
            tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
            os.replace(tmp,json_path)
            label=f"Patrón {mode} · {length} pasos"
            if update_existing:
                _,clip=session.clip(self.editing_clip_id)
                previous=deepcopy(session.state)
                clip["file"]=session._materialize(midi_path)
                duration=probe(midi_path)[1]
                clip["duration"]=duration
                clip["source_duration"]=duration
                clip["offset"]=0.
                clip["label"]=label
                clip["step_pattern"]=ident
                clip["fade_in"]=min(clip.get("fade_in",0.),duration)
                clip["fade_out"]=min(clip.get("fade_out",0.),duration)
                session.commit(previous)
                clip_id=self.editing_clip_id
            else:
                track_id=self.destination.currentData()
                if track_id:
                    track=session.track(track_id)
                    if track["type"]!="midi":
                        raise ValueError("La pista de destino no es MIDI")
                created_track_id,clip_id=session.add(midi_path,track_id=track_id,
                                       at_beat=self.composer.playhead_beat)
                track,clip=session.clip(clip_id)
                previous=deepcopy(session.state)
                if track_id is None:
                    track["name"]=f"Secuencia {mode}"
                clip["label"]=label
                clip["step_pattern"]=ident
                session.commit(previous)
            # Live low-latency playback and persisted arrangement must
            # update together. Rendering MIDI is prewarmed in background.
            target_track,_=session.clip(clip_id)
            self.composer.on_arrangement_edited([clip_id])
            # Mostrar la fila real que recibió el clip; no dejar otra seleccionada.
            row=next(i for i,t in enumerate(session.state["tracks"])
                     if t["id"]==target_track["id"])
            self.composer.track_table.selectRow(row)
            self.refresh_destinations(prefer_selected=True)
            self.composer.refresh_catalog(True)
            self.editing_clip_id=clip_id
            self._destination_changed()
            if hasattr(self.composer,"_keep_selected_clip_visible"):
                self.composer._keep_selected_clip_visible()
            operation="actualizado" if update_existing else "añadido"
            self.status.setText(
                f"Patrón {operation} en {target_track['name']} · "
                f"compás {self.composer.playhead_beat/4+1:.2f}")
        except (OSError,ValueError,RuntimeError,KeyError,IndexError) as error:
            QMessageBox.warning(self,"No se pudo guardar el patrón",str(error))
