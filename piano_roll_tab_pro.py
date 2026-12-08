"""Piano Roll tab only: full editor + real floating tools in a professional dock.

Moves the exact existing tool widgets between the tab and the floating card.
No change to playback, MIDI algorithms, other tabs, or the float's native UI.
"""
from __future__ import annotations
import math
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSignalBlocker, QObject, QEvent, QPoint, QUrl, QMimeData
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QMenu,
    QFrame, QWidget, QLabel, QHBoxLayout, QVBoxLayout, QGridLayout,
    QTabWidget, QScrollArea, QSplitter, QLayout, QSizePolicy,
    QAbstractItemView, QProgressBar, QListWidgetItem, QComboBox, QPushButton, QSlider, QCheckBox, QSpinBox, QDoubleSpinBox,
    QGraphicsRectItem, QGraphicsSimpleTextItem
)


class _PianoMidiDrop(QObject):
    """Accept local MIDI drops from Results/mixer on the real project list."""
    def __init__(self,owner,widget):
        super().__init__(widget)
        self.owner=owner
        self.list=widget
        widget.setAcceptDrops(True)
        widget.viewport().setAcceptDrops(True)
        widget.setDragEnabled(True)
        widget.setDragDropMode(QAbstractItemView.DragDrop)
        widget.installEventFilter(self)
        widget.viewport().installEventFilter(self)

    def eventFilter(self,obj,event):
        if (self.owner._floating or
                obj not in (self.list,self.list.viewport())):
            return False
        kind=event.type()
        if kind in (QEvent.DragEnter,QEvent.DragMove,QEvent.Drop):
            from results_dragdrop import valid_mime_paths
            paths=valid_mime_paths(event.mimeData())
            valid=bool(paths and all(p.suffix.lower() in
                            ('.mid','.midi','.kar') for p in paths))
            if not valid:
                event.ignore()
                return True
            if kind==QEvent.Drop:
                for file in paths:
                    if not self.owner._load_project_midi(file):
                        event.ignore()
                        return True
                event.setDropAction(Qt.CopyAction)
                event.accept()
            else:
                event.setDropAction(Qt.CopyAction)
                event.accept()
            return True
        return False


class _PianoCatalogDrag(QObject):
    """Los elementos del catálogo se arrastran con rutas reales QUrl."""
    def __init__(self, owner):
        super().__init__(owner.tools.files)
        self.owner=owner
        self.widget=owner.tools.files
        self.start=None
        self.entry=None
        self.widget.viewport().installEventFilter(self)

    def eventFilter(self,obj,event):
        if self.owner._floating or obj is not self.widget.viewport():
            return False
        kind=event.type()
        if kind==QEvent.MouseButtonPress and event.button()==Qt.LeftButton:
            self.start=event.position().toPoint()
            self.entry=self.widget.itemAt(self.start)
        elif kind==QEvent.MouseButtonRelease:
            self.start=None
            self.entry=None
        elif (kind==QEvent.MouseMove and self.start is not None
              and event.buttons() & Qt.LeftButton):
            if (event.position().toPoint()-self.start).manhattanLength()<QApplication.startDragDistance():
                return False
            item=self.entry
            self.start=None
            self.entry=None
            if item is None:return False
            path=Path(str(item.data(Qt.UserRole) or ""))
            if not path.is_file() or path.suffix.lower() not in ('.mid','.midi','.kar'):
                return False
            drag=QDrag(self.widget)
            mime=QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(path.resolve()))])
            drag.setMimeData(mime)
            drag.exec(Qt.CopyAction)
            return True
        return False


class _PianoRollCanvasDrop(QObject):
    """Inserta un MIDI en una pista nueva en el cursor, sin borrar el rollo."""
    def __init__(self,owner):
        view=owner.piano.view
        super().__init__(view)
        self.owner=owner
        self.view=view
        view.setAcceptDrops(True)
        view.viewport().setAcceptDrops(True)
        view.installEventFilter(self)
        view.viewport().installEventFilter(self)

    def eventFilter(self,obj,event):
        if self.owner._floating or obj not in (self.view,self.view.viewport()):
            return False
        kind=event.type()
        if kind not in (QEvent.DragEnter,QEvent.DragMove,QEvent.Drop):return False
        from results_dragdrop import valid_mime_paths
        paths=valid_mime_paths(event.mimeData())
        if not paths and getattr(event,"source",lambda:None)() is self.owner.tools.files:
            paths=[Path(str(item.data(Qt.UserRole)))
                   for item in self.owner.tools.files.selectedItems()]
        valid=bool(paths and all(path.is_file() and
                   path.suffix.lower() in ('.mid','.midi','.kar') for path in paths))
        if not valid:
            event.ignore()
            return True
        if kind==QEvent.Drop:
            if not all(self.owner._append_imported_midi(path) for path in paths):
                event.ignore()
                return True
        event.setDropAction(Qt.CopyAction)
        event.accept()
        return True


class PianoRollTabPro:
    def __init__(self, main):
        self.main=main
        self.piano=main.workbench.piano
        # El transporte del editor usa FluidSynth con las notas EN MEMORIA,
        # igual que la ventana flotante: no la última versión guardada.
        self.piano._studio_tab=self
        home=main.studio_home
        self.home=home
        self.bridge=home._floating_manager.advanced_parity_bridges[home.piano_card]
        assert self.bridge.kind=='piano'
        self.tools=self.bridge.expanded.piano_tools
        self._packed=False
        self._floating=False
        self._piano_default_settings=None
        self._preset_soundfont_initialised=False
        self._ai_dialog=None
        self._composer_window=None
        self._drum_option_cache={}
        self._shared_section_enabled=False
        self._shared_section_context=None
        self._director_running=False
        self._build_workspace()
        self._capture_tools()
        self._pack_tools()
        self._organize_top_and_left()
        self._connect_soundfont_to_composer()
        self._rearrange_tool_tabs()
        self._build_drum_ai_panel()
        self._install_ai_director_launcher()
        self._fix_tab_keyboard_zoom()
        # Piano Roll only: recorder occupies the unused lower-left curve
        # gutter and numbered rolls live under the SF2 instrument selector.
        from piano_roll_recorder import PianoRollMidiRecorder
        self.recorder=PianoRollMidiRecorder(self)
        self._sync_meter_selector()
        self._build_role_edit_buttons()
        from piano_role_soundfonts import install
        install(self)
        from piano_role_compact_selector import CompactRoleSoundFont
        self.role_soundfonts.compact=CompactRoleSoundFont(self.role_soundfonts)
        self.role_soundfonts.compact.attach_to_route()
        QApplication.instance().aboutToQuit.connect(self.recorder.close)
        self._bridge_to_float=self.bridge.to_floating
        self._bridge_to_tab=self.bridge.to_tab
        self.bridge.to_floating=self._to_floating
        self.bridge.to_tab=self._to_tab
        # No extra timer or file scan while other tabs are visible.
        main.tabs.currentChanged.connect(self._tab_changed)
        self.piano.midiOpened.connect(self._on_midi_opened)
        self._last_audio_revision=getattr(self.piano,"_edit_revision",0)
        self.piano.notesChanged.connect(self._refresh_live_edited_midi)
        self._vu_timer=QTimer(self.piano)
        self._vu_timer.setInterval(90)
        self._vu_timer.timeout.connect(self._refresh_live_vus)
        self._vu_timer.start()
        QTimer.singleShot(0,self._finish_layout)
        QTimer.singleShot(0,self._apply_global_transport_visibility)
        QTimer.singleShot(0,self._init_composition_if_visible)

    def _build_role_edit_buttons(self):
        """Three exclusive actual track selectors in the lower MIDI editor."""
        from PySide6.QtWidgets import QButtonGroup
        lane=self.expression_editor
        row=QHBoxLayout()
        row.setContentsMargins(2,0,2,0)
        row.setSpacing(4)
        title=QLabel("EDITAR PISTA",lane)
        title.setStyleSheet("color:#89dcf2;font-size:10px;font-weight:700;")
        row.addWidget(title)
        self._role_button_group=QButtonGroup(lane)
        self._role_button_group.setExclusive(True)
        self.role_edit_buttons={}
        for role,label in (("melody","Melodía"),
                           ("chords","Acordes"),("drum","Batería")):
            button=QPushButton(label,lane)
            button.setObjectName("pianoEditRole"+role.title())
            button.setCheckable(True)
            button.setMinimumWidth(76)
            button.setMaximumWidth(96)
            button.setFixedHeight(22)
            button.setStyleSheet("""
                QPushButton{background:#104269;color:#e6f9ff;
                   border:1px solid #458ec0;border-radius:3px;
                   font-weight:700;font-size:10px;padding:1px 4px;}
                QPushButton:checked{background:#1cb5bd;color:#052b38;
                   border:1px solid #a9f6f0;}
                QPushButton:disabled{color:#7392a8;border-color:#274b6a;}
            """)
            button.setToolTip("Seleccionar la pista MIDI de "+label.lower()+
                              " para ver y editar sus notas y eventos.")
            button.clicked.connect(
                lambda _=False,requested=role:self._select_edit_role(requested))
            self._role_button_group.addButton(button)
            self.role_edit_buttons[role]=button
            row.addWidget(button)
        row.addStretch(1)
        # Existing first two rows and canvas remain intact; use the
        # previously blank bottom-of-roll area for the track selectors.
        lane.layout().insertLayout(2,row)
        lane.setMinimumHeight(177)
        lane.setMaximumHeight(234)
        self.piano.tracks_list.currentItemChanged.connect(
            lambda *_:self._refresh_role_edit_buttons())
        self.piano.midiOpened.connect(
            lambda *_:self._refresh_role_edit_buttons())
        self.piano.notesChanged.connect(self._refresh_role_edit_buttons)
        self._refresh_role_edit_buttons()

    def _role_track_indices(self,role):
        from composition_linked_rhythm import track_role
        return [index for index,track in enumerate(self.piano.tracks)
                if track_role(track)==role]

    def _refresh_role_edit_buttons(self):
        if not hasattr(self,"role_edit_buttons"):return
        e=self.piano
        from composition_linked_rhythm import track_role
        selected=(track_role(e.tracks[e.track_index])
                  if e.tracks and 0<=e.track_index<len(e.tracks)
                  else None)
        for role,button in self.role_edit_buttons.items():
            matches=self._role_track_indices(role)
            button.setEnabled(bool(matches))
            if not matches:
                button.setToolTip("Aún no hay pista de "+button.text()+
                    " en este MIDI. Genera esa parte o carga su MIDI.")
            else:
                button.setToolTip(
                    f"Editar {button.text().lower()} · "
                    f"{len(matches)} pista(s) disponible(s) · "
                    "la selección conserva la posición del cursor.")
            with QSignalBlocker(button):
                button.setChecked(bool(matches) and selected==role)

    def _select_edit_role(self,role):
        e=self.piano
        matches=self._role_track_indices(role)
        if not matches:return
        # An empty tagged track must not conceal a populated chord
        # or melody lane when the user clicks the role edit button.
        populated=[i for i in matches if e.tracks[i].get("notes")]
        choice=(e.track_index if e.track_index in populated
                else populated[-1] if populated
                else e.track_index if e.track_index in matches
                else matches[-1])
        item=e.tracks_list.topLevelItem(choice)
        if item is None:return
        guide=int(getattr(e,"_live_seek_tick",0))
        e._preserve_view_on_track_change=True
        try:
            e.tracks_list.setCurrentItem(item)
        finally:
            e._preserve_view_on_track_change=False
        # Changing the note editing focus NEVER changes the insertion time.
        e._live_seek_tick=guide
        e.update_playhead()
        self._refresh_role_edit_buttons()

    def _refresh_live_edited_midi(self):
        """Audition applied MIDI controller changes during Play."""
        revision=getattr(self.piano,"_edit_revision",0)
        if revision==self._last_audio_revision:return
        self._last_audio_revision=revision
        transport=getattr(self,"_direct_transport",None)
        if transport is None or not transport.piano_live.running:return
        try:
            transport.piano_live.refresh_edited_midi()
        except (OSError,ValueError,RuntimeError,TypeError) as exc:
            self.expression_editor.status.setText(
                "No se pudo actualizar la reproducción MIDI: "+str(exc)[:70])

    def _build_workspace(self):
        piano=self.piano
        root=piano.content_layout
        assert root.count()==5,('Unexpected Piano Roll tab contents',root.count())
        # Preserve original header/source chooser (MIDI project selection).
        for name in ('transport','host','edition','grid'):
            item=root.takeAt(1)
            widget=item.widget()
            assert widget is not None,('Missing piano section',name)
            setattr(self,name,widget)
        assert self.host is self.bridge.host
        # The old whole-page scrolling pushed the actual edit grid below
        # the screen. Only individual tool tabs may scroll now.
        root.setSizeConstraint(QLayout.SetDefaultConstraint)
        root.setContentsMargins(7,3,7,5)
        root.setSpacing(4)
        piano.content_page.setMinimumSize(0,0)
        piano.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        piano.page_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        piano.page_scroll.setMinimumSize(0,0)

        self.splitter=QSplitter(Qt.Horizontal,piano.content_page)
        self.splitter.setObjectName('pianoStudioBodySplitter')
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(8)
        self.splitter.setStyleSheet("""
            QSplitter#pianoStudioBodySplitter::handle:horizontal{
              background:#103d65;border-left:2px solid #42b8e6;
              border-right:2px solid #42b8e6;border-radius:3px;
            }
            QSplitter#pianoStudioBodySplitter::handle:horizontal:hover{
              background:#1486ac;border-color:#7defff;
            }
        """)
        self.left=QFrame(self.splitter)
        self.left.setObjectName('pianoStudioEditorCanvas')
        ll=QVBoxLayout(self.left)
        ll.setContentsMargins(0,0,0,0)
        ll.setSpacing(4)
        # Full-width transport: at 1100px a left-only transport could not
        # fit both the progress scrubber and the horizontal stereo meters.
        self.transport.setParent(piano.content_page)
        self.grid.setParent(self.left)
        self.transport.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Maximum)
        self.grid.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        ll.addWidget(self.grid,1)
        # Professional controller editor shares the SAME horizontal time
        # axis and scroll position as the MIDI roll, like FL Studio.
        from piano_roll_expression_lane import ExpressionEditor
        self.expression_editor=ExpressionEditor(piano,self.left)
        ll.addWidget(self.expression_editor,0)
        # The tab already has a MIDI/transport header. Remove the two
        # redundant SectionCard headings and their large padding so the
        # interactive piano grid gets another ~50px on laptop displays.
        for card in (self.transport,self.grid):
            header=card.layout().itemAt(0).widget()
            if header is not None:header.hide()
            card.body.setContentsMargins(6,3,6,3)
            card.body.setSpacing(3)
        self.left.setMinimumWidth(440)

        self.right=QFrame(self.splitter)
        self.right.setObjectName('pianoStudioToolsDock')
        self.right.setStyleSheet("""
          QFrame#pianoStudioToolsDock {background:#051c3d;
            border:1px solid #318bc7;border-radius:5px;}
          QTabWidget#pianoStudioToolsTabs::pane {
            border:1px solid #318bc7;background:#061b3b;
          }
          QTabWidget#pianoStudioToolsTabs QTabBar::tab {
            padding:5px 5px;min-height:22px;font-size:10px;
            margin-right:1px;
          }
        """)
        rl=QVBoxLayout(self.right)
        rl.setContentsMargins(3,3,3,3)
        rl.setSpacing(2)
        # R44: history belongs with ALL Piano Roll tools, not in the
        # global sound-route controls on the left.
        self.history_strip=QFrame(self.right)
        self.history_strip.setObjectName("pianoRollToolsHistoryStrip")
        self.history_strip.setMinimumHeight(34)
        self.history_strip.setMaximumHeight(40)
        self.history_strip.setStyleSheet("""
          QFrame#pianoRollToolsHistoryStrip{
            background:#0b2945;border:1px solid #3977a2;
            border-radius:4px;}
          QFrame#pianoRollToolsHistoryStrip QLabel{
            color:#b7dcf1;border:none;font-size:11px;font-weight:700;}
          QFrame#pianoRollToolsHistoryStrip QPushButton{
            color:#fff;background:#185a83;border:1px solid #4ca4ce;
            border-radius:4px;padding:3px 6px;min-height:23px;
            font-weight:700;font-size:11px;}
          QFrame#pianoRollToolsHistoryStrip QPushButton:hover{
            background:#237eab;}
          QFrame#pianoRollToolsHistoryStrip QPushButton:disabled{
            color:#b9d2dc;background:#254059;border-color:#43607a;}
        """)
        self.history_layout=QHBoxLayout(self.history_strip)
        self.history_layout.setContentsMargins(6,2,6,2)
        self.history_layout.setSpacing(4)
        history_label=QLabel("ACCIONES",self.history_strip)
        self.history_layout.addWidget(history_label,0)
        self.history_layout.addStretch(1)
        rl.addWidget(self.history_strip,0)
        self.tabs=QTabWidget(self.right)
        self.tabs.setObjectName('pianoStudioToolsTabs')
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.ElideRight)
        self.tabs.tabBar().setExpanding(False)
        rl.addWidget(self.tabs,1)
        self.right.setMinimumWidth(380)
        self.right.setMaximumWidth(490)

        self.pages={}
        for key,title in (
            ('project','MIDI'),('correction','Limpiar'),
            ('composition','Componer'),('edition','Editar'),
            ('session','Sesión')
        ):
            area=QScrollArea(self.tabs)
            area.setObjectName('pianoStudioToolsScroll_'+key)
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            inner=QWidget(area)
            inner.setObjectName('pianoStudioToolsContent_'+key)
            body=QVBoxLayout(inner)
            body.setContentsMargins(4,4,4,5)
            body.setSpacing(6)
            body.setAlignment(Qt.AlignTop)
            area.setWidget(inner)
            self.pages[key]=(area,inner,body)
            self.tabs.addTab(area,title)

        # On demand, expose the floating Piano Roll's FluidSynth / SF2
        # program browser and REAL PCM playback in the tab's Session area.
        # Do not open another synth during startup or other module use.
        self._direct_transport=None
        self.tabs.currentChanged.connect(self._tool_tab_changed)

        # The original piano-roll section "Edición, zoom y tempo" is kept
        # intact and MOVED only in this tab; nothing is reconstructed.
        self.edition.setParent(self.pages['edition'][1])
        self.edition.setMinimumWidth(0)
        self.pages['edition'][2].addWidget(self.edition)
        self._make_edition_fit()

        self.splitter.addWidget(self.left)
        self.splitter.addWidget(self.right)
        self.splitter.setStretchFactor(0,7)
        self.splitter.setStretchFactor(1,4)
        root.addWidget(self.transport,0)
        # R41: Tempo del Piano Roll siempre visible aunque Componer
        # esté abierto. La sección Editar no debe esconder su BPM.
        controller=getattr(piano,"_professional_tempo_controller",None)
        if controller is not None:
            tempo_bar=controller.widget
            self.edition.body.removeWidget(tempo_bar)
            tempo_bar.setParent(piano.content_page)
            tempo_bar.setMinimumHeight(34)
            tempo_bar.setMaximumHeight(41)
            root.addWidget(tempo_bar,0)
            tempo_bar.show()
        root.addWidget(self.splitter,1)

        # Avoid an oversized 400px minimum inherited from the floating
        # editor; the editing grid expands with the available actual tab.
        self.roll_split=self.grid.findChild(QSplitter)
        assert self.roll_split is not None
        self._previous_roll_min=self.roll_split.minimumHeight()
        self.roll_split.setMinimumHeight(210)
        self.grid.setMinimumHeight(225)
        self.left.setMinimumHeight(0)
        self.splitter.setMinimumHeight(0)
        self.transport.setMaximumHeight(112)

        # Shared parity host is kept alive for detached mode, but no longer
        # wastes a 500px-high area above the grid in the tab.
        self.host.hide()
        self.host.setParent(piano.content_page)
        self.tabs.setCurrentIndex(self.tabs.indexOf(self.pages['composition'][0]))

    def _organize_top_and_left(self):
        """R35 — only the Piano Roll tab: reclaim both dead transport rows."""
        piano=self.piano
        header=piano.content_layout.itemAt(0).layout()
        assert isinstance(header,QHBoxLayout) and header.count()==3
        source_row=header.itemAt(2).layout()
        assert isinstance(source_row,QHBoxLayout)
        header.removeItem(source_row)
        # Keep the actual stateful choice alive for project synchronization,
        # but the users now select files from the VISIBLE left-hand catalog.
        while source_row.count():
            entry=source_row.takeAt(0)
            if entry.widget() is not None:
                entry.widget().hide()
                entry.widget().setParent(piano.content_page)
        piano.file_label.setMaximumWidth(155)
        piano.file_label.setToolTip(
            "Archivo MIDI actualmente editado; selección de archivos a la izquierda")
        piano.file_label.show()
        header.addWidget(piano.file_label)
        header.setSpacing(5)

        # Move the existing note-edit actions into the title bar rather
        # than leaving an orphan toolbar below the piano roll.
        actions=self.grid.body.itemAt(1).layout()
        assert isinstance(actions,QHBoxLayout)
        for button in (piano.delete_button,piano.copy_button,piano.paste_button):
            actions.removeWidget(button)
            button.setParent(piano.content_page)
            button.setMinimumWidth(0)
            button.setMaximumHeight(29)
            button.setStyleSheet("QPushButton{font-size:11px;padding:3px 6px;}")
            header.addWidget(button)
        # The existing top bar was imposing a width greater than the
        # viewport and creating an OUTER scroll after 'Encajar todo'.
        # Compact only this Piano Roll bar; semantics and click actions stay.
        piano.delete_button.setText("Eliminar")
        piano.delete_button.setToolTip(
            "Eliminar las notas seleccionadas del piano roll")
        piano.fit_roll.setText("Encajar todo")
        piano.fit_roll.setToolTip(
            "Encajar vista completa: todos los compases y alturas MIDI, "
            "sin barras de desplazamiento al estar encajado.")
        actions.removeWidget(piano.listen_toggle)
        piano.listen_toggle.hide()
        piano.listen_toggle.setParent(piano.content_page)
        actions.removeWidget(piano.stats)
        piano.stats.setParent(piano.content_page)
        piano.stats.hide()
        self.grid.body.removeItem(actions)

        # Keep PreviewPlayer as the EXISTING audio backend; remove the
        # redundant bottom transport, its controls and its meter entirely.
        self.grid.body.removeWidget(piano.preview)
        piano.preview.setParent(piano.content_page)
        piano.preview.hide()

        # Existing singleton "Conservar compases y figuras" is a stored
        # internal tempo mode, not an actionable list. Hide the dead combo.
        assert piano.tempo_mode.count()==1
        piano.tempo_mode.hide()
        piano.tempo_mode.setToolTip(
            "Conservar figuras y compases: BPM modifica solo el tempo MIDI")

        # The same genuine MIDI project catalog from the floating view
        # moves above the per-file track/channel list. No duplicate lists.
        self._track_panel=self.roll_split.widget(0)
        self._track_panel.setMinimumWidth(0)
        self._track_panel.setMaximumWidth(16777215)
        self._track_layout=self._track_panel.layout()
        self._track_layout.setContentsMargins(3,3,3,4)
        self._track_layout.setSpacing(4)
        self._project_frame=self._frames[0][0]
        self._project_layout=self._project_frame.layout()
        self._float_file_sizes=(
            self._project_frame.minimumHeight(),self._project_frame.maximumHeight(),
            self._project_frame.sizePolicy(),
            self.tools.files.minimumHeight(),self.tools.files.maximumHeight(),
            self.tools.files.sizePolicy(),
            self.tools.files.acceptDrops(),
            self.tools.files.viewport().acceptDrops(),
            self.tools.files.dragEnabled(),self.tools.files.dragDropMode())
        self._project_frame.setMinimumHeight(0)
        self._project_frame.setMaximumHeight(16777215)
        self._project_frame.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
        # The MIDI file CATALOG is the only vertically elastic element.
        # The R70 fixed 98px list produced a tall blank band ABOVE its title
        # and an unused band BELOW the roll controls.
        self.tools.files.setMinimumHeight(90)
        self.tools.files.setMaximumHeight(16777215)
        self.tools.files.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        # Keep both REAL actions in the same compact row, without creating
        # a second loader or changing the existing Open MIDI callback.
        load_button=next(
            (self._project_layout.itemAt(i).widget()
             for i in range(self._project_layout.count())
             if isinstance(self._project_layout.itemAt(i).widget(),QPushButton)
             and "Cargar MIDI" in self._project_layout.itemAt(i).widget().text()),
            None)
        assert load_button is not None,"El botón Cargar MIDI debe existir"
        self._project_layout.removeWidget(load_button)
        load_button.setParent(self._project_frame)
        load_button.setText("Cargar MIDI")
        self.catalog_load_midi=load_button
        piano.reload_midis.setParent(self._project_frame)
        piano.reload_midis.hide()
        self.add_piano_midi=QPushButton("Añadir a la lista",self._project_frame)
        self.add_piano_midi.setObjectName("pianoRollPublishToFileCatalog")
        self.add_piano_midi.setToolTip(
            "Aprueba y guarda la melodía, acordes y eventos actuales como "
            "archivo MIDI real dentro del proyecto. Permanecerá en la lista "
            "al seleccionar otra canción o al volver a abrir el proyecto.")
        self.add_piano_midi.clicked.connect(self._publish_piano_midi)
        catalog_actions=QHBoxLayout()
        catalog_actions.setContentsMargins(0,0,0,0)
        catalog_actions.setSpacing(3)
        for button,limit in ((load_button,101),
                             (self.add_piano_midi,116)):
            button.setMinimumWidth(0)
            button.setMaximumWidth(limit)
            button.setMinimumHeight(22)
            button.setMaximumHeight(24)
            button.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
            button.setStyleSheet(
                "QPushButton{font-size:10px;font-weight:600;"
                "padding:1px 3px;min-height:20px;}")
            catalog_actions.addWidget(button,0)
            button.show()
        catalog_actions.addStretch(1)
        self._catalog_action_row=catalog_actions
        self._project_layout.addLayout(catalog_actions)
        self._project_drop=_PianoMidiDrop(self,self.tools.files)
        self.tools.files.itemActivated.connect(self.tools.select_file)
        self._track_layout.insertWidget(0,self._project_frame,0)
        self._track_layout.setAlignment(Qt.AlignTop)
        self._track_layout.setSpacing(3)
        # Visually separate the file inventory from the tracks inside it.
        self._track_layout.itemAt(1).widget().setText("PISTAS DEL MIDI SELECCIONADO")
        self.piano.tracks_list.setMinimumHeight(75)
        self.piano.tracks_list.setMaximumHeight(145)

        # The editor can be 300px tall on a laptop. Scroll ONLY the left
        # inspector when needed, never the piano grid or the entire page.
        self._track_scroller=QScrollArea()
        self._track_scroller.setObjectName("pianoProjectTracksInspector")
        self._track_scroller.setFrameShape(QFrame.NoFrame)
        self._track_scroller.setWidgetResizable(True)
        self._track_scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._track_scroller.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._track_scroller.setMinimumWidth(185)
        self._track_scroller.setMaximumWidth(300)
        old=self.roll_split.replaceWidget(0,self._track_scroller)
        assert old is self._track_panel,(old,self._track_panel)
        self._track_scroller.setWidget(old)
        self.roll_split.setSizes([235,max(440,self.roll_split.width()-235)])

        # The MIDI tab is redundant now that its complete real catalog is
        # permanently visible on the left; the other FOUR tools stay intact.
        project_index=self.tabs.indexOf(self.pages['project'][0])
        if project_index>=0:self.tabs.removeTab(project_index)

        # Editor has the real precision number boxes. Both actual sliders
        # are always reachable in a compact row directly above the grid.
        self._build_compact_transport()
        self._assemble_single_top_bar()
        self._simplify_track_inspector()
        self._build_roll_instrument_panel()
        self._dock_roll_sidebar()
        self._catalog_drag=_PianoCatalogDrag(self)
        self._canvas_drop=_PianoRollCanvasDrop(self)
        self.piano.view.setAlignment(Qt.AlignLeft|Qt.AlignTop)
        self._set_catalog_contrast()
        self._refresh_project_files()

    def _build_compact_transport(self):
        piano=self.piano
        transport_scroll=self.transport.body.itemAt(0).widget()
        assert isinstance(transport_scroll,QScrollArea)
        native_row=transport_scroll.widget().layout()
        assert isinstance(native_row,QHBoxLayout)
        pos_row=self.transport.body.itemAt(1).layout()
        assert isinstance(pos_row,QHBoxLayout)
        pos_row.removeWidget(piano.timeline)
        piano.timeline.setParent(transport_scroll.widget())
        pos_row.removeWidget(piano.bar_position)
        piano.bar_position.setParent(transport_scroll.widget())
        piano.timeline.setMinimumWidth(90)
        piano.timeline.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        native_row.insertWidget(native_row.indexOf(piano.position_label),
                                piano.timeline,1)
        native_row.insertWidget(native_row.indexOf(piano.position_label),
                                piano.bar_position)
        # One single horizontal transport row; remove dead position-only
        # row and the empty "POSICIÓN" label.
        for item in list((pos_row.itemAt(i) for i in range(pos_row.count()))):
            if item and item.widget():item.widget().hide()
        self.transport.body.removeItem(pos_row)
        for button in (piano.to_start,piano.rewind,piano.play_roll,
                       piano.pause_roll,piano.stop_roll,piano.forward,piano.to_end):
            button.setMinimumWidth(26)
            button.setMaximumWidth(46 if button is piano.play_roll else 36)
            button.setStyleSheet(
                "QPushButton{font-size:11px;min-height:25px;padding:2px 2px;}")
        # The preset selector belongs to the editing tools, not transport.
        native_row.removeWidget(piano.view_presets_toggle)
        piano.view_presets_toggle.setParent(self.pages['edition'][1])
        self.pages['edition'][2].insertWidget(0,piano.view_presets_toggle)

        # Two genuine stereo meters: source is the same PCM measurement as
        # the player, never a simulated activity visualization.
        from studio_vu_unified import UnifiedPercentBar
        self.meter_panel=QFrame(transport_scroll.widget())
        self.meter_panel.setObjectName('pianoTopHorizontalVus')
        vum=QVBoxLayout(self.meter_panel)
        vum.setContentsMargins(2,0,2,0)
        vum.setSpacing(1)
        self.vus={}
        for channel in ('L','R'):
            row=QHBoxLayout()
            row.setContentsMargins(0,0,0,0)
            row.setSpacing(3)
            label=QLabel(channel,self.meter_panel)
            label.setFixedWidth(10)
            row.addWidget(label)
            meter=UnifiedPercentBar(self.meter_panel)
            meter.setRange(0,100)
            meter.setValue(0)
            meter.setTextVisible(False)
            meter.setFixedHeight(8)
            meter.setFixedWidth(95)
            row.addWidget(meter)
            vum.addLayout(row)
            self.vus[channel]=meter
        native_row.insertWidget(native_row.indexOf(piano.position_label),
                                self.meter_panel,0)
        self.transport.setMaximumHeight(120)

        # The two real existing zoom sliders, with their exact numeric
        # editors, are permanently accessible directly under transport.
        zoom_row=QHBoxLayout()
        zoom_row.setContentsMargins(4,0,4,0)
        zoom_row.setSpacing(5)
        for label,slider,digit in (
            ('Zoom H',piano.zoom,piano.zoom_digit),
            ('Zoom V',piano.zoom_vertical,piano.zoom_vertical_digit)):
            zoom_row.addWidget(QLabel(label),0)
            slider.setParent(self.transport)
            slider.setMinimumWidth(48)
            slider.setMaximumWidth(190)
            zoom_row.addWidget(slider,1)
            digit.setParent(self.transport)
            digit.setMinimumWidth(68)
            digit.setMaximumWidth(103)
            zoom_row.addWidget(digit,0)
        zoom_row.addStretch(0)
        self.transport.body.addLayout(zoom_row)
        transport_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        transport_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        transport_scroll.setFixedHeight(40)

    def _assemble_single_top_bar(self):
        """Exactly one top bar: title, real transport, scrub, stereo VU,
        timer, horizontal and vertical zoom. No separate toolbar or dropdown.
        """
        piano=self.piano
        root=piano.content_layout
        header=root.itemAt(0).layout()
        assert isinstance(header,QHBoxLayout)
        title=header.itemAt(0).widget()
        assert isinstance(title,QLabel)
        title.setText("PIANO ROLL")
        title.setToolTip("Editor de notas MIDI")
        title.setMinimumWidth(72)
        title.setMaximumWidth(106)
        title.setStyleSheet("font-weight:800;font-size:12px;")
        while header.count()>1:
            item=header.takeAt(1)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().setParent(piano.content_page)
        # The R35 transport scroll widget is no longer a scrolling row.
        native=self.transport.body.itemAt(0).widget().widget().layout()
        assert isinstance(native,QHBoxLayout)
        buttons=(piano.to_start,piano.rewind,piano.play_roll,
                 piano.pause_roll,piano.stop_roll,piano.forward,piano.to_end)
        ordered=(*buttons,piano.loop_toggle,piano.follow_cursor,
                 piano.timeline,self.meter_panel,piano.position_label)
        # Consola de transporte unificada, sin siete cajas dispersas.
        self.transport_cluster=QFrame(piano.content_page)
        self.transport_cluster.setObjectName('pianoNeonTransportCluster')
        self.transport_cluster.setStyleSheet(
            'QFrame#pianoNeonTransportCluster{'
            'background:qlineargradient(x1:0,y1:0,x2:0,y2:1,'
            'stop:0 #0f344f,stop:1 #071e34);'
            'border:1px solid #3181a7;border-radius:9px;}')
        cluster=QHBoxLayout(self.transport_cluster)
        cluster.setContentsMargins(4,2,4,2)
        cluster.setSpacing(3)
        header.addWidget(self.transport_cluster,0)
        for widget in ordered:
            native.removeWidget(widget)
            widget.setParent(piano.content_page)
            if widget in buttons:
                widget.setMaximumWidth(36 if widget is not piano.play_roll else 55)
                widget.setMinimumWidth(27)
                is_play=(widget is piano.play_roll)
                widget.setStyleSheet(
                    'QPushButton{'
                    'color:#d7f3ff;font-size:12px;font-weight:750;'
                    'min-height:27px;padding:2px 5px;'
                    'border-radius:6px;'
                    'border:1px solid '+('#41d9d1' if is_play else '#397da5')+';'
                    'background:qlineargradient(x1:0,y1:0,x2:0,y2:1,'
                    'stop:0 '+('#127b8e' if is_play else '#19466a')+','
                    'stop:1 '+('#064052' if is_play else '#09283f')+');}'
                    'QPushButton:hover{border:1px solid #8cf8ef;'
                    'background:#245c79;}'
                    'QPushButton:pressed{background:#064652;'
                    'border:1px solid #40edbd;}'
                    'QPushButton:disabled{color:#7890a0;'
                    'background:#13283b;border-color:#273e51;}')
            if widget in buttons:
                cluster.addWidget(widget)
            elif widget is piano.timeline:
                widget.setMinimumWidth(65)
                widget.setMaximumWidth(16777215)
                widget.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
                header.addWidget(widget,1)
            else:
                header.addWidget(widget,0)
            widget.show()
        piano.loop_toggle.setText("↻ Bucle")
        piano.loop_toggle.setFixedWidth(98)
        piano.loop_toggle.setFixedHeight(33)
        piano.loop_toggle.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        piano.loop_toggle.setStyleSheet(
            'QCheckBox{padding:5px 6px;min-height:23px;'
            'border:1px solid #3b83a2;border-radius:6px;'
            'background:#0b2b40;color:#b4ddec;font-weight:700;}'
            'QCheckBox:checked{background:#a56112;'
            'border:1px solid #ffc65c;color:#fff5d2;}'
            'QCheckBox::indicator{width:12px;height:12px;}')
        piano.follow_cursor.setText("Seguir cursor")
        self.meter_panel.setMaximumWidth(100)
        piano.position_label.setMinimumWidth(77)
        piano.position_label.setMaximumWidth(100)
        piano.position_label.setStyleSheet("font-size:10px;")
        # Edición y encaje son acciones permanentes de la MISMA barra
        # que Play/Stop. Sin ocultarlas en el inspector o desplegables.
        for button,title,wide in (
            (piano.delete_button,"Eliminar",74),
            (piano.copy_button,"Copiar",50),
            (piano.paste_button,"Pegar",49)):
            header.removeWidget(button)
            button.setParent(piano.content_page)
            button.setText(title)
            button.setMinimumWidth(0)
            button.setMaximumWidth(wide)
            button.setStyleSheet("QPushButton{font-size:10px;padding:2px 3px;min-height:26px;}")
            header.addWidget(button,0)
            button.show()
        piano.fit_roll.setParent(piano.content_page)
        piano.fit_roll.setText("Encajar todo")
        piano.fit_roll.setToolTip(
            "Encajar vista completa: todas las notas, alturas y compases "
            "del MIDI, sin desplazar la vista")
        piano.fit_roll.setMinimumWidth(0)
        piano.fit_roll.setMaximumWidth(137)
        piano.fit_roll.setStyleSheet("QPushButton{font-size:10px;padding:2px 3px;min-height:26px;}")
        header.addWidget(piano.fit_roll,0)
        piano.fit_roll.show()
        # The musical bar counter and precise zoom numbers still receive
        # state updates internally; they are not extra visible controls.
        for widget in (piano.bar_position,piano.file_label,
                       piano.zoom_digit,piano.zoom_vertical_digit):
            widget.setParent(piano.content_page)
            widget.hide()
        for label,slider in (("H",piano.zoom),("V",piano.zoom_vertical)):
            caption=QLabel(label,piano.content_page)
            caption.setFixedWidth(12)
            caption.setToolTip("Zoom horizontal" if label=="H"
                               else "Zoom vertical")
            header.addWidget(caption,0)
            slider.setParent(piano.content_page)
            slider.setMinimumWidth(43)
            slider.setMaximumWidth(102)
            slider.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
            slider.setToolTip("Zoom "+("horizontal" if label=="H" else "vertical"))
            header.addWidget(slider,1)
            slider.show()
        header.setSpacing(3)
        header.setContentsMargins(2,0,2,0)
        root.removeWidget(self.transport)
        self.transport.hide()
        self._title_bar=header
        self._title_label=title

    def _simplify_track_inspector(self):
        """One selected track at a time; other channels via the dropdown."""
        p=self.piano
        lay=self._track_layout
        # Library title and style belong exclusively to the docked tab.
        caption=self._project_layout.itemAt(0).widget()
        assert isinstance(caption,QLabel)
        self._floating_catalog_caption=caption.text()
        caption.setText("ARCHIVOS DEL PROYECTO")
        # Delete only the redundant Refresh button from this tab. No
        # change to the floating window and no new mandatory refresh.
        self._project_layout.removeWidget(p.reload_midis)
        p.reload_midis.hide()
        p.reload_midis.setParent(p.content_page)

        # The actual QTreeWidget remains the authoritative model; show a
        # single selected track using a QComboBox instead of many rows.
        track_label=lay.itemAt(1).widget()
        assert isinstance(track_label,QLabel)
        # A permanently visible header plus expanding spacer used the
        # entire lower sidebar for a one-track MIDI. The compact track
        # picker is shown only if there are at least TWO tracks.
        track_label.setText("PISTA SELECCIONADA")
        track_label.hide()
        p.tracks_list.hide()
        self.track_choice=QComboBox(self._track_panel)
        self.track_choice.setObjectName('pianoSelectedInternalTrack')
        self.track_choice.setToolTip(
            "Una sola pista visible. Abre la lista para elegir otra "
            "pista interna del MIDI; la rejilla cambia automáticamente.")
        self.track_choice.setMinimumWidth(0)
        self.track_choice.setMinimumHeight(22)
        self.track_choice.setMaximumHeight(24)
        # Qt derives QComboBox.minimumSizeHint() from the LONGEST track
        # title. Without an ignored horizontal size policy, that hint
        # stretches the scroll area's inner panel to 253px while its
        # viewport is only 226px. The right-hand blue borders of all
        # sidebar cards then disappear under the keyboard. A compact
        # minimum content length keeps the full inspector inside the
        # viewport; users can still open the dropdown for the full title.
        self.track_choice.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.track_choice.setMinimumContentsLength(4)
        self.track_choice.setSizePolicy(
            QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.track_choice.setToolTip(
            self.track_choice.toolTip()+
            " Solo aparece cuando hay varias pistas internas.")
        lay.insertWidget(2,self.track_choice,0)
        self.track_choice.currentIndexChanged.connect(self._choose_internal_track)
        p.tracks_list.currentItemChanged.connect(
            lambda current,previous:self._sync_internal_track_choice())
        p.midiOpened.connect(lambda _:self._sync_internal_track_choice())
        p.notesChanged.connect(self._sync_internal_track_if_changed)

        # Remove note-properties widgets and 'Quantize selected' from left;
        # all advanced edit controls remain in the existing EDITAR tool tab.
        for index in range(lay.count()):
            item=lay.itemAt(index)
            widget=item.widget()
            if widget is p.tracks_list or widget is self._project_frame:
                continue
            if widget is not None:
                txt=widget.text().strip() if isinstance(widget,QLabel) else (
                    widget.text().strip() if hasattr(widget,'text') else "")
                if txt.startswith("Nota seleccionada") or widget is p.selected_label:
                    widget.hide()
                if widget.objectName()=="inner" or txt.startswith("Cuantizar pista"):
                    widget.hide()
            if item.layout() is not None:
                inner=item.layout()
                if any(inner.itemAt(i).widget() is p.velocity
                       for i in range(inner.count())):
                    for i in range(inner.count()):
                        inner_item=inner.itemAt(i)
                        if inner_item.widget() is not None:
                            inner_item.widget().hide()
        # Eliminar/Copiar/Pegar permanecen arriba junto al transporte.
        self._sync_internal_track_choice()

    def _sync_internal_track_choice(self):
        if not hasattr(self,'track_choice'):return
        tree=self.piano.tracks_list
        current=tree.currentItem()
        selected=tree.indexOfTopLevelItem(current) if current else -1
        with QSignalBlocker(self.track_choice):
            self.track_choice.clear()
            for i in range(tree.topLevelItemCount()):
                item=tree.topLevelItem(i)
                # Only the currently selected track is displayed in the
                # closed control, while every other track can be chosen.
                self.track_choice.addItem(
                    item.text(0)+" · "+item.text(1)+" notas",i)
            if selected>=0:
                self.track_choice.setCurrentIndex(selected)
        multiple=tree.topLevelItemCount()>1
        self.track_choice.setEnabled(multiple)
        self.track_choice.setVisible(multiple and not self._floating)

    def _sync_internal_track_if_changed(self):
        if not hasattr(self,'track_choice'):return
        tree=self.piano.tracks_list
        if self.track_choice.count()!=tree.topLevelItemCount():
            self._sync_internal_track_choice()
        elif 0<=tree.indexOfTopLevelItem(tree.currentItem())<self.track_choice.count():
            i=tree.indexOfTopLevelItem(tree.currentItem())
            item=tree.topLevelItem(i)
            label=item.text(0)+" · "+item.text(1)+" notas"
            if self.track_choice.itemText(i)!=label:
                with QSignalBlocker(self.track_choice):
                    self.track_choice.setItemText(i,label)

    def _choose_internal_track(self,index):
        item=self.piano.tracks_list.topLevelItem(index)
        if item is not None:
            self.piano.tracks_list.setCurrentItem(item)

    def _set_catalog_contrast(self):
        catalog=self.tools.files
        self._float_catalog_qss=catalog.styleSheet()
        self._tab_catalog_qss="""
        QListWidget#rollMidiFiles {
          color:#e7f9ff;background:#071a34;
          alternate-background-color:#0b2b4b;
          border:1px solid #38aee7;border-radius:3px;
          selection-background-color:#075d91;
          selection-color:#ffffff;font-size:12px;
        }
        QListWidget#rollMidiFiles::item {
          color:#e7f9ff;background:#09213e;
          min-height:23px;padding:2px 5px;
          border-bottom:1px solid #16476b;
        }
        QListWidget#rollMidiFiles::item:alternate {
          background:#103351;color:#e7f9ff;
        }
        QListWidget#rollMidiFiles::item:selected {
          background:#086fa7;color:#ffffff;
          border-left:3px solid #58f3e4;
        }
        QListWidget#rollMidiFiles::item:hover {
          background:#17527a;color:#ffffff;
        }
        """
        catalog.setAlternatingRowColors(True)
        catalog.setStyleSheet(self._tab_catalog_qss)

    def _build_drum_ai_panel(self):
        """R67: compact inline generator immediately after composer controls."""
        from drum_ai_generator import load_model,available_styles,training_summary
        self._drum_ai_model=None
        # Unlike R66, the panel lives inside the composition's natural
        # vertical flow, NOT as a fixed footer at the bottom of the dock.
        footer=QFrame(self.tools)
        footer.setObjectName("pianoDrumAIFooter")
        footer.setStyleSheet(
            "QFrame#pianoDrumAIFooter{background:transparent;border:none;}")
        footer_layout=QVBoxLayout(footer)
        footer_layout.setContentsMargins(0,0,0,0)
        footer_layout.setSpacing(1)
        self.drum_ai_actions=QHBoxLayout()
        self.drum_ai_actions.setContentsMargins(4,0,4,0)
        self.drum_ai_actions.setSpacing(5)
        footer_layout.addLayout(self.drum_ai_actions)

        panel=QFrame(footer)
        panel.setObjectName("pianoDrumAI")
        panel.setStyleSheet("""
          QFrame#pianoDrumAI{
              background:#082849;border:1px solid #338bc1;border-radius:5px;}
          QFrame#pianoDrumAI QLabel{color:#d1f1ff;font-size:10px;}
          QFrame#pianoDrumAI QComboBox{
              color:#f7ffff;background:#0b375e;border:1px solid #44a5d6;
              border-radius:3px;padding:1px 3px;min-height:21px;}
          QFrame#pianoDrumAI QPushButton{
              background:#125a96;color:white;border:1px solid #5ac6f0;
              border-radius:4px;min-height:23px;font-weight:700;padding:1px 5px;}
          QFrame#pianoDrumAI QPushButton:hover{background:#177bb5;}
        """)
        layout=QVBoxLayout(panel)
        layout.setContentsMargins(4,2,4,2)
        layout.setSpacing(1)
        header=QLabel("BATERÍA IA · GENERADOR DE RITMOS",panel)
        header.setStyleSheet("font-size:11px;font-weight:700;color:#88eaff;")
        header_row=QHBoxLayout()
        header_row.setContentsMargins(0,0,0,0)
        header_row.setSpacing(4)
        header_row.addWidget(header,0)
        self.drum_ai_status=QLabel("Modelo disponible",panel)
        self.drum_ai_status.setObjectName("pianoDrumAIStatus")
        self.drum_ai_status.setWordWrap(True)
        self.drum_ai_status.setStyleSheet("font-size:9px;color:#9bddf5;")
        self.drum_ai_status.setSizePolicy(
            QSizePolicy.Expanding,QSizePolicy.Preferred)
        self.drum_ai_status.setMinimumWidth(0)
        self.drum_ai_status.setMaximumHeight(54)
        layout.addLayout(header_row)
        # Full-width, multi-line status. Never trim warning at 205 pixels.
        layout.addWidget(self.drum_ai_status)
        engine_row=QHBoxLayout()
        engine_row.setContentsMargins(0,0,0,0)
        engine_row.setSpacing(4)
        engine_row.addWidget(QLabel("Motor",panel))
        self.drum_ai_engine=QComboBox(panel)
        self.drum_ai_engine.setObjectName("pianoDrumAIEngine")
        self.drum_ai_engine.setMinimumWidth(165)
        self.drum_ai_engine.setMaximumWidth(205)
        self.drum_ai_engine.addItem("Clásico · estadístico","classic")
        from neural_drum_engine import available as neural_available
        installed=neural_available()
        if installed:
            self.drum_ai_engine.addItem("Neuronal · experimental","neural")
        self.drum_ai_engine.setStatusTip(
            "Neuronal disponible, 119 KiB (CPU local)"
            if installed else
            "No está instalado el modelo neuronal. "
            "Instálalo desde el gestor de modelos")
        self.drum_ai_engine.setToolTip(
            "Motor estadístico validado o nueva red neuronal local "
            "de dos capas y 119 KB. Selección por generación, sin "
            "reemplazar los ritmos ni modificar otras pistas.")
        engine_row.addWidget(self.drum_ai_engine,0)
        self.drum_engine_indicator=QLabel(
            "● Neuronal instalado" if installed else "○ Modelo neuronal ausente",
            panel)
        self.drum_engine_indicator.setObjectName("pianoNeuralInstalled")
        self.drum_engine_indicator.setStyleSheet(
            "color:#67ffce;font-weight:800;font-size:10px"
            if installed else "color:#f9c489;font-size:10px")
        engine_row.addWidget(self.drum_engine_indicator,0)
        engine_row.addStretch(1)
        layout.addLayout(engine_row)

        # SF2 percussion bank 128, independent from the melodic generator
        # and the selected piano-roll track's program.
        kit_row=QHBoxLayout();kit_row.setSpacing(3)
        kit_row.addWidget(QLabel("Grupo",panel))
        self.drum_kit_group=QComboBox(panel)
        self.drum_kit_group.setObjectName("pianoDrumKitGroup")
        self.drum_kit_group.setMinimumWidth(0)
        self.drum_kit_group.setMaximumWidth(165)
        kit_row.addWidget(self.drum_kit_group,1)
        kit_row.addWidget(QLabel("Kit",panel))
        self.drum_kit_preset=QComboBox(panel)
        self.drum_kit_preset.setObjectName("pianoDrumKitPreset")
        self.drum_kit_preset.setMinimumWidth(0)
        self.drum_kit_preset.setSizePolicy(
            QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.drum_kit_preset.setToolTip(
            "Kit de batería real del banco percusión 128 del SoundFont. "
            "Al generar se inserta el cambio de programa de batería desde "
            "el cursor sin modificar los kits de compases anteriores.")
        kit_row.addWidget(self.drum_kit_preset,2)
        layout.addLayout(kit_row)
        self.drum_kit_group.currentIndexChanged.connect(
            self._refresh_drum_kit_presets)

        first=QHBoxLayout()
        first.setSpacing(4)
        first.addWidget(QLabel("Estilo",panel))
        self.drum_ai_style=QComboBox(panel)
        self.drum_ai_style.setObjectName("pianoDrumAIStyle")
        self.drum_ai_style.setProperty("preserveComboWidth",True)
        self.drum_ai_style.setMinimumWidth(100)
        self.drum_ai_style.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.drum_ai_style.setMaxVisibleItems(34)
        self.drum_ai_style.setToolTip(
            "Todos los estilos y subestilos realmente clasificados. "
            "Los perfiles FANTOM proceden del resumen estadístico privado "
            "de 56 fuentes; no son los 59 archivos MIDI originales.")
        first.addWidget(self.drum_ai_style,1)
        first.addWidget(QLabel("Patrón",panel))
        self.drum_ai_pattern=QComboBox(panel)
        self.drum_ai_pattern.setObjectName("pianoDrumAIPattern")
        self.drum_ai_pattern.setProperty("preserveComboWidth",True)
        self.drum_ai_pattern.setMinimumWidth(100)
        self.drum_ai_pattern.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.drum_ai_pattern.setMaxVisibleItems(18)
        # El corpus ahora tiene más de 1600 presets: búsqueda directa por
        # nombre para no desplazarse por un desplegable interminable.
        from PySide6.QtWidgets import QCompleter
        self.drum_ai_pattern.setEditable(True)
        self.drum_ai_pattern.setInsertPolicy(QComboBox.NoInsert)
        completion=self.drum_ai_pattern.completer()
        if completion is not None:
            completion.setCaseSensitivity(Qt.CaseInsensitive)
            completion.setFilterMode(Qt.MatchContains)
            completion.setCompletionMode(QCompleter.PopupCompletion)
        self.drum_ai_pattern.setToolTip(
            "Todos los MIDI de batería admitidos se representan por perfiles "
            "rítmicos aprendidos. Se conserva su nombre original.")
        first.addWidget(self.drum_ai_pattern,2)
        layout.addLayout(first)

        second=QHBoxLayout()
        second.setSpacing(4)
        second.addWidget(QLabel("Compases",panel))
        self.drum_ai_bars=QSlider(Qt.Horizontal,panel)
        self.drum_ai_bars.setObjectName("pianoDrumAIBars")
        self.drum_ai_bars.setRange(1,64)
        self.drum_ai_bars.setSingleStep(1)
        self.drum_ai_bars.setPageStep(4)
        self.drum_ai_bars.setValue(max(1,min(64,self.tools.bars.value())))
        self.drum_ai_bars.setToolTip(
            "Desliza para elegir entre 1 y 64 compases de batería.")
        second.addWidget(self.drum_ai_bars,2)
        self.drum_ai_bars_value=QLabel(str(self.drum_ai_bars.value()),panel)
        self.drum_ai_bars_value.setObjectName("pianoDrumAIBarsValue")
        self.drum_ai_bars_value.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        self.drum_ai_bars_value.setFixedWidth(24)
        self.drum_ai_bars.valueChanged.connect(
            lambda value:self.drum_ai_bars_value.setText(str(value)))
        second.addWidget(self.drum_ai_bars_value)
        second.addWidget(QLabel("Variación",panel))
        self.drum_ai_variation=QSlider(Qt.Horizontal,panel)
        self.drum_ai_variation.setObjectName("pianoDrumAIVariation")
        self.drum_ai_variation.setRange(0,100)
        self.drum_ai_variation.setValue(30)
        second.addWidget(self.drum_ai_variation,2)
        self.drum_ai_variation_readout=QLabel("30 %",panel)
        self.drum_ai_variation_readout.setFixedWidth(32)
        self.drum_ai_variation_readout.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        self.drum_ai_variation.valueChanged.connect(
            lambda value:self.drum_ai_variation_readout.setText(f"{value} %"))
        second.addWidget(self.drum_ai_variation_readout)
        layout.addLayout(second)
        tempo_row=QHBoxLayout();tempo_row.setSpacing(3)
        tempo_row.addWidget(QLabel("Pulso batería",panel))
        self.drum_tempo=QSlider(Qt.Horizontal,panel)
        self.drum_tempo.setObjectName("pianoDrumTempo")
        self.drum_tempo.setRange(35,300)
        self.drum_tempo.setValue(120)
        self.drum_tempo.setMaximumWidth(175)
        self.drum_tempo.setMinimumWidth(32)
        self.drum_tempo.setToolTip(
            "Cadencia interna del ritmo, BPM equivalentes. "
            "60 BPM eq. respecto a una canción de 120 BPM significa "
            "un ritmo más pausado/menos ataques, alineado con sus compases. "
            "No cambia el BPM global ni la velocidad de las demás pistas.")
        tempo_row.addWidget(self.drum_tempo,1)
        self.drum_tempo_value=QLabel("120",panel)
        self.drum_tempo_value.setFixedWidth(29)
        self.drum_tempo_value.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        self.drum_tempo.valueChanged.connect(
            lambda v:self.drum_tempo_value.setText(str(v)))
        tempo_row.addWidget(self.drum_tempo_value)
        tempo_row.addWidget(QLabel("BPM eq.",panel))
        tempo_row.addStretch(1)
        layout.addLayout(tempo_row)

        # Musical adaptation follows marked MIDI tracks, not a guessed genre
        # and not merely the clock speed. Keeping a compact single line.
        follow_row=QHBoxLayout()
        follow_row.setContentsMargins(0,0,0,0)
        follow_row.setSpacing(4)
        follow_row.addWidget(QLabel("Seguir",panel))
        self.drum_ai_follow=QComboBox(panel)
        self.drum_ai_follow.setObjectName("pianoDrumAIFollow")
        self.drum_ai_follow.setProperty("preserveComboWidth",True)
        for title in ("Libre","Melodía","Acordes","Ambos"):
            self.drum_ai_follow.addItem(title,title)
        self.drum_ai_follow.setToolTip(
            "Libre: acompañamiento autónomo. Melodía: sigue ataques y frases "
            "de la pista de melodía. Acordes: sigue los cambios de armonía. "
            "Ambos: coordina ritmo melódico y armonía. No modifica esas pistas.")
        self.drum_ai_follow.setMinimumWidth(115)
        follow_row.addWidget(self.drum_ai_follow,1)
        follow_row.addWidget(QLabel("Adaptación",panel))
        self.drum_ai_follow_strength=QSlider(Qt.Horizontal,panel)
        self.drum_ai_follow_strength.setObjectName("pianoDrumAIFollowStrength")
        self.drum_ai_follow_strength.setRange(0,100)
        self.drum_ai_follow_strength.setValue(75)
        follow_row.addWidget(self.drum_ai_follow_strength,2)
        self.drum_ai_follow_value=QLabel("75 %",panel)
        self.drum_ai_follow_value.setFixedWidth(35)
        self.drum_ai_follow_value.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        self.drum_ai_follow_strength.valueChanged.connect(
            lambda v:self.drum_ai_follow_value.setText(f"{v} %"))
        follow_row.addWidget(self.drum_ai_follow_value)
        layout.addLayout(follow_row)

        # Variaciones estructurales visibles y editables.
        # Generan SOLO notas de percusión desde el cursor MIDI actual.
        section_row=QHBoxLayout()
        section_row.setContentsMargins(0,0,0,0)
        section_row.setSpacing(3)
        section_row.addWidget(QLabel("Sección",panel))
        self.drum_ai_section=QComboBox(panel)
        self.drum_ai_section.setObjectName("pianoDrumSection")
        for name in ("Normal","Intro","Estrofa","Estribillo",
                     "Puente","Variación","Salida"):
            self.drum_ai_section.addItem(name,name)
        self.drum_ai_section.setMinimumWidth(75)
        self.drum_ai_section.setMaximumWidth(119)
        section_row.addWidget(self.drum_ai_section)
        for part in ("Intro","Puente","Variación","Salida"):
            b=QPushButton(part,panel)
            b.setObjectName("pianoGenerateDrum"+part)
            b.setMinimumWidth(48)
            b.setMaximumHeight(23)
            b.setToolTip(
              "Generar "+part+" coordinada en batería, acordes y melodía. "
              "Compás y tonalidad compartidos. No borra lo existente.")
            b.clicked.connect(
                lambda checked=False,name=part:
                self._generate_named_drum_section(name))
            section_row.addWidget(b,1)
        layout.addLayout(section_row)
        # Action belongs with Generate chords / Evaluate MIDI directly
        # above this panel: one row, no oversized gap and no bottom clipping.
        self.drum_ai_generate=QPushButton("Generar batería IA",footer)
        self.drum_ai_generate.setObjectName("pianoDrumAIGenerate")
        self.drum_ai_generate.setMinimumWidth(110)
        self.drum_ai_generate.setToolTip(
            "Genera el kit real de este estilo, con acentos, cambios "
            "de sección y opción de seguir melodía o acordes.")
        self.drum_ai_generate.clicked.connect(self._generate_drums_from_model)

        footer_layout.addWidget(panel)
        # Chord controls have their OWN melodic SF2 voice. A selected
        # percussion kit must never disable or retune the chord generator.
        self._build_chord_settings_panel(footer,footer_layout)
        self._pin_module_labels(self.chord_settings_panel)
        self._pin_module_labels(panel)
        # The dock has ~730 vertical px below the transport at 1080p.
        # Use the space economically: three compact independent modules,
        # not a taller right-hand column that runs below the visible edge.
        self.tools.composition_column.setSpacing(1)
        for combo in (self.tools.instrument_style,self.tools.instrument_preset,
                      self.tools.harmony_mode,self.tools.tonic,
                      self.tools.scale,self.tools.progression,
                      self.tools.rhythm,self.tools.rhythm_style,
                      self.tools.style_group):
            combo.setFixedHeight(22)
        # Kept at index 14, AFTER the original arpeggio/ligature row
        # (indices 8-13 are still used by _wrap_composition_rows).
        self.tools.composition_column.insertWidget(14,footer)
        self.drum_ai_footer=footer
        self.drum_ai_panel=panel
        self._pin_drum_ai_buttons()
        try:
            self._drum_ai_model=load_model()
            self._drum_ai_style_options=available_styles(self._drum_ai_model)
            for style in self._drum_ai_style_options:
                self.drum_ai_style.addItem(style,style)
                if style.startswith("FANTOM · "):
                    self.drum_ai_style.setItemData(
                        self.drum_ai_style.count()-1,
                        "Perfil estadístico agregado de 56 bases GM. "
                        "No incorpora los 59 archivos MIDI originales.",
                        Qt.ToolTipRole)
            self.drum_ai_style.currentIndexChanged.connect(
                self._refresh_drum_ai_patterns)
            preferred=self.drum_ai_style.findData("Rock")
            self.drum_ai_style.setCurrentIndex(max(0,preferred))
            self._refresh_drum_ai_patterns()
            self.drum_ai_status.setToolTip(training_summary(self._drum_ai_model))
        except (OSError,ValueError,KeyError) as exc:
            self.drum_ai_status.setText("Modelo no disponible: "+str(exc)[:100])
            self.drum_ai_generate.setEnabled(False)
            self.drum_ai_status.setToolTip(str(exc))
        footer.show()
        panel.show()

    def _refresh_drum_ai_patterns(self,*_args):
        """Expose all grounded genre labels, substyles and FANTOM priors."""
        if self._drum_ai_model is None:return
        from drum_ai_generator import available_patterns
        from drum_style_catalog import is_roland_aggregate
        family=self.drum_ai_style.currentData()
        options=available_patterns(self._drum_ai_model,family)
        previous=self.drum_ai_pattern.currentData()
        roland=is_roland_aggregate(family)
        with QSignalBlocker(self.drum_ai_pattern):
            self.drum_ai_pattern.clear()
            if roland:
                self.drum_ai_pattern.addItem(
                    "Perfil GM (estadístico)",None)
            else:
                self.drum_ai_pattern.addItem(
                    "Aleatorio del estilo",None)
            for key,filename in options:
                self.drum_ai_pattern.addItem(filename,key)
                self.drum_ai_pattern.setItemData(
                    self.drum_ai_pattern.count()-1,filename,Qt.ToolTipRole)
            found=self.drum_ai_pattern.findData(previous)
            if found>=0 and not roland:
                self.drum_ai_pattern.setCurrentIndex(found)
        self.drum_ai_pattern.setEnabled(not roland)
        if roland:
            status=f"{len(self._drum_ai_style_options)} estilos · FANTOM (56 MIDI)"
            tooltip=("Perfil estadístico de 56 patrones GM anteriormente "
                     "analizados. No están disponibles los 59 MIDI originales.")
        else:
            available=len(self._drum_ai_model.get("profiles",{}))
            status=(f"{len(self._drum_ai_style_options)} estilos · "
                    f"{len(options)} presets")
            tooltip=(f"Motor reentrenado: {available} presets disponibles. "
                     f"{len(options)} pertenecen a {family}. Escribe parte "
                     "del nombre para buscar. Selecciona uno o usa Aleatorio.")
        self.drum_ai_status.setText(status)
        self.drum_ai_status.setToolTip(tooltip)
        self.drum_ai_pattern.setToolTip(tooltip)

    def _build_chord_settings_panel(self,parent,footer_layout):
        """Visible harmonic controls, not detached/inert duplicates.

        Original composition controls are still the authoritative Qt
        widgets. Mirrors below are bidirectionally connected to their
        values; chord preset and source mode are deliberately independent.
        """
        frame=QFrame(parent)
        frame.setObjectName("pianoChordSettings")
        frame.setStyleSheet("""
          QFrame#pianoChordSettings{
             background:#092644;border:1px solid #36b4e8;
             border-radius:4px;}
          QFrame#pianoChordSettings QLabel{
             color:#d8f5ff;font-size:10px;}
          QFrame#pianoChordSettings QComboBox{
             color:#ecfbff;background:#0b385d;
             border:1px solid #429dcb;border-radius:3px;
             padding:0px 3px;min-height:19px;}
          QFrame#pianoChordSettings QCheckBox{
             font-size:10px;spacing:2px;}
        """)
        lay=QVBoxLayout(frame)
        lay.setContentsMargins(4,2,4,2)
        lay.setSpacing(1)
        title=QLabel("ACORDES · AJUSTES ARMÓNICOS",frame)
        title.setObjectName("pianoChordSettingsTitle")
        title.setStyleSheet("font-size:11px;font-weight:700;color:#83edff;")
        lay.addWidget(title)
        row=QHBoxLayout();row.setSpacing(3)
        row.addWidget(QLabel("Grupo",frame))
        self.chord_group=QComboBox(frame)
        self.chord_group.setObjectName("pianoChordInstrumentGroup")
        self.chord_group.setProperty("preserveComboWidth",True)
        self.chord_group.setMinimumWidth(0)
        self.chord_group.setMaximumWidth(155)
        row.addWidget(self.chord_group,1)
        row.addWidget(QLabel("Instrumento",frame))
        self.chord_voice=QComboBox(frame)
        self.chord_voice.setObjectName("pianoChordInstrument")
        self.chord_voice.setProperty("preserveComboWidth",True)
        self.chord_voice.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.chord_voice.setMinimumWidth(0)
        self.chord_voice.setToolTip(
            "Preset polifónico real del SoundFont cargado, independiente"
            " del instrumento de la pista o del kit de batería.")
        row.addWidget(self.chord_voice,2)
        lay.addLayout(row)
        self.chord_group.currentIndexChanged.connect(
            self._refresh_chord_voice)
        row=QHBoxLayout();row.setSpacing(3)
        row.addWidget(QLabel("Modo",frame))
        self.chord_mode=QComboBox(frame)
        self.chord_mode.setObjectName("pianoChordMode")
        self.chord_mode.addItems(("Composición nueva","Adaptarse al MIDI"))
        self.chord_mode.setToolTip(
            "Nueva: crear una progresión según los ajustes; Adaptar:"
            " armonizar la melodía MIDI existente sin contar la percusión.")
        row.addWidget(self.chord_mode,1)
        row.addWidget(QLabel("Progresión",frame))
        self.chord_progression=QComboBox(frame)
        self.chord_progression.setObjectName("pianoChordProgression")
        self.chord_progression.setMinimumWidth(0)
        self.chord_progression.setSizePolicy(
            QSizePolicy.Expanding,QSizePolicy.Fixed)
        for i in range(self.tools.progression.count()):
            self.chord_progression.addItem(
                self.tools.progression.itemText(i),
                self.tools.progression.itemData(i))
        self.chord_progression.setCurrentIndex(
            self.tools.progression.currentIndex())
        self.chord_progression.currentIndexChanged.connect(
            self.tools.progression.setCurrentIndex)
        self.tools.progression.currentIndexChanged.connect(
            self.chord_progression.setCurrentIndex)
        row.addWidget(self.chord_progression,2)
        lay.addLayout(row)

        # All 72 existing symbolic styles, not a reduced list.
        row=QHBoxLayout();row.setSpacing(3)
        row.addWidget(QLabel("Estilo",frame))
        self.chord_style_group=QComboBox(frame)
        self.chord_style_group.setObjectName("pianoChordStyleFamily")
        self.chord_style_group.setMinimumWidth(0)
        self.chord_style_group.setMaximumWidth(150)
        self.chord_style_group.addItem("Sin estilo",None)
        for family in self.tools._style_groups:
            self.chord_style_group.addItem(family,family)
        row.addWidget(self.chord_style_group,1)
        self.chord_rhythm_style=QComboBox(frame)
        self.chord_rhythm_style.setObjectName("pianoChordRhythmStyle")
        self.chord_rhythm_style.setMinimumWidth(0)
        self.chord_rhythm_style.setToolTip(
            "Todos los estilos armónicos existentes, sin perder ninguno. "
            "La melodía tiene su selector de estilos independiente arriba.")
        row.addWidget(self.chord_rhythm_style,2)
        lay.addLayout(row)
        self.chord_style_group.currentIndexChanged.connect(
            self._change_chord_style_family)
        self._change_chord_style_family(0)

        def control_slider(row,title,source):
            row.addWidget(QLabel(title,frame))
            slider=QSlider(Qt.Horizontal,frame)
            slider.setRange(source.minimum(),source.maximum())
            slider.setValue(source.value())
            slider.setMinimumWidth(25)
            slider.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
            slider.setToolTip("Modifica el ajuste real de "+title.lower())
            output=QLabel(str(source.value()),frame)
            output.setFixedWidth(19)
            output.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
            slider.valueChanged.connect(source.setValue)
            source.valueChanged.connect(slider.setValue)
            slider.valueChanged.connect(
                lambda value,display=output:display.setText(str(value)))
            row.addWidget(slider,1)
            row.addWidget(output)
            return slider

        row=QHBoxLayout();row.setSpacing(3)
        self.chord_bars=control_slider(row,"Compases",self.tools.bars)
        self.chord_inversion=control_slider(
            row,"Inversión",self.tools.inversion)
        self.chord_bars.setObjectName("pianoChordBars")
        self.chord_inversion.setObjectName("pianoChordInversion")
        lay.addLayout(row)
        row=QHBoxLayout();row.setSpacing(4)
        self.chord_octave=control_slider(row,"Octava",self.tools.octave)
        self.chord_octave.setObjectName("pianoChordOctave")
        self.chord_fifths=QCheckBox("5ª",frame)
        self.chord_fifths.setObjectName("pianoChordFifths")
        self.chord_fifths.setToolTip(
            "Acordes de quinta: fundamental y quinta justa, "
            "sin tercera. No altera las demás pistas.")
        row.addWidget(self.chord_fifths)
        for title,source,name in (
            ("7ª",self.tools.seventh,"pianoChordSeventh"),
            ("Arpegios",self.tools.arpeggiate,"pianoChordArpeggios"),
            ("Ligaduras",self.tools.ligatures,"pianoChordLegato")):
            mirror=QCheckBox(title,frame)
            mirror.setObjectName(name)
            mirror.setChecked(source.isChecked())
            mirror.toggled.connect(source.setChecked)
            source.toggled.connect(mirror.setChecked)
            row.addWidget(mirror)
            if title=="Arpegios":self.chord_arpeggios=mirror
        lay.addLayout(row)
        tempo_line=QHBoxLayout();tempo_line.setSpacing(3)
        tempo_line.addWidget(QLabel("Pulso acordes",frame))
        self.chord_tempo=QSlider(Qt.Horizontal,frame)
        self.chord_tempo.setObjectName("pianoChordTempo")
        self.chord_tempo.setRange(35,300)
        self.chord_tempo.setValue(120)
        self.chord_tempo.setToolTip(
            "Pulso de generación (BPM equivalentes), independiente de "
            "los 120 BPM de la canción y de la batería. Reduce o aumenta "
            "la frecuencia de ataques sin cambiar el compás global.")
        self.chord_tempo.setMinimumWidth(40)
        self.chord_tempo.setMaximumWidth(180)
        tempo_line.addWidget(self.chord_tempo,1)
        self.chord_tempo_value=QLabel("120",frame)
        self.chord_tempo_value.setFixedWidth(28)
        self.chord_tempo_value.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        self.chord_tempo.valueChanged.connect(
            lambda bpm:self.chord_tempo_value.setText(str(bpm)))
        tempo_line.addWidget(self.chord_tempo_value)
        tempo_line.addWidget(QLabel("BPM eq.",frame))
        tempo_line.addStretch(1)
        lay.addLayout(tempo_line)
        self.chord_status=QLabel("Instrumento armónico independiente",frame)
        self.chord_status.setObjectName("pianoChordGenerationStatus")
        self.chord_status.setSizePolicy(
            QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.chord_status.setMinimumWidth(0)
        self.chord_status.setStyleSheet("font-size:9px;color:#96d8ee;")
        lay.addWidget(self.chord_status)
        # One shared rhythmic clock, explicit sources for MELODY and CHORDS.
        # Their source may be in a previous section: repeat its 4-bar motif,
        # but never move the generation position away from the guide.
        self.melody_rhythm_source=QComboBox(frame)
        self.melody_rhythm_source.setObjectName("pianoMelodyRhythmSource")
        for mode in ("Libre","Acordes","Batería","Acordes y batería"):
            self.melody_rhythm_source.addItem(mode,mode)
        self.chord_rhythm_source=QComboBox(frame)
        self.chord_rhythm_source.setObjectName("pianoChordRhythmSource")
        for mode in ("Libre","Melodía","Batería","Melodía y batería"):
            self.chord_rhythm_source.addItem(mode,mode)
        # Keep labels right beside their corresponding combo boxes.
        for kind in ("melody","chord"):
            is_melody=kind=="melody"
            holder=(self.tools if is_melody else frame)
            row=QHBoxLayout();row.setSpacing(3)
            title=("Melodía sigue" if is_melody else "Acordes sigue")
            follow_label=QLabel(title,holder)
            follow_label.setFixedWidth(
                follow_label.fontMetrics().horizontalAdvance(title)+4)
            row.addWidget(follow_label)
            combo=(self.melody_rhythm_source if is_melody
                   else self.chord_rhythm_source)
            combo.setToolTip(
                "Patrón rítmico de la pista elegida. Puede repetir "
                "un tramo anterior sin mover el cursor.")
            combo.setMinimumWidth(0)
            combo.setMaximumWidth(135)
            combo.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
            row.addWidget(combo,0)
            adaptation=QLabel("Adapt.",holder)
            adaptation.setFixedWidth(
                adaptation.fontMetrics().horizontalAdvance("Adapt.")+4)
            row.addWidget(adaptation)
            slider=QSlider(Qt.Horizontal,holder)
            slider.setRange(0,100)
            slider.setValue(75)
            slider.setMinimumWidth(20)
            slider.setMaximumWidth(105)
            slider.setObjectName("piano"+kind.title()+"RhythmStrength")
            output=QLabel("75 %",holder)
            output.setFixedWidth(31)
            slider.valueChanged.connect(
                lambda v,label=output:label.setText(f"{v} %"))
            row.addWidget(slider,1)
            row.addWidget(output)
            if is_melody:
                self.melody_rhythm_strength=slider
                # Only insert AFTER original tool row remapping: an extra
                # layout at original row 10 breaks float/redock indices.
                self._melody_follow_row=row
                self._place_melody_follow_in_tab()
            else:
                self.chord_rhythm_strength=slider
                lay.addLayout(row)
        # Footer order: generator actions, chord settings, drum settings.
        footer_layout.insertWidget(1,frame,0)
        self.chord_settings_panel=frame
        self.chord_voice.currentIndexChanged.connect(
            lambda _=0:self.tools._sync_chord_availability())
        self._refresh_chord_voice()
        self._hide_duplicate_chord_tools()

    def _change_chord_style_family(self,index):
        prior=self.chord_rhythm_style.currentData()
        family=self.chord_style_group.itemData(index)
        with QSignalBlocker(self.chord_rhythm_style):
            self.chord_rhythm_style.clear()
            self.chord_rhythm_style.addItem("Sin estilo",None)
            for code,label in self.tools._style_groups.get(family,()):
                self.chord_rhythm_style.addItem(label,code)
            chosen=self.chord_rhythm_style.findData(prior)
            self.chord_rhythm_style.setCurrentIndex(
                chosen if chosen>=0 else 0)

    def _hide_duplicate_chord_tools(self):
        # Keep original widgets alive as actual data sources, and remove
        # their duplicate visual presence from the MELODY-only top.
        for widget in (self.tools.progression,self.tools.seventh,
                       self.tools.arpeggiate,self.tools.ligatures,
                       self.tools.inversion):
            widget.hide()
        if hasattr(self.tools.inversion,"readout"):
            self.tools.inversion.readout.hide()
        column=self.tools.composition_column
        for i in range(column.count()):
            row=column.itemAt(i).layout()
            if row is None:continue
            found=any(row.itemAt(j).widget() is self.tools.inversion
                      for j in range(row.count()))
            if found:
                for j in range(row.count()):
                    w=row.itemAt(j).widget()
                    if isinstance(w,QLabel) and "Inversión" in w.text():
                        w.hide()
        self.tools.density.setMaximumWidth(155)
        # Hide the ORIGINAL "Inversión" caption from the melody area.
        # The only visible inversion control is now in ACORDES.
        # The upper inversion QLabel is inside a nested QHBoxLayout,
        # not in the direct row: traverse the entire layout tree.
        def hide_original_inversion(layout):
            for pos in range(layout.count()):
                item=layout.itemAt(pos)
                widget=item.widget()
                if (isinstance(widget,QLabel)
                        and widget.text().strip()=="Inversión"):
                    widget.hide()
                if item.layout() is not None:
                    hide_original_inversion(item.layout())
        hide_original_inversion(self.tools.composition_column)

    def _detach_melody_follow_row(self):
        row=getattr(self,"_melody_follow_row",None)
        if row is None:return
        column=self.tools.composition_column
        index=column.indexOf(row)
        if index>=0:
            column.takeAt(index)
            row.setParent(None)

    def _place_melody_follow_in_tab(self):
        row=getattr(self,"_melody_follow_row",None)
        if row is None:return
        self._detach_melody_follow_row()
        column=self.tools.composition_column
        after=next((i for i in range(column.count())
                    if (column.itemAt(i).layout() is not None
                        and column.itemAt(i).layout().indexOf(
                            self.tools.gen_melody)>=0)),-1)
        column.insertLayout(after+1 if after>=0 else 10,row)

    def _refresh_chord_voice(self,*_args):
        """Read real SF2 voices by chord group, excluding mono and drums."""
        if not hasattr(self,"chord_voice"):return
        transport=self._direct_transport
        live=(transport.piano_live if transport is not None else None)
        presets=(live.catalog() if live is not None else {})
        from composition_adaptive import profile_for_program
        families=transport.sf2_family if transport is not None else None
        available={}
        for group,entries in sorted(presets.items()):
            poly=[(int(bank),int(program),str(name))
                  for bank,program,name in entries
                  if int(bank)!=128 and not profile_for_program(
                      int(program)).mono]
            if poly:available[group]=poly
        previous_group=self.chord_group.currentData()
        previous=self.chord_voice.currentData()
        with QSignalBlocker(self.chord_group):
            self.chord_group.clear()
            for group in available:
                pos=(next((i for i in range(families.count())
                           if families.itemData(i)==group),-1)
                     if families is not None else -1)
                label=(families.itemText(pos) if pos>=0
                       else "Grupo "+str(group[1]))
                self.chord_group.addItem(label,group)
            current=(previous_group if previous_group in available else
                     ((0,0) if (0,0) in available else
                      next(iter(available),None)))
            ix=next((i for i in range(self.chord_group.count())
                     if self.chord_group.itemData(i)==current),-1)
            self.chord_group.setCurrentIndex(ix)
        selected=self.chord_group.currentData()
        voices=available.get(selected,())
        keys={(bank,program) for bank,program,_ in voices}
        if previous not in keys:
            previous=((0,0) if (0,0) in keys else
                      ((voices[0][0],voices[0][1]) if voices else None))
        with QSignalBlocker(self.chord_voice):
            self.chord_voice.clear()
            for bank,program,name in voices:
                self.chord_voice.addItem(
                    f"{program+1:03d} · {name}",(bank,program))
            index=next((i for i in range(self.chord_voice.count())
                        if self.chord_voice.itemData(i)==previous),-1)
            self.chord_voice.setCurrentIndex(index)
        self.chord_group.setEnabled(bool(available))
        self.chord_voice.setEnabled(bool(voices))
        if not available:
            self.chord_status.setText("No hay instrumentos polifónicos en el SF2.")
        else:
            self.chord_status.setText(
                f"{sum(len(voices) for voices in available.values())} "
                "instrumentos melódicos disponibles")
        self.tools._sync_chord_availability()

    def _refresh_drum_kit_presets(self,*_args):
        transport=self._direct_transport
        catalog=(transport.piano_live.catalog()
                 if transport is not None else {})
        percussion={key:entries for key,entries in catalog.items()
                    if int(key[0])==128}
        families=transport.sf2_family if transport is not None else None
        selected_group=self.drum_kit_group.currentData()
        selected_kit=self.drum_kit_preset.currentData()
        with QSignalBlocker(self.drum_kit_group):
            self.drum_kit_group.clear()
            for key in sorted(percussion):
                index=(next((i for i in range(families.count())
                             if families.itemData(i)==key),-1)
                       if families is not None else -1)
                label=(families.itemText(index) if index>=0 else
                       "Batería · "+str(key[1]))
                self.drum_kit_group.addItem(label,key)
            which=next((i for i in range(self.drum_kit_group.count())
                        if self.drum_kit_group.itemData(i)==selected_group),0)
            self.drum_kit_group.setCurrentIndex(
                which if self.drum_kit_group.count() else -1)
        group=self.drum_kit_group.currentData()
        voices=percussion.get(group,())
        valid={(int(bank),int(program)) for bank,program,name in voices}
        if selected_kit not in valid:
            selected_kit=((128,0) if (128,0) in valid
                          else next(iter(valid),None))
        with QSignalBlocker(self.drum_kit_preset):
            self.drum_kit_preset.clear()
            for bank,program,name in voices:
                self.drum_kit_preset.addItem(
                    f"{int(program):03d} · {name}",(int(bank),int(program)))
            index=next((i for i in range(self.drum_kit_preset.count())
                        if self.drum_kit_preset.itemData(i)==selected_kit),-1)
            self.drum_kit_preset.setCurrentIndex(index)
        self.drum_kit_group.setEnabled(bool(percussion))
        self.drum_kit_preset.setEnabled(bool(voices))
        if not voices:
            self.drum_kit_preset.setToolTip(
                "El SoundFont cargado no tiene kits de percusión en banco 128.")

    @staticmethod
    def _pin_module_labels(frame):
        """Label width equals its actual caption, not spare row width."""
        excluded={"pianoChordSettingsTitle","pianoDrumAIStatus"}
        for label in frame.findChildren(QLabel):
            if label.objectName() in excluded:continue
            title=label.text().strip()
            if (not title or len(title)>23 or
                    title[0] in "+0123456789" or
                    title.endswith("%")):
                continue
            # Keep every label immediately beside the relevant combo,
            # dial, slider or checkbox; put remaining space at row end.
            label.setFixedWidth(
                label.fontMetrics().horizontalAdvance(title)+4)
            label.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)

    def _pin_drum_ai_buttons(self):
        """Keep generation actions in their correct functional sections."""
        if not hasattr(self,"drum_ai_footer"):return
        if not hasattr(self,"_chord_generation_actions"):
            self._chord_generation_actions=QHBoxLayout()
            self._chord_generation_actions.setSpacing(5)
            self.chord_settings_panel.layout().addLayout(
                self._chord_generation_actions)
        for widget in (self.tools.gen_chords,self.tools.analyze_midi):
            # Disassociate only from a former layout; reparent the button.
            self.drum_ai_actions.removeWidget(widget)
            widget.setParent(self.chord_settings_panel)
            self._chord_generation_actions.addWidget(widget,1)
            widget.show()
        if not hasattr(self,"_drum_generation_actions"):
            self._drum_generation_actions=QHBoxLayout()
            self._drum_generation_actions.setSpacing(4)
            self.drum_ai_panel.layout().addLayout(
                self._drum_generation_actions)
        self.drum_ai_actions.removeWidget(self.drum_ai_generate)
        self.drum_ai_generate.setParent(self.drum_ai_panel)
        self._drum_generation_actions.addWidget(self.drum_ai_generate)
        self.drum_ai_generate.show()
        self.drum_ai_footer.setVisible(not self._floating)

    def _generate_named_drum_section(self,section):
        # Las secciones ya no son únicamente batería: el mismo cursor y
        # número de compases se comparten con acordes y melodía.
        self.drum_ai_section.setCurrentText(section)
        return self._run_common_section(section)

    def _run_neural_role(self,role):
        from composition_song_plan import SongSection
        from director_isolated_runtime import start_isolated
        from PySide6.QtWidgets import QMessageBox
        if not getattr(self,"_neural_model_reviewed",False):
            QMessageBox.information(
                self.piano,"Modelo candidato",
                "Abre Canción completa → Revisar candidato y "
                "autoriza su uso experimental antes de generar.")
            return False
        if getattr(self,"_isolated_director",None) is not None:
            return False
        bars=int(self.tools.bars.value())
        part=self.drum_ai_section.currentData() or "Estrofa"
        def succeed(out):
            self.drum_ai_status.setText(
                "Red neuronal "+role+" · "+str(out.get("counts")))
        def fail(reason):
            self.drum_ai_status.setText("Sin cambios: "+str(reason)[:65])
            if "cancelad" not in str(reason).lower():
                QMessageBox.warning(
                    self.piano,"Generación neuronal",str(reason))
        import secrets
        controls=dict(getattr(self,"_neural_generation_controls",{"creativity":100,"density":65}))
        controls["seed"]=int(self.tools.seed.value())^(secrets.randbits(32) if self.tools.random_each.isChecked() else 0)
        try:
            start_isolated(self,(SongSection(part,0,bars,1),),
                on_success=succeed,on_failure=fail,
                source="Desde cero",engine="neural",only_role=role,
                neural_controls=controls)
        except (OSError,ValueError,RuntimeError) as error:
            fail(str(error))
            return False
        return True

    def _run_common_section(self,section):
        from composition_song_plan import SongSection
        from director_isolated_runtime import start_isolated
        from PySide6.QtWidgets import QMessageBox
        if getattr(self,"_isolated_director",None) is not None:
            return False
        bars=int(self.drum_ai_bars.value())
        from composition_song_style import apply_shared_style
        apply_shared_style(self,self.drum_ai_style.currentData())
        is_neural=(getattr(self,"_neural_song_engine","classic")
                   =="neural" and
                   getattr(self,"_neural_model_reviewed",False))
        def succeed(outcome):
            self.drum_ai_status.setText(
                f"{section} · {bars} compases · "
                +("neuronales " if is_neural else "")
                +"batería, acordes y melodía sincronizados")
        def fail(reason):
            self.drum_ai_status.setText(
                "Sección no generada: "+str(reason)[:65])
            if "cancelad" not in str(reason).lower():
                QMessageBox.warning(self.piano,
                    "Director de composición",str(reason))
        try:
            start_isolated(self,(SongSection(section,0,bars,1),),
                on_success=succeed,on_failure=fail,
                source="Desde cero",fade_seconds=0,
                engine="neural" if is_neural else "classic",
                neural_controls=getattr(self,
                    "_neural_generation_controls",None))
        except (OSError,ValueError,RuntimeError) as error:
            fail(str(error))
            return False
        return True

    _DRUM_OPTIONS={
        "classic_swing":(0,55,0),"classic_ghost":(0,60,0),
        "classic_fill":(0,100,30),"classic_density":(40,150,100),
        "neural_temperature":(30,200,100),"neural_density":(40,180,100),
        "neural_memory":(0,100,100),"neural_humanize":(0,40,0)}

    def _drum_option(self,key,default):
        from shiboken6 import isValid
        control=getattr(self,key,None)
        if control is not None and isValid(control):
            return int(control.value())
        if key not in self._drum_option_cache:
            from PySide6.QtCore import QSettings
            saved=QSettings("StemMIDI Studio","Composition Director").value(
                "model_parameters/"+key,default)
            try: value=int(saved)
            except (ValueError,TypeError):value=default
            low,high,_=self._DRUM_OPTIONS.get(key,(value,value,default))
            self._drum_option_cache[key]=max(low,min(high,value))
        return int(self._drum_option_cache[key])

    def _snapshot_drum_options(self):
        # Los valores son datos persistentes, no referencias a QWidget.
        return {key:self._drum_option(key,limits[2])
                for key,limits in self._DRUM_OPTIONS.items()}

    def _install_ai_director_launcher(self):
        """Motor visible AL INICIO de Componer, no escondido al fondo."""
        frame=QFrame(self.pages["composition"][1])
        frame.setObjectName("compositionAIDirectorLauncher")
        frame.setStyleSheet("""
          QFrame#compositionAIDirectorLauncher{
             background:#0b2849;border:1px solid #4dcefc;
             border-radius:5px;}
          QFrame#compositionAIDirectorLauncher QLabel{
             color:#a6fcfc;font-size:11px;font-weight:800;}
          QFrame#compositionAIDirectorLauncher QPushButton{
             color:#eafaff;background:#145683;
             border:1px solid #58e5f7;border-radius:4px;
             padding:3px 6px;font-size:11px;font-weight:700;}
          QFrame#compositionAIDirectorLauncher QComboBox{
             color:#affff0;background:#113657;
             border:1px solid #50e5d2;border-radius:4px;padding:2px;}
        """)
        layout=QVBoxLayout(frame)
        layout.setContentsMargins(5,4,5,4);layout.setSpacing(3)
        first=QHBoxLayout();first.setSpacing(4)
        first.addWidget(QLabel("MOTOR IA · BATERÍA",frame),0)
        self.ai_engine_visible=QComboBox(frame)
        self.ai_engine_visible.setObjectName("compositionNeuralEngineVisibleAtTop")
        for i in range(self.drum_ai_engine.count()):
            self.ai_engine_visible.addItem(
                self.drum_ai_engine.itemText(i),
                self.drum_ai_engine.itemData(i))
        self.ai_engine_visible.setCurrentIndex(
            self.drum_ai_engine.currentIndex())
        self.ai_engine_visible.setMinimumWidth(140)
        self.ai_engine_visible.setToolTip(
            "Seleccionar claramente Clásico o Neuronal. "
            "Afecta al motor real de generación de batería.")
        self.ai_engine_visible.currentIndexChanged.connect(
            self.drum_ai_engine.setCurrentIndex)
        self.drum_ai_engine.currentIndexChanged.connect(
            self.ai_engine_visible.setCurrentIndex)
        first.addWidget(self.ai_engine_visible,1)
        layout.addLayout(first)
        actions=QHBoxLayout();actions.setSpacing(4)
        self.open_ai_floating=QPushButton("↗ Ventana IA",frame)
        self.open_ai_floating.setObjectName("openNeuralDirectorFloating")
        self.open_ai_floating.setToolTip(
            "Abrir todos los ajustes en una ventana redimensionable "
            "con memoria de tamaño")
        self.open_ai_floating.clicked.connect(
            lambda:self._show_ai_floating("Batería"))
        actions.addWidget(self.open_ai_floating,1)
        self.open_song_director=QPushButton("↗ Canción completa",frame)
        self.open_song_director.setObjectName("openFullSongComposer")
        self.open_song_director.clicked.connect(
            lambda:self._show_ai_floating("Canción"))
        actions.addWidget(self.open_song_director,1)
        layout.addLayout(actions)
        self.pages["composition"][2].insertWidget(0,frame)
        frame.show()
        self._ai_launcher=frame
        # Atajo SIEMPRE VISIBLE arriba del panel de herramientas, fuera
        # del desplazamiento del contenido de Componer. Evita que el
        # generador quede oculto detrás de los estilos y los instrumentos.
        quick=QFrame(self.right)
        quick.setObjectName("pianoRollAIDirectorPersistentHeader")
        quick.setStyleSheet("""
          QFrame#pianoRollAIDirectorPersistentHeader{
             background:#0b2c50;border:1px solid #5dd4e5;
             border-radius:5px;}
          QFrame#pianoRollAIDirectorPersistentHeader QLabel{
             color:#66fce8;font-weight:800;font-size:10px;}
          QFrame#pianoRollAIDirectorPersistentHeader QComboBox{
             color:#d2fff7;background:#12375b;border:1px solid #49bfff;
             padding:2px;border-radius:3px;min-height:18px;font-size:11px;}
          QFrame#pianoRollAIDirectorPersistentHeader QPushButton{
             color:#f0faff;background:#164e7a;
             border:1px solid #60caf3;border-radius:4px;
             min-height:21px;padding:2px 6px;font-size:11px;font-weight:700;}
          QFrame#pianoRollAIDirectorPersistentHeader QPushButton:hover{
             background:#207ca8;border-color:#8effe8;}
        """)
        stack=QVBoxLayout(quick)
        stack.setContentsMargins(5,3,5,4)
        stack.setSpacing(3)
        model_row=QGridLayout()
        model_row.setContentsMargins(0,0,0,0)
        model_row.setHorizontalSpacing(6)
        model_row.setVerticalSpacing(4)
        model_row.setSizeConstraint(QLayout.SetNoConstraint)
        motor_group=QWidget(quick)
        motor_layout=QHBoxLayout(motor_group)
        motor_layout.setContentsMargins(0,0,0,0)
        motor_layout.setSpacing(5)
        motor_label=QLabel("BATERÍA · MOTOR",motor_group)
        motor_layout.addWidget(motor_label,0)
        self.ai_header_engine=QComboBox(quick)
        self.ai_header_engine.setObjectName("pianoVisibleNeuralEngineSelector")
        for index in range(self.drum_ai_engine.count()):
            self.ai_header_engine.addItem(
                self.drum_ai_engine.itemText(index),
                self.drum_ai_engine.itemData(index))
        self.ai_header_engine.setCurrentIndex(
            self.drum_ai_engine.currentIndex())
        self.ai_header_engine.currentIndexChanged.connect(
            self.drum_ai_engine.setCurrentIndex)
        self.drum_ai_engine.currentIndexChanged.connect(
            self.ai_header_engine.setCurrentIndex)
        self.ai_header_engine.setProperty("preserveComboWidth",True)
        self.ai_header_engine.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.ai_header_engine.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        motor_label.setBuddy(self.ai_header_engine)
        motor_layout.addWidget(self.ai_header_engine,0)
        motor_group.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        # Two compact access buttons, with the two existing real dialogs.
        action_group=QWidget(quick)
        actions=QHBoxLayout(action_group)
        actions.setContentsMargins(0,0,0,0)
        actions.setSpacing(5)
        self.ai_header_director=QPushButton("Director avanzado",action_group)
        self.ai_header_director.setObjectName("pianoDirectNeuralDirector")
        self.ai_header_director.setToolTip("Abrir el Director Musical en la pestaña Director avanzado.")
        self.ai_header_director.clicked.connect(lambda:self._show_ai_floating("Director"))
        self.ai_header_detach=QPushButton("Compositor IA",action_group)
        self.ai_header_detach.setObjectName("pianoComposeEntirePanelFloatingToggle")
        self.ai_header_detach.setToolTip("Abrir los ajustes completos de acordes, melodía y batería.")
        self.ai_header_detach.clicked.connect(self._open_composer_ia)
        for button in (self.ai_header_director,self.ai_header_detach):
            button.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
            actions.addWidget(button)
        action_group.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        model_row.addWidget(motor_group,0,0,Qt.AlignLeft)
        model_row.addWidget(action_group,0,1,Qt.AlignLeft)
        model_row.setColumnStretch(2,1)
        stack.addLayout(model_row)
        # Keep the row compact at the ordinary 490 px dock width; wrap only
        # the two access buttons together if the user narrows the splitter.
        self_outer=self
        class HeaderReflow(QObject):
            def __init__(self,owner):
                super().__init__(owner)
                self.wrapped=None
                owner.installEventFilter(self)
            def reflow(self):
                for widget in (motor_group,action_group):
                    widget.ensurePolished()
                # Reserve only the measured text and the dropdown arrow,
                # rather than the application-wide oversized combo padding.
                engine=self_outer.ai_header_engine
                engine.ensurePolished()
                wanted=max(engine.fontMetrics().horizontalAdvance(engine.itemText(i))
                           for i in range(engine.count()))+25
                if engine.width()!=wanted or engine.minimumWidth()!=wanted:
                    engine.setFixedWidth(wanted)
                for btn in (self_outer.ai_header_director,self_outer.ai_header_detach):
                    btn.ensurePolished()
                    wanted=btn.fontMetrics().horizontalAdvance(btn.text())+14
                    if btn.minimumWidth()!=wanted:btn.setFixedWidth(wanted)
                motor_layout.invalidate();actions.invalidate()
                available=quick.width()-10
                needed=motor_group.sizeHint().width()+action_group.sizeHint().width()+6
                wrap=available<needed
                if self.wrapped==wrap:return
                self.wrapped=wrap
                model_row.removeWidget(action_group)
                if wrap:
                    model_row.addWidget(action_group,1,0,1,3,Qt.AlignLeft)
                else:
                    model_row.addWidget(action_group,0,1,Qt.AlignLeft)
                model_row.invalidate()
                quick.updateGeometry()
            def eventFilter(self,obj,event):
                if event.type() in (QEvent.Resize,QEvent.Show,QEvent.FontChange):
                    QTimer.singleShot(0,self.reflow)
                return False
        self._ai_header_reflow=HeaderReflow(quick)
        QTimer.singleShot(0,self._ai_header_reflow.reflow)
        meter_row=QHBoxLayout();meter_row.setSpacing(4)
        meter_row.addWidget(QLabel("Compás",quick),0)
        self.ai_meter=QComboBox(quick)
        self.ai_meter.setObjectName("pianoRealDrumTimeSignature")
        from drum_meter_inference import learned_meters
        learned=set(learned_meters())
        favorites=[(4,4),(3,4),(6,8),(2,4),(5,4),(7,8),
                   (6,4),(7,4),(5,8),(9,8),(11,8),(13,8)]
        for meter in favorites:
            ready=meter==(4,4) or meter in learned
            self.ai_meter.addItem(
                f"{meter[0]}/{meter[1]}"+
                (" · aprendido" if ready and meter!=(4,4) else
                 (" · sin datos" if not ready else "")),meter)
        self.ai_meter.setCurrentIndex(
            next((i for i in range(self.ai_meter.count())
                  if self.ai_meter.itemData(i)==(4,4)),0))
        self.ai_meter.setMinimumWidth(125)
        self.ai_meter.currentIndexChanged.connect(self._change_compose_meter)
        meter_row.addWidget(self.ai_meter,1)
        self.ai_meter_info=QLabel("Red neuronal entrenada · 4/4",quick)
        self.ai_meter_info.setObjectName("pianoMeterLearningStatus")
        self.ai_meter_info.setWordWrap(True)
        self.ai_meter_info.setStyleSheet(
            "font-size:10px;color:#c1f4e8;")
        meter_row.addWidget(self.ai_meter_info,2)
        stack.addLayout(meter_row)
        self.right.layout().insertWidget(0,quick)
        self._ai_persistent_header=quick
        quick.show()

    def _open_composer_ia(self):
        if self._composer_window is not None:
            self._composer_window.show()
            self._composer_window.raise_()
            self._composer_window.activateWindow()
            return True
        return self._toggle_full_composer()

    def _retire_cached_director(self):
        """Dispose a cached Director before changing the composition host.
        The draft is persisted by close/shutdown; no QWidget can outlive
        the Composer window and subsequently be shown under a new host.
        """
        dialog=self._ai_dialog
        if dialog is None:return True
        if not dialog.close():return False
        page=getattr(dialog,"consolidated",None)
        if page is not None and not page.shutdown():return False
        for signal,slot in dialog._mirror_cleanup:
            try:signal.disconnect(slot)
            except (RuntimeError,TypeError):pass
        dialog._mirror_cleanup.clear()
        self._dock_ai_panel()
        dialog.deleteLater()
        return True

    def _toggle_full_composer(self):
        if self._composer_window is not None:
            self._composer_window.close()
            return True
        if self._floating:
            return False
        if not self._retire_cached_director():return False
        from studio_composer_detach import ComposerDetached
        app=QApplication.instance()
        filters=[getattr(app,"_floating_policy",None),getattr(app,"_stem_dialog_focus_observer",None),getattr(self.main,"_combo_polisher",None),getattr(self.main,"_context_help",None)]
        filters=[f for f in filters if f is not None]
        for f in filters:app.removeEventFilter(f)
        try:window=ComposerDetached(self)
        finally:
            for f in filters:app.installEventFilter(f)
        self._composer_window=window
        window.show()
        window.raise_()
        window.activateWindow()
        return True

    def _sync_meter_selector(self):
        if not hasattr(self,"ai_meter") or not hasattr(self,"recorder"):
            return
        meter=(self.recorder.meter if self.piano.midi is None
               else self.piano.current_meter())
        where=next((i for i in range(self.ai_meter.count())
                    if self.ai_meter.itemData(i)==meter),-1)
        if where<0:
            self.ai_meter.addItem(
                f"{meter[0]}/{meter[1]} · sin datos",meter)
            where=self.ai_meter.count()-1
        with QSignalBlocker(self.ai_meter):
            self.ai_meter.setCurrentIndex(where)
        self._refresh_meter_status()

    def _refresh_meter_status(self):
        from drum_meter_inference import learned_meter_profile
        meter=(self.recorder.meter if self.piano.midi is None
               else self.piano.current_meter())
        if meter==(4,4):
            from neural_drum_engine import available
            installed=available()
            message="Red neuronal 4/4 + motor clásico" if installed else "Modelo neuronal 4/4 no instalado"
            ready=True
        else:
            profile=learned_meter_profile(meter)
            ready=profile is not None
            if ready:
                message=(f"Aprendido: {profile['files']} MIDI / "
                         f"{profile['bars']} compases. "
                         "Modelo estadístico por métrica, no red neuronal.")
            else:
                message="Sin entrenamiento suficiente para este compás"
        self.ai_meter_info.setText(message)
        self.ai_meter_info.setToolTip(message)
        self.drum_ai_generate.setEnabled(
            ready and self._drum_ai_model is not None)
        if hasattr(self,"drum_ai_status"):
            self.drum_ai_status.setToolTip(
                f"Compás {meter[0]}/{meter[1]} · {message}")

    def _change_compose_meter(self,index):
        meter=self.ai_meter.itemData(index)
        if not meter or not hasattr(self,"recorder"):return
        if not self.recorder.set_meter(*meter):
            self._sync_meter_selector()
            return
        self._sync_meter_selector()

    def _show_ai_floating(self,page="Batería",_warm_only=False):
        if self._floating:
            return False
        if self._ai_dialog is not None:
            if _warm_only:return True
            try:
                self._ai_dialog.set_composer_owner(self._composer_window or self.piano)
                if hasattr(self._ai_dialog,'resume_cached'):self._ai_dialog.resume_cached()
                if str(page).startswith("Dir") and hasattr(self._ai_dialog,"consolidated"):
                    self._ai_dialog.pages.setCurrentWidget(self._ai_dialog.consolidated)
                elif str(page).startswith("Can"):
                    self._ai_dialog.pages.setCurrentWidget(self._ai_dialog.song_page)
                elif hasattr(self._ai_dialog,'generators_page'):
                    self._ai_dialog.pages.setCurrentWidget(self._ai_dialog.generators_page)
                self._ai_dialog.fit_available_height()
                self._ai_dialog.show()
                self._ai_dialog.raise_()
                self._ai_dialog.activateWindow()
                self._ai_dialog.restack_composer_owner()
                QTimer.singleShot(0,self._ai_dialog.restack_composer_owner)
                return True
            except RuntimeError:
                self._ai_dialog=None
        from studio_ai_director_dialog import AIDirectorDialog
        compact=getattr(self._composer_window,"compact",None)
        if compact is not None:compact.restore_drum()
        app=QApplication.instance()
        filters=[getattr(app,'_floating_policy',None),getattr(app,'_stem_dialog_focus_observer',None),getattr(self.main,'_combo_polisher',None),getattr(self.main,'_context_help',None)]
        filters=[f for f in filters if f is not None]
        for f in filters:app.removeEventFilter(f)
        try:dialog=AIDirectorDialog(self,page=page)
        except Exception:
            if compact is not None:compact.apply_drum()
            raise
        finally:
            for f in filters:app.installEventFilter(f)
        self._ai_dialog=dialog
        if _warm_only:
            dialog.close();return True
        if str(page).startswith("Dir") and hasattr(dialog,"consolidated"):
            dialog.pages.setCurrentWidget(dialog.consolidated)
        dialog.fit_available_height()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.restack_composer_owner()
        QTimer.singleShot(0,dialog.restack_composer_owner)
        return True

    def _dock_ai_panel(self):
        dlg=self._ai_dialog
        if dlg is None:return
        self._drum_option_cache.update(self._snapshot_drum_options())
        # El diálogo tiene WA_DeleteOnClose. No guardar los wrappers C++
        # de sus controles después de destruirlo.
        for name in self._DRUM_OPTIONS:
            if name in vars(self):
                delattr(self,name)
        from PySide6.QtCore import QSettings
        preference=QSettings("StemMIDI Studio","Composition Director")
        for name,value in self._drum_option_cache.items():
            preference.setValue("model_parameters/"+name,int(value))
        preference.sync()
        self.drum_ai_panel.setParent(self.drum_ai_footer)
        target=self.drum_ai_footer.layout()
        if target.indexOf(self.drum_ai_panel)<0:
            target.insertWidget(0,self.drum_ai_panel)
        self.drum_ai_panel.show()
        self._ai_dialog=None
        compact=getattr(self._composer_window,"compact",None)
        if compact is not None:compact.apply_drum()

    def _generate_drums_from_model(self):
        """Generate an editable GM channel 10 drum track; preserve other tracks."""
        if self._drum_ai_model is None:
            self.drum_ai_status.setText("No hay un modelo de batería cargado.")
            return
        editor=self.piano
        if editor.midi is None or not editor.tracks:
            if not hasattr(self,"recorder") or not self.recorder.new_roll():
                self.drum_ai_status.setText(
                    "No se pudo crear un rollo MIDI para la batería.")
                return
        from drum_meter_inference import learned_meter_profile
        meter_signature=editor.current_meter()
        profile_meter=(learned_meter_profile(meter_signature)
                       if meter_signature!=(4,4) else None)
        if meter_signature!=(4,4) and profile_meter is None:
            self.drum_ai_status.setText(
                f"Compás {meter_signature[0]}/{meter_signature[1]}: "
                "no hay suficientes patrones MIDI para esta métrica. "
                "Elige un compás marcado «aprendido».")
            return
        from drum_arranger_musical import (
            generate_arrangement,extract_context,classify_track)
        engine=self.drum_ai_engine.currentData()
        extra={}
        if engine=="neural":
            from neural_drum_engine import (
                generate_neural_arrangement as generate_arrangement)
            extra={
                "temperature_percent":self._drum_option(
                    "neural_temperature",100),
                "density_percent":self._drum_option(
                    "neural_density",100),
                "history_percent":self._drum_option(
                    "neural_memory",100),
                "humanize_ms":self._drum_option(
                    "neural_humanize",0)}
        from genre_rhythm_trained import load as load_roland_priors
        import secrets
        import mido
        style=self.drum_ai_style.currentData()
        pattern_id=self.drum_ai_pattern.currentData()
        bars=int(self.drum_ai_bars.value())
        variation=int(self.drum_ai_variation.value())
        # All generators share the SAME playhead. Never rewind the drum
        # generator to the first note of the reference melody/harmony.
        start=max(0,int(self.tools._generation_start_tick(
            editor,meter_signature)))
        measure=editor.measure_ticks()
        follow=self.drum_ai_follow.currentData()
        seed=(self.tools.seed.value()^secrets.randbits(32)
              if self.tools.random_each.isChecked()
              else self.tools.seed.value())
        try:
            from composition_linked_rhythm import reference_tracks
            # Read only from real reference notes or a repeated previous
            # motif; never rewrite the original melody or chord tracks.
            references=reference_tracks(
                editor.tracks,follow,start,bars*measure,measure,
                exclude_role="drum")
            context=extract_context(
                references,follow,start_tick=start,
                end_tick=start+bars*measure)
            if meter_signature==(4,4):
                notes=generate_arrangement(
                    self._drum_ai_model,style,bars=bars,
                    ticks_per_beat=editor.ticks_per_beat,
                    start_tick=start,variation=variation,seed=seed,
                    pattern_id=pattern_id,accompaniment=context,
                    follow_strength=self.drum_ai_follow_strength.value(),
                    roland_profiles=load_roland_priors(),**extra)
            else:
                from drum_meter_inference import generate_metered
                notes=generate_metered(
                    meter=meter_signature,bars=bars,
                    ticks_per_beat=editor.ticks_per_beat,
                    start_tick=start,seed=seed,variation=variation,
                    temperature_percent=self._drum_option(
                        "neural_temperature",100) if engine=="neural" else 100,
                    density_percent=self._drum_option(
                        "neural_density",100) if engine=="neural" else 100,
                    humanize_ms=self._drum_option(
                        "neural_humanize",0) if engine=="neural" else 0)
        except (ValueError,KeyError,TypeError) as exc:
            self.drum_ai_status.setText("No generada: "+str(exc)[:65])
            self.drum_ai_status.setToolTip(
                "No se modificó el MIDI. "+str(exc))
            return
        if not notes:
            self.drum_ai_status.setText("Modelo sin notas para este ritmo.")
            return
        from drum_section_engine import transform_notes
        notes=transform_notes(
            notes,section=self.drum_ai_section.currentData(),
            bars=bars,ticks_per_beat=editor.ticks_per_beat,
            start_tick=start,variation=variation,seed=seed,
            meter=meter_signature)
        if engine=="classic":
            from drum_model_tuning import classic_adjust
            notes=classic_adjust(
                notes,start_tick=start,
                ticks_per_beat=editor.ticks_per_beat,
                seed=seed,
                swing_percent=self._drum_option("classic_swing",0),
                ghost_probability=self._drum_option("classic_ghost",0),
                fill_percent=self._drum_option("classic_fill",30),
                density_percent=self._drum_option("classic_density",100))
        if not notes:
            self.drum_ai_status.setText(
                "Sección sin notas. Prueba otra semilla o más compases.")
            return
        from composition_linked_rhythm import drum_internal_pulse
        # Independent phrase cadence; preserve a common MIDI clock.
        base_bpm=max(35,int(round(editor.current_bpm())))
        notes=drum_internal_pulse(
            notes,start_tick=start,beat_ticks=editor.ticks_per_beat,
            base_bpm=base_bpm,pulse_bpm=self.drum_tempo.value())
        if not notes:
            self.drum_ai_status.setText(
                "Pulso sin ataques: cambia el pulso de batería.")
            return
        cutoff=start+bars*measure
        notes=[{**n,"end":min(int(n["end"]),cutoff)}
               for n in notes if start<=int(n["start"])<cutoff]
        selected_pattern=self.drum_ai_pattern.currentText()
        label=(selected_pattern if pattern_id else style)
        name=("Batería IA · "+str(self.drum_ai_section.currentData())+
             " · "+(f"{meter_signature[0]}/{meter_signature[1]} aprendido"
                     if meter_signature!=(4,4) else label))+(
            " · sigue "+follow.lower() if follow!="Libre" else "")
        from composition_linked_rhythm import track_role,replace_window,align_new_notes
        # Pick the CURRENT drum track, otherwise the last existing drum
        # layer. Never overwrite an earlier section or any other track.
        target=(editor.track_index if
                0<=editor.track_index<len(editor.tracks)
                and track_role(editor.tracks[editor.track_index])=="drum"
                else next((i for i in range(len(editor.tracks)-1,-1,-1)
                           if track_role(editor.tracks[i])=="drum"),None))
        drum_track=None
        if target is None:
            drum_track={
                "name":name,"notes":[],"other":[(0,mido.Message(
                    "program_change",channel=9,program=0,time=0))],
                "channels":[9],"program":0,"_composition_role":"drum"}
        else:
            drum_track=editor.tracks[target]
        old_notes=drum_track["notes"]
        previous_count=len(old_notes)
        if follow!="Libre":
            local=[dict(n,start=n["start"]-start,end=n["end"]-start) for n in notes]
            aligned=align_new_notes(local,references,start,bars*measure,measure,self.drum_ai_follow_strength.value())
            notes=[dict(n,start=n["start"]+start,end=n["end"]+start) for n in aligned]
        merged,inserted=replace_window(old_notes,notes,start,cutoff)
        if not inserted:
            self.drum_ai_status.setText(
                "Sin cambios: esas notas ya existen en el cursor.")
            self.drum_ai_status.setToolTip(
                "Se conserva la batería existente. Desplaza el cursor al "
                "compás donde quieres ampliar, o utiliza otra variación.")
            return
        editor.snapshot()
        # Only this role gets the chosen SF2 GM drum kit. Standard GM
        # drum pitches are unchanged; bank/program change is at the cursor.
        kit=self.drum_kit_preset.currentData()
        if kit is None:kit=(128,0)
        bank,program=map(int,kit)
        if bank==128:
            drum_track["other"]=[
                (at,msg) for at,msg in drum_track["other"]
                if not (int(at)==int(start)
                        and getattr(msg,"channel",None)==9
                        and (msg.type=="program_change" or
                             (msg.type=="control_change"
                              and msg.control in (0,32))))]
            drum_track["other"].extend([
                (start,mido.Message(
                    "control_change",channel=9,control=0,
                    value=bank//128,time=0)),
                (start,mido.Message(
                    "control_change",channel=9,control=32,
                    value=bank%128,time=0)),
                (start,mido.Message(
                    "program_change",channel=9,program=program,time=0)),
            ])
            drum_track["other"].sort(key=lambda pair:pair[0])
            if start==0:drum_track["program"]=program
        if target is None:
            drum_track["notes"]=merged
            editor.tracks.append(drum_track)
            editor.track_index=len(editor.tracks)-1
        else:
            drum_track["notes"][:]=merged
            editor.track_index=target
        editor.selected_indices.clear()
        editor.selected_index=None
        editor.update_track_list()
        tree_item=editor.tracks_list.topLevelItem(editor.track_index)
        if tree_item is not None:
            editor.tracks_list.setCurrentItem(tree_item)
        if self._direct_transport is not None:
            self._direct_transport.piano_live.stop()
        self.tools._publish_preview()
        self._refresh_role_edit_buttons()
        # Redraw should never reset where the user placed their guide.
        editor._live_seek_tick=start
        editor.update_playhead()
        saved=False  # Generation is an undoable in-memory edit, not an implicit disk save.
        state=(" · Guardado" if saved
               else " · En memoria (guardar MIDI)")
        self.drum_ai_status.setText(
            f"{len(inserted)} notas (toma sustituida) · desde compás {start//measure+1}"
            f" · {meter_signature[0]}/{meter_signature[1]} · {follow}{state}")
        effective=self.drum_ai_engine.currentText()
        if meter_signature!=(4,4):
            effective="Estadístico aprendido por compás (no neuronal)"
        elif self.drum_ai_engine.currentData()=="neural":
            from neural_drum_engine import supported_style
            if not supported_style(self._drum_ai_model,style):
                effective="Clásico (sin entrenamiento neuronal suficiente)"
        self.drum_ai_status.setToolTip(
            f"Motor {effective} · Sección {self.drum_ai_section.currentData()} · "
            f"{len(inserted)} notas de sustitución en {bars} compases a partir del "
            f"cursor {start}; {previous_count} notas antes de generar "
            f"(total {len(merged)}); {label}; sigue {follow}. "
            "La guía no se mueve. Deshacer disponible. "
            "Las otras pistas MIDI no se modifican.")
        self._last_drum_generated_count=len(inserted)
        return len(inserted)

    def _rearrange_tool_tabs(self):
        """Full labels and the requested left-to-right tool order.

        Keep the four existing pages/widgets; no tool cloned or removed.
        Undo/Redo operate on the editor history, whereas Reset ONLY
        restores settings, never deletes user notes.
        """
        order=(('composition','Componer'),('edition','Editar'),
               ('correction','Limpiar'),('session','SF2'))
        previous=self.tabs.blockSignals(True)
        try:
            for index,(key,title) in enumerate(order):
                page=self.pages[key][0]
                old_index=self.tabs.indexOf(page)
                assert old_index>=0,(key,old_index)
                self.tabs.removeTab(old_index)
                self.tabs.insertTab(index,page,title)
                self.tabs.setTabToolTip(index,title)
            self.tabs.setCurrentIndex(0)
        finally:
            self.tabs.blockSignals(previous)
        self.tabs.tabBar().setExpanding(True)
        self.tabs.setElideMode(Qt.ElideNone)
        self.tabs.setUsesScrollButtons(False)
        self.right.setMinimumWidth(402)
        self.right.setMaximumWidth(510)
        self.tabs.setStyleSheet("""
          QTabWidget#pianoStudioToolsTabs::pane{
            border:1px solid #318bc7;background:#061b3b;}
          QTabWidget#pianoStudioToolsTabs QTabBar::tab{
            min-width:75px;min-height:25px;
            padding:5px 8px;margin-right:1px;
            font-size:12px;font-weight:700;color:#c9e9ff;
            background:#0b3152;border:1px solid #326d99;}
          QTabWidget#pianoStudioToolsTabs QTabBar::tab:selected{
            background:#157fbd;color:#fff;border-color:#56cdff;}
        """)
        # Global Piano Roll actions reside beside the editing tools,
        # not inside the Componer/Editar/Limpiar/SF2 dock.
        control=self.piano._professional_tempo_controller
        self.undo_action=control.undo_action
        self.redo_action=control.redo_action
        self.reset_action=control.reset_action
        control._reset_handler=self._reset_piano_settings
        # El ajuste de cuantización es accesible con clic DERECHO; el clic
        # izquierdo aplica EXACTAMENTE estos parámetros a las notas MIDI.
        self._quant_scope="track"
        self.quant_top=QPushButton("Cuantizar",control.widget)
        self.quant_top.setObjectName("pianoRollQuantizeAction")
        self.quant_top.setFixedWidth(69)
        self.quant_top.setToolTip(
            "Izquierdo: cuantizar con el ajuste elegido. Derecho: rejilla,"
            " intensidad, finales y alcance real de notas MIDI.")
        self.quant_top.clicked.connect(self._apply_top_quantize)
        self.quant_status=QLabel("1/16 · Pista",control.widget)
        self.quant_status.setObjectName("pianoRollQuantizeStatus")
        self.quant_status.setMinimumWidth(0)
        self.quant_status.setMaximumWidth(168)
        self.quant_status.setStyleSheet(
            "QLabel#pianoRollQuantizeStatus{color:#93e8ff;font-size:10px;}")
        self.quant_top.setContextMenuPolicy(Qt.CustomContextMenu)
        self.quant_top.customContextMenuRequested.connect(
            lambda point:self._show_quantization_menu(
                self.quant_top.mapToGlobal(point)))
        strip=control.widget.layout()
        strip.insertWidget(strip.indexOf(control.note_menu),self.quant_top,0)
        strip.insertWidget(strip.indexOf(control.note_menu),self.quant_status,0)
        self.tools.quant_div.currentIndexChanged.connect(
            lambda *_:self._show_quant_settings_status())
        self.tools.quant_strength.valueChanged.connect(
            lambda *_:self._show_quant_settings_status())
        self.tools.quant_ends.toggled.connect(
            lambda *_:self._show_quant_settings_status())
        self.tools.quant_button.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tools.quant_button.customContextMenuRequested.connect(
            lambda point:self._show_quantization_menu(
                self.tools.quant_button.mapToGlobal(point)))
        self.history_strip.hide()
        self._show_quant_settings_status()
        # Guard against accidentally treating "Adaptarse al MIDI" as new
        # composition when no actual musical reference exists in this song.
        self._generator_buttons=(self.tools.gen_melody,self.tools.gen_chords)
        for button,callback,role in (
            (self.tools.gen_melody,self.tools.generate_melody,'melody'),
            (self.tools.gen_chords,self.tools.generate_chords,'harmony')
        ):
            button.clicked.disconnect(callback)
            button.clicked.connect(lambda _=False,r=role:self._generate_in_tab(r))
        self.tools.harmony_mode.setToolTip(
            'Composición nueva: progresión/melodía nueva según ajustes. '
            'Adaptarse al MIDI: utilizar las notas y acordes existentes '
            'como referencia para generar una parte musical compatible.')
        self.tools.instrument_style.setToolTip(
            'Familias disponibles en el SoundFont SF2 actualmente cargado.')
        self.tools.instrument_preset.setToolTip(
            'Únicamente instrumentos de la familia SF2 seleccionada arriba.')

    def _show_quant_settings_status(self):
        if not hasattr(self,"quant_status"):return
        label=self.tools.quant_div.currentText()
        strength=int(self.tools.quant_strength.value())
        scope={"all":"Todas","track":"Pista",
               "selected":"Selección"}.get(self._quant_scope,"Pista")
        ends=" + finales" if self.tools.quant_ends.isChecked() else ""
        self.quant_status.setText(f"{label} · {strength}% · {scope}{ends}")

    def _apply_top_quantize(self):
        if self._floating:return
        outcome=self.tools.quantize_scope(self._quant_scope)
        if not isinstance(outcome,dict):
            self.quant_status.setText(self.tools.info.text()[:55])
            return
        count=outcome.get("changed",0)
        if count:
            self.quant_status.setText(f"Aplicado: {count} notas")
            self.quant_status.setToolTip(
                f"{count} notas realmente ajustadas y guardadas en el rollo.")
        elif outcome.get("status")=="already":
            self.quant_status.setText("Notas ya alineadas")
            self.quant_status.setToolTip(
                "La rejilla seleccionada ya coincide con las notas. "
                "Prueba otra resolución o activar finales.")
        else:
            self.quant_status.setText(self.tools.info.text()[:55])

    def _update_quant_scope(self,scope):
        self._quant_scope=scope
        self._show_quant_settings_status()

    def _set_quant_grid(self,division):
        combo=self.tools.quant_div
        index=combo.findData(int(division))
        if index>=0:combo.setCurrentIndex(index)

    def _show_quantization_menu(self,position):
        """Opciones MIDI reales: la operación usa estos mismos controles."""
        menu=QMenu("Cuantización MIDI",self.quant_top)
        grid=menu.addMenu("Rejilla de cuantización")
        for division in (1,2,4,8,12,16,24,32,48,64):
            label=next((self.tools.quant_div.itemText(i)
                        for i in range(self.tools.quant_div.count())
                        if self.tools.quant_div.itemData(i)==division),str(division))
            action=grid.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.tools.quant_div.currentData()==division)
            action.triggered.connect(
                lambda _=False,n=division:self._set_quant_grid(n))
        strength=menu.addMenu("Intensidad")
        for percent in (25,50,75,100):
            action=strength.addAction(f"{percent} %")
            action.setCheckable(True)
            action.setChecked(round(self.tools.quant_strength.value())==percent)
            action.triggered.connect(
                lambda _=False,n=percent:self.tools.quant_strength.setValue(n))
        end=menu.addAction("Cuantizar también finales/duración")
        end.setCheckable(True)
        end.setChecked(self.tools.quant_ends.isChecked())
        end.toggled.connect(self.tools.quant_ends.setChecked)
        menu.addSeparator()
        scope=menu.addMenu("Aplicar a")
        for key,label in (("selected","Notas seleccionadas"),
                          ("track","Pista MIDI actual"),
                          ("all","Todas las pistas MIDI")):
            action=scope.addAction(label)
            action.setCheckable(True)
            action.setChecked(self._quant_scope==key)
            if key=="selected":
                e=self.piano
                action.setEnabled(bool(e.midi and
                    self.tools._selected_note_keys(e)))
            action.triggered.connect(
                lambda _=False,choice=key:self._update_quant_scope(choice))
        menu.addSeparator()
        now=menu.addAction("Aplicar cuantización ahora")
        now.triggered.connect(self._apply_top_quantize)
        menu.exec(position)

    def _generate_in_tab(self,role):
        """Generate from guide, never reject a late cursor without context.

        In Adaptarse mode the music engine now projects the last existing
        chord/melody motif into a later empty phrase, without changing
        the user's earlier tracks. If nothing exists to follow, it
        composes freely rather than making the Generate button inert.
        """
        if self._floating or not self._packed:
            return (self.tools.generate_melody() if role=="melody"
                    else self.tools.generate_chords())
        if role=="melody":
            outcome=self.tools.generate_melody()
            self._refresh_role_edit_buttons()
            if hasattr(self,"melody_generation_status"):
                message=self.tools.info.text()
                self.melody_generation_status.setText(message[:100])
                self.melody_generation_status.setToolTip(message)
            return outcome
        outcome=self.tools.generate_chords()
        self._refresh_role_edit_buttons()
        if hasattr(self,"chord_status"):
            message=self.tools.info.text()
            self.chord_status.setText(message[:88])
            self.chord_status.setToolTip(message)
        return outcome

    def _capture_piano_settings(self):
        if self._piano_default_settings is not None:return
        tracked=[]
        for name,widget in vars(self.tools).items():
            if name in ('instrument_style','instrument_preset'):continue
            if isinstance(widget,(QSlider,QSpinBox,QDoubleSpinBox)):
                tracked.append((widget,widget.value()))
            elif isinstance(widget,QCheckBox):
                tracked.append((widget,widget.isChecked()))
            elif isinstance(widget,QComboBox):
                tracked.append((widget,widget.currentIndex()))
        # Editor-side view/tools also have independent defaults.
        for widget in (self.piano.zoom,self.piano.zoom_vertical,
                       self.piano.grid,self.piano.tool):
            if isinstance(widget,(QSlider,QSpinBox,QDoubleSpinBox)):
                tracked.append((widget,widget.value()))
            elif isinstance(widget,QComboBox):
                tracked.append((widget,widget.currentIndex()))
        self._piano_default_settings=tracked

    def _reset_piano_settings(self,*,confirm_events=True):
        from soundfont_catalog import system_soundfont
        from PySide6.QtWidgets import QMessageBox
        import copy
        editor=self.piano
        baseline=getattr(editor,"_initial_tracks",None)
        types={"control_change","pitchwheel","aftertouch","polytouch"}
        if editor.tracks and baseline:
            def controllers(track):
                return [(tick,msg) for tick,msg in track["other"]
                        if msg.type in types]
            modified=any(controllers(track)!=(
                controllers(baseline[i]) if i<len(baseline) else [])
                for i,track in enumerate(editor.tracks))
            if modified:
                approved=(not confirm_events or QMessageBox.question(
                    editor,"Restablecer eventos MIDI",
                    "¿Restablecer la automatización MIDI (panorama, sustain, "
                    "modulación, pitch bend, aftertouch, expresión, etc.) "
                    "a su estado al cargar o aprobar el archivo?\n"
                    "No se borrará ninguna nota. Se puede deshacer.",
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
                    ==QMessageBox.Yes)
                if approved:
                    editor.snapshot()
                    for i,track in enumerate(editor.tracks):
                        keep=[(tick,msg) for tick,msg in track["other"]
                              if msg.type not in types]
                        originals=(controllers(baseline[i])
                                   if i<len(baseline) else [])
                        track["other"]=sorted(keep+copy.deepcopy(originals),
                                             key=lambda pair:pair[0])
                    editor.redraw()
                    lane=getattr(editor,"professional_expression_editor",None)
                    if lane is not None:
                        lane.selected_events.clear()
                        lane.clear_pending()
                        lane._pen_committed=False
        self._ensure_composer_soundfont()
        for widget,value in self._piano_default_settings or ():
            if isinstance(widget,QCheckBox):
                widget.setChecked(value)
            elif isinstance(widget,QComboBox):
                if 0<=value<widget.count():widget.setCurrentIndex(value)
            else:widget.setValue(value)
        transport=self._direct_transport
        default_sf2=system_soundfont()
        if transport is not None and default_sf2 is not None:
            transport.piano_live.select_soundfont(default_sf2)
            transport._piano_refresh_banks()
            # Prefer the original bank-0 GM acoustic piano, not an
            # arbitrary bank-8 piano or user-loaded preset.
            family=next((i for i in range(transport.sf2_family.count())
                         if transport.sf2_family.itemData(i)==(0,0)),0)
            transport.sf2_family.setCurrentIndex(family)
            piano=next((i for i in range(transport.sf2_program.count())
                        if transport.sf2_program.itemData(i)==(0,0)),0)
            transport.sf2_program.setCurrentIndex(piano)
            self.tools.sync_soundfont_catalog(transport)
        self.tools.info.setText(
            'Ajustes restaurados · notas MIDI conservadas.')

    def _connect_soundfont_to_composer(self):
        """The tab shares actual SF2 voices with its hidden native player."""
        self._original_sound_transport=self.tools._piano_sound_transport
        self.tools._piano_sound_transport=lambda: (
            self._original_sound_transport() if self._floating
            else self._direct_transport or self._original_sound_transport())

    def _init_composition_if_visible(self):
        if (self.main.tabs.currentWidget() is self.piano
                and not self._floating):
            self._ensure_composer_soundfont()

    def _ensure_composer_soundfont(self):
        if self._floating:return
        if self._direct_transport is None:
            # Same tested FluidSynth/SF2 transport as the floating window,
            # created only when Piano Roll is first opened.
            from floating_transport import FloatingTransport
            parent=self.pages['session'][1]
            self._direct_transport=FloatingTransport(self.home,'piano',parent)
            self._direct_transport.setObjectName('pianoTabSF2DirectTransport')
            self._direct_transport.setMinimumWidth(0)
            self._direct_transport.sf2_family.setMinimumWidth(0)
            self._direct_transport.sf2_program.setMinimumWidth(0)
            self._direct_transport.clock.setMaximumWidth(90)
            self._direct_transport.timeline.setMinimumWidth(0)
            self._direct_transport.hide()
            self._direct_transport.timer.stop()
            self._setup_audio_output_selector()
        if not self._preset_soundfont_initialised:
            # Bundled FluidR3 GM is the tab's initial SoundFont. Once loaded
            # the user can switch to a custom SF2 without being overridden.
            from soundfont_catalog import system_soundfont
            bundled=system_soundfont()
            if bundled is not None:
                try:
                    self._direct_transport.piano_live.select_soundfont(bundled)
                    self._direct_transport._piano_refresh_banks()
                except (ValueError,OSError) as exc:
                    self.tools.info.setText('SF2: '+str(exc))
            self._preset_soundfont_initialised=bool(
                self._direct_transport.piano_live.soundfont())
        self.tools.sync_soundfont_catalog(self._direct_transport)
        if hasattr(self,'roll_instrument'):
            self._refresh_roll_soundfont_controls()
        if hasattr(self,'chord_voice'):
            self._refresh_chord_voice()
        if hasattr(self,'drum_kit_preset'):
            self._refresh_drum_kit_presets()
        self._capture_piano_settings()

    def _setup_audio_output_selector(self):
        """R43: ruta visible (audio USB estéreo o FANTOM MIDI hardware).

        Never bury selected FANTOM in the hidden floating transport. USB
        audio and GM's CoreMIDI synthesizer are distinct routes.
        """
        import sounddevice as sd
        from PySide6.QtCore import QSettings
        from piano_fantom_midi import FantomMidiTransport
        from PySide6.QtWidgets import QFrame,QHBoxLayout,QLabel,QPushButton
        live=self._direct_transport.piano_live
        self._piano_route_settings=QSettings("StemMIDI Studio",
                                               "PianoRollSoundRoute")
        frame=QFrame(self.piano.content_page)
        frame.setObjectName("pianoRollPersistentRouteBar")
        frame.setMinimumHeight(32)
        frame.setMaximumHeight(39)
        frame.setStyleSheet("""
           QFrame#pianoRollPersistentRouteBar{
             background:#0b2d44;border:1px solid #387b9d;
             border-radius:4px;}
           QFrame#pianoRollPersistentRouteBar QLabel{
             border:none;color:#bdeaff;font-weight:700;font-size:11px;}
           QFrame#pianoRollPersistentRouteBar QComboBox{
             background:#08223b;color:#e8fbff;border:1px solid #458cb2;
             border-radius:3px;min-height:23px;padding:1px 5px;}
           QFrame#pianoRollPersistentRouteBar QPushButton{
             color:#fff;background:#164b6f;border:1px solid #4386b5;
             border-radius:3px;padding:2px 6px;font-size:11px;min-height:24px;}
           QFrame#pianoRollPersistentRouteBar QPushButton:hover{
             background:#22769d;}
        """)
        row=QHBoxLayout(frame)
        row.setContentsMargins(5,2,5,2)
        row.setSpacing(5)
        self._persistent_actions=row
        self.route_header=QLabel("SALIDA",frame)
        self.route_header.setMinimumWidth(39)
        self.piano_output_choice=QComboBox(frame)
        self.piano_output_choice.setObjectName("pianoDirectAudioOutput")
        self.piano_output_choice.setMinimumWidth(180)
        self.piano_output_choice.setMaximumWidth(460)
        self.piano_output_choice.setToolTip(
            "Audio USB del GM (FluidR3 GM por altavoces del FANTOM) "
            "o MIDI hardware al generador GM interno. "
            "No son equivalentes.")
        index_default=None
        self.piano_output_choice.addItem("Audio del sistema (FluidR3)",("audio",None,0))
        try:
            default=int(sd.default.device[1])
            for index,entry in enumerate(sd.query_devices()):
                channels=int(entry["max_output_channels"])
                if channels<2:continue
                label=str(entry["name"])
                is_roland="FANTOM" in label.upper()
                if is_roland:
                    self.piano_output_choice.addItem(
                        f"FANTOM audio USB 1/2 · FluidR3",("audio",index,0))
                    self.piano_output_choice.addItem(
                        f"FANTOM audio USB 3/4 · FluidR3",("audio",index,2))
                else:
                    self.piano_output_choice.addItem(
                        f"{label} · FluidR3",("audio",index,0))
                if index==default:
                    data=("audio",index,0)
                    index_default=self.piano_output_choice.findData(data)
        except (OSError,RuntimeError,ValueError) as exc:
            self.piano_output_choice.setToolTip("CoreAudio: "+str(exc))
        for port in FantomMidiTransport.ports():
            label=("FANTOM MIDI · sonidos GM"
                if "FANTOM" in port.upper() and "DAW CTRL" not in port.upper()
                   and "MIDI OUT" not in port.upper()
                else f"{port} · MIDI")
            self.piano_output_choice.addItem(label,("midi",port,0))
        saved=str(self._piano_route_settings.value("route","") or "")
        saved_index=next((i for i in range(self.piano_output_choice.count())
                if repr(self.piano_output_choice.itemData(i))==saved),-1)
        configured_midi=self.main.config.get("midi_output")
        configured_index=(self.piano_output_choice.findData(
            ("midi",configured_midi,0)) if configured_midi else -1)
        chosen=(configured_index if configured_index>=0 else
                saved_index if saved_index>=0 else
                index_default if index_default is not None and index_default>=0 else 0)
        self.piano_output_choice.setCurrentIndex(chosen)
        row.addWidget(self.route_header)
        row.addWidget(self.piano_output_choice,2)
        self.route_test=QPushButton("Probar salida",frame)
        self.route_test.setObjectName("pianoRouteTestOutput")
        self.route_test.setMaximumWidth(112)
        row.addWidget(self.route_test)
        self.route_test.clicked.connect(self._test_piano_route)
        self.route_status=QLabel("Seleccione salida de audio o MIDI",frame)
        self.route_status.setObjectName("pianoRouteActiveStatus")
        row.addWidget(self.route_status,1)
        self.route_frame=frame
        if hasattr(self,"role_soundfonts"):
            self.role_soundfonts.compact.attach_to_route()
        # Insert above the editing canvas, beneath the BPM tools.
        root=self.piano.content_layout
        root.insertWidget(max(0,root.indexOf(self.splitter)),frame,0)
        self.piano_output_choice.currentIndexChanged.connect(
            self._change_audio_output)
        self._change_audio_output(self.piano_output_choice.currentIndex())

    def _change_audio_output(self,index):
        live=self._direct_transport.piano_live
        route=self.piano_output_choice.itemData(index)
        if not isinstance(route,tuple) or len(route)!=3:return
        mode,device,pair=route
        old=(getattr(live.config,'hardware_midi_port',None),
             getattr(live.config,'output_device',None),
             getattr(live.config,'output_pair',0))
        desired=(device if mode=="midi" else None,
                 device if mode=="audio" else None,
                 pair if mode=="audio" else 0)
        position=live.position_tick() if live.running else 0
        was_running=live.running
        was_paused=live.engine.paused if was_running else False
        if was_running:live.stop()
        (live.config.hardware_midi_port,
         live.config.output_device,
         live.config.output_pair)=desired
        if mode=="midi":
            self.route_status.setText("GM MIDI · voces internas")
        elif device is not None:
            self.route_status.setText(
                "CoreAudio · USB "+("3/4" if pair==2 else "1/2"))
        else:
            self.route_status.setText("CoreAudio · dispositivo del sistema")
        if hasattr(self,'_piano_route_settings'):
            self._piano_route_settings.setValue("route",repr(route))
        if was_running:
            if live.play():
                if position:live.seek_tick(position)
                if was_paused:live.pause()
            else:
                self.route_status.setText(
                    "Error iniciando ruta · revisar dispositivo")

    def configure_midi_output(self,name):
        """Apply Preferences to live Piano Roll route without changing audio output."""
        combo=getattr(self,"piano_output_choice",None)
        if combo is None:return True  # lazy creation will read main.config
        if name:
            data=("midi",name,0)
            idx=combo.findData(data)
            if idx<0:
                combo.addItem(f"{name} · MIDI",data)
                idx=combo.findData(data)
            combo.setCurrentIndex(idx)
        elif isinstance(combo.currentData(),tuple) and combo.currentData()[0]=="midi":
            idx=combo.findData(("audio",None,0))
            if idx>=0:combo.setCurrentIndex(idx)
        return True

    def _test_piano_route(self):
        """Short, low-volume output test on the exact route being selected."""
        import numpy as np
        import sounddevice as sd
        import mido
        from PySide6.QtCore import QTimer
        route=self.piano_output_choice.currentData()
        if not isinstance(route,tuple):return
        mode,device,pair=route
        if mode=="midi":
            try:
                port=mido.open_output(device)
                port.send(mido.Message("program_change",channel=0,program=0))
                port.send(mido.Message("note_on",channel=0,note=60,velocity=48))
                self.route_status.setText("Prueba MIDI GM · Do4")
                def off():
                    try:
                        port.send(mido.Message("note_off",
                                  channel=0,note=60,velocity=0))
                        port.close()
                    except (OSError,RuntimeError):pass
                QTimer.singleShot(350,off)
            except (OSError,RuntimeError,ImportError) as exc:
                self.route_status.setText("MIDI no disponible: "+str(exc)[:70])
            return
        try:
            device_info=sd.query_devices(
                device if device is not None else sd.default.device[1])
            sr=round(device_info["default_samplerate"]) or 48000
            nch=4 if int(device_info["max_output_channels"])>=4 else 2
            if pair==2 and nch<4:
                raise ValueError("Salida sin canales 3/4")
            seconds=.32
            n=round(sr*seconds)
            samples=np.zeros((n,nch),dtype=np.float32)
            tone=np.sin(2*np.pi*440*np.arange(n,dtype=np.float64)/sr)
            env=np.sin(np.linspace(0,np.pi,n))**2
            # Around -32 dBFS for a safe click-to-audition test.
            tone=(tone*env*.025).astype(np.float32)
            samples[:,pair]=tone
            samples[:,pair+1]=tone
            sd.play(samples,samplerate=sr,device=device,blocking=False)
            self.route_status.setText(
                "Prueba audio enviada · "+("USB 3/4" if pair==2 else "USB 1/2"))
        except (OSError,ValueError,RuntimeError) as exc:
            self.route_status.setText("Error audio: "+str(exc)[:72])

    def _fix_tab_keyboard_zoom(self):
        """Single sticky keyboard; minimum zoom fills the whole viewport."""
        from piano_roll import HIGH,LOW,RULER,KEY_WIDTH
        p=self.piano
        self._base_redraw=p.redraw
        self._base_row_zoom=p.set_row_zoom
        self._base_beat_zoom=p.set_beat_zoom

        def redraw_unique_keyboard(*args,**kwargs):
            # Mantener las opciones de repintado en lotes del editor.
            # Este envoltorio sólo retira el teclado duplicado, no debe
            # ocultar parámetros nuevos del motor gráfico.
            self._base_redraw(*args,**kwargs)
            # The QGraphicsView.drawForeground() already paints the
            # stationary keyboard/ruler. Delete the old scene copies;
            # otherwise the user sees two simultaneous keyboards.
            for item in list(p.scene.items()):
                if isinstance(item,QGraphicsRectItem):
                    rect=item.rect()
                    if (abs(rect.x())<.01 and
                        abs(rect.width()-(KEY_WIDTH-2))<.1 and
                        rect.y()>=RULER-.01):
                        p.scene.removeItem(item)
                elif isinstance(item,QGraphicsSimpleTextItem):
                    if item.pos().x()<KEY_WIDTH-10 and item.pos().y()>=RULER-2:
                        p.scene.removeItem(item)
            p.view.viewport().update()

        # El deslizador horizontal anterior repartía casi todo su recorrido
        # entre 0,000001 y 1px/negra: un 70% parecía no tener efecto.
        # La escala ahora se adapta a la duración del MIDI y mantiene
        # correspondencia exacta entre posición y zoom real.
        original_to=p._to_slider
        original_from=p._from_slider
        def sensible_min():
            # A single range for the entire MIDI, not a different one
            # for every selected track. Includes the fitted scale.
            beats=p._overview_end_tick()/max(1,p.ticks_per_beat) if p.midi else 64.
            usable=max(32,p.view.viewport().width()-KEY_WIDTH-12)
            return max(.000001,min(18.,usable/max(1.,beats)*.80))
        def to_slider(value,low,high,steps=1200):
            if low==.000001 and high==300.:
                low,high=sensible_min(),300.
            elif low==.5 and high==48.:
                low,high=.5,48.
            return original_to(value,low,high,steps)
        def from_slider(value,low,high,steps=1200):
            if low==.000001 and high==300.:
                low,high=sensible_min(),300.
            elif low==.5 and high==48.:
                low,high=.5,48.
            return original_from(value,low,high,steps)
        p._to_slider=to_slider
        p._from_slider=from_slider
        p.redraw=redraw_unique_keyboard
        self._zoom_guard_timer=QTimer(p)
        self._zoom_guard_timer.setSingleShot(True)
        self._zoom_guard_timer.timeout.connect(self._enforce_piano_zoom_limits)
        p.midiOpened.connect(lambda _:self._enforce_piano_zoom_limits())
        # Existing zoom actions call self.set_*_zoom dynamically, so the
        # constraints apply to sliders, wheel, numeric edit and presets.
        self._enforce_piano_zoom_limits()

    def _enforce_piano_zoom_limits(self):
        p=self.piano
        # Sin saltos forzados al cambiar de pestaña ni topes artificiales:
        # el encuadre es una acción EXPLÍCITA del botón Encajar.
        p.set_row_zoom(p.row_px,redraw=False)
        p.set_beat_zoom(p.beat_px,redraw=False)
        p.redraw()

    def _make_edition_fit(self):
        piano=self.piano
        transport_scroll=self.transport.body.itemAt(0).widget()
        assert isinstance(transport_scroll,QScrollArea)
        native_row=transport_scroll.widget().layout()
        assert isinstance(native_row,QHBoxLayout)
        pos_row=self.transport.body.itemAt(1).layout()
        assert isinstance(pos_row,QHBoxLayout)
        pos_row.removeWidget(piano.timeline)
        piano.timeline.setParent(transport_scroll.widget())
        pos_row.removeWidget(piano.bar_position)
        piano.bar_position.setParent(transport_scroll.widget())
        piano.timeline.setMinimumWidth(90)
        piano.timeline.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        native_row.insertWidget(native_row.indexOf(piano.position_label),
                                piano.timeline,1)
        native_row.insertWidget(native_row.indexOf(piano.position_label),
                                piano.bar_position)
        # One single horizontal transport row; remove dead position-only
        # row and the empty "POSICIÓN" label.
        for item in list((pos_row.itemAt(i) for i in range(pos_row.count()))):
            if item and item.widget():item.widget().hide()
        self.transport.body.removeItem(pos_row)
        for button in (piano.to_start,piano.rewind,piano.play_roll,
                       piano.pause_roll,piano.stop_roll,piano.forward,piano.to_end):
            button.setMinimumWidth(26)
            button.setMaximumWidth(46 if button is piano.play_roll else 36)
            button.setStyleSheet(
                "QPushButton{font-size:11px;min-height:25px;padding:2px 2px;}")
        # The preset selector belongs to the editing tools, not transport.
        native_row.removeWidget(piano.view_presets_toggle)
        piano.view_presets_toggle.setParent(self.pages['edition'][1])
        self.pages['edition'][2].insertWidget(0,piano.view_presets_toggle)

        # Two genuine stereo meters: source is the same PCM measurement as
        # the player, never a simulated activity visualization.
        from studio_vu_unified import UnifiedPercentBar
        self.meter_panel=QFrame(transport_scroll.widget())
        self.meter_panel.setObjectName('pianoTopHorizontalVus')
        vum=QVBoxLayout(self.meter_panel)
        vum.setContentsMargins(2,0,2,0)
        vum.setSpacing(1)
        self.vus={}
        for channel in ('L','R'):
            row=QHBoxLayout()
            row.setContentsMargins(0,0,0,0)
            row.setSpacing(3)
            label=QLabel(channel,self.meter_panel)
            label.setFixedWidth(10)
            row.addWidget(label)
            meter=UnifiedPercentBar(self.meter_panel)
            meter.setRange(0,100)
            meter.setValue(0)
            meter.setTextVisible(False)
            meter.setFixedHeight(8)
            meter.setFixedWidth(95)
            row.addWidget(meter)
            vum.addLayout(row)
            self.vus[channel]=meter
        native_row.insertWidget(native_row.indexOf(piano.position_label),
                                self.meter_panel,0)
        self.transport.setMaximumHeight(120)

        # The two real existing zoom sliders, with their exact numeric
        # editors, are permanently accessible directly under transport.
        zoom_row=QHBoxLayout()
        zoom_row.setContentsMargins(4,0,4,0)
        zoom_row.setSpacing(5)
        for label,slider,digit in (
            ('Zoom H',piano.zoom,piano.zoom_digit),
            ('Zoom V',piano.zoom_vertical,piano.zoom_vertical_digit)):
            zoom_row.addWidget(QLabel(label),0)
            slider.setParent(self.transport)
            slider.setMinimumWidth(48)
            slider.setMaximumWidth(190)
            zoom_row.addWidget(slider,1)
            digit.setParent(self.transport)
            digit.setMinimumWidth(68)
            digit.setMaximumWidth(103)
            zoom_row.addWidget(digit,0)
        zoom_row.addStretch(0)
        self.transport.body.addLayout(zoom_row)
        transport_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        transport_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        transport_scroll.setFixedHeight(40)

    def _refresh_project_files(self):
        if not self._packed:return
        self.tools.refresh_files(force=True)
        # KAR is also an ordinary MIDI container accepted by this editor.
        catalog=self.tools.files
        existing={str(catalog.item(i).data(Qt.UserRole))
                  for i in range(catalog.count())}
        imported=[Path(x) for x in self.home._gather_files()
                  if Path(x).suffix.lower()=='.kar' and Path(x).is_file()]
        if (self.piano.current_path is not None and
                self.piano.current_path.suffix.lower()=='.kar'):
            imported.append(self.piano.current_path)
        with QSignalBlocker(catalog):
            for path in imported:
                absolute=str(path.resolve())
                if absolute in existing:continue
                entry=QListWidgetItem(path.name)
                entry.setData(Qt.UserRole,absolute)
                entry.setToolTip(absolute)
                catalog.addItem(entry)
                existing.add(absolute)
        return len(existing)

    def _load_project_midi(self,path):
        path=Path(path)
        if (not path.is_file() or path.is_symlink()
                or path.suffix.lower() not in ('.mid','.midi','.kar')):
            return False
        # Use the original floating tool's loader and selection bookkeeping
        # to keep the project, results, current MIDI and piano notes in sync.
        existing=next((self.tools.files.item(i)
                    for i in range(self.tools.files.count())
                    if self.tools.files.item(i).data(Qt.UserRole)==str(path.resolve())),None)
        if existing is None:
            existing=QListWidgetItem(path.name)
            existing.setData(Qt.UserRole,str(path.resolve()))
            self.tools.files.addItem(existing)
        self.tools.select_file(existing)
        success=(self.piano.current_path==path.resolve())
        if success:
            self._refresh_project_files()
            current=next((self.tools.files.item(i)
                for i in range(self.tools.files.count())
                if self.tools.files.item(i).data(Qt.UserRole)==str(path.resolve())),None)
            if current is not None:
                with QSignalBlocker(self.tools.files):
                    self.tools.files.setCurrentItem(current)
        return success

    def _publish_piano_midi(self):
        """Piano Roll only: publish approved in-memory composition to its list."""
        import copy
        import mido
        from piano_roll import export_file
        from project_layout import module_dir
        from task_staging import unique_dest
        import re
        editor=self.piano
        if editor.midi is None or not editor.tracks or not any(
                tr.get("notes") for tr in editor.tracks):
            self.tools.info.setText("No hay ninguna melodía o acorde para añadir.")
            return False
        project=getattr(self.main,"project_dir",None)
        if not project:
            # The compositor needs a real project. Reuse first-save flow;
            # cancellation preserves the in-memory composition.
            from studio_shell import save_unnamed_project
            history=list(editor.history);future=list(editor.future)
            if not save_unnamed_project(self.main,show_confirmation=False):
                self.tools.info.setText("Añadir cancelado: el MIDI sigue en memoria.")
                return False
            editor.history=history;editor.future=future
            project=getattr(self.main,"project_dir",None)
            if not project:return False
        raw=(self.tools.new_name.text().strip()
             or (Path(editor.current_path).stem+"_composicion"
                 if editor.current_path else "composicion"))
        name=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",raw).strip(" .")[:80]
        if not name:name="composicion"
        if not name.lower().endswith(".mid"):name+=".mid"
        base=module_dir(project,"piano_roll")
        base.mkdir(parents=True,exist_ok=True)
        destination=unique_dest(base,name)
        try:
            export_file(editor.midi,editor.tracks,destination)
            parsed=mido.MidiFile(str(destination))
            if sum(msg.type=="note_on" and msg.velocity>0
                    for tr in parsed.tracks for msg in tr)==0:
                raise ValueError("El archivo generado no tiene notas")
        except (OSError,ValueError,EOFError,TypeError) as exc:
            destination.unlink(missing_ok=True)
            self.tools.info.setText("No se pudo añadir el MIDI: "+str(exc))
            return False
        editor.current_path=destination.resolve()
        editor.file_label.setText(destination.name)
        editor._initial_tracks=copy.deepcopy(editor.tracks)
        editor.dirty=False
        # Publishing a copy must not erase the editing history.
        self.tools._draft_active=False
        self.home.selected_midi=destination.resolve()
        self.home._set_piano_active_name(destination)
        editor.preview.load(destination)
        editor.refresh_midi_list()
        self.home.refresh(force=True)
        self._refresh_project_files()
        compositor=getattr(self.main,"composer_tab",None)
        if compositor is not None:
            compositor.sync_project()
            compositor.refresh_catalog(force=True)
        editor.notesChanged.emit()
        catalog=self.tools.files
        for index in range(catalog.count()):
            item=catalog.item(index)
            if str(item.data(Qt.UserRole))==str(destination.resolve()):
                with QSignalBlocker(catalog):
                    catalog.setCurrentItem(item)
                break
        else:
            item=QListWidgetItem(destination.name)
            item.setData(Qt.UserRole,str(destination.resolve()))
            item.setToolTip(str(destination.resolve()))
            with QSignalBlocker(catalog):
                catalog.addItem(item)
                catalog.setCurrentItem(item)
        self.tools.new_name.setText(destination.stem)
        self.tools.info.setText(
            "Añadido y guardado: "+destination.name
            +" · permanecerá en Archivos del proyecto.")
        if hasattr(self,"role_soundfonts"):
            self.role_soundfonts.save_current(destination)
        return destination

    def _build_roll_instrument_panel(self):
        """SF2, banco real, familia y preset, con todos los campos visibles."""
        frame=QFrame(self._project_frame)
        frame.setObjectName("pianoRollSoundfontSidebar")
        frame.setStyleSheet("""
          QFrame#pianoRollSoundfontSidebar {
              background:#092949;border:1px solid #36bff0;border-radius:5px;}
          QFrame#pianoRollSoundfontSidebar QLabel {color:#d8f5ff;}
          QFrame#pianoRollSoundfontSidebar QComboBox {
              background:#0a345a;color:white;border:1px solid #3699d2;
              border-radius:3px;padding:0px 2px;font-size:10px;min-height:20px;}
          QFrame#pianoRollSoundfontSidebar QPushButton {
              padding:0px 3px;font-size:10px;min-height:20px;}
        """)
        lay=QVBoxLayout(frame)
        lay.setContentsMargins(4,3,4,3)
        lay.setSpacing(2)
        heading=QLabel("SONIDO DEL PIANO ROLL",frame)
        heading.setObjectName("pianoRollSoundfontTitle")
        heading.setStyleSheet(
            "font-weight:700;font-size:12px;color:#88eeff;")
        heading.setMinimumHeight(18)
        lay.addWidget(heading)
        choose=QPushButton("Cargar SoundFont SF2…",frame)
        choose.setObjectName("pianoRollLoadSoundfont")
        choose.setToolTip("Seleccionar un archivo SF2 para este Piano Roll")
        choose.clicked.connect(self._choose_roll_sf2)
        choose.setMinimumHeight(22)
        choose.setMaximumHeight(24)
        choose.setMaximumWidth(151)
        lay.addWidget(choose,0,Qt.AlignLeft)
        fields=QVBoxLayout()
        fields.setContentsMargins(0,0,0,0)
        fields.setSpacing(2)
        self.roll_soundfont_labels={}
        self.roll_soundfont_rows={}
        self.roll_sf2=QComboBox(frame)
        self.roll_sf2.setObjectName("pianoRollSoundfont")
        self.roll_sf2.currentIndexChanged.connect(self._roll_sf2_changed)
        self.roll_bank=QComboBox(frame)
        self.roll_bank.setObjectName("pianoRollSoundfontBank")
        self.roll_bank.currentIndexChanged.connect(self._roll_bank_changed)
        self.roll_family=QComboBox(frame)
        self.roll_family.setObjectName("pianoRollInstrumentFamily")
        self.roll_family.setToolTip("Familias reales disponibles en el banco SF2")
        self.roll_family.currentIndexChanged.connect(self._roll_family_changed)
        self.roll_instrument=QComboBox(frame)
        self.roll_instrument.setObjectName("pianoRollInstrument")
        self.roll_instrument.setToolTip("Instrumento real del banco SoundFont")
        self.roll_instrument.currentIndexChanged.connect(self._roll_program_changed)
        for key,label,combo in (
                ("soundfont","SoundFont",self.roll_sf2),
                ("bank","Banco",self.roll_bank),
                ("family","Familia",self.roll_family),
                ("instrument","Instrumento",self.roll_instrument)):
            # Every label is immediately beside its OWN combo.  A fixed
            # 62px grid column was creating dead space and clipping the
            # Instrumento caption in the narrow Piano Roll catalog.
            row=QHBoxLayout()
            row.setContentsMargins(0,0,0,0)
            row.setSpacing(3)
            caption=QLabel(label,frame)
            caption.setObjectName("pianoRollLabel_"+key)
            caption.setStyleSheet("font-size:11px;font-weight:600;")
            caption.setFixedWidth(
                max(35,caption.fontMetrics().horizontalAdvance(label)+3))
            caption.setAlignment(Qt.AlignLeft|Qt.AlignVCenter)
            row.addWidget(caption,0)
            combo.setProperty("preserveComboWidth",True)
            combo.setMinimumWidth(80)
            combo.setMaximumWidth(110)
            combo.setMinimumHeight(22)
            combo.setMaximumHeight(24)
            combo.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
            combo.setSizeAdjustPolicy(
                QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(5)
            combo.currentTextChanged.connect(
                lambda value,w=combo:w.setToolTip(value))
            row.addWidget(combo,0,Qt.AlignVCenter)
            row.addStretch(1)
            fields.addLayout(row)
            self.roll_soundfont_labels[key]=caption
            self.roll_soundfont_rows[key]=row
        lay.addLayout(fields)
        # Full 4 soundfont rows + the numbered roll buttons; no clipping.
        frame.setMinimumHeight(176)
        frame.setMaximumHeight(190)
        frame.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self._roll_soundfont_paths=[]
        self._roll_user_program=None
        assert self.catalog_load_midi is not None
        # This frame gets moved to the LEFT inspector at docking. The MIDI
        # action buttons remain together in their own horizontal layout.
        self._project_layout.addWidget(frame)
        self.piano.tracks_list.currentItemChanged.connect(
            lambda *_:self._sync_roll_selected_track())
        self.piano.midiOpened.connect(lambda *_:self._sync_roll_selected_track())
        self.piano.notesChanged.connect(self._sync_roll_selected_track)
        self._roll_soundfont_frame=frame
        for combo,caption in (
                (self.roll_sf2,"Cargando FluidR3…"),
                (self.roll_bank,"Cargando bancos…"),
                (self.roll_family,"Cargando familias…"),
                (self.roll_instrument,"Cargando instrumentos…")):
            with QSignalBlocker(combo):combo.addItem(caption,None)

    def _refresh_roll_soundfont_controls(self):
        """SF2 real: banco -> familia GM -> presets de esa sola familia."""
        transport=self._direct_transport
        if transport is None:return
        live=transport.piano_live
        sf=live.soundfont()
        if sf is None:
            from soundfont_catalog import system_soundfont
            fallback=system_soundfont()
            if fallback is not None:
                live.select_soundfont(fallback)
                self._direct_transport._piano_refresh_banks()
                sf=live.soundfont()
        if sf is None:
            self.roll_sf2.setToolTip("No se encontró FluidR3 GM. Comprueba la instalación del banco SF2.")
            return
        sf=Path(sf).resolve()
        with QSignalBlocker(self.roll_sf2):
            for idx in range(self.roll_sf2.count()-1,-1,-1):
                if self.roll_sf2.itemData(idx) is None:self.roll_sf2.removeItem(idx)
            if self.roll_sf2.findData(str(sf))<0:
                self.roll_sf2.addItem(sf.stem,str(sf))
            self.roll_sf2.setCurrentIndex(self.roll_sf2.findData(str(sf)))
        self._roll_soundfont_paths=list(dict.fromkeys(
            self._roll_soundfont_paths+[str(sf)]))
        old_bank=self.roll_bank.currentData()
        banks=sorted({int(group[0]) for group in live.catalog()})
        with QSignalBlocker(self.roll_bank):
            self.roll_bank.clear()
            for bank in banks:
                description=("General MIDI" if bank==0 else
                             "Percusión" if bank==128 else "Banco "+str(bank))
                self.roll_bank.addItem(f"{bank:03d} · {description}",bank)
            index=self.roll_bank.findData(old_bank)
            if index<0:index=self.roll_bank.findData(0)
            self.roll_bank.setCurrentIndex(max(0,index))
        self._roll_bank_changed(self.roll_bank.currentIndex())
        self._sync_roll_selected_track()

    def _roll_bank_changed(self,index):
        """Solo catálogo del banco elegido. No reasignar el MIDI al navegar."""
        if self._direct_transport is None:return
        bank=self.roll_bank.itemData(index)
        if bank is None:return
        transport=self._direct_transport
        selected_group=self.roll_family.currentData()
        groups=transport.piano_live.catalog()
        with QSignalBlocker(self.roll_family):
            self.roll_family.clear()
            for group,voices in sorted(groups.items(),key=lambda item:str(item[0][1])):
                if int(group[0])!=int(bank):continue
                idx=next((i for i in range(transport.sf2_family.count())
                          if transport.sf2_family.itemData(i)==group),-1)
                label=(transport.sf2_family.itemText(idx) if idx>=0 else
                       ("Batería" if bank==128 else "Familia "+str(group[1])))
                self.roll_family.addItem(label,group)
            chosen=self.roll_family.findData(selected_group)
            self.roll_family.setCurrentIndex(max(0,chosen))
        self._roll_family_changed(self.roll_family.currentIndex())

    def _roll_family_changed(self,index):
        """Al navegar entre familias NO modificar el MIDI ni reproducirlo."""
        if self._direct_transport is None:return
        family=self.roll_family.itemData(index)
        voices=self._direct_transport.piano_live.catalog().get(family,[])
        previous=self.roll_instrument.currentData()
        with QSignalBlocker(self.roll_instrument):
            self.roll_instrument.clear()
            for bank,program,name in voices:
                self.roll_instrument.addItem(f"{program+1:03d} · {name}",
                                             (bank,program))
            wanted=next((i for i in range(self.roll_instrument.count())
                         if self.roll_instrument.itemData(i)==previous),-1)
            if wanted>=0:self.roll_instrument.setCurrentIndex(wanted)
            self.roll_instrument.setEnabled(bool(voices))

    def _sync_roll_selected_track(self):
        if not hasattr(self,"roll_instrument") or not self.roll_family.count():return
        e=self.piano
        if not e.tracks:return
        track=e.tracks[e.track_index]
        channel=next((n['channel'] for n in track['notes'] if n['channel']!=9),
                     next((n['channel'] for n in track['notes']),0))
        bank=128 if channel==9 else 0
        if channel!=9:
            msb=lsb=0
            for tick,msg in track.get('other',()):
                if getattr(msg,'channel',None)!=channel or tick!=0:continue
                if msg.type=='control_change' and msg.control==0:msb=msg.value
                if msg.type=='control_change' and msg.control==32:lsb=msg.value
            bank=msb*128+lsb
        target=(bank,int(track.get('program',0)))
        group=(128,'Drums') if bank==128 else (bank,target[1]//8)
        bank_idx=self.roll_bank.findData(bank)
        if bank_idx>=0 and self.roll_bank.currentIndex()!=bank_idx:
            with QSignalBlocker(self.roll_bank):
                self.roll_bank.setCurrentIndex(bank_idx)
            self._roll_bank_changed(bank_idx)
        family=next((i for i in range(self.roll_family.count())
                     if self.roll_family.itemData(i)==group),-1)
        if family<0:return
        if self.roll_family.currentIndex()!=family:
            with QSignalBlocker(self.roll_family):
                self.roll_family.setCurrentIndex(family)
            self._roll_family_changed(family)
        instrument=next((i for i in range(self.roll_instrument.count())
                         if self.roll_instrument.itemData(i)==target),-1)
        if instrument>=0:
            with QSignalBlocker(self.roll_instrument):
                self.roll_instrument.setCurrentIndex(instrument)

    def _roll_sf2_changed(self,index):
        path=self.roll_sf2.itemData(index)
        if not path or self._direct_transport is None:return
        live=self._direct_transport.piano_live
        if str(live.soundfont())==path:return
        try:
            live.select_soundfont(path)
            self._direct_transport._piano_refresh_banks()
            self.tools.sync_soundfont_catalog(self._direct_transport)
            self._refresh_roll_soundfont_controls()
            recorder=getattr(self,"recorder",None)
            if recorder is not None:recorder.remember_soundfont(path)
        except (OSError,ValueError) as exc:
            self.tools.info.setText("SoundFont: "+str(exc))

    def _choose_roll_sf2(self):
        path,_=QFileDialog.getOpenFileName(
            self.piano,"Elegir banco SoundFont",
            str(Path.home()),"SoundFont SF2 (*.sf2)")
        if not path:return
        if self.roll_sf2.findData(str(Path(path).resolve()))<0:
            self.roll_sf2.addItem(Path(path).stem,str(Path(path).resolve()))
        self.roll_sf2.setCurrentIndex(self.roll_sf2.findData(str(Path(path).resolve())))

    def _roll_program_changed(self,index):
        preset=self.roll_instrument.itemData(index)
        if preset is None or self._direct_transport is None:return
        self._roll_user_program=preset
        e=self.piano
        if e.midi is None or not e.tracks:
            self.tools.info.setText("Instrumento elegido para el próximo rollo.")
            return
        if not e.current_notes:
            track=e.tracks[e.track_index]
            bank,program=map(int,preset)
            channel=9 if bank==128 else (
                track.get("channels",[0])[0] if track.get("channels") else 0)
            current_bank=(0,0)
            current_prog=track.get("program",0)
            if (current_prog,track.get("channels"))==(program,[channel]):
                current_bank=preset
            e.snapshot()
            track["other"]=[(tick,msg) for tick,msg in track["other"]
                 if not ((msg.type=="program_change" and
                          getattr(msg,"channel",-1)==channel)
                     or (msg.type=="control_change" and
                         getattr(msg,"channel",-1)==channel and
                         msg.control in (0,32)))]
            import mido
            if bank not in (0,128):
                track["other"].extend([
                    (0,mido.Message("control_change",channel=channel,
                                    control=0,value=min(127,bank//128))),
                    (0,mido.Message("control_change",channel=channel,
                                    control=32,value=bank%128))])
            track["other"].append((0,mido.Message("program_change",
                               channel=channel,program=program)))
            track["other"].sort(key=lambda pair:pair[0])
            track["program"]=program
            track["channels"]=[channel]
            e.dirty=True
            e.redraw()
            recorder=getattr(self,"recorder",None)
            if recorder is not None:recorder._save_active()
            self.tools.info.setText("Instrumento asignado al rollo y guardado.")
            return
        live=self._direct_transport.piano_live
        live.select_preset(*preset)
        if live.apply_instrument_to_midi():
            self.tools.info.setText("Instrumento aplicado a la pista · Deshacer disponible.")

    def _append_imported_midi(self,path):
        """Añadir a la guía actual las notas del archivo, sin reemplazar el proyecto."""
        from piano_roll import parse_file
        import copy
        import mido
        path=Path(path)
        if not path.is_file() or path.suffix.lower() not in ('.mid','.midi','.kar'):
            return False
        try:
            source,tracks=parse_file(path)
        except (OSError,ValueError,EOFError) as exc:
            self.tools.info.setText("MIDI no válido: "+str(exc))
            return False
        usable=[tr for tr in tracks if tr['notes']]
        if not usable:
            self.tools.info.setText("Ese archivo MIDI no contiene notas.")
            return False
        editor=self.piano
        if editor.midi is None:
            self.tools.create_new()
        if editor.midi is None:return False
        # Solo un rollo sin notas adopta el tempo del MIDI importado.
        # Si ya hay música, manda el BPM del piano roll; el compositor de
        # la derecha conserva siempre su propio BPM de GENERACIÓN.
        was_empty=not any(t["notes"] for t in editor.tracks)
        source_tpb=max(1,int(source.ticks_per_beat))
        target_tpb=max(1,int(editor.ticks_per_beat))
        def scale_tick(value):
            return round(int(value)*target_tpb/source_tpb)
        first_source_tick=min(n["start"] for track in usable
                              for n in track["notes"])
        live=editor._studio_live()
        tick=(live.position_tick() if live is not None and live.running
              else getattr(editor,'_live_seek_tick',0))
        tick=max(0,int(tick))
        used={n['channel'] for track in editor.tracks for n in track['notes']}
        available=[ch for ch in range(16) if ch!=9 and ch not in used]
        remapped=[]
        for tr in usable:
            originals=sorted({n['channel'] for n in tr['notes']})
            mapping={}
            for ch in originals:
                if ch==9:
                    mapping[ch]=9
                elif available:
                    mapping[ch]=available.pop(0)
                else:
                    self.tools.info.setText(
                        "No quedan canales MIDI libres para importar sin mezclar instrumentos.")
                    return False
            remapped.append((tr,mapping))
        if live is not None:live.stop()
        editor.snapshot()
        if was_empty:
            # Mantener también los cambios de tempo del archivo, no solo
            # su primer BPM. No tocar la escala temporal de las notas.
            imported_tempo=sorted(
                (scale_tick(when),msg.copy(time=0))
                for track in tracks
                for when,msg in track.get("other",())
                if msg.type=="set_tempo")
            if not imported_tempo:
                imported_tempo=[(0,mido.MetaMessage(
                    "set_tempo",tempo=500000,time=0))]
            if imported_tempo[0][0]>0:
                imported_tempo.insert(0,(0,mido.MetaMessage(
                    "set_tempo",tempo=500000,time=0)))
            editor.tracks[0]["other"]=[
                (when,msg) for when,msg in editor.tracks[0]["other"]
                if msg.type!="set_tempo"]+imported_tempo
            editor.tracks[0]["other"].sort(key=lambda item:item[0])
            bpm=editor.current_bpm()
            with QSignalBlocker(editor.tempo_bpm):
                editor.tempo_bpm.setValue(round(bpm))
            self.home._sync_piano_song_tempo()
        first_added=len(editor.tracks)
        inserted=0
        for tr,mapping in remapped:
            notes=[]
            for n in tr['notes']:
                note=copy.deepcopy(n)
                note['start']=tick+scale_tick(n['start']-first_source_tick)
                note['end']=tick+scale_tick(n['end']-first_source_tick)
                note['end']=max(note['start']+1,note['end'])
                note['channel']=mapping[n['channel']]
                notes.append(note)
            events=[]
            for when,msg in tr['other']:
                ch=getattr(msg,'channel',None)
                if ch not in mapping:continue
                if msg.type not in ('program_change','control_change',
                                    'pitchwheel','aftertouch','polytouch'):continue
                events.append((max(tick,tick+scale_tick(when-first_source_tick)),
                               msg.copy(channel=mapping[ch],time=0)))
            channels=sorted(set(mapping.values()))
            track={"name":f"{path.stem} · {tr['name']}",
                   "notes":sorted(notes,key=lambda n:(n['start'],n['pitch'])),
                   "other":events,"channels":channels,"program":int(tr.get('program',0))}
            editor.tracks.append(track)
            inserted+=len(notes)
        editor.track_index=first_added
        editor.selected_indices.clear()
        editor.selected_index=None
        editor._live_seek_tick=tick
        editor.update_track_list()
        editor.redraw()
        editor.update_playhead()
        self._sync_internal_track_choice()
        self._sync_roll_selected_track()
        self.tools.info.setText(
            f"{path.name}: {inserted} notas desde cursor {tick} · "
            f"{len(remapped)} pistas · BPM {editor.current_bpm():.1f} "
            +("del MIDI importado" if was_empty else "del Piano Roll")
            +" · Deshacer disponible.")
        return True

    def _refresh_live_vus(self):
        if self.main.tabs.currentWidget() is not self.piano:
            return
        measured=(0.,0.)
        transport=self._direct_transport
        if (transport is not None
                and transport.piano_live.running
                and not transport.piano_live.engine.paused):
            pcm=transport.piano_live.engine.levels
            measured=(max(pcm[0],pcm[2]),max(pcm[1],pcm[3]))
        else:
            player=self.piano.preview
            active=bool(player._play_process is not None or player._qt_active)
            vu=getattr(player,'_measured_vu',None)
            if active and not player._paused and vu is not None:
                measured=vu.sample_at(player._position())[2:]
        for channel,value in zip(('L','R'),measured):
            db=20*math.log10(max(1e-8,value))
            self.vus[channel].setValue(max(0,min(100,round((db+60)*100/60))))
            self.vus[channel].setToolTip(f'{channel}: {db:.1f} dBFS'
                                               if value>0 else 'Silencio')

    def _apply_global_transport_visibility(self):
        bar=getattr(self.main,'studio_midi_transport',None)
        if bar is None:return
        if self.main.tabs.currentWidget() is self.piano:
            # Native global bar remains intact for all other modules.
            if bar.preview._qt_active or bar.preview._render is not None:
                bar.stop()
            bar.hide()

    def _make_edition_fit(self):
        """Compact all native editing/zoom/tempo toolbars, same controls."""
        from PySide6.QtWidgets import QAbstractScrollArea
        body=self.edition.body
        for row in range(body.count()):
            item=body.itemAt(row)
            wrapper=item.widget()
            if wrapper is None:
                continue
            if isinstance(wrapper,QScrollArea):
                inner=wrapper.widget()
                layout=inner.layout()
                if not isinstance(layout,QHBoxLayout):
                    continue
                widgets=self._take_widgets(layout)
                if not widgets:
                    continue
                layout.setSizeConstraint(QLayout.SetDefaultConstraint)
                layout.setContentsMargins(0,0,0,0)
                compact=QGridLayout()
                compact.setContentsMargins(2,2,2,2)
                compact.setHorizontalSpacing(5)
                compact.setVerticalSpacing(5)
                layout.addLayout(compact)
                for i,widget in enumerate(widgets):
                    widget.setParent(inner)
                    compact.addWidget(widget,i//2,i%2)
                    widget.setMinimumWidth(0)
                    if isinstance(widget,QLabel):
                        widget.setWordWrap(True)
                wrapper.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                wrapper.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                wrapper.setFixedHeight(max(48,36*((len(widgets)+1)//2)+8))
                inner.setMinimumWidth(0)
            elif wrapper is self.piano.roll_presets:
                # Native preset strip: two columns, no hidden horizontal
                # overflow, full choices and Save/Delete still functional.
                preset=wrapper
                layout=preset.layout()
                widgets=self._take_widgets(layout)
                compact=QGridLayout()
                compact.setContentsMargins(2,2,2,2)
                compact.setSpacing(4)
                layout.addLayout(compact)
                for i,widget in enumerate(widgets):
                    widget.setParent(preset)
                    compact.addWidget(widget,i//2,i%2)
                    widget.setMinimumWidth(0)
                preset.setMaximumHeight(155)
                preset.setMinimumHeight(0)
                preset.setVisible(True)

    def _capture_tools(self):
        root=self.tools.layout()
        assert root.count()==4,('Floating Piano Roll structure changed',root.count())
        self._old_root=root
        self._old_cols=root.takeAt(0).layout()
        self._old_actions=root.takeAt(0).layout()
        self._old_sustain=root.takeAt(0).layout()
        self._old_info=root.takeAt(0).widget()
        assert self._old_cols and self._old_actions and self._old_sustain
        for layout in (self._old_cols,self._old_actions,self._old_sustain):
            # QLayout.takeAt removes the layout ITEM, but QObject ownership
            # can still point to its old parent. Detach it explicitly to
            # allow safe repeated float/dock cycles.
            layout.setParent(None)
        self._frames=[]
        for i in range(3):
            item=self._old_cols.takeAt(0)
            widget=item.widget()
            assert widget is not None
            self._frames.append((widget,widget.minimumWidth()))
        assert len(self._frames)==3
        self._action_widgets=self._take_widgets(self._old_actions)
        self._sustain_widgets=self._take_widgets(self._old_sustain)
        assert len(self._action_widgets)==5,self._action_widgets
        assert len(self._sustain_widgets)==5,self._sustain_widgets
        # On the tab, wrap the two overlong composition rows. On the
        # floating card they are restored byte-for-byte (same widgets).
        self._composition_wrapped=[]
        self._old_info_wordwrap=self._old_info.wordWrap()
        self._old_tool_height=(self.tools.minimumHeight(),self.tools.maximumHeight())
        self._old_scroll_height=(self.bridge.scroll.minimumHeight(),
                                 self.bridge.scroll.maximumHeight())
        self._old_extra_size=(self.bridge.extra.minimumHeight(),
                              self.bridge.extra.maximumHeight())

    @staticmethod
    def _take_widgets(layout):
        widgets=[]
        while layout.count():
            item=layout.takeAt(0)
            if item.widget() is not None:
                widgets.append(item.widget())
        return widgets

    def _wrap_composition_rows(self):
        if self._composition_wrapped:return
        column=self.tools.composition_column
        for row_index in (8,10,11,12,13):
            # Components may have moved into independent role modules
            # (chords/battery) during an earlier dock. Do not try to
            # re-wrap a frame or a missing original action row.
            item=(column.itemAt(row_index)
                  if row_index<column.count() else None)
            row=(item.layout() if item is not None else None)
            if not isinstance(row,QHBoxLayout):continue
            expected={8:3,10:2,11:2,12:3,13:4}[row_index]
            if sum(row.itemAt(j).widget() is not None
                   for j in range(row.count()))!=expected:
                continue
            widgets=self._take_widgets(row)
            if row_index==8:
                # Tres conmutadores en una fila: el panel disponía de
                # espacio horizontal pero desperdiciaba una línea entera.
                group=QHBoxLayout()
                group.setContentsMargins(0,0,0,0);group.setSpacing(4)
                for widget in widgets:group.addWidget(widget,1)
            elif row_index==10:
                # La acción y su opción caben en la misma fila sin ocultar.
                group=QHBoxLayout()
                group.setContentsMargins(0,0,0,0);group.setSpacing(4)
                group.addWidget(widgets[0],2)
                group.addWidget(widgets[1],1)
            elif row_index==11:
                group=QHBoxLayout()
                group.setContentsMargins(0,0,0,0)
                group.addWidget(widgets[0],1)
                group.addWidget(widgets[1])
            elif row_index==12:
                # Familia/estilo se alinean: no dejar un salto de 30 px
                # entre la etiqueta y el selector del estilo aprendido.
                group=QHBoxLayout()
                group.setContentsMargins(0,0,0,0);group.setSpacing(4)
                group.addWidget(widgets[0],0)
                group.addWidget(widgets[1],1)
                group.addWidget(widgets[2],2)
            else:
                group=QGridLayout()
                group.setContentsMargins(0,0,0,0)
                group.setSpacing(4)
                for i,j,widget in ((0,0,widgets[0]),(0,1,widgets[1]),
                                   (1,0,widgets[2]),(1,1,widgets[3])):
                    group.addWidget(widget,i,j)
            minimums={widget:widget.minimumWidth() for widget in widgets}
            for widget in widgets:
                widget.setMinimumWidth(0)
            row.addLayout(group)
            self._composition_wrapped.append((row,group,widgets,minimums))

    def _unwrap_composition_rows(self):
        def clear(layout):
            while layout.count():
                item=layout.takeAt(0)
                if item.widget() is not None:
                    item.widget().setParent(self.tools)
                elif item.layout() is not None:
                    clear(item.layout())
        for row,group,widgets,minimums in self._composition_wrapped:
            row.removeItem(group)
            clear(group)
            for widget in widgets:
                widget.setMinimumWidth(minimums[widget])
                row.addWidget(widget)
        self._composition_wrapped=[]

    def _pack_tools(self):
        if self._packed:return
        # The native float re-added its three layouts. Remove them again
        # before placing their real child widgets in the dock's pages.
        while self._old_root.count():
            self._old_root.takeAt(0)
        for layout in (self._old_cols,self._old_actions,self._old_sustain):
            layout.setParent(None)
        for frame,_ in self._frames:
            self._old_cols.removeWidget(frame)
        for widget in self._action_widgets:
            self._old_actions.removeWidget(widget)
        for widget in self._sustain_widgets:
            self._old_sustain.removeWidget(widget)
        self._wrap_composition_rows()
        # Reclaim vertical space for composer actions on 1366x768 laptop
        # screens; keep labels and controls adjacent without a second
        # whole-page scroll.
        self.tools.composition_column.setSpacing(2)
        self.tools.composition_column.setContentsMargins(2,1,2,1)
        self.pages['composition'][2].setSpacing(2)
        self.pages['composition'][2].setContentsMargins(2,1,2,2)
        # Single source of truth. These are the EXACT same four groups used
        # by the floating Piano Roll, reparented only when tab is docked.
        for key,(frame,minimum) in zip(
            ('project','correction','composition'),self._frames):
            if key=='project':
                parent=self._track_panel if hasattr(self,'_track_panel') else self.pages[key][1]
                layout=(self._track_layout if hasattr(self,'_track_layout')
                        else self.pages[key][2])
                frame.setParent(parent)
                if hasattr(self,'_track_layout'):
                    layout.insertWidget(0,frame,1)
                    frame.setMinimumHeight(0)
                    frame.setMaximumHeight(16777215)
                    frame.setSizePolicy(
                        QSizePolicy.Expanding,QSizePolicy.Expanding)
                    # Expand the project list *inside its own frame*.
                    # Scroll the MIDI catalog when its contents exceed the
                    # available height, never sacrifice the SoundFont rows.
                    self.tools.files.setMinimumHeight(90)
                    self.tools.files.setMaximumHeight(16777215)
                    self.tools.files.setSizePolicy(
                        QSizePolicy.Expanding,QSizePolicy.Expanding)
                    self._project_layout.removeWidget(self.piano.reload_midis)
                    self.piano.reload_midis.hide()
                    self.piano.reload_midis.setParent(self.piano.content_page)
                    if hasattr(self,'_floating_catalog_caption'):
                        self._project_layout.itemAt(0).widget().setText(
                            "ARCHIVOS DEL PROYECTO")
                        self.tools.files.setStyleSheet(self._tab_catalog_qss)
                    self.tools.files.setAcceptDrops(True)
                    self.tools.files.viewport().setAcceptDrops(True)
                    self.tools.files.setDragEnabled(True)
                    self.tools.files.setDragDropMode(QAbstractItemView.DragDrop)
                else:
                    layout.addWidget(frame)
            else:
                _,parent,layout=self.pages[key]
                frame.setParent(parent)
                layout.addWidget(frame)
            frame.setMinimumWidth(0)
            frame.show()
        _,parent,layout=self.pages['session']
        name=self._action_widgets
        caption,namefield,new,recover,add=name
        for widget in self._action_widgets+self._sustain_widgets:
            widget.setParent(parent)
        namerow=QHBoxLayout()
        namerow.addWidget(caption)
        namerow.addWidget(namefield,1)
        layout.addLayout(namerow)
        buttons=QHBoxLayout()
        buttons.addWidget(new,1);buttons.addWidget(recover,1)
        layout.addLayout(buttons)
        layout.addWidget(add)
        sustain_label,sustain,readout,apply,tie=self._sustain_widgets
        layout.addWidget(sustain_label)
        span=QHBoxLayout()
        span.addWidget(sustain,1);span.addWidget(readout)
        layout.addLayout(span)
        sustain_buttons=QHBoxLayout()
        sustain_buttons.addWidget(apply,1);sustain_buttons.addWidget(tie,1)
        layout.addLayout(sustain_buttons)
        self._old_info.setParent(parent)
        layout.addWidget(self._old_info)
        self._old_info.setWordWrap(True)
        if self._direct_transport is not None:
            self._direct_transport.setParent(parent)
            layout.addWidget(self._direct_transport)
            self._direct_transport.show()

        # Retain just one vertical scrollbar in the currently selected tool
        # page; the Piano Roll grid never moves away off-screen.
        self.bridge.extra.setMinimumHeight(0)
        self.bridge.extra.setMaximumHeight(16777215)
        self.tools.setMinimumHeight(0)
        self.tools.setMaximumHeight(16777215)
        self.bridge.scroll.setMinimumHeight(0)
        self.bridge.scroll.setMaximumHeight(16777215)
        self._packed=True
        self._floating=False
        self._dock_roll_sidebar()
        self.host.hide()
        self.right.show()

    def _dock_roll_sidebar(self):
        """Keep SF2 and roll numbers below, outside the expanding file list."""
        frame=getattr(self,"_roll_soundfont_frame",None)
        if frame is None:return
        layout=self._track_layout
        current=layout.indexOf(frame)
        if current>=0:layout.removeWidget(frame)
        if self._project_layout.indexOf(frame)>=0:
            self._project_layout.removeWidget(frame)
        frame.setParent(self._track_panel)
        layout.insertWidget(1,frame,0)
        frame.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        frame.setMinimumWidth(0)
        # Four aligned rows fit in ~152px; the previous mandatory 202px
        # created a second blank zone and hid the bottom instrument list.
        frame.setMinimumHeight(176)
        frame.setMaximumHeight(190)
        frame.show()
        frame.raise_()
        frame.update()
        # Fill all the upper-left inspector: header anchored to the TOP,
        # project list grows until the two MIDI buttons and the SF2 heading.
        # The roll numbers / optional internal-track selector remain below.
        # No wasted spacer under the roll controls.
        caption=self._project_layout.itemAt(0).widget()
        assert isinstance(caption,QLabel)
        caption.setAlignment(Qt.AlignLeft|Qt.AlignVCenter)
        caption.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
        caption.setMinimumHeight(19)
        caption.setMaximumHeight(23)
        self._project_layout.setContentsMargins(5,4,5,4)
        self._project_layout.setSpacing(3)
        self._project_layout.setStretch(
            self._project_layout.indexOf(self.tools.files),1)
        self._project_frame.setMinimumHeight(155)
        self._project_frame.setMaximumHeight(16777215)
        self._project_frame.setSizePolicy(
            QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.tools.files.setMinimumHeight(90)
        self.tools.files.setMaximumHeight(16777215)
        self.tools.files.setSizePolicy(
            QSizePolicy.Expanding,QSizePolicy.Expanding)
        # The project catalog takes ALL spare height, not an empty filler.
        self._track_layout.setStretch(0,1)
        self._track_layout.setStretch(1,0)
        self._track_layout.setAlignment(Qt.AlignTop)
        self._track_panel.setMinimumHeight(0)

    def _restore_tools_for_floating(self):
        if not self._packed:return
        if hasattr(self,"_roll_soundfont_frame"):
            self._roll_soundfont_frame.hide()
        self._unwrap_composition_rows()
        if self._direct_transport is not None:
            transport=self._direct_transport
            transport.stop_selected()
            transport.timer.stop()
            self.pages['session'][2].removeWidget(transport)
            transport.setParent(self.piano.content_page)
            transport.hide()
        if hasattr(self,'_track_layout'):
            # These controls have been visible ONLY in the Piano tab.
            # Keep the floating three-column window exactly as before.
            self._project_layout.removeWidget(self.piano.reload_midis)
            self.piano.reload_midis.hide()
            self.piano.reload_midis.setParent(self.piano.content_page)
            if hasattr(self,'_floating_catalog_caption'):
                self._project_layout.itemAt(0).widget().setText(
                    self._floating_catalog_caption)
                self.tools.files.setStyleSheet(self._float_catalog_qss)
            (min_h,max_h,policy,min_list,max_list,list_policy,
             drops,viewdrops,drag,dragmode)=self._float_file_sizes
            self._project_frame.setMinimumHeight(min_h)
            self._project_frame.setMaximumHeight(max_h)
            self._project_frame.setSizePolicy(policy)
            self.tools.files.setMinimumHeight(min_list)
            self.tools.files.setMaximumHeight(max_list)
            self.tools.files.setSizePolicy(list_policy)
            self.tools.files.setAcceptDrops(drops)
            self.tools.files.viewport().setAcceptDrops(viewdrops)
            self.tools.files.setDragEnabled(drag)
            self.tools.files.setDragDropMode(dragmode)
        for key,(frame,minimum) in zip(
            ('project','correction','composition'),self._frames):
            if key=='project' and hasattr(self,'_track_layout'):
                self._track_layout.removeWidget(frame)
            else:
                self.pages[key][2].removeWidget(frame)
            frame.setParent(self.tools)
            frame.setMinimumWidth(minimum)
            self._old_cols.addWidget(frame)
        _,parent,layout=self.pages['session']
        # Clear original temporary rows, removing their widgets (not
        # deleting them), then reassemble the FLOATING layout unchanged.
        while layout.count():
            item=layout.takeAt(0)
            if item.layout() is not None:
                sub=item.layout()
                while sub.count():
                    subitem=sub.takeAt(0)
                    if subitem.widget() is not None:
                        subitem.widget().setParent(self.tools)
            elif item.widget() is not None:
                item.widget().setParent(self.tools)
        for widget in self._action_widgets:
            self._old_actions.addWidget(widget)
        for widget in self._sustain_widgets:
            self._old_sustain.addWidget(widget)
        self._old_info.setParent(self.tools)
        self._old_info.setWordWrap(self._old_info_wordwrap)
        for layout in (self._old_cols,self._old_actions,self._old_sustain):
            layout.setParent(None)
        self._old_root.addLayout(self._old_cols,1)
        self._old_root.addLayout(self._old_actions)
        self._old_root.addLayout(self._old_sustain)
        self._old_root.addWidget(self._old_info)
        self.tools.setMinimumHeight(self._old_tool_height[0])
        self.tools.setMaximumHeight(self._old_tool_height[1])
        self.bridge.extra.setMinimumHeight(self._old_extra_size[0])
        self.bridge.extra.setMaximumHeight(self._old_extra_size[1])
        self.bridge.scroll.setMinimumHeight(self._old_scroll_height[0])
        self.bridge.scroll.setMaximumHeight(self._old_scroll_height[1])
        self._packed=False
        self._floating=True

    def _to_floating(self):
        if self._composer_window is not None:
            self._composer_window.close()
        if self._ai_dialog is not None:
            try:self._ai_dialog.close()
            except RuntimeError:self._ai_dialog=None
        if self.bridge.docked:
            self._detach_melody_follow_row()
            if hasattr(self,"drum_ai_footer"):
                self.drum_ai_footer.hide()
            self._restore_tools_for_floating()
            # The original floating compositor still owns the native
            # chord widgets; these must not remain hidden after redocking.
            for widget in (self.tools.progression,self.tools.seventh,
                           self.tools.arpeggiate,self.tools.ligatures,
                           self.tools.inversion,self.tools.gen_chords,
                           self.tools.analyze_midi):
                widget.show()
            if hasattr(self.tools.inversion,"readout"):
                self.tools.inversion.readout.show()
            # The floating compositor can still use the melody-follow
            # settings, but appended AFTER native rows 8–13.
            if hasattr(self,"_melody_follow_row"):
                self.tools.composition_column.addLayout(
                    self._melody_follow_row)
        answer=self._bridge_to_float()
        self.right.hide()
        return answer

    def _to_tab(self):
        self._detach_melody_follow_row()
        answer=self._bridge_to_tab()
        if self.bridge.docked:
            self._pack_tools()
            self._place_melody_follow_in_tab()
            self._pin_drum_ai_buttons()
            self._hide_duplicate_chord_tools()
            if (self.main.tabs.currentWidget() is self.piano
                    and self.tabs.currentWidget() is self.pages['session'][0]):
                self._tool_tab_changed(self.tabs.currentIndex())
        return answer

    def _tool_tab_changed(self,index):
        if self._floating or not self._packed:return
        if hasattr(self,"drum_ai_footer"):
            self.drum_ai_footer.setVisible(not self._floating)
        if self.tabs.widget(index) is not self.pages['session'][0]:
            if self._direct_transport is not None:
                self._direct_transport.timer.stop()
            if self.tabs.widget(index) is self.pages['composition'][0]:
                self._ensure_composer_soundfont()
            return
        self._ensure_composer_soundfont()
        if self.pages['session'][2].indexOf(self._direct_transport)<0:
            self.pages['session'][2].addWidget(self._direct_transport)
        self._direct_transport.show()
        self._direct_transport.timer.start()
        self._direct_transport.refresh()

    def _finish_layout(self):
        side_width=min(475,max(392,round(self.splitter.width()*.355)))
        self.splitter.setSizes([max(460,self.splitter.width()-side_width),
                                side_width])
        self._refresh_project_files()
        self._on_midi_opened(None)

    def _on_midi_opened(self,filename):
        self._sync_meter_selector()
        if hasattr(self,"role_soundfonts"):
            self.role_soundfonts.restore_current()
        if self._packed:
            self._ensure_composer_soundfont()
            # Opening a new MIDI must update the project list, but moving
            # between tabs must not repeatedly rescan thousands of files.
            self._refresh_project_files()
            self.tools._sync_composer_bpm()
            self._sync_internal_track_choice()
            self._enforce_piano_zoom_limits()
            if hasattr(self,"role_soundfonts"):
                self.role_soundfonts.compact.sync()

    def _tab_changed(self,index):
        if self.main.tabs.widget(index) is self.piano and self._packed:
            self._ensure_composer_soundfont()
            if hasattr(self,"recorder"):
                self.recorder._ensure_store()
            self._refresh_project_files()
            self._tool_tab_changed(self.tabs.currentIndex())
            self._enforce_piano_zoom_limits()
        elif self._direct_transport is not None:
            self._direct_transport.timer.stop()
        # Connected before global_midi_transport installs; therefore its
        # own tab handler may show the bar afterwards. Defer our Piano-only
        # hide until that original handler has run.
        QTimer.singleShot(0,self._apply_global_transport_visibility)


def install(main):
    if getattr(main,'piano_roll_pro_tab',None) is not None:
        return main.piano_roll_pro_tab
    main.piano_roll_pro_tab=PianoRollTabPro(main)
    return main.piano_roll_pro_tab
