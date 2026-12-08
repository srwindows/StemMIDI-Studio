"""Ventana flotante del Director IA con geometría persistente macOS.

Reutiliza el MISMO QWidget de batería; no son controles visuales falsos.
Los controles de melodía y acordes son espejos bidireccionales de los
widgets originales, y la pestaña Canción construye la estructura global.
"""
from __future__ import annotations
from PySide6.QtCore import Qt,QSettings,QSignalBlocker,QTimer
from PySide6.QtGui import QStandardItemModel,QStandardItem
from PySide6.QtWidgets import (
    QWidget,QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QGridLayout,
    QGroupBox,QLabel,QPushButton,QComboBox,QSlider,QSpinBox,QCheckBox,
    QScrollArea,QTabWidget,QPlainTextEdit,QProgressDialog,QMessageBox,
    QApplication,QSizePolicy
)
from composition_song_plan import plan_song,song_bars

def _label_control(title,widget):
    row=QHBoxLayout()
    row.setContentsMargins(0,0,0,0)
    row.setSpacing(4)
    label=QLabel(title,widget.parentWidget())
    label.setFixedWidth(min(142,max(52,len(title)*7)))
    row.addWidget(label,0)
    row.addWidget(widget,1)
    return row

class AIDirectorDialog(QDialog):
    def __init__(self,tab,page="Batería"):
        # The Director is a child window of the actual composition workspace,
        # not a sibling of the floating Composer.
        import sys
        self._native_owner_mode=sys.platform=="darwin" and QApplication.platformName()=="cocoa"
        owner=tab._composer_window or tab.piano
        super().__init__(tab.piano if self._native_owner_mode else owner)
        self._composer_owner=owner
        self.tab=tab
        self._mirror_cleanup=[]
        self._candidate_reviewed=bool(
            getattr(tab,"_neural_model_reviewed",False))
        self.setObjectName("stemMIDICompositionDirectorWindow")
        self.setWindowTitle("StemMIDI Studio · Director de composición IA")
        self.setWindowFlags(Qt.Tool|Qt.FramelessWindowHint|Qt.WindowCloseButtonHint|
                            Qt.WindowMinMaxButtonsHint)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow,False)
        self.setMinimumSize(690,590)
        self.setSizeGripEnabled(True)
        self.setStyleSheet("""
            QDialog#stemMIDICompositionDirectorWindow{
              background:#07182e;color:#e0f6ff;}
            QDialog#stemMIDICompositionDirectorWindow QGroupBox{
              color:#bfeaff;border:1px solid #358fba;
              border-radius:6px;margin-top:13px;padding:12px 6px 7px 6px;
              font-weight:700;}
            QDialog#stemMIDICompositionDirectorWindow QLabel{
              color:#c6e6f8;}
            QDialog#stemMIDICompositionDirectorWindow QComboBox,
            QDialog#stemMIDICompositionDirectorWindow QSpinBox{
              background:#12365b;color:#e1faff;
              border:1px solid #49c3fa;border-radius:4px;
              padding:4px;min-height:22px;}
            QDialog#stemMIDICompositionDirectorWindow QPushButton{
              background:#17436c;border:1px solid #53bdf4;
              border-radius:5px;color:#e2ffff;
              padding:5px 9px;font-weight:700;min-height:24px;}
            QDialog#stemMIDICompositionDirectorWindow QPushButton:hover{
              background:#2a658c;border-color:#b581ff;}
            QDialog#stemMIDICompositionDirectorWindow QPushButton#generateSong{
              background:#0b776a;border:1px solid #4dfcce;
              color:white;min-height:30px;}
            QDialog#stemMIDICompositionDirectorWindow QSlider::groove:horizontal{
              height:5px;background:#19476c;border-radius:3px;}
            QDialog#stemMIDICompositionDirectorWindow QSlider::handle:horizontal{
              background:#50ffe0;border:1px solid #e4fff8;
              width:13px;margin:-5px 0;border-radius:6px;}
            QDialog#stemMIDICompositionDirectorWindow QTabWidget::pane{
              border:1px solid #287baa;background:#081b34;}
            QDialog#stemMIDICompositionDirectorWindow QTabBar::tab:selected{
              background:#185884;color:#dfffff;}
            QDialog#stemMIDICompositionDirectorWindow QPlainTextEdit{
              background:#0a2944;color:#b8f4ff;
              border:1px solid #347da8;font:11px Menlo;}
        """)
        root=QVBoxLayout(self)
        root.setContentsMargins(9,7,9,8)
        root.setSpacing(6)
        top=QHBoxLayout()
        head=QLabel("DIRECTOR MUSICAL · IA LOCAL",self)
        head.setStyleSheet("color:#70ffe5;font-size:16px;font-weight:800")
        top.addWidget(head)
        self.model_badge=QLabel(self)
        self.model_badge.setObjectName("floatingActiveEngine")
        top.addWidget(self.model_badge)
        subtitle=QLabel(
            "Batería: neuronal o clásico. Acordes y melodía: composición "
            "simbólica coordinada. Los tres comparten secciones y compases.",self)
        subtitle.setObjectName("directorInlineDescription");subtitle.setWordWrap(False)
        subtitle.setMinimumWidth(0);subtitle.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        subtitle.setToolTip(subtitle.text());subtitle.setStyleSheet("color:#b9e1ed;font-size:11px;")
        top.insertSpacing(1,12);top.insertWidget(2,subtitle,1)
        self.director_subtitle=subtitle
        from integrated_window_header import integrated_header
        root.addWidget(integrated_header(self,top,head))
        self.pages=QTabWidget(self)
        self.pages.setObjectName("aiDirectorFloatingTabs")
        root.addWidget(self.pages,1)
        self.battery_page=self._build_battery()
        self.pages.addTab(self.battery_page,"Batería IA")
        self.melody_page=self._build_role_page("Melodía")
        self.pages.addTab(self.melody_page,"Melodía")
        self.chord_page=self._build_role_page("Acordes")
        self.pages.addTab(self.chord_page,"Acordes")
        self.song_page=self._build_song_page()
        self.pages.addTab(self.song_page,"Canción completa")
        # The old Generate button lived BELOW a tall scroll area and was
        # not discoverable on 768/900px screens. Keep all actions fixed.
        self.song_actions=QWidget(self)
        self.song_actions.setObjectName("fixedSongGenerationActions")
        action_rows=QVBoxLayout(self.song_actions)
        action_rows.setContentsMargins(4,4,4,3)
        action_rows.setSpacing(4)
        primary=QHBoxLayout()
        primary.setSpacing(6)
        self.preview_song=QPushButton("Ver estructura",self.song_actions)
        self.preview_song.setObjectName("previewCompleteSongStructure")
        self.preview_song.clicked.connect(self.refresh_plan)
        primary.addWidget(self.preview_song,0)
        self.generate_song=QPushButton(
            "Generar canción completa · TODO",self.song_actions)
        self.generate_song.setObjectName("generateSong")
        self.generate_song.clicked.connect(
            lambda checked=False:self._generate(only_role=None))
        primary.addWidget(self.generate_song,1)
        action_rows.addLayout(primary)
        individual=QHBoxLayout()
        individual.setSpacing(6)
        for text_label,role in (
            ("Solo batería","drum"),
            ("Solo acordes","harmony"),
            ("Solo melodía","melody")):
            button=QPushButton(text_label,self.song_actions)
            button.setObjectName("generateFullSong_"+role)
            button.clicked.connect(
                lambda checked=False,r=role:self._generate(only_role=r))
            individual.addWidget(button,1)
            setattr(self,"song_only_"+role,button)
        action_rows.addLayout(individual)
        root.addWidget(self.song_actions)
        self.pages.currentChanged.connect(self._toggle_song_actions)
        self._toggle_song_actions(self.pages.currentIndex())
        close_row=QHBoxLayout()
        self.status=QLabel("Cambios en memoria; guardar el MIDI cuando apruebes.",self)
        self.status.setStyleSheet("color:#a9ecf5")
        close_row.addWidget(self.status,1)
        close=QPushButton("Cerrar ventana",self)
        close.setObjectName("closeCompositionDirector")
        close.clicked.connect(self.close)
        close_row.addWidget(close,0)
        root.addLayout(close_row)
        self.tab.drum_ai_engine.currentIndexChanged.connect(self._update_engine)
        self._update_engine()
        self.pages.setCurrentIndex(
            3 if str(page).lower().startswith("can") else 0)
        settings=QSettings("StemMIDI Studio","Composition Director")
        geometry=settings.value("floating_window_geometry")
        self.resize(940,760)
        if geometry is not None:
            try:self.restoreGeometry(geometry)
            except (ValueError,TypeError):pass
        self._clamp_to_screen()
        self.setAttribute(Qt.WA_DeleteOnClose,True)

    def set_composer_owner(self,owner):
        """Rebind the cached, hidden dialog without discarding its state."""
        if self._composer_owner is owner:return
        self._composer_owner=owner
        if self._native_owner_mode:
            self._unlink_native_owner()
            # Qt owns the fixed Piano Roll parent. Rebinding both Qt and
            # Cocoa during reopening can recursively show a stale NSPanel.
            return
        if self.parentWidget() is owner:return
        geometry=self.saveGeometry()
        self._unlink_native_owner()
        self.setParent(owner,self.windowFlags())
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow,False)
        self.restoreGeometry(geometry)

    def _native_window(self,widget):
        """Resolve the real NSWindow from Qt's NSView on macOS."""
        import ctypes,sys
        if sys.platform!="darwin" or QApplication.platformName()!="cocoa":
            return None
        if not widget.windowHandle():
            return None
        lib=ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        lib.sel_registerName.argtypes=[ctypes.c_char_p]
        lib.sel_registerName.restype=ctypes.c_void_p
        send=ctypes.CFUNCTYPE(ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p)(("objc_msgSend",lib))
        win=send(int(widget.winId()),lib.sel_registerName(b"window"))
        return (lib,send,win) if win else None

    def _unlink_native_owner(self):
        import ctypes
        native=self._native_window(self)
        if not native:return
        lib,send,win=native
        parent=send(win,lib.sel_registerName(b"parentWindow"))
        if parent:
            remove=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p)(("objc_msgSend",lib))
            remove(parent,lib.sel_registerName(b"removeChildWindow:"),win)

    def restack_composer_owner(self):
        # QWindow transientParent alone is not a Cocoa child relationship.
        # Establish it explicitly: ordering the parent forward must carry
        # the Director with it. Utility panels remain app-local.
        import ctypes
        if not self.isVisible() or self._composer_owner is None:return
        owner=self._composer_owner.window()
        handle=self.windowHandle()
        if not self._native_owner_mode and handle and owner.windowHandle() and handle.transientParent()!=owner.windowHandle():
            handle.setTransientParent(owner.windowHandle())
        native=self._native_window(self)
        parent_native=self._native_window(owner)
        if not native or not parent_native:return
        lib,send,win=native
        parent=parent_native[2]
        sel=lib.sel_registerName
        if send(win,sel(b"parentWindow"))!=parent:
            self._unlink_native_owner()
            add=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_long)(("objc_msgSend",lib))
            add(parent,sel(b"addChildWindow:ordered:"),win,1)
        # Higher than ordinary app palettes, below native modal panels.
        # NSPanel still hides on application deactivation.
        set_level=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_long)(("objc_msgSend",lib))
        set_level(win,sel(b"setLevel:"),max(4,int(send(parent,sel(b"level")) or 0)+1))
        hide=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_bool)(("objc_msgSend",lib))
        hide(win,sel(b"setHidesOnDeactivate:"),True)

    def hideEvent(self,event):
        self._unlink_native_owner()
        super().hideEvent(event)

    def fit_available_height(self):
        # The Director must utilize the visible monitor vertically on opening;
        # do not accidentally restore the shorter geometry of a QA/session.
        screen=self.screen() or QApplication.primaryScreen()
        if screen is None:return
        rect=screen.availableGeometry()
        width=min(self.width(),rect.width())
        self.resize(width,rect.height())
        self.move(max(rect.left(),min(self.x(),rect.right()-width+1)),rect.top())

    def _clamp_to_screen(self):
        screen=QApplication.primaryScreen()
        if screen is None:return
        visible=screen.availableGeometry()
        if not self.frameGeometry().intersects(visible):
            self.resize(min(940,visible.width()),
                        min(750,visible.height()))
            self.move(visible.center()-self.rect().center())

    def _make_scroll_page(self,name):
        page=QWidget(self)
        layout=QVBoxLayout(page)
        layout.setContentsMargins(5,5,5,5)
        layout.setSpacing(7)
        scroll=QScrollArea(page)
        scroll.setObjectName(name)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        contents=QWidget(scroll)
        items=QVBoxLayout(contents)
        items.setContentsMargins(6,7,6,10)
        items.setSpacing(8)
        items.setAlignment(Qt.AlignTop)
        scroll.setWidget(contents)
        layout.addWidget(scroll)
        return page,items

    def _build_battery(self):
        page,layout=self._make_scroll_page("directorBatteryScroll")
        pane=self.tab
        old=pane.drum_ai_footer.layout()
        old.removeWidget(pane.drum_ai_panel)
        pane.drum_ai_panel.setParent(page)
        pane.drum_ai_panel.setMinimumWidth(0)
        pane.drum_ai_panel.setMaximumWidth(16777215)
        layout.addWidget(pane.drum_ai_panel)
        # Advanced changes are exposed separately for each engine, not
        # re-labelled variants of the same sliders.
        self.classic=QGroupBox("MOTOR CLÁSICO · EXPRESIÓN Y GROOVE",page)
        cl=QVBoxLayout(self.classic)
        for key,title,low,high,value in (
            ("classic_swing","Swing / desplazamiento",0,55,0),
            ("classic_ghost","Ghost notes",0,60,0),
            ("classic_fill","Intensidad de fills",0,100,30),
            ("classic_density","Densidad rítmica",40,150,100)):
            cl.addLayout(self._slider(key,title,low,high,value,page))
        layout.addWidget(self.classic)
        self.neural=QGroupBox("MOTOR NEURONAL · AJUSTES DEL MODELO",page)
        nl=QVBoxLayout(self.neural)
        for key,title,low,high,value in (
            ("neural_temperature","Temperatura / creatividad",30,200,100),
            ("neural_density","Probabilidad de ataques",40,180,100),
            ("neural_memory","Memoria entre compases",0,100,100),
            ("neural_humanize","Humanización (ms)",0,40,0)):
            nl.addLayout(self._slider(key,title,low,high,value,page))
        notice=QLabel(
            "Modelo local MLP entrenado para patrones de batería. "
            "Su memoria es de dos compases; no genera melodía ni "
            "armonía neuronal. Si faltan datos de un estilo, utiliza "
            "el motor clásico y lo indica.",self.neural)
        notice.setWordWrap(True)
        nl.addWidget(notice)
        layout.addWidget(self.neural)
        # El botón original reside en la fila de acción del Piano Roll;
        # al mover el panel necesitamos sus acciones REALES aquí también.
        actions=QHBoxLayout();actions.setSpacing(7)
        run_drums=QPushButton("Generar solo batería",page)
        run_drums.setObjectName("floatingGenerateDrums")
        run_drums.clicked.connect(self.tab._generate_drums_from_model)
        actions.addWidget(run_drums,1)
        run_trio=QPushButton("Generar sección · 3 motores",page)
        run_trio.setObjectName("floatingGenerateWholeSection")
        run_trio.clicked.connect(lambda:self.tab._run_common_section(
            self.tab.drum_ai_section.currentData()))
        actions.addWidget(run_trio,1)
        layout.addLayout(actions)
        undo=QHBoxLayout();undo.setSpacing(6)
        undo.addWidget(QLabel("Edición MIDI",page))
        undo_action=QPushButton("↶ Deshacer",page)
        undo_action.clicked.connect(self.tab.piano.undo)
        undo.addWidget(undo_action)
        redo_action=QPushButton("↷ Rehacer",page)
        redo_action.clicked.connect(self.tab.piano.redo)
        undo.addWidget(redo_action)
        undo.addStretch(1)
        layout.addLayout(undo)
        layout.addStretch(1)
        return page

    def _slider(self,key,title,minimum,maximum,default,parent):
        from PySide6.QtCore import Qt
        control=QSlider(Qt.Horizontal,parent)
        control.setRange(minimum,maximum)
        preference=QSettings("StemMIDI Studio","Composition Director")
        saved=preference.value("model_parameters/"+key,default)
        try:saved=int(saved)
        except (ValueError,TypeError):saved=default
        previous=int(self.tab._drum_option_cache.get(key,saved))
        control.setValue(max(minimum,min(maximum,previous)))
        control.setObjectName(key)
        setattr(self.tab,key,control)
        readout=QLabel(str(control.value()),parent)
        readout.setMinimumWidth(34)
        readout.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        control.valueChanged.connect(lambda v,read=readout:
                                     read.setText(str(v)))
        row=QHBoxLayout()
        row.setSpacing(6)
        text=QLabel(title,parent)
        text.setFixedWidth(192)
        row.addWidget(text)
        row.addWidget(control,1)
        row.addWidget(readout)
        return row

    def _update_engine(self,*args):
        active=self.tab.drum_ai_engine.currentData()
        is_neural=active=="neural"
        self.classic.setVisible(not is_neural)
        self.neural.setVisible(is_neural)
        self.model_badge.setText(
            "● NEURONAL · CPU" if is_neural else
            "● CLÁSICO · SIMBÓLICO")
        self.model_badge.setStyleSheet(
            "color:#55ffe0;font-weight:800" if is_neural
            else "color:#d2aeff;font-weight:800")
        if hasattr(self,'transport_header') and self.pages.currentWidget() is getattr(self,'consolidated',None):self.transport_header.update_badge()

    def _mirror(self,key,label,source,layout):
        """Control espejo; cualquier cambio modifica el widget ORIGINAL."""
        if isinstance(source,QComboBox):
            clone=QComboBox(self)
            clone.setObjectName("director_"+key)
            clone.setMinimumWidth(140)
            # Explicit QObject ownership: implicit combo models can be
            # rewrapped as a stale QStandardItem after a floating dialog
            # is destroyed and reconstructed (PySide6/Cocoa).
            mirror_model=QStandardItemModel(clone)
            clone.setModel(mirror_model)
            clone._director_mirror_model=mirror_model
            source_model=getattr(source,"_director_source_model",None)
            if source_model is None:
                source_model=source.model()
                source._director_source_model=source_model
            items=[]
            def sync_from_source(*args):
                expected=[(source.itemText(i),source.itemData(i)) for i in range(source.count())]
                actual=[(clone.itemText(i),clone.itemData(i)) for i in range(clone.count())]
                with QSignalBlocker(clone):
                    if expected!=actual:
                        items.clear()
                        mirror_model.removeRows(0,mirror_model.rowCount())
                        for title,data in expected:
                            item=QStandardItem(title)
                            item.setData(data,Qt.UserRole)
                            mirror_model.appendRow(item)
                            items.append(item)
                    clone.setCurrentIndex(source.currentIndex())
                    for i,item in enumerate(items):
                        item.setEnabled(bool(source_model.flags(source_model.index(i,0)) & Qt.ItemIsEnabled))
                clone.setEnabled(source.isEnabled())
            sync_from_source()
            source.currentIndexChanged.connect(sync_from_source)
            self._mirror_cleanup.append((source.currentIndexChanged,sync_from_source))
            # Dependent lists are rebuilt with QSignalBlocker(source).
            # Observe the actual model, then sync once after rebuilding.
            pending=QTimer(clone);pending.setSingleShot(True)
            pending.timeout.connect(sync_from_source)
            def queue_sync(*args):pending.start(0)
            for signal in (source_model.rowsInserted,source_model.rowsRemoved,source_model.modelReset,source_model.dataChanged):
                signal.connect(queue_sync)
                self._mirror_cleanup.append((signal,queue_sync))
            clone.currentIndexChanged.connect(source.setCurrentIndex)
        elif isinstance(source,QCheckBox):
            clone=QCheckBox(self)
            clone.setObjectName("director_"+key)
            clone.setChecked(source.isChecked())
            source.toggled.connect(clone.setChecked)
            self._mirror_cleanup.append((source.toggled,clone.setChecked))
            clone.toggled.connect(source.setChecked)
        else:
            clone=QSlider(Qt.Horizontal,self)
            clone.setObjectName("director_"+key)
            clone.setRange(source.minimum(),source.maximum())
            clone.setValue(source.value())
            source.valueChanged.connect(clone.setValue)
            self._mirror_cleanup.append((source.valueChanged,clone.setValue))
            clone.valueChanged.connect(source.setValue)
        row=_label_control(label,clone)
        layout.addLayout(row)
        return clone

    def _build_role_page(self,role):
        page,lay=self._make_scroll_page("director"+role+"Scroll")
        pane=self.tab
        tools=pane.tools
        panel=QGroupBox(role+" · ajustes vinculados al Piano Roll",page)
        inner=QVBoxLayout(panel)
        if role=="Melodía":
            fields=[
              ("melody_group","Familia de instrumento",tools.instrument_style),
              ("melody_instrument","Instrumento",tools.instrument_preset),
              ("melody_tonic","Tonalidad",tools.tonic),
              ("melody_scale","Escala",tools.scale),
              ("melody_bars","Compases",tools.bars),
              ("melody_tempo","Tempo",tools.tempo_bpm),
              ("melody_density","Densidad",tools.density),
              ("melody_octave","Octava",tools.octave),
              ("melody_rhythm","Ritmo",tools.rhythm),
              ("melody_style_family","Familia de estilo",tools.style_group),
              ("melody_style","Estilo",tools.rhythm_style),
              ("melody_follow","Seguir",pane.melody_rhythm_source),
              ("melody_follow_weight","Adaptación",pane.melody_rhythm_strength),
              ("melody_variation","Variar cada vez",tools.random_each),
              ("melody_pedal","Pedal CC64",tools.melody_pedal),
              ("melody_quality","Revisión musical",tools.auto_quality),
            ]
        else:
            fields=[
              ("chord_group","Grupo / banco",pane.chord_group),
              ("chord_voice","Instrumento",pane.chord_voice),
              ("chord_tonic","Tonalidad",tools.tonic),
              ("chord_scale","Escala",tools.scale),
              ("chord_mode","Modo",pane.chord_mode),
              ("chord_progression","Progresión",pane.chord_progression),
              ("chord_family","Estilo musical",pane.chord_style_group),
              ("chord_style","Patrón de acordes",pane.chord_rhythm_style),
              ("chord_bars","Compases",tools.bars),
              ("chord_inversion","Inversión",tools.inversion),
              ("chord_octave","Octava",tools.octave),
              ("chord_tempo","Tempo",pane.chord_tempo),
              ("chord_follow","Seguir",pane.chord_rhythm_source),
              ("chord_adapt","Adaptación",pane.chord_rhythm_strength),
              ("chord_arpeggios","Arpegios",tools.arpeggiate),
              ("chord_ligatures","Ligaduras",tools.ligatures),
              ("chord_sevenths","Séptimas",tools.seventh),
              ("chord_fifths","Quintas",pane.chord_fifths),
            ]
        for key,label,source in fields:
            self._mirror(key,label,source,inner)
        action=QHBoxLayout()
        make=QPushButton("Generar "+role.lower(),panel)
        make.clicked.connect(
           lambda: pane._generate_in_tab(
                "melody" if role=="Melodía" else "harmony"))
        action.addWidget(make)
        neural=QPushButton("Generar "+role.lower()+" neuronal",panel)
        neural.setObjectName(
            "generateNeural"+("Melody" if role=="Melodía" else "Chords"))
        neural.setToolTip(
            "Predicción neuronal entrenada con MIDI reales. "
            "El resultado es editable y requiere Review.")
        from neural_music_model import available as neural_music_available
        neural.setEnabled(neural_music_available())
        neural.clicked.connect(
            lambda:pane._run_neural_role(
                "melody" if role=="Melodía" else "harmony"))
        action.addWidget(neural)
        section=QPushButton("Generar sección completa (3 motores)",panel)
        section.clicked.connect(lambda:pane._run_common_section(
            pane.drum_ai_section.currentData()))
        action.addWidget(section)
        inner.addLayout(action)
        lay.addWidget(panel)
        lay.addStretch(1)
        return page

    def _song_number_row(self,parent,key,title,minimum,maximum,default):
        """Value shown directly beside its slider, tightly aligned."""
        row=QWidget(parent)
        row.setObjectName("songRow_"+key)
        line=QHBoxLayout(row)
        line.setContentsMargins(2,1,2,1)
        line.setSpacing(5)
        name=QLabel(title,row)
        name.setFixedWidth(139)
        name.setToolTip(title)
        line.addWidget(name,0)
        slider=QSlider(Qt.Horizontal,row)
        slider.setObjectName("songSlider_"+key)
        slider.setRange(minimum,maximum)
        slider.setSingleStep(1)
        slider.setPageStep(4 if maximum>50 else 1)
        slider.setValue(default)
        slider.setMinimumWidth(53)
        line.addWidget(slider,1)
        value=QSpinBox(row)
        value.setObjectName("song_"+key)
        value.setRange(minimum,maximum)
        value.setFixedWidth(59)
        value.setAlignment(Qt.AlignCenter)
        value.setValue(default)
        slider.valueChanged.connect(value.setValue)
        value.valueChanged.connect(slider.setValue)
        line.addWidget(value,0)
        self._song_controls[key]=value
        self._song_sliders[key]=slider
        return row

    def _populate_song_substyles(self,*args):
        from composition_style_presets import SONG_GENRES
        selected=self.song_substyle.currentData()
        genre=self.song_style.currentData()
        names=SONG_GENRES.get(genre,())
        with QSignalBlocker(self.song_substyle):
            self.song_substyle.clear()
            for name in names:
                self.song_substyle.addItem(name,name)
            idx=self.song_substyle.findData(selected)
            self.song_substyle.setCurrentIndex(max(idx,0))
        self._substyle_changed()

    def _substyle_changed(self,*args):
        from composition_style_presets import drum_style_for
        profile,warning=drum_style_for(
            self.song_substyle.currentData(),
            [self.tab.drum_ai_style.itemData(i)
             for i in range(self.tab.drum_ai_style.count())])
        self.song_drum_style=profile
        self.song_style_info.setText(
            f"Patrón original para acordes/melodía · "
            f"Batería: {profile}" +
            (f" · {warning}" if warning else " · perfil disponible"))
        self.song_style_info.setToolTip(
            "Los subestilos usan patrones simbólicos originales; "
            "no equivalen a modelos neuronales entrenados individualmente. "
            +str(warning or ""))
        if hasattr(self,"timeline"):
            self.refresh_plan()

    def _toggle_song_actions(self,index):
        self.song_actions.setVisible(self.pages.widget(index) is self.song_page)

    def _build_song_page(self):
        page,layout=self._make_scroll_page("directorSongScroll")
        form=QGroupBox("ESTRUCTURA MUSICAL COORDINADA",page)
        container=QVBoxLayout(form)
        explanation=QLabel(
            "Planificador híbrido local: batería (clásica o neuronal), "
            "progresión armónica y melodía con tonalidad y compases "
            "compartidos. No sintetiza voz.",form)
        explanation.setWordWrap(True)
        container.addWidget(explanation)
        source_help=QLabel(
            "Origen: pista MIDI del proyecto. Si el origen es audio, "
            "convierte primero el archivo a MIDI para usar su contexto.",form)
        source_help.setWordWrap(True)
        source_help.setStyleSheet("color:#91d8f0;font-size:11px")
        container.addWidget(source_help)
        structure=QGroupBox("01 · ESTRUCTURA Y DURACIÓN",form)
        grid=QGridLayout(structure)
        grid.setContentsMargins(7,10,7,8)
        grid.setSpacing(4)
        grid.setColumnStretch(0,1)
        grid.setColumnStretch(1,1)
        self._song_controls={}
        self._song_sliders={}
        for index,(key,title,minimum,maximum,default) in enumerate((
            ("intro_bars","Compases de entrada",0,32,4),
            ("verses","Número de estrofas",1,8,2),
            ("verse_bars","Compases por estrofa",1,32,8),
            ("choruses","Número de estribillos",1,8,2),
            ("chorus_bars","Compases por estribillo",1,32,8),
            ("bridges","Número de puentes",0,4,1),
            ("bridge_bars","Compases por puente",1,32,4),
            ("variations","Número de variaciones",0,4,1),
            ("variation_bars","Compases por variación",1,16,4),
            ("outro_bars","Compases de salida",0,32,4),
            ("fade_seconds","Fundido de salida (s)",0,30,4),
            ("tempo","Tempo global (BPM)",35,300,120)
        )):
            if key=="tempo":
                try:default=int(round(self.tab.piano.current_bpm()))
                except (ValueError,TypeError,AttributeError):pass
            control=self._song_number_row(
                structure,key,title,minimum,maximum,default)
            grid.addWidget(control,index//2,index%2)
        container.addWidget(structure)
        direction=QGroupBox("02 · DIRECCIÓN MUSICAL Y ESTILO",form)
        dgrid=QGridLayout(direction)
        dgrid.setContentsMargins(8,10,8,8)
        dgrid.setHorizontalSpacing(7)
        dgrid.setVerticalSpacing(6)
        source_label=QLabel("Origen musical",direction)
        source_label.setFixedWidth(104)
        source_pair=QWidget(direction)
        source_line=QHBoxLayout(source_pair)
        source_line.setContentsMargins(0,0,0,0)
        source_line.setSpacing(5)
        source_line.addWidget(source_label,0)
        self.song_source=QComboBox(direction)
        self.song_source.setObjectName("songSourceMusic")
        for title in ("Desde cero","Base rítmica","Acordes","Melodía"):
            self.song_source.addItem(title,title)
        source_line.addWidget(self.song_source,1)
        dgrid.addWidget(source_pair,0,0)
        family_label=QLabel("Estilo principal",direction)
        family_label.setFixedWidth(104)
        family_pair=QWidget(direction)
        family_line=QHBoxLayout(family_pair)
        family_line.setContentsMargins(0,0,0,0)
        family_line.setSpacing(5)
        family_line.addWidget(family_label,0)
        self.song_style=QComboBox(direction)
        self.song_style.setObjectName("songStyle")
        from composition_style_presets import SONG_GENRES
        for name in SONG_GENRES:
            self.song_style.addItem(name,name)
        previous=self.tab.drum_ai_style.currentData()
        preferred=next((name for name,options in SONG_GENRES.items()
                        if previous in options),None)
        if preferred is None:
            preferred=previous if previous in SONG_GENRES else "Rock"
        family_index=self.song_style.findData(preferred)
        self.song_style.setCurrentIndex(max(0,family_index))
        family_line.addWidget(self.song_style,1)
        dgrid.addWidget(family_pair,0,1)
        sublabel=QLabel("Subestilo / preset",direction)
        sublabel.setFixedWidth(104)
        substyle_pair=QWidget(direction)
        substyle_line=QHBoxLayout(substyle_pair)
        substyle_line.setContentsMargins(0,0,0,0)
        substyle_line.setSpacing(5)
        substyle_line.addWidget(sublabel,0)
        self.song_substyle=QComboBox(direction)
        self.song_substyle.setObjectName("songSubstylePreset")
        self.song_substyle.setMinimumWidth(160)
        substyle_line.addWidget(self.song_substyle,1)
        dgrid.addWidget(substyle_pair,1,0,1,2)
        self.song_style_info=QLabel(direction)
        self.song_style_info.setObjectName("songStyleAvailability")
        self.song_style_info.setWordWrap(True)
        self.song_style_info.setStyleSheet(
            "font-size:10px;color:#8ce7d7;")
        dgrid.addWidget(self.song_style_info,2,0,1,2)
        self.song_style.currentIndexChanged.connect(
            self._populate_song_substyles)
        self.song_substyle.currentIndexChanged.connect(
            self._substyle_changed)
        self._populate_song_substyles()
        container.addWidget(direction)
        engine_box=QGroupBox("03 · MOTOR Y CONTROL DE GENERACIÓN",form)
        engine_wrap=QVBoxLayout(engine_box)
        engine_row=QHBoxLayout()
        engine_row.setSpacing(6)
        engine_label=QLabel("Motor",engine_box)
        engine_label.setFixedWidth(65)
        engine_row.addWidget(engine_label,0)
        self.song_engine=QComboBox(form)
        self.song_engine.setObjectName("songFullNeuralEngine")
        self.song_engine.addItem("Clásico coordinado","classic")
        from neural_music_model import available as neural_music_available
        if neural_music_available():
            self.song_engine.addItem(
                "Neuronal multipista · candidato Review","neural")
        else:
            self.song_engine.addItem(
                "Neuronal multipista · falta entrenar","missing")
            self.song_engine.model().item(1).setEnabled(False)
        engine_row.addWidget(self.song_engine,1)
        self.review_engine=QPushButton("Revisar candidato",form)
        self.review_engine.setObjectName("reviewNeuralSongModel")
        self.review_engine.setEnabled(neural_music_available())
        self.review_engine.setToolTip(
            "Comparar resultados sobre canciones reservadas y "
            "autorizar manualmente el candidato; sin promoción automática")
        self.review_engine.clicked.connect(self.review_candidate)
        engine_row.addWidget(self.review_engine)
        engine_wrap.addLayout(engine_row)
        management=QHBoxLayout()
        self.approve_neural=QPushButton(
            "Aprobar e instalar modelo…",form)
        self.approve_neural.setObjectName("approveReviewedNeuralModel")
        self.approve_neural.setToolTip(
            "Promoción manual de candidato con test superado; "
            "nunca se hace automáticamente")
        self.approve_neural.clicked.connect(self.promote_candidate)
        management.addWidget(self.approve_neural)
        self.restore_neural=QPushButton(
            "Restaurar modelo anterior…",form)
        self.restore_neural.setObjectName("rollbackNeuralMusicModel")
        self.restore_neural.clicked.connect(self.rollback_candidate)
        management.addWidget(self.restore_neural)
        management.addStretch(1)
        engine_wrap.addLayout(management)
        # A numeric box alone was not enough; the same real controls
        # now have short synchronized sliders and adjacent value fields.
        self.neural_creativity=QSpinBox(engine_box)
        self.neural_creativity.setObjectName("songNeuralCreativity")
        self.neural_creativity.setRange(30,200)
        self.neural_creativity.setValue(100)
        self.neural_creativity.setSuffix(" %")
        self.neural_density=QSpinBox(engine_box)
        self.neural_density.setObjectName("songNeuralDensity")
        self.neural_density.setRange(25,100)
        self.neural_density.setValue(65)
        self.neural_density.setSuffix(" %")
        self._neural_sliders={}
        neuron=QHBoxLayout()
        neuron.setSpacing(5)
        for key,title,spin in (
            ("creativity","Creatividad neuronal",self.neural_creativity),
            ("density","Densidad musical",self.neural_density)):
            part=QWidget(engine_box)
            line=QHBoxLayout(part)
            line.setContentsMargins(0,0,0,0)
            line.setSpacing(4)
            label=QLabel(title,part)
            label.setFixedWidth(135)
            line.addWidget(label,0)
            slider=QSlider(Qt.Horizontal,part)
            slider.setObjectName("songSlider_"+key)
            slider.setRange(spin.minimum(),spin.maximum())
            slider.setValue(spin.value())
            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(slider.setValue)
            line.addWidget(slider,1)
            spin.setFixedWidth(68)
            line.addWidget(spin,0)
            neuron.addWidget(part,1)
            self._neural_sliders[key]=slider
        engine_wrap.addLayout(neuron)
        self.review_state=QLabel(
            "Modelo neuronal candidato pendiente de revisión manual.",form)
        self.review_state.setObjectName("neuralReviewState")
        self.review_state.setStyleSheet(
            "color:#f5c8a5;font-weight:700;font-size:11px")
        engine_wrap.addWidget(self.review_state)
        container.addWidget(engine_box)
        self.song_engine.currentIndexChanged.connect(
            self._engine_changed)
        self.neural_creativity.valueChanged.connect(
            self._engine_changed)
        self.neural_density.valueChanged.connect(
            self._engine_changed)
        self._engine_changed()
        layout.addWidget(form)
        self.timeline=QPlainTextEdit(page)
        self.timeline.setObjectName("songPlanTimeline")
        self.timeline.setReadOnly(True)
        self.timeline.setMinimumHeight(140)
        self.timeline.setMaximumHeight(230)
        layout.addWidget(self.timeline)
        # Generation controls are in the fixed dialog footer, above
        # "Cerrar", so scrolling never hides Generate.
        self.song_status=QLabel(
            "Los cambios generados quedarán en memoria hasta guardar MIDI.",
            page)
        self.song_status.setWordWrap(True)
        layout.addWidget(self.song_status)
        layout.addStretch(1)
        for control in self._song_controls.values():
            control.valueChanged.connect(self.refresh_plan)
        self.song_source.currentIndexChanged.connect(self.refresh_plan)
        self.song_style.currentIndexChanged.connect(self.refresh_plan)
        self.refresh_plan()
        return page

    def _engine_changed(self,*args):
        choice=self.song_engine.currentData()
        self.tab._neural_song_engine=choice
        self.tab._neural_generation_controls={
            "creativity":int(self.neural_creativity.value()),
            "density":int(self.neural_density.value()),
            "seed":1735}
        if hasattr(self,"review_state"):
            self.review_state.setText(
                "Candidato autorizado para esta sesión · Review"
                if self._candidate_reviewed else
                "Candidato pendiente de aprobación; clásico por defecto.")
        if hasattr(self,"timeline"):
            self.refresh_plan()

    def review_candidate(self):
        import json
        from neural_music_model import NeuralMusicModel,active_model_dir
        from neural_music_registry import candidates,get_approved
        try:
            existing=candidates()
            active=get_approved()
            # candidates() devuelve NOMBRES, no rutas. Resolverlos desde el
            # almacén local; en el .app la carpeta de trabajo NO es modelos/.
            candidate=(active_model_dir()/existing[0] if existing else active)
            model=NeuralMusicModel(candidate)
        except (OSError,ValueError,KeyError) as error:
            QMessageBox.warning(self,"Modelo no disponible",str(error))
            return False
        report=model.validation_report
        result=report.get("metrics",{})
        lines=[
            "Esta versión es un CANDIDATO EXPERIMENTAL local.",
            "Redes independientes para acordes, melodía y bajo.",
            "Batería: red neuronal existente.",
            "",
            "Pruebas sobre canciones completas no usadas en entrenamiento:"]
        for role in ("chord","melody","bass"):
            info=result.get(role,{})
            improvement=info.get(
                "improvement_over_unigram_percent","?")
            lines.append(f"· {role}: {improvement}% menos error "
                         "que la línea base de frecuencias.")
        lines.extend([
            "",
            "La predicción musical NO garantiza una composición profesional.",
            "No se cargan ni distribuyen tus MIDI originales.",
            "No habrá sustitución automática del motor principal.",
            "¿Autorizar USAR este candidato durante la sesión actual?",
        ])
        reply=QMessageBox.question(
            self,"Review · Modelo neuronal multipista",
            "\n".join(lines),
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
        if reply!=QMessageBox.Yes:return False
        self._candidate_reviewed=True
        self.tab._neural_model_reviewed=True
        self.tab._neural_model_path=str(model.path)
        self._review_candidate_name=model.path.name
        self._engine_changed()
        self.review_state.setText(
            "Candidato autorizado para esta sesión · sin promoción automática")
        return True

    def promote_candidate(self):
        from neural_music_registry import promote,candidates
        try:
            found=candidates()
            if not found:
                raise ValueError("No hay candidatos entrenados")
            model_name=getattr(self,"_review_candidate_name",None)
            if model_name not in found:
                raise ValueError(
                    "Revisa el candidato específico antes de activarlo")
            choice=QMessageBox.question(
                self,"Promoción manual · modelo neuronal",
                "Se activará el candidato validado: " + model_name + "\n"
                "La versión aprobada anterior quedará disponible para "
                "rollback. Solo modelos; no se copian canciones ni MIDI. "
                "¿Aprobar e instalar expresamente esta versión?",
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
            if choice!=QMessageBox.Yes:return False
            path=promote(model_name,approved_by_user=True)
            self._candidate_reviewed=True
            self.tab._neural_model_reviewed=True
            self.tab._neural_model_path=str(path)
            self._engine_changed()
            self.review_state.setText(
                "Motor aprobado manualmente: "+path.name)
            return True
        except (OSError,ValueError,PermissionError,KeyError) as err:
            QMessageBox.warning(self,"No se activó el modelo",str(err))
            return False

    def rollback_candidate(self):
        from neural_music_registry import rollback
        choice=QMessageBox.question(
            self,"Restaurar motor neuronal",
            "¿Restaurar la versión anteriormente aprobada? "
            "La operación no modifica MIDI ni proyectos.",
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
        if choice!=QMessageBox.Yes:return False
        try:
            path=rollback(approved_by_user=True)
            self.tab._neural_model_path=str(path)
            self.review_state.setText("Restaurado modelo: "+path.name)
            return True
        except (OSError,ValueError,PermissionError) as err:
            QMessageBox.warning(self,"Rollback no disponible",str(err))
            return False

    def _make_plan(self):
        settings={key:control.value()
                  for key,control in self._song_controls.items()}
        return plan_song(**settings,
            style=self.song_substyle.currentData(),
            source=self.song_source.currentData())

    def refresh_plan(self,*args):
        # A fade only exists in an outro. Keep the two visible controls
        # coherent instead of leaving an impossible plan after moving a slider.
        fade=self._song_controls["fade_seconds"]
        slider=self._song_sliders["fade_seconds"]
        enabled=self._song_controls["outro_bars"].value()>0
        if not enabled:
            with QSignalBlocker(fade),QSignalBlocker(slider):
                fade.setValue(0);slider.setValue(0)
        fade.setEnabled(enabled);slider.setEnabled(enabled)
        try:
            plan=self._make_plan()
        except (ValueError,TypeError) as error:
            self.timeline.setPlainText(str(error))
            if hasattr(self,"generate_song"):
                for action in (self.generate_song,self.song_only_drum,self.song_only_harmony,self.song_only_melody):action.setEnabled(False)
            return
        if hasattr(self,"generate_song"):
            available=getattr(self.tab,"_isolated_director",None) is None
            for action in (self.generate_song,self.song_only_drum,self.song_only_harmony,self.song_only_melody):action.setEnabled(available)
        bpm=self._song_controls["tempo"].value()
        bars=song_bars(plan)
        meter=self.tab.piano.current_meter()
        duration=round(bars*60/bpm*meter[0]*4/meter[1])
        lines=[
            f"{bars} compases · aprox. {duration//60}:{duration%60:02d}"
            f" · {len(plan)} secciones · {bpm} BPM",
            f"Origen: {self.song_source.currentText()} · "
            f"Estilo: {self.song_style.currentText()} · "
            f"Preset: {self.song_substyle.currentText()}",
            f"Motor: {self.song_engine.currentText()}",
            "--------------------------------------------------------"]
        for item in plan:
            lines.append(
                f"{item.start_bar+1:03d}–{item.end_bar:03d}  "
                f"{item.label:<18} {item.bars:2d} compases   "
                "Batería + acordes + melodía")
        self.timeline.setPlainText("\n".join(lines))

    def _generate(self,only_role=None):
        from director_isolated_runtime import start_isolated
        if getattr(self.tab, "_isolated_director", None) is not None:
            self.song_status.setText("Ya hay una generación en curso.")
            return
        try:
            plan=self._make_plan()
        except (ValueError,TypeError) as error:
            QMessageBox.warning(self,"Estructura inválida",str(error))
            return
        tab=self.tab
        chosen_engine=self.song_engine.currentData()
        if chosen_engine=="neural" and not self._candidate_reviewed:
            if not self.review_candidate():
                self.song_status.setText(
                    "Generación cancelada: candidato no autorizado.")
                return
        if chosen_engine=="missing":
            QMessageBox.warning(
                self,"Red neuronal no instalada",
                "Entrena primero el motor neuronal multipista.")
            return
        from composition_style_presets import drum_style_for
        from composition_song_style import apply_shared_style
        substyle=self.song_substyle.currentData()
        profile,style_notice=drum_style_for(
            substyle,[tab.drum_ai_style.itemData(i)
                      for i in range(tab.drum_ai_style.count())])
        drum_idx=tab.drum_ai_style.findData(profile)
        if drum_idx>=0:
            tab.drum_ai_style.setCurrentIndex(drum_idx)
        rhythmic_style=apply_shared_style(tab,substyle)
        if rhythmic_style is None and only_role not in ("drum",):
            QMessageBox.warning(self,"Preset no disponible",
                "Este subestilo no tiene patrón simbólico para "
                "melodía y acordes. No se ha generado nada.")
            return
        actions=(self.generate_song,self.song_only_drum,
                 self.song_only_harmony,self.song_only_melody)
        for button in actions:
            button.setEnabled(False)
        self.song_status.setText(
            "Generación aislada en curso. La reproducción sigue disponible.")
        def restore_buttons():
            for button in actions:
                button.setEnabled(True)
            self._generation_job=None
        meter=tab.piano.current_meter()
        history_meta=dict(genre=self.song_style.currentText(), style=self.song_substyle.currentText(),
                          bpm=int(self._song_controls["tempo"].value()), meter=f"{meter[0]}/{meter[1]}", role=only_role or "full")
        def succeeded(result):
            restore_buttons()
            details=", ".join(f"{k}: +{v}"
                              for k,v in result["counts"].items())
            self.song_status.setText(
                ("Pista seleccionada: "+str(only_role)+". "
                 if only_role else "Canción completa. ")
                + f"Generados {result['bars']} compases en "
                f"{result['sections']} secciones. {details}. "
                + ("Armonía/melodía/bajo: redes neuronales locales. "
                   if chosen_engine=="neural" else
                   (f"Ritmo melódico y armónico: {rhythmic_style}. "
                    if rhythmic_style else
                    "Sin estilo melódico equivalente. "))
                + (style_notice+" " if style_notice else "")
                + "Revisa el resultado y GUARDA el MIDI cuando quieras.")
            self.status.setText("Canción generada: edición en memoria.")
            if hasattr(self,"song_history"):
                try:
                    self.song_history.capture(history_meta,result)
                    self.song_status.setText(self.song_status.text()+" Copia MIDI guardada en el historial.")
                except (OSError,ValueError,RuntimeError,TypeError,KeyError) as error:
                    self.song_status.setText(self.song_status.text()+" No se guardó la copia del historial: "+str(error))
        def failed(reason):
            restore_buttons()
            if getattr(self, "_close_after_cancel", False):
                self._close_after_cancel = False
                QTimer.singleShot(0, self.close)
                return
            self.song_status.setText("No se generó canción: "+str(reason))
            if "cancelad" not in str(reason).lower():
                QMessageBox.warning(
                    self,"Director de composición · sin cambios",str(reason))
        try:
            self._generation_job=start_isolated(
                tab,plan,on_success=succeeded,on_failure=failed,
                source=self.song_source.currentData(),
                tempo=self._song_controls["tempo"].value(),
                fade_seconds=self._song_controls["fade_seconds"].value(),
                only_role=only_role,engine=chosen_engine,
                neural_controls={
                    "creativity":self.neural_creativity.value(),
                    "density":self.neural_density.value(),
                    "seed":int(tab.tools.seed.value())^(__import__("secrets").randbits(32) if tab.tools.random_each.isChecked() else 0)})
        except (OSError,ValueError,RuntimeError) as error:
            failed(str(error))

    def closeEvent(self,event):
        job=getattr(self, "_generation_job", None)
        if job is not None and not getattr(job, "_done", False):
            self._close_after_cancel = True
            job.cancel()
            event.ignore()
            return
        for signal,slot in self._mirror_cleanup:
            try:signal.disconnect(slot)
            except (RuntimeError,TypeError):pass
        self._mirror_cleanup.clear()
        QSettings("StemMIDI Studio","Composition Director").setValue(
            "floating_window_geometry",self.saveGeometry())
        compact=getattr(self,"_compact_drum",None)
        if compact is not None:compact.restore()
        self.tab._dock_ai_panel()
        super().closeEvent(event)
