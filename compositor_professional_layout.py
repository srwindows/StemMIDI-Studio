"""Compositor: distribución de trabajo inspirada en convenciones DAW.

Implementación PySide6 ORIGINAL: NO importa código ni recursos de Qtractor.
Qtractor (GPL-2.0-or-later) solo se estudia como referencia histórica.
"""
from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor,QPen,QBrush
from PySide6.QtWidgets import (
 QWidget,QVBoxLayout,QHBoxLayout,QFrame,QLabel,QPushButton,QComboBox,
 QSlider,QSpinBox,QLineEdit,QTableWidget,QHeaderView,QAbstractItemView,
 QSplitter,QMenuBar,QProgressBar,QTabWidget,QSizePolicy,QCheckBox,
 QToolButton)
from compositor_tab import ComposerTimeline,LEFT,TOP,ROW
from compositor_pinned_bars import ComposerPinnedBars,BARS_HEIGHT
from compositor_meters import LevelMeter

STYLE="""
QWidget#compositorMainTab {background:#111923;color:#d6e5ef;}
QWidget#composerWorkspace {background:#101b28;}
QFrame#composerResultsBrowser,QFrame#composerTrackDock,
QFrame#composerInspectorPanel,QFrame#composerToolbar {
    background:#172331;border:1px solid #354b60;border-radius:4px;}
QFrame#composerPositionPanel,QFrame#composerTempoPanel {
    background:#071a2a;border:1px solid #3278a2;border-radius:7px;}
QLabel#composerPosition {
    background:transparent;border:none;color:#55f3fb;
    font-family:Menlo,monospace;font-weight:800;font-size:23px;
    min-width:167px;}
QLabel#composerCounterTitle {
    background:transparent;border:none;color:#b0d8ed;
    font-size:9px;}
QLabel#composerCounterValue {
    background:transparent;border:none;color:#ecf9ff;
    font-family:Menlo,monospace;font-weight:bold;font-size:12px;}
QPushButton#composerTransportKey {
    background:#143a5a;color:#d7f8ff;border:1px solid #4eabdf;
    border-radius:6px;font-size:19px;font-weight:800;
    min-height:34px;max-height:38px;min-width:38px;}
QPushButton#composerTransportKey:hover {background:#1e608d;}
QPushButton#composerTransportPlay {
    background:#096894;color:#f0ffff;border:2px solid #44deff;
    border-radius:6px;font-size:19px;font-weight:800;
    min-height:34px;max-height:38px;min-width:46px;}
QPushButton#composerTransportPlay:hover {background:#0b93bf;}
QPushButton#composerRecordKey {
    background:#143a5a;color:#fc5267;border:1px solid #4eabdf;
    border-radius:6px;font-size:21px;font-weight:800;
    min-height:34px;max-height:38px;min-width:38px;}
QPushButton#composerLoopKey {
    background:#142f46;color:#a5d3e8;border:1px solid #477c9d;
    border-radius:6px;font-size:12px;font-weight:700;
    min-height:34px;max-height:38px;padding:2px 10px;}
QPushButton#composerLoopKey:checked {
    background:#087b9a;color:white;border:2px solid #40edff;}

QFrame#composerFooter {
    background:#101c2b;border:1px solid #355571;border-radius:3px;}
QFrame#composerSubModule {
    background:#0b1b30;border:1px solid #3384ae;border-radius:5px;}
QLabel#composerModuleTitle {
    color:#79e9fa;font-weight:800;font-size:11px;
    background:#123a58;border:0;padding:5px;}
QWidget#composerEQModule {background:transparent;}
QLabel {color:#dbe7f2;}
QLabel#composerHeading {
    color:#f2f6fa;font-weight:700;font-size:13px;}
QLabel#composerMuted {color:#a0b5c6;font-size:10px;}
QMenuBar#composerMenu {background:#162333;color:#e5f2fb;
    border-bottom:1px solid #37516b;min-height:27px;}
QMenuBar::item {padding:4px 13px;}
QMenuBar::item:selected {background:#284966;}
QMenu {background:#1a2939;color:#e6f2fc;border:1px solid #416481;}
QMenu::item:selected {background:#295a7f;}
QToolButton,QPushButton {background:#26394e;color:#e4edf7;
    border:1px solid #49647d;border-radius:3px;
    font-size:11px;padding:4px 7px;min-height:23px;}
QToolButton:hover,QPushButton:hover {background:#31658a;border-color:#4ab8ef;}
QPushButton:pressed {background:#1b486d;}
QPushButton:disabled {color:#758b9e;background:#172a3c;border-color:#334b5e;}
QPushButton#composerPrimary {background:#1877a9;border:1px solid #51c6ee;
    font-weight:700;color:white;}
QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox {
    background:#0d1e2e;color:#e6f3fa;border:1px solid #42617c;
    border-radius:3px;padding:2px 4px;min-height:22px;}
QListWidget#composerProjectFiles {
    background:#0b1825;color:#d9e8f4;
    border:1px solid #354b60;alternate-background-color:#162535;
    selection-background-color:#27587a;selection-color:white;
    outline:0;font-size:12px;}
QListWidget#composerProjectFiles::item {padding:5px 4px;min-height:21px;
    border-bottom:1px solid #16283a;}
QListWidget#composerProjectFiles::item:selected {color:#fff;}
QListWidget#composerProjectFiles::item:hover {background:#28415b;}
QTableWidget#composerTrackList {
    background:#101e2d;color:#e0edf7;border:1px solid #37546a;
    alternate-background-color:#1c2a3a;gridline-color:#33485b;
    selection-background-color:#b87e41;selection-color:#ffffff;
    outline:0;}
QTableWidget#composerTrackList::item {padding:5px;}
QTableWidget#composerTrackList::item:selected {
    background:#9c6738;color:#fff9eb;
    border-top:2px solid #ffe1a1;border-bottom:2px solid #ffe1a1;}
QHeaderView::section {
    background:#20384c;color:#cddfeb;font-weight:600;
    border:0;border-right:1px solid #344b5d;padding:3px;}
QGraphicsView#composerTimeline {
    background:#0b1623;border:1px solid #37546a;}
QSplitter::handle {background:#344e64;}
QSplitter::handle:hover {background:#58b8ed;}
QTabWidget#composerDetails::pane {border:1px solid #38536a;background:#152234;}
QTabWidget#composerDetails QTabBar::tab {
    background:#263748;color:#cddce8;padding:4px 14px;}
QTabWidget#composerDetails QTabBar::tab:selected {
    background:#346080;color:#fff;}
QProgressBar {background:#081927;color:#f5fcff;border:1px solid #4c6b82;
    border-radius:3px;min-height:12px;}
QProgressBar::chunk {background:#39b9de;}
"""


class ComposerTrackHeader(QHeaderView):
    """Cabecera colectiva con M/S de tres estados: ninguno, mixto, todos."""
    def __init__(self,parent):
        super().__init__(Qt.Horizontal,parent)
        self._mix={1:0,2:0}
        self._available=False
        self.setSectionsClickable(True)
        self.setToolTip("M: mutear todas las pistas · S: activar Solo en todas. Pulsa otra vez para desactivar.")

    def set_mix_state(self,tracks):
        self._available=bool(tracks)
        for index,key in ((1,"mute"),(2,"solo")):
            n=sum(bool(t[key]) for t in tracks)
            self._mix[index]=2 if n and n==len(tracks) else 1 if n else 0
        self.viewport().update()

    def paintSection(self,painter,rect,index):
        super().paintSection(painter,rect,index)
        if index not in self._mix:return
        painter.save()
        box=rect.adjusted(1,max(2,(rect.height()-23)//2),-1,-max(2,(rect.height()-23)//2))
        state=self._mix[index]
        color=("#a95628" if index==1 else "#208363") if state==2 else (
            "#64482d" if index==1 else "#245b53") if state==1 else "#19364d"
        painter.setBrush(QBrush(QColor(color)))
        painter.setPen(QPen(QColor("#84e8ee" if state==2 else "#597e98")))
        painter.drawRoundedRect(box,3,3)
        painter.setPen(QColor("#fff7e9" if self._available else "#7e95aa"))
        painter.drawText(box,Qt.AlignCenter,"M" if index==1 else "S")
        if state==1:
            painter.setPen(QColor("#d7faff"))
            painter.drawLine(box.left()+4,box.bottom()-3,box.right()-4,box.bottom()-3)
        painter.restore()


def build(c):
    from compositor_tab import ComposerFileList
    from PySide6.QtWidgets import QGraphicsScene
    c.setStyleSheet(STYLE)
    root=QVBoxLayout(c)
    root.setContentsMargins(5,4,5,4)
    root.setSpacing(4)

    # 1. Menú de sesión completo, en lugar de 11 botones truncados.
    menubar=QMenuBar(c)
    menubar.setObjectName("composerMenu")
    c.menu=menubar
    root.setMenuBar(menubar)
    menus={}
    for title in ("Archivo","Edición","Pistas","Clips","Transporte","Ver"):
        menus[title]=menubar.addMenu(title)

    def action(menu,title,callback,shortcut=None):
        a=menus[menu].addAction(title)
        a.triggered.connect(callback)
        if shortcut:a.setShortcut(shortcut)
        return a

    action("Archivo","Importar pistas MIDI/audio…",c.import_media,"Ctrl+I")
    action("Archivo","Guardar arreglo",c.save,"Ctrl+S")
    action("Archivo","Exportar mezcla o MIDI…",c.export_dialog,"Ctrl+E")
    action("Edición","Deshacer",c.undo,"Ctrl+Z")
    action("Edición","Rehacer",c.redo,"Ctrl+Shift+Z")
    action("Edición","Copiar clip",c.copy_selected,"Ctrl+C")
    action("Edición","Pegar clip en la guía",c.paste_clip,"Ctrl+V")
    action("Edición","Duplicar clip",c.duplicate_selected,"Ctrl+D")
    action("Edición","Eliminar clip",c.delete_selected,"Delete")
    action("Pistas","Añadir pista MIDI vacía",lambda:c.create_empty_track("midi"))
    action("Pistas","Añadir pista de audio vacía",lambda:c.create_empty_track("audio"))
    action("Pistas","Importar archivos de Resultados",c.add_from_results)
    action("Pistas","Subir pista",lambda:c.move_track(-1))
    action("Pistas","Bajar pista",lambda:c.move_track(1))
    action("Pistas","Eliminar pista seleccionada",c.delete_track)
    action("Clips","Dividir en posición de guía",c.split_selected,"Ctrl+K")
    action("Clips","Crear loop: repetir clips…",c.repeat_selected_as_loop,"Ctrl+R")
    action("Clips","Marcar bucle A–B con clips",c.mark_selected_as_loop)
    action("Clips","Abrir clip MIDI en Piano Roll",c.open_clip_midi)
    action("Clips","Secuenciador de pasos MIDI…",c.open_step_sequencer,"Ctrl+Shift+P")
    # El menú Transporte de QMenuBar se muestra globalmente en macOS,
    # aunque el QMenuBar pertenezca al Compositor. Al abrir Piano Roll no
    # debe seguir disparando acciones del compositor oculto.
    def active_piano():
        main=c.main
        tab=getattr(main,"piano_roll_pro_tab",None)
        tabs=getattr(main,"tabs",None)
        if (tab is not None and tabs is not None
                and tabs.currentWidget() is getattr(tab,"piano",None)):
            return getattr(tab,"_direct_transport",None)
        return None

    def transport_play_pause():
        tr=active_piano()
        if tr is None:
            return c.toggle_playback()
        live=tr.piano_live
        if live.running and not getattr(live.engine,"paused",False):
            return tr.pause_selected()
        return tr.play_selected()

    def transport_stop():
        tr=active_piano()
        return tr.stop_selected() if tr is not None else c.stop_play()

    def transport_pause():
        tr=active_piano()
        return tr.pause_selected() if tr is not None else c.pause_playback()

    def transport_go_start():
        tr=active_piano()
        if tr is None:
            return c.go_to_start()
        if not tr.piano_live.running:
            return tr.stop_selected()
        tr.piano_live.seek(0.)
        tr.timeline.setValue(0)
        tr.refresh()

    def transport_toggle_loop():
        tr=active_piano()
        if tr is None:
            return c.toggle_loop()
        roll=c.main.piano_roll_pro_tab.piano
        if hasattr(roll,"loop_toggle"):
            roll.loop_toggle.setChecked(not roll.loop_toggle.isChecked())

    action("Transporte","Reproducir / Pausa",transport_play_pause,"Space")
    action("Transporte","Detener",transport_stop)
    action("Transporte","Ir al inicio",transport_go_start)
    action("Transporte","Activar/desactivar bucle",transport_toggle_loop,"Ctrl+L")
    action("Transporte","Pausar",transport_pause)
    action("Ver","Mostrar/ocultar archivos",c.toggle_library)
    action("Ver","Mostrar/ocultar inspector",c.toggle_inspector)
    # Mezclador existente en pestaña independiente: no duplicar consola.

    # Native macOS application menu: version, credits, real licence and quit.
    from studio_app_info import install_app_menu
    install_app_menu(c.main,menubar,menus["Archivo"])

    # 2. Transporte profesional. Misma jerarquía visual que la referencia:
    # botones principales | display grande | BPM/compás | Bucle | ajuste.
    heading=QHBoxLayout()
    title=QLabel("COMPOSITOR  |  EDICIÓN MULTIPISTA")
    title.setObjectName("composerHeading")
    heading.addWidget(title)
    c.project_title=QLabel("Sin proyecto")
    c.project_title.setObjectName("composerMuted")
    heading.addWidget(c.project_title,1)
    # Acciones siempre visibles: el menú Edición y los atajos no bastan.
    # No invadir ni sustituir la barra de reproducción superior.
    c.undo_btn=c._button("↶ Deshacer",c.undo,
              "Deshacer la última edición del Compositor (⌘Z)")
    c.redo_btn=c._button("↷ Rehacer",c.redo,
              "Rehacer la última edición del Compositor (⌘⇧Z)")
    for control in (c.undo_btn,c.redo_btn):
        control.setObjectName("composerEditHistory")
        control.setFixedSize(87,27)
        control.setStyleSheet(
            "QPushButton{background:#143d55;border:1px solid #6fa4bf;"
            "color:#f0faff;font-weight:700;font-size:11px;"
            "border-radius:4px;padding:2px 4px;}"
            "QPushButton:disabled{background:#203142;color:#7695a9;"
            "border:1px solid #3b5667;}"
            "QPushButton:hover{background:#24658b;border:1px solid #8be6fa;}")
        heading.addWidget(control)
    c.undo_btn.setEnabled(False)
    c.redo_btn.setEnabled(False)
    root.addLayout(heading)

    transport_panel=QFrame(c)
    transport_panel.setObjectName("composerToolbar")
    transport=QHBoxLayout(transport_panel)
    transport.setContentsMargins(8,5,8,5)
    transport.setSpacing(6)

    def transport_key(symbol,handler,tooltip,style="composerTransportKey"):
        # On the real 1920x1080 Mac display 22x18 was almost unusable.
        # Compact ~60% of former native button footprint, but still legible.
        btn=c._button(symbol,handler,tooltip)
        btn.setObjectName(style)
        width=38 if style=="composerTransportPlay" else 33
        height=29
        btn.setStyleSheet(
            f"QPushButton {{min-width:{width-2}px;max-width:{width-2}px;"
            "min-height:27px;max-height:27px;padding:0;"
            "font-size:14px;font-weight:800;border-radius:5px;"
            "border:1px solid #63add1;"
            "background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            "stop:0 #39708f,stop:.45 #194b6d,stop:1 #09213a);"
            "color:#e5faff;}"
            "QPushButton:hover {border:1px solid #8ff4ff;background:#185779;}"
            "QPushButton:pressed {background:#08233c;border:1px solid #b6fcff;}")
        btn.setFixedSize(width,height)
        btn.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        return btn

    c.go_start=transport_key("⏮",c.go_to_start,"Ir al inicio")
    transport.addWidget(c.go_start)
    c.listen_btn=transport_key("▶",c.toggle_playback,
        "Reproducir las pistas MIDI/audio desde el cabezal","composerTransportPlay")
    transport.addWidget(c.listen_btn)
    c.pause_btn=transport_key("Ⅱ",c.pause_playback,"Pausar reproducción")
    transport.addWidget(c.pause_btn)
    c.stop_btn=transport_key("■",c.stop_play,"Detener y volver al inicio")
    transport.addWidget(c.stop_btn)
    c.record_btn=transport_key("●",c.open_midi_recorder,
        "Abrir el grabador MIDI del Piano Roll","composerRecordKey")
    transport.addWidget(c.record_btn)

    display=QFrame(c)
    display.setObjectName("composerPositionPanel")
    # The original panel needs its full 301px to avoid overlapping
    # "Compás/Tiempo/Tick" with the position text when extras are appended.
    display.setFixedWidth(301)
    display_row=QHBoxLayout(display)
    display_row.setContentsMargins(10,2,10,2)
    display_row.setSpacing(8)
    c.position_label=QLabel("001.01.000",display)
    c.position_label.setObjectName("composerPosition")
    c.position_label.setMinimumWidth(178)
    display_row.addWidget(c.position_label)
    c.counter_labels={}
    for key,caption in (("bar","Compás"),("beat","Tiempo"),("tick","Tick")):
        column=QVBoxLayout()
        column.setContentsMargins(0,0,0,0)
        column.setSpacing(1)
        t=QLabel(caption,display)
        t.setObjectName("composerCounterTitle")
        v=QLabel("001" if key=="bar" else "00",display)
        v.setObjectName("composerCounterValue")
        v.setAlignment(Qt.AlignHCenter)
        t.setAlignment(Qt.AlignHCenter)
        column.addWidget(t)
        column.addWidget(v)
        display_row.addLayout(column)
        c.counter_labels[key]=v
    transport.addWidget(display,0)

    tempo_panel=QFrame(c)
    tempo_panel.setObjectName("composerTempoPanel") 
    tempo_panel.setFixedWidth(128)
    tempo_row=QHBoxLayout(tempo_panel)
    tempo_row.setContentsMargins(7,3,7,3)
    tempo_row.setSpacing(5)
    tempo_row.addWidget(QLabel("4/4"))
    tempo_row.addWidget(QLabel("♩"))
    c.tempo=QSpinBox(c)
    c.tempo.setObjectName("composerBpm")
    c.tempo.setRange(35,300)
    c.tempo.setValue(120)
    c.tempo.setFixedWidth(59)
    c.tempo.valueChanged.connect(c.change_bpm)
    c.tempo.setToolTip("Tempo del arreglo; no cambia la duración del audio original")
    tempo_row.addWidget(c.tempo)
    transport.addWidget(tempo_panel,0)

    c.loop_btn=c._button("⟲  Bucle",c.toggle_loop,
                       "Repetir el tramo seleccionado en la barra de bucle")
    c.loop_btn.setObjectName("composerLoopKey")
    c.loop_btn.setCheckable(True)
    c.loop_btn.setFixedWidth(89)
    transport.addWidget(c.loop_btn)
    # Restored transport through "Bucle" is identical to the approved photo.
    # The following widgets occupy only the vacant RIGHT-HAND portion.
    # Compact spacing only in the newly added right-hand widgets.
    # Never change the original transport buttons, display or Bucle.
    extras=QHBoxLayout()
    extras.setContentsMargins(0,0,0,0)
    extras.setSpacing(2)
    transport.addLayout(extras,1)
    from compositor_meters import CompactInwardStereoMeter
    c.master_meter=CompactInwardStereoMeter(c)
    c.master_meter.setObjectName("composerInwardPeakMeter")
    c.master_meter.setMinimumWidth(164)
    # With the old upper bound 345px, the parent distributed empty space
    # into the transport buttons/display at full-screen. Let the VU absorb it.
    c.master_meter.setMaximumWidth(500)
    c.master_meter.setToolTip(
        "L y R de fuera hacia el centro, niveles de audio reales y memoria de pico. "
        "Clic para reiniciar los picos.")
    extras.addWidget(c.master_meter,3)
    # Windows 01–04 only: no lower inspector occupying track timeline space.
    c.float_buttons={}
    for number,title in (("01","Editor de clip"),("02","Dinámica / fundidos"),
                         ("03","Secuenciador MIDI"),("04","EQ y VU 3D")):
        button=c._button(number,
                         lambda checked=False,n=number:c.open_composer_module(n),
                         "Abrir ventana flotante "+title)
        button.setObjectName("composerFloat"+number)
        button.setAccessibleName("Módulo "+number+" · "+title)
        button.setFixedSize(32,30)
        button.setStyleSheet(
            "QPushButton {background:#163850;border:1px solid #4fa7c8;"
            "border-radius:4px;color:#e3faff;font-weight:800;font-size:10px;"
            "padding:0;} QPushButton:hover {background:#24729a;}"
        )
        c.float_buttons[number]=button
        extras.addWidget(button)
    master_label=QLabel("Máster",c)
    extras.addWidget(master_label)
    c.master_volume=QSlider(Qt.Horizontal,c)
    c.master_volume.setObjectName("composerMasterVolume")
    c.master_volume.setRange(0,100)
    c.master_volume.setValue(100)
    c.master_volume.setFixedWidth(82)
    c.master_volume.setToolTip("Volumen general de la mezcla MIDI y audio")
    c.master_volume.setAccessibleName("Volumen máster")
    extras.addWidget(c.master_volume)
    c.master_volume_value=QLabel("100%",c)
    c.master_volume_value.setFixedWidth(35)
    extras.addWidget(c.master_volume_value)
    c.midi_editor_btn=c._button("Secuenciador MIDI",c.open_midi_editor,"Abrir secuenciador multipista MIDI independiente")
    c.midi_editor_btn.setObjectName("composerMIDIEditor")
    c.midi_editor_btn.setFixedWidth(86)
    c.midi_editor_btn.setStyleSheet("""QPushButton {background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #118ec8,stop:1 #075082);color:#f0ffff;border:1px solid #49dcff;border-radius:4px;font-weight:700;padding:2px;} QPushButton:hover{background:#12b3df;} QPushButton:pressed{background:#084774;}""")
    extras.addWidget(c.midi_editor_btn)
    c.master_volume.valueChanged.connect(c.master_volume_changed)
    c.master_volume.sliderReleased.connect(c.commit_master_volume)
    # Share surplus between a generous but bounded VU and clean whitespace;
    # no runaway 900px meters and no stretched transport keys.
    extras.addStretch(1)

    c.add_tracks_btn=c._button("+ Añadir",c.add_from_results,
                   "Añadir a pistas los archivos seleccionados")
    c.add_tracks_btn.setObjectName("composerPrimary")
    c.add_tracks_btn.setFixedWidth(60)
    extras.addWidget(c.add_tracks_btn)

    c.import_btn=c._button("Importar",c.import_media,
                  "Importar archivos MIDI y audio al Compositor")
    c.import_btn.setFixedWidth(65)
    extras.addWidget(c.import_btn)

    c.grid=QComboBox(c)
    c.grid.setObjectName("composerGridSnap")
    for name,step in (("Libre",0),("1/4",1.),("1/8",.5),
                      ("1/16",.25),("1/32",.125)):
        c.grid.addItem(name,step)
    c.grid.setCurrentIndex(3)
    c.grid.setFixedWidth(52)
    c.grid.setToolTip("Cuantización o ajuste de la línea de tiempo")
    extras.addWidget(c.grid)

    extras.addWidget(QLabel("H"))
    c.zoom=QSlider(Qt.Horizontal,c)
    c.zoom.setRange(0,1000)
    c.zoom.setToolTip("Zoom H · máximo 3× respecto al anterior")
    c.zoom.setValue(c._zoom_position(c.pixels_per_beat,c.ZOOM_H))
    c.zoom.setFixedWidth(82)
    c.zoom.setToolTip("Zoom horizontal · escala progresiva")
    c.zoom.setAccessibleName("Zoom horizontal")
    c.zoom.valueChanged.connect(c.change_zoom)
    extras.addWidget(c.zoom)

    extras.addWidget(QLabel("V"))
    c.zoom_vertical=QSlider(Qt.Horizontal,c)
    c.zoom_vertical.setObjectName("composerZoomVertical")
    c.zoom_vertical.setRange(0,1000)
    c.zoom_vertical.setToolTip("Zoom V · máximo 3× respecto al anterior")
    c.zoom_vertical.setValue(c._zoom_position(c.row_height,c.ZOOM_V))
    c.zoom_vertical.setFixedWidth(82)
    c.zoom_vertical.setToolTip("Zoom vertical · escala progresiva")
    c.zoom_vertical.setAccessibleName("Zoom vertical")
    c.zoom_vertical.valueChanged.connect(c.change_vertical_zoom)
    extras.addWidget(c.zoom_vertical)

    c.export_btn=c._button("Exportar",c.export_dialog,
                "Exportar WAV, FLAC, MP3, OGG, AIFF, M4A y MIDI; "
                "seleccionar nombre y ubicación")
    c.export_btn.setObjectName("composerPrimary")
    c.export_btn.setFixedWidth(60)
    c.export_btn.setFixedHeight(32)
    extras.addWidget(c.export_btn)
    root.addWidget(transport_panel)
    # 3. Disposición de Qtractor: control de pistas a la izquierda,
    # gran arreglo central, archivos de proyecto a la derecha.
    c.vertical_split=QSplitter(Qt.Vertical,c)
    c.vertical_split.setObjectName("composerVerticalWorkspace")
    c.vertical_split.setChildrenCollapsible(False)
    c.vertical_split.setHandleWidth(6)
    horizontal=QSplitter(Qt.Horizontal,c)
    horizontal.setObjectName("composerThreePane")
    horizontal.setChildrenCollapsible(False)
    horizontal.setHandleWidth(7)

    trackdock=QFrame(c)
    trackdock.setObjectName("composerTrackDock")
    tracklay=QVBoxLayout(trackdock)
    tracklay.setContentsMargins(3,3,3,3)
    tracklay.setSpacing(2)
    tracks_label=QLabel("PISTAS  ·  CONTROLES")
    tracks_label.setObjectName("composerHeading")
    tracklay.addWidget(tracks_label)
    c.track_table=QTableWidget(0,6)
    c.track_table.setObjectName("composerTrackList")
    header=ComposerTrackHeader(c.track_table)
    c.track_table.setHorizontalHeader(header)
    header.sectionClicked.connect(c.toggle_all_track_mix)
    c.track_table.setHorizontalHeaderLabels(
        ["Pista","M","S","Vol","Pan","VU L/R"])
    # The track-name column used 347px on a 1920px screen. Reduce to
    # about one third (116px); release its former width to the timeline.
    c.track_table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Fixed)
    c.track_table.setColumnWidth(0,116)
    for col,width in ((1,24),(2,24),(3,98),(4,88),(5,120)):
        c.track_table.horizontalHeader().setSectionResizeMode(
            col,QHeaderView.Fixed)
        c.track_table.setColumnWidth(col,width)
    c.track_table.horizontalHeader().setFixedHeight(BARS_HEIGHT)
    c.track_table.verticalHeader().setVisible(False)
    c.track_table.verticalHeader().setMinimumSectionSize(10)
    c.track_table.verticalHeader().setDefaultSectionSize(ROW)
    c.track_table.setSelectionBehavior(QAbstractItemView.SelectRows)
    c.track_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    c.track_table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    c.track_table.setAlternatingRowColors(True)
    c.track_table.setContextMenuPolicy(Qt.CustomContextMenu)
    c.track_table.customContextMenuRequested.connect(c._track_context_menu)
    c.track_table.itemSelectionChanged.connect(c._select_row_related_clip)
    c.track_table.cellDoubleClicked.connect(c.rename_track)
    tracklay.addWidget(c.track_table,1)
    horizontal.addWidget(trackdock)
    trackdock.setMinimumWidth(480)
    trackdock.setMaximumWidth(500)

    timeline_container=QFrame(c)
    timeline_container.setObjectName("composerTrackDock")
    tl=QVBoxLayout(timeline_container)
    tl.setContentsMargins(2,3,2,3)
    tl.setSpacing(2)
    name_row=QHBoxLayout()
    name_row.setSpacing(4)
    name=QLabel("ARREGLO  ·  CLIPS MIDI Y AUDIO")
    name.setObjectName("composerHeading")
    name_row.addWidget(name,1)
    c.fit_tracks_btn=c._button("Encajar pistas",c.fit_arrangement,
        "Mostrar toda la canción y todas las pistas en el espacio disponible")
    c.fit_tracks_btn.setObjectName("composerPrimary")
    c.fit_tracks_btn.setFixedHeight(26)
    name_row.addWidget(c.fit_tracks_btn)
    c.clip_loop_btn=QPushButton("⟲ Loop clip")
    c.clip_loop_btn.setCheckable(True)
    c.clip_loop_btn.setEnabled(False)
    c.clip_loop_btn.setFixedHeight(26)
    c.clip_loop_btn.setToolTip(
        "Selecciona cualquier clip MIDI o audio; activa Loop y "
        "arrastra su tirador naranja por tiempo, sin cuadrícula")
    c.clip_loop_btn.setStyleSheet(
        "QPushButton{background:#413322;color:#ffe1bb;"
        "border:1px solid #bd9460;font-weight:700;border-radius:4px;"
        "padding:2px 9px;}QPushButton:checked{background:#8a5629;"
        "color:#fff0df;border:2px solid #ffc07e;}"
        "QPushButton:disabled{background:#243449;color:#8197a7;}")
    c.clip_loop_btn.clicked.connect(c.toggle_selected_clip_loop)
    name_row.addWidget(c.clip_loop_btn)
    tl.addLayout(name_row)
    c.timeline=ComposerTimeline(c)
    # Regla 34px y bucle 30px: ambos fijos, siempre fuera del
    # QGraphicsView que desplaza pistas con scroll vertical.
    c.pinned_bars=ComposerPinnedBars(c)
    tl.addWidget(c.pinned_bars,0)
    tl.addWidget(c.timeline,1)
    c.timeline.horizontalScrollBar().valueChanged.connect(
        c.pinned_bars.update)
    horizontal.addWidget(timeline_container)
    timeline_container.setMinimumWidth(390)

    browser=QFrame(c)
    browser.setObjectName("composerResultsBrowser")
    c.browser=browser
    left=QVBoxLayout(browser)
    left.setContentsMargins(4,4,4,4)
    left.setSpacing(4)
    heading=QHBoxLayout()
    heading.addWidget(QLabel("ARCHIVOS · RESULTADOS"),1)
    heading.addWidget(c._button("↻",lambda:c.refresh_catalog(True)))
    left.addLayout(heading)
    c.filter=QLineEdit(c)
    c.filter.setPlaceholderText("Buscar pistas y stems…")
    c.filter.textChanged.connect(c.refresh_catalog)
    left.addWidget(c.filter)
    c.files=ComposerFileList(c)
    from compositor_catalog_preview import CatalogPreviewDelegate
    c.files.setItemDelegate(CatalogPreviewDelegate(c.files,c))
    c.files.setObjectName("composerProjectFiles")
    c.files.setAlternatingRowColors(True)
    c.files.setSelectionMode(QAbstractItemView.ExtendedSelection)
    c.files.itemDoubleClicked.connect(lambda _:c.add_from_results())
    left.addWidget(c.files,1)
    c.files.setToolTip("Doble clic o arrastrar para añadir audio/MIDI al arreglo")
    browser.setMinimumWidth(315)
    horizontal.addWidget(browser)
    # 20 % of prior central width goes to track controls (left)
    # and 20 % to Files/Results (right). Central becomes ~60 %.
    horizontal.setSizes([488,950,396])
    horizontal.setStretchFactor(0,0)
    horizontal.setStretchFactor(1,1)
    c.horizontal_split=horizontal
    c.vertical_split.addWidget(horizontal)

    # 4. Cuatro MÓDULOS simultáneos (no pestañas). La columna derecha
    # ocupa desde la parte alta del arreglo hasta el borde inferior.
    c.inspector=QFrame(c)
    c.inspector.setObjectName("composerInspectorPanel")
    lower=QVBoxLayout(c.inspector)
    lower.setContentsMargins(4,3,4,3)
    lower.setSpacing(3)
    modules=QHBoxLayout();modules.setSpacing(4)
    lower.addLayout(modules,1)

    def module(label):
        frame=QFrame(c.inspector)
        frame.setObjectName("composerSubModule")
        lay=QVBoxLayout(frame)
        lay.setContentsMargins(5,4,5,4)
        lay.setSpacing(3)
        head=QLabel(label)
        head.setObjectName("composerModuleTitle")
        lay.addWidget(head)
        frame.setMinimumWidth(165)
        frame.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        modules.addWidget(frame,1)
        return frame,lay
    c.clip_module,clip_box=module("01 · EDITOR DE CLIP")
    c.clip_name=QLabel("Sin selección")
    c.clip_name.setWordWrap(True)
    clip_box.addWidget(c.clip_name)
    c.clip_beat=c._value(0,10000,2)
    c.clip_offset=c._value(0,100000,2)
    c.clip_duration=c._value(.01,100000,2)
    from compositor_parameter_slider import LinkedParameterSlider
    c.clip_slider_rows={}
    for key,label,widget,scale in (
        ("beat","Compás",c.clip_beat,"beat"),
        ("offset","Inicio (s)",c.clip_offset,"time"),
        ("duration","Duración (s)",c.clip_duration,"time")):
        pair=LinkedParameterSlider(label,widget,scale,c.clip_module)
        c.clip_slider_rows[key]=pair
        clip_box.addWidget(pair)
    c.apply_clip=c._button("Aplicar edición",c.apply_clip_edit)
    clip_box.addWidget(c.apply_clip)
    clip_box.addWidget(c._button("Abrir en Piano Roll",c.open_clip_midi))
    clip_box.addStretch(1)

    c.dynamics_module,fade=module("02 · DINÁMICA / FUNDIDOS")
    c.clip_gain=c._value(0,4,2);c.clip_gain.setValue(1.)
    c.clip_fade_in=c._value(0,300,2)
    c.clip_fade_out=c._value(0,300,2)
    c.dynamics_slider_rows={}
    for key,label,control,scale,tip in (
        ("gain","Ganancia",c.clip_gain,"linear","Ganancia del clip, 0–400 %"),
        ("fade_in","Entrada (s)",c.clip_fade_in,"fade","Fundido de entrada real"),
        ("fade_out","Salida (s)",c.clip_fade_out,"fade","Fundido de salida real")):
        pair=LinkedParameterSlider(label,control,scale,c.dynamics_module)
        pair.setToolTip(tip)
        c.dynamics_slider_rows[key]=pair
        fade.addWidget(pair)
    fade.addWidget(c._button("Aplicar ganancia y fundidos",c.apply_clip_edit))
    fade.addStretch(1)

    c.sequencer_container,sequencer_lay=module("03 · SECUENCIADOR MIDI")
    c.sequencer_layout=sequencer_lay

    c.eq_container,eq_lay=module("04 · EQ / ANALÓGICOS 3D")
    from compositor_eq import ComposerEQ
    c.eq_panel=ComposerEQ(c,c.eq_container)
    eq_lay.addWidget(c.eq_panel,1)
    # Cuatro módulos SIEMPRE en paralelo. EQ gana algo de espacio para
    # mostrar los dos VU analógicos, sin ocultar el secuenciador ni editores.
    for column,weight in enumerate((3,3,4,7)):
        modules.setStretch(column,weight)

    # Controles legacy ocultos: la selección de pista sigue sincronizada,
    # sin introducir aquí un segundo mixer.
    c.mixer_track_label=QLabel("Sin pista",c)
    c.mixer_mute=QCheckBox("Mute",c)
    c.mixer_solo=QCheckBox("Solo",c)
    c.mixer_volume=QSlider(Qt.Horizontal,c);c.mixer_volume.setRange(0,200)
    c.mixer_pan=QSlider(Qt.Horizontal,c);c.mixer_pan.setRange(-100,100)
    for control in (c.mixer_track_label,c.mixer_mute,c.mixer_solo,
                    c.mixer_volume,c.mixer_pan):
        control.hide()

    progressrow=QHBoxLayout()
    c.progress=QProgressBar(c)
    c.progress.setRange(0,1);c.progress.setValue(0)
    c.progress.setMaximumWidth(108)
    progressrow.addWidget(c.progress)
    c.status=QLabel("Sin proyecto. Crea o abre una sesión.")
    c.status.setObjectName("composerMuted")
    progressrow.addWidget(c.status,1)
    lower.addLayout(progressrow)

    # Motor de audio interno: NO añadir un transporte ni vista de
    # previsualización abajo. El único control visible es el de arriba.
    c.preview=__import__("preview_player").PreviewPlayer(
        "MOTOR INTERNO DEL COMPOSITOR",c)
    c.preview.set_compact(True)
    c.preview.hide()

    # Four real modules are retained with their live controls and state,
    # but no longer consume the timeline's vertical area.
    # They are reparented into non-modal QDialogs on demand.
    c.inspector.hide()
    footer=QFrame(c)
    footer.setObjectName("composerFooter")
    foot=QHBoxLayout(footer)
    foot.setContentsMargins(5,1,5,1)
    foot.setSpacing(8)
    c.progress.setParent(footer)
    c.status.setParent(footer)
    foot.addWidget(c.progress)
    foot.addWidget(c.status,1)
    # Antes el navegador acababa donde comenzaba el inspector. Ahora
    # forma una columna independiente a toda la altura de Compositor.
    browser.setParent(None)
    c.workspace_split=QSplitter(Qt.Horizontal,c)
    c.workspace_split.setChildrenCollapsible(False)
    c.workspace_split.setHandleWidth(6)
    c.workspace_split.addWidget(c.vertical_split)
    c.workspace_split.addWidget(browser)
    c.workspace_split.setSizes([1034,396])
    c.workspace_split.setStretchFactor(0,1)
    c.workspace_split.setStretchFactor(1,0)
    root.addWidget(c.workspace_split,1)
    root.addWidget(footer)
    c.track_table.verticalScrollBar().valueChanged.connect(
        c.timeline.verticalScrollBar().setValue)
    c.timeline.verticalScrollBar().valueChanged.connect(
        c.track_table.verticalScrollBar().setValue)
