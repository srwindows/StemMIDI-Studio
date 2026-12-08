"""Tempo de reproducción del Piano Roll visible e independiente del compositor."""
from __future__ import annotations

from PySide6.QtCore import QObject,Qt,QTimer,QSignalBlocker
from PySide6.QtWidgets import (QFrame,QHBoxLayout,QLabel,QPushButton,QSlider,
                                QSpinBox,QSizePolicy,QSplitter,QWidget,QButtonGroup,QComboBox,QMenu)

class PianoRollTempoStrip(QObject):
    """BPM real del MIDI; no usa el slider BPM del generador de acordes."""

    def __init__(self,editor):
        super().__init__(editor)
        self.editor=editor
        parent=editor.content_page
        frame=QFrame(parent)
        frame.setObjectName("pianoRollSongTempoBar")
        frame.setMaximumHeight(39)
        frame.setMinimumHeight(34)
        frame.setStyleSheet("""
            QFrame#pianoRollSongTempoBar {
              background:#0c2336; border:1px solid #376b8d;
              border-radius:5px; }
            QFrame#pianoRollSongTempoBar QLabel {
              color:#cee8f8; border:none; font-size:11px; }
            QFrame#pianoRollSongTempoBar QLabel#tempoStripHeading {
              font-weight:700; color:#8edfff; }
            QFrame#pianoRollSongTempoBar QSpinBox {
              background:#08182b; color:#f2faff; border:1px solid #4983a8;
              border-radius:3px; padding:2px 4px; font-size:12px; }
            QFrame#pianoRollSongTempoBar QPushButton {
              background:#14567b;color:#f2faff;border:1px solid #4795bc;
              border-radius:3px;padding:2px 2px; min-height:22px;
              font-size:10px; }
            QFrame#pianoRollSongTempoBar QPushButton:hover {
              background:#1e779c; }
        """)
        lay=QHBoxLayout(frame)
        lay.setContentsMargins(4,2,4,2)
        lay.setSpacing(3)
        name=QLabel("TEMPO MIDI",frame)
        name.setObjectName("tempoStripHeading")
        lay.addWidget(name,0)
        self.slider=QSlider(Qt.Horizontal,frame)
        self.slider.setObjectName("pianoRollMainTempoSlider")
        self.slider.setRange(35,300)
        self.slider.setMinimumWidth(64)
        self.slider.setMaximumWidth(170)
        self.slider.setToolTip("Tempo de la canción MIDI: 35 a 300 BPM")
        lay.addWidget(self.slider,1)
        self.spin=QSpinBox(frame)
        self.spin.setObjectName("pianoRollMainTempoBpm")
        self.spin.setRange(35,300)
        self.spin.setSuffix(" BPM")
        self.spin.setFixedWidth(78)
        lay.addWidget(self.spin,0)
        self.minus=QPushButton("−",frame)
        self.plus=QPushButton("+",frame)
        self.minus.setObjectName("pianoRollTempoMinus")
        self.plus.setObjectName("pianoRollTempoPlus")
        for button in (self.minus,self.plus):
            button.setFixedWidth(22)
            lay.addWidget(button,0)
        self.apply=QPushButton("Aplicar",frame)
        self.apply.setObjectName("pianoRollTempoApply")
        self.apply.setToolTip(
            "Aplicar la velocidad al MIDI sin desplazar las notas "
            "ni cambiar el tempo de composición")
        self.apply.setFixedWidth(54)
        lay.addWidget(self.apply,0)
        # Tools kept on-screen instead of hiding the native pencil in Editar.
        self.next_section=QPushButton("▶| Continuar",frame)
        self.next_section.setObjectName("pianoRollContinueSection")
        self.next_section.setToolTip(
            "Situar la guía al final del MIDI y generar los próximos compases")
        self.next_section.setText("Continuar")
        self.next_section.setFixedWidth(69)
        self.next_section.clicked.connect(self.go_to_end)
        lay.addWidget(self.next_section,0)
        self.tool_group=QButtonGroup(frame)
        self.tool_group.setExclusive(True)
        self.tool_buttons={}
        for value,label,tip in (
            ("pointer","↖ Puntero","Selecciona una nota para moverla, estirarla o abrir sus propiedades · V"),
            ("select","Editar","Seleccionar varias notas por marco · S"),
            ("pencil","✎ Pintar","Mantén pulsado y arrastra horizontalmente para notas de 1, 2 o más compases · P"),
            ("curve","〰 Curva","Dibuja expresión MIDI dentro de la nota; elige parámetro · C"),
            ("erase","Borrar","Eliminar nota al pulsarla · E")):
            button=QPushButton(label,frame)
            button.setObjectName("pianoRollTool_"+value)
            button.setCheckable(True)
            button.setFixedWidth(60 if value=="pointer" else 49)
            button.setToolTip(tip)
            button.setStyleSheet(
                "QPushButton:checked{background:#18899e;"
                "border:1px solid #a4f6e4;color:white;font-weight:700;}")
            self.tool_group.addButton(button)
            button.clicked.connect(lambda _=False,v=value:self.set_tool(v))
            self.tool_buttons[value]=button
            lay.addWidget(button,0)
        self.curve_choice=QComboBox(frame)
        self.curve_choice.setObjectName("pianoRollNoteCurveChoice")
        self.curve_choice.setToolTip(
            "Qué parámetro dibujar DENTRO de la nota seleccionada. "
            "MIDI 1 aísla canales cuando hay acordes; MIDI CC se guarda realmente.")
        for label,mode in (
            ("Curva: modulación CC1","modulation"),
            ("Curva: expresión CC11","expression"),
            ("Curva: afinación / vibrato","pitchbend"),
            ("Curva: presión","pressure"),
            ("Curva: panorama CC10","pan"),
            ("Curva: sustain CC64","sustain"),
            ("Curva: portamento CC65","portamento")):
            self.curve_choice.addItem(label,mode)
        self.curve_choice.currentIndexChanged.connect(self.on_curve_mode)
        # Keep controller selection in the existing lower editor and menu.
        # Never spend more top-bar width on a second chooser.
        self.curve_choice.hide()
        self.note_menu=QPushButton("Notas ▾",frame)
        self.note_menu.setObjectName("pianoRollNoteToolsMenu")
        notes=QMenu(self.note_menu)
        self.note_menu.setMenu(notes)
        notes.addAction("Propiedades de notas…",self.open_properties)
        notes.addAction("Copiar selección",lambda:editor.context_copy_notes(editor.context_note_keys()))
        notes.addAction("Pegar en marcador",self.paste_at_marker)
        notes.addAction("Eliminar selección",editor.delete_selected)
        notes.addAction("Alinear notas al compás",
              lambda:editor.context_align_to_measure(editor.context_note_keys()))
        self.expression_menu=notes.addMenu("Expresión de nota")
        expression=self.expression_menu
        for label,key in (
              ("Modulación CC1","modulation"),
              ("Expresión CC11","expression"),
              ("Pitch bend","pitchbend"),
              ("Vibrato","vibrato"),
              ("Aftertouch","pressure"),
              ("Sustain CC64","sustain"),
              ("Portamento CC65","portamento"),
              ("Tiempo portamento CC5","portatime"),
              ("Panorama CC10","pan")):
            expression.addAction(label,
                lambda _=False,k=key:self.select_expression(k))
        self.select_menu=QPushButton("Selección ▾",frame)
        self.select_menu.setObjectName("pianoRollSelectionToolsMenu")
        selection=QMenu(self.select_menu)
        self.select_menu.setMenu(selection)
        selection.addAction("Seleccionar todas las notas",editor.select_all_notes)
        selection.addAction("Deseleccionar notas",self.clear_selection)
        selection.addAction("Seleccionar compás actual",self.select_current_measure)
        selection.addAction("Encajar vista completa",editor.fit_notes)
        self.note_menu.setFixedWidth(59)
        self.select_menu.setFixedWidth(71)
        lay.addWidget(self.note_menu,0)
        lay.addWidget(self.select_menu,0)
        self.undo_action=QPushButton("↶ Deshacer",frame)
        self.redo_action=QPushButton("↷ Rehacer",frame)
        self.reset_action=QPushButton("Restablecer",frame)
        for button,obj,width in (
            (self.undo_action,"pianoGlobalUndo",67),
            (self.redo_action,"pianoGlobalRedo",64),
            (self.reset_action,"pianoGlobalReset",45)):
            button.setObjectName(obj)
            button.setFixedWidth(width)
            lay.addWidget(button,0)
        self.undo_action.clicked.connect(editor.undo)
        self.redo_action.clicked.connect(editor.redo)
        self.reset_action.setToolTip(
            "Restablecer ajustes del Piano Roll sin borrar notas ni MIDI")
        self.reset_action.clicked.connect(self.reset_defaults)
        lay.addStretch(0)
        self._reset_handler=None
        editor.tool.currentIndexChanged.connect(self.sync_tool)
        self.sync_tool()
        self.widget=frame
        self.layout=lay
        container=editor.content_layout
        # Crucial: replace the EXISTING TEMPO MIDI row, do not add a
        # twelfth item. studio_workspace_cards.decorate_piano expects
        # exactly 11 content widgets and the pro tab moves them by index.
        legacy=editor.tempo_apply.parentWidget()
        while legacy is not None and container.indexOf(legacy)<0:
            legacy=legacy.parentWidget()
        index=container.indexOf(legacy) if legacy is not None else -1
        if index<0:
            raise RuntimeError("Fila TEMPO MIDI no localizada en Piano Roll")
        container.removeWidget(legacy)
        legacy.hide()
        editor._legacy_tempo_widget=legacy
        container.insertWidget(index,frame)
        self.debounce=QTimer(self)
        self.debounce.setInterval(320)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.commit)
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        self.slider.sliderReleased.connect(self.commit)
        self.spin.editingFinished.connect(self.commit)
        self.minus.clicked.connect(lambda:self.spin.setValue(self.spin.value()-1))
        self.plus.clicked.connect(lambda:self.spin.setValue(self.spin.value()+1))
        self.apply.clicked.connect(self.commit)
        editor.midiOpened.connect(lambda *_:self.refresh())
        editor.notesChanged.connect(self.refresh)
        self.refresh()

    def open_properties(self):
        from piano_roll_note_properties import show_note_properties
        return show_note_properties(self.editor,self.widget)

    def clear_selection(self):
        e=self.editor
        e.selected_indices.clear()
        e.selected_index=None
        e._paint_selection()
        e.update_selected()
        e.view.viewport().update()

    def paste_at_marker(self):
        e=self.editor
        return e.context_paste_notes(max(0,int(getattr(e,"_live_seek_tick",0))))

    def select_current_measure(self):
        e=self.editor
        t=max(0,int(getattr(e,"_live_seek_tick",0)))
        changes=[(0,4,4)]
        changes.extend((int(tick),msg.numerator,msg.denominator)
                       for track in e.tracks for tick,msg in track.get("other",())
                       if msg.type=="time_signature" and tick<=t)
        origin,num,den=sorted(changes,key=lambda row:row[0])[-1]
        bar=max(1,round(e.ticks_per_beat*4*num/den))
        first=origin+((t-origin)//bar)*bar
        e.selected_indices={i for i,n in enumerate(e.current_notes)
             if n["start"]<first+bar and n["end"]>first}
        e.selected_index=min(e.selected_indices) if e.selected_indices else None
        e._paint_selection()
        e.update_selected()

    def select_expression(self,mode):
        editor=self.editor
        editor.set_tool_mode("curve")
        lane=getattr(editor,"professional_expression_editor",None)
        if lane is not None:
            index=lane.mode.findData(mode)
            if index>=0:
                lane.mode.setCurrentIndex(index)
                return
        # The lower editor hasn't been opened yet, preserve the selection.
        editor.note_curve_mode=("pitchbend" if mode=="vibrato" else mode)
        index=self.curve_choice.findData(editor.note_curve_mode)
        if index>=0:
            self.curve_choice.setCurrentIndex(index)

    def reset_defaults(self):
        if self._reset_handler is not None:
            self._reset_handler()
            return
        self.editor.set_beat_zoom(96)
        self.editor.set_row_zoom(18)
        self.editor.set_tool_mode("pointer")
        self.editor.follow_cursor.setChecked(True)

    def set_tool(self,mode):
        i=self.editor.tool.findData(mode)
        if i>=0:
            self.editor.tool.setCurrentIndex(i)
            self.editor.change_tool(i)
        self.sync_tool()

    def on_curve_mode(self,*_):
        self.editor.note_curve_mode=self.curve_choice.currentData()
        self.editor.view.viewport().update()
        lane=getattr(self.editor,"professional_expression_editor",None)
        if lane is not None:
            lane.select_mode_from_top(self.curve_choice.currentData())

    def sync_tool(self,*_):
        mode=self.editor.tool.currentData() or "pointer"
        for name,button in self.tool_buttons.items():
            button.setChecked(name==mode)
        self.curve_choice.hide()
        self.editor.view.viewport().update()

    def go_to_end(self):
        """Move edit marker to exact end of the composition; allow extension."""
        e=self.editor
        if not e.midi:return
        # Continue at the next clean measure, not 20 ticks before it
        # because the last note happened to release early.
        meter=(4,4)
        for track in e.tracks:
            for tick,msg in track.get("other",()):
                if msg.type=="time_signature":
                    meter=(msg.numerator,msg.denominator)
                    break
        bar_ticks=max(1,round(e.ticks_per_beat*4*meter[0]/meter[1]))
        last=e.last_tick()
        boundary=(last+bar_ticks-1)//bar_ticks*bar_ticks
        e.seek_tick(boundary)
        scrollbar=e.view.horizontalScrollBar()
        scrollbar.setValue(max(scrollbar.minimum(),min(
            scrollbar.maximum(),int(e.tick_x(boundary)-205))))
        e.update_playhead()

    def refresh(self):
        editor=self.editor
        if editor.midi is None or not editor.tracks:
            # Keep painting/select/erase controls accessible even before
            # the first MIDI is loaded; only the BPM actions need MIDI.
            self.widget.setEnabled(True)
            for control in (self.slider,self.spin,self.apply,self.next_section):
                control.setEnabled(False)
            with QSignalBlocker(self.slider),QSignalBlocker(self.spin):
                self.slider.setValue(120)
                self.spin.setValue(120)
            return
        self.widget.setEnabled(True)
        for control in (self.slider,self.spin,self.apply,self.next_section):
            control.setEnabled(True)
        current=round(editor.current_bpm())
        current=max(35,min(300,current))
        # Do not override a pending manual BPM drag with a repaint.
        if self.debounce.isActive():return
        with QSignalBlocker(self.slider),QSignalBlocker(self.spin):
            self.slider.setValue(current)
            self.spin.setValue(current)

    def _from_slider(self,value):
        with QSignalBlocker(self.spin):
            self.spin.setValue(value)
        self.debounce.start()

    def _from_spin(self,value):
        with QSignalBlocker(self.slider):
            self.slider.setValue(value)
        self.debounce.start()

    def commit(self):
        self.debounce.stop()
        editor=self.editor
        if editor.midi is None:return
        desired=self.spin.value()
        if abs(editor.current_bpm()-desired)<.01:return
        live=None
        try:
            live=editor._studio_live()
        except (AttributeError,RuntimeError):pass
        was_playing=bool(live is not None and live.running)
        paused=bool(was_playing and live.engine.paused)
        position=live.position_tick() if was_playing else 0
        if was_playing:live.stop()
        with QSignalBlocker(editor.tempo_bpm):
            editor.tempo_bpm.setValue(desired)
        editor.apply_tempo_change()
        if was_playing and live.play():
            if position:live.seek_tick(position)
            if paused:live.pause()
        self.refresh()


def install_professional_tempo(editor):
    """Idempotent and safe for the tab as well as the floating MIDI editor."""
    current=getattr(editor,"_professional_tempo_controller",None)
    if current is not None:return current
    result=PianoRollTempoStrip(editor)
    editor._professional_tempo_controller=result
    return result