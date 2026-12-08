#!/usr/bin/env python3
"""Monitor de Grabación: aplicación gráfica de captura de audio para Debian."""
from __future__ import annotations

# El ejecutable macOS de PyInstaller reutiliza el mismo entrypoint para
# el subproceso de audio. Despacharlo ANTES de importar Widgets/captura:
# reduce memoria, arranque y dependencias del motor CoreAudio en tiempo real.
import sys as _bootstrap_sys
if (__name__ == "__main__" and
        "--stemmidi-audio-worker" in _bootstrap_sys.argv):
    import os as _bootstrap_os
    from isolated_audio_runtime import run_audio_worker as _audio_worker
    try:
        _audio_code = _audio_worker()
    except BaseException as _audio_error:
        print("Motor de audio independiente: "+str(_audio_error),
              file=_bootstrap_sys.stderr,flush=True)
        _audio_code = 2
    _bootstrap_sys.stdout.flush()
    _bootstrap_sys.stderr.flush()
    _bootstrap_os._exit(int(_audio_code))

# Exportador de MIDI de la reproducción: proceso sin widgets, distinto
# tanto de la interfaz como del motor de audio/FluidSynth y del director IA.
if (__name__ == "__main__" and
        "--stemmidi-midi-export-worker" in _bootstrap_sys.argv):
    import os as _bootstrap_os
    from midi_export_isolated_runtime import run_worker as _midi_export_worker
    try:
        _export_code=_midi_export_worker()
    except BaseException as _export_error:
        try:_bootstrap_os.write(2,("Exportador MIDI: "+str(_export_error)+"\n").encode())
        except OSError:pass
        _export_code=2
    _bootstrap_os._exit(int(_export_code))

# Los ejecutables nativos incluidos deben estar disponibles para todos
# los módulos (captura, compositor, mixer, separación, Audio→MIDI).
# El .app no puede depender de un FFmpeg instalado por el usuario.
if getattr(_bootstrap_sys,"frozen",False):
    import os as _bootstrap_os
    from pathlib import Path as _bootstrap_Path
    _native_tools = (_bootstrap_Path(_bootstrap_sys.executable).resolve()
                     .parent.parent/"Resources"/"vendor"/"native"/"bin")
    if _native_tools.is_dir():
        _bootstrap_os.environ["PATH"] = (
            str(_native_tools)+_bootstrap_os.pathsep+
            _bootstrap_os.environ.get("PATH",""))

import file_dialogs

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, QProcess, QTimer, QUrl, QEvent
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLayout, QLineEdit, QMainWindow, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget, QTabWidget,
)

from audio_engine import CaptureWorker, FORMAT_OPTIONS, SAMPLE_RATES, default_monitor, list_sources
from widgets import Oscilloscope, Spectrum, StereoMeter
from preview_player import PreviewPlayer, AudioRoute

from studio_paths import workspace_root
ROOT = workspace_root(__file__)
RECORDINGS = ROOT / "grabaciones"
PREFS = ROOT / "configuracion.json"

STYLE = """
* {font-family: __STEMMIDI_UI_FONT__; font-size: 12px;}
QMainWindow, QWidget#main {background:#031434; color:#e0f8ff;}
QLabel {color:#e0f8ff;}
QLabel#title {font-size:24px; font-weight:750; color:#e0f8ff;}
QLabel#subtitle, QLabel#muted {color:#a3e4f0;}
QLabel#section {font-size:14px; font-weight:700; color:#e0f8ff;}
QLabel#bigtime {font-family: "DejaVu Sans Mono", monospace; font-size:25px; color:#e0f8ff; font-weight:700;}
QLabel#status {color:#66d5c1; font-weight:600;}
QFrame#panel {background:#04193f; border:1px solid #2085bd; border-radius:13px;}
QFrame#inner {background:#04173b; border:1px solid #1f7eb4; border-radius:10px;}
QComboBox, QLineEdit {background:#031534; border:1px solid #259bdc; border-radius:5px;
    padding:4px 7px; color:#e0f8ff; min-height:20px;}
QComboBox:hover, QLineEdit:focus {border:1px solid #2bb1fc;}
QComboBox::drop-down {border:0; width:24px;}
QComboBox QAbstractItemView {background:#041c46; color:#e0f8ff; selection-background-color:#2aaef8;}
QPushButton {background:#052052; color:#e0f8ff; border:1px solid #29a9f1;
   border-radius:5px; min-height:18px; padding:4px 9px; font-weight:550;font-size:11px;}
QPushButton:hover {background:#093d9b;}
QPushButton:pressed {background:#041d49;}
QPushButton:disabled {color:#a3e4f0; background:#041a42; border-color:#1b70a0;}
QPushButton#primary {background:#0b48b4; border-color:#2bb1fc; color:white;}
QPushButton#primary:hover {background:#0d53d2;}
QPushButton#record {background:#9e3440; border-color:#d95159; color:white;}
QPushButton#record:hover {background:#bb4050;}
QPushButton#stop {background:#c83745; border-color:#ad4d55; color:#fff;}
QCheckBox {color:#e0f8ff; spacing:8px;}
QCheckBox::indicator {width:16px; height:16px;}
QPlainTextEdit {background:#031637; color:#a3e4f0; border:1px solid #2085bd;
    border-radius:7px; padding:7px; font-family:"DejaVu Sans Mono"; font-size:10px;}
QScrollBar:vertical {background:#04173b; width:10px;}
QScrollBar::handle:vertical {background:#093c98; border-radius:4px;}
QDialog, QScrollArea, QScrollArea > QWidget > QWidget {background:#031434; color:#e0f8ff;}
QSpinBox {background:#031534; border:1px solid #259bdc; border-radius:5px;
    padding:4px 7px; color:#e0f8ff;}
QTableWidget {background:#031637; color:#e0f8ff; gridline-color:#a3cad6; border:1px solid #269ee1;
    border-radius:7px; selection-background-color:#27a3e8; selection-color:white;}
QTableWidget::item {padding:5px;}
QTreeWidget {background:#031637; color:#e0f8ff; border:1px solid #269ee1;
  border-radius:7px; selection-background-color:#27a3e8; selection-color:#fff;}
QTreeWidget::item {padding:5px; min-height:20px;}
QTreeWidget::item:alternate {background:#041a42;}
QTreeWidget::item:selected {background:#0b48b5; color:white;}
QTreeWidget::branch {background:#031637;}
QGraphicsView {background:#041a42; border:1px solid #269ee1; border-radius:5px;}
QTabWidget::pane {background:#031434; border:1px solid #228ecb; top:-1px;}
QTabBar::tab {background:#051e4c; color:#e0f8ff; border:1px solid #2597d8;
  border-bottom:0; padding:6px 12px; margin-right:1px; font-size:11px;}
QTabBar::tab:selected {background:#0b48b7; border-color:#2bb1fc; color:white;}
QTabBar::tab:hover:!selected {background:#093c96;}
QSplitter::handle {background:#083689; width:5px;}
QHeaderView::section {background:#052052; color:#e0f8ff; padding:4px;
    border:0; border-right:1px solid #2494d4; font-weight:600;}
QProgressBar {background:#04193f; color:white; border:1px solid #27a3e8;
    height:9px; border-radius:4px; text-align:center;}
QProgressBar::chunk {background:#0d59e0; border-radius:4px;}
""".replace("__STEMMIDI_UI_FONT__", '"Helvetica Neue", sans-serif' if sys.platform=="darwin" else '"Noto Sans", "DejaVu Sans", sans-serif')


class StemMIDIApplication(QApplication):
    """Finder/macOS: abrir .stemmidi por doble clic, también en marcha.

    QFileOpenEvent puede llegar ANTES de construir la ventana principal.
    Se conserva la petición y se despacha únicamente con proyecto listo,
    respetando la confirmación de cambios no guardados.
    """
    def __init__(self,argv):
        self._window_filters={}
        self._window_routes={}
        self._incoming_projects=[]
        self._main_window=None
        self._dispatching_project=False
        super().__init__(argv)
        # All standard Qt widgets, context menus and dialogs use the OS language.
        from PySide6.QtCore import QLocale, QTranslator, QLibraryInfo
        from floating_window_policy import FloatingWindowPolicy
        self._floating_policy = FloatingWindowPolicy(self)
        self.removeEventFilter(self._floating_policy)
        self._floating_policy_deferred=True
        self.installEventFilter(self)
        self._system_translators = []
        for catalog in ("qtbase", "qt"):
            translator = QTranslator(self)
            if translator.load(QLocale.system(), catalog, "_", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
                self.installTranslator(translator)
                self._system_translators.append(translator)

    _WINDOW_FILTER_EVENTS={
        "FloatingWindowPolicy":(QEvent.Polish,QEvent.Show,QEvent.Resize),
        "ComboPolisher":(QEvent.Show,),
        "DropdownGuard":(QEvent.Show,QEvent.Resize,QEvent.MouseButtonPress,QEvent.MouseButtonRelease,QEvent.KeyPress),
        "ContextHelp":(QEvent.Show,QEvent.ToolTip,QEvent.MouseMove,QEvent.HoverMove,QEvent.MouseButtonPress,QEvent.MouseButtonDblClick,QEvent.Wheel,QEvent.Leave,QEvent.WindowDeactivate,QEvent.KeyPress,QEvent.TouchBegin),
        "_FocusObserver":(QEvent.WindowActivate,),
    }
    def _rebuild_window_routes(self):
        routes={}
        for observer,types in reversed(tuple(self._window_filters.items())):
            for typ in types:routes.setdefault(typ,[]).append(observer)
        self._window_routes={k:tuple(v) for k,v in routes.items()}
    def installEventFilter(self,observer):
        types=self._WINDOW_FILTER_EVENTS.get(type(observer).__name__)
        if types is None:return super().installEventFilter(observer)
        self._window_filters.pop(observer,None)
        self._window_filters[observer]=types;self._rebuild_window_routes()
    def removeEventFilter(self,observer):
        if observer in self._window_filters:
            del self._window_filters[observer];self._rebuild_window_routes()
        else:super().removeEventFilter(observer)

    def eventFilter(self,obj,event):
        typ=event.type()
        for observer in self._window_routes.get(typ,()):
            if observer.eventFilter(obj,event):return True
        # Do not touch a widget during construction/Polish: Qt may still be
        # constructing its native children. Enter is sufficient for hover.
        if typ==QEvent.Enter:
            from PySide6.QtWidgets import QAbstractButton,QTabBar
            try:
                if isinstance(obj,(QAbstractButton,QTabBar)):
                    if obj.cursor().shape() in (Qt.ArrowCursor,Qt.OpenHandCursor,Qt.ClosedHandCursor):
                        obj.setCursor(Qt.PointingHandCursor)
            except RuntimeError:
                pass
        return False

    def event(self,event):
        if event.type()==QEvent.FileOpen:
            target=str(event.file() or "").strip()
            if target and Path(target).suffix.lower() in (
                    ".stemmidi",".json"):
                self._queue_project(target)
                return True
        return super().event(event)

    def _queue_project(self,target):
        if target not in self._incoming_projects:
            self._incoming_projects.append(target)
        # Finder puede entregar QFileOpenEvent mientras se muestra el
        # diálogo modal de bienvenida. Hay que cerrarlo SIN cerrar el programa
        # y DESPUÉS despachar la petición real de abrir documento.
        modal=getattr(self._main_window,"_project_welcome_dialog",None)
        if modal is not None and modal.isVisible():
            modal._cancelled_by_document=True
            modal.reject()
        QTimer.singleShot(0,self._try_open_project)

    def bind_main_window(self,window):
        self._main_window=window
        self._floating_policy.bind(window)
        if getattr(self,'_floating_policy_deferred',False):
            self.installEventFilter(self._floating_policy)
            self._floating_policy_deferred=False
        import dialog_guard
        dialog_guard.activate_observer(self)
        for arg in sys.argv[1:]:
            if Path(arg).suffix.lower()==".stemmidi" and Path(arg).is_file():
                self._queue_project(arg)
        QTimer.singleShot(200,self._try_open_project)

    def _try_open_project(self):
        if (self._main_window is None or self._dispatching_project or
                not self._incoming_projects):
            return
        path=self._incoming_projects.pop(0)
        self._dispatching_project=True
        try:
            from studio_shell import open_project
            result=open_project(self._main_window,path=path)
            if result:self._opened_document=True
            if os.environ.get("STEMMIDI_PROJECT_OPEN_QA_LOG"):
                with open(os.environ["STEMMIDI_PROJECT_OPEN_QA_LOG"],"a",
                          encoding="utf8") as logfile:
                    logfile.write(json.dumps({
                        "requested":path,
                        "result":bool(result),
                        "project_name":self._main_window.project_name
                    },ensure_ascii=False)+"\n")
        finally:
            self._dispatching_project=False
        if self._incoming_projects:
            QTimer.singleShot(100,self._try_open_project)


def panel(title=None):
    w = QFrame()
    w.setObjectName("panel")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(9, 7, 9, 8)
    lay.setSpacing(4)
    if title:
        label = QLabel(title)
        label.setObjectName("section")
        lay.addWidget(label)
    return w, lay


def lbl(text, muted=False):
    widget = QLabel(text)
    if muted:
        widget.setObjectName("muted")
    return widget


class MonitorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        # Capturar ANTES de que los controles disparen guardados automáticos.
        from preference_session_guard import PreferenceSessionGuard
        self._preference_session_guard=PreferenceSessionGuard(ROOT)
        # Solo la ventana PRINCIPAL: retirar barra de título y bordes de KDE.
        # La cabecera azul ya contiene botones propios de minimizar/max/cerrar.
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setObjectName("stemMainWindow")
        self.setStyleSheet("QMainWindow#stemMainWindow {background:transparent; border:0;}")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        # Todos los QMessageBox/QFileDialog/QInputDialog/QDialog del programa
        # comparten propietario y prioridad mientras haya tarjetas flotantes.
        import dialog_guard
        dialog_guard.install(QApplication.instance())
        self.setWindowTitle("StemMIDI Studio")
        self.resize(1340, 860)
        self.setMinimumSize(970, 660)
        self.worker = None
        # La captura del audio de salida de macOS se supervisa de forma
        # automática al entrar en Monitor, pero Stop manual la respeta.
        self._auto_monitor_suppressed = False
        self._screen_audio_permission_requested_this_run=False
        self.recording = False
        self.record_pending = False
        self.record_started = None
        self.last_file = None
        self.config = self.load_config()
        self.input_gain_db=max(-60,min(12,int(self.config.get("input_gain_db",0))))
        self.input_balance=max(-100,min(100,int(self.config.get("input_balance",0))))
        stored_eq=self.config.get("input_eq",{})
        if not isinstance(stored_eq,dict):stored_eq={}
        self.input_eq_enabled=bool(stored_eq.get("enabled",True))
        self.input_eq_values=tuple(max(-12,min(12,int(stored_eq.get(k,0))))
            for k in ("bass","mid","treble"))
        self.project_id=uuid4().hex
        self.project_path=None
        self.project_name=None
        self.project_dir=None
        self.projects_base=self.config.get("projects_base",
                            str(__import__("project_flow").PROJECTS))
        self.project_recordings=[]

        host = QWidget()
        host.setObjectName("main")
        self.tabs = QTabWidget(self)
        self.tabs.setDocumentMode(True)
        self.tabs.setMovable(False)
        self.setCentralWidget(self.tabs)
        self.tabs.addTab(host,"Monitor / Grabación")
        root = QVBoxLayout(host)
        root.setContentsMargins(11, 9, 11, 9)
        root.setSpacing(8)

        top = QHBoxLayout()
        title_col = QVBoxLayout()
        title = QLabel("MONITOR DE GRABACIÓN")
        title.setObjectName("title")
        title_col.addWidget(title)
        title_col.addWidget(lbl("Supervisión y captura del audio del sistema · 48 kHz estéreo", True))
        top.addLayout(title_col)
        top.addStretch()
        top.addWidget(QLabel("SALIDA DE ESCUCHA"))
        self.playback_device=QComboBox(self)
        self.playback_device.setMinimumWidth(180)
        self.playback_device.setMaximumWidth(320)
        self.playback_device.setToolTip("Dispositivo donde se reproducen audio, extracciones y MIDI. "
                     "No cambia la salida predeterminada del sistema.")
        AudioRoute.register_control(self.playback_device)
        top.addWidget(self.playback_device)
        self.mode = QLabel("●  PREPARANDO")
        self.mode.setObjectName("status")
        top.addWidget(self.mode, alignment=Qt.AlignVCenter)
        root.addLayout(top)

        # Tres columnas compactas independientes, sin QScrollArea.
        # El espectro deja de reclamar altura mediante stretch expansivo.
        scroller_content = QWidget()
        scroller_content.setObjectName("monitorCanvas")
        content = QHBoxLayout(scroller_content)
        content.setContentsMargins(2,1,2,2)
        content.setSpacing(8)
        root.addWidget(scroller_content, 1)
        left=QVBoxLayout()
        middle=QVBoxLayout()
        right=QVBoxLayout()
        for lane in (left,middle,right):
            lane.setSpacing(6)
        content.addLayout(left,25)
        content.addLayout(middle,31)
        content.addLayout(right,44)

        source_card, sl = panel("FUENTE DE AUDIO")
        source_row = QHBoxLayout()
        self.sources = QComboBox()
        self.sources.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        source_row.addWidget(self.sources, 1)
        self.refresh_button = QPushButton("↻")
        self.refresh_button.setToolTip("Actualizar los dispositivos reales de audio disponibles.")
        self.refresh_button.setFixedWidth(36)
        self.refresh_button.clicked.connect(self.refresh_sources)
        source_row.addWidget(self.refresh_button)
        sl.addLayout(source_row)
        self.show_mics = QCheckBox("Micrófonos / línea")
        self.show_mics.setToolTip("Incluir en la lista los micrófonos y entradas de línea, "
                                 "además de los monitores de audio del sistema.")
        self.show_mics.setChecked(True if sys.platform=="darwin" else
                                  self.config.get("show_mics", False))
        self.show_mics.toggled.connect(self.refresh_sources)
        sl.addWidget(self.show_mics)
        if sys.platform=="darwin":
            # Las entradas CoreAudio aparecen SIEMPRE, sin leer micrófonos
            # ni solicitar permiso durante la enumeración.
            self.show_mics.hide()
        self.source_note = lbl("Los monitores de salida capturan lo que reproduce el ordenador.", True)
        self.source_note.setWordWrap(True)
        sl.addWidget(self.source_note)
        self.source_note.setVisible(False)  # Disponible en la ayuda de fuente
        self.monitor_button = QPushButton("Iniciar supervisión")
        self.monitor_button.setObjectName("primary")
        self.monitor_button.clicked.connect(self.toggle_monitor)
        self.monitor_button.setMaximumWidth(220)
        sl.addWidget(self.monitor_button,alignment=Qt.AlignLeft)
        left.addWidget(source_card)

        vu_card, vl = panel("NIVELES ESTÉREO · dBFS")
        self.meter = StereoMeter()
        self.meter.setMaximumHeight(72)
        vl.addWidget(self.meter)
        lev = QHBoxLayout()
        self.level_left = lbl("L: −∞ dBFS", True)
        self.level_right = lbl("R: −∞ dBFS", True)
        lev.addWidget(self.level_left)
        lev.addStretch()
        lev.addWidget(self.level_right)
        vl.addLayout(lev)
        left.addWidget(vu_card)

        spec_card, spl = panel("ESPECTRO · FRECUENCIAS")
        self.spectrum = Spectrum()
        self.spectrum.setMinimumHeight(76)
        self.spectrum.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        spl.addWidget(self.spectrum, 1)
        spec_card.setMaximumHeight(167)
        spec_card.setMinimumHeight(126)
        left.addWidget(spec_card, 0)

        wave_card, wl = panel("FORMA DE ONDA")
        self.oscillo = Oscilloscope()
        self.oscillo.setMinimumHeight(45)
        self.oscillo.setMaximumHeight(86)
        wl.addWidget(self.oscillo)
        wave_card.setMaximumHeight(136)
        left.addWidget(wave_card,0)
        left.addStretch(1)

        rec_card, rl = panel("GRABADORA")
        time_area = QVBoxLayout()
        self.clock = QLabel("00:00:00")
        self.clock.setObjectName("bigtime")
        self.clock.setAlignment(Qt.AlignHCenter)
        time_area.addWidget(self.clock)
        self.rec_hint = lbl("Listo para grabar", True)
        self.rec_hint.setAlignment(Qt.AlignHCenter)
        time_area.addWidget(self.rec_hint)
        rl.addLayout(time_area)
        rl.addWidget(lbl("Formato de salida"))
        self.format = QComboBox()
        self.format.addItems(FORMAT_OPTIONS.keys())
        self.format.setCurrentText(self.config.get("format", "FLAC (sin pérdida)"))
        rl.addWidget(self.format)
        rl.addWidget(lbl("Frecuencia de muestreo · Hz"))
        self.capture_rate=QComboBox()
        for rate in SAMPLE_RATES:
            self.capture_rate.addItem(f"{rate/1000:g} kHz · estéreo",rate)
        selected_rate=int(self.config.get("sample_rate",44100))
        rate_index=self.capture_rate.findData(selected_rate)
        if rate_index>=0:self.capture_rate.setCurrentIndex(rate_index)
        self.capture_rate.setToolTip(
            "El servidor de audio puede remuestrear fuentes de menor frecuencia. "
            "Seleccionar 192 kHz no convierte una fuente de 48 kHz en audio de alta resolución.")
        rl.addWidget(self.capture_rate)
        self.format.currentTextChanged.connect(self.limit_lossy_rate)
        self.capture_rate.currentIndexChanged.connect(
            lambda idx:self.limit_lossy_rate(self.format.currentText()))
        self.limit_lossy_rate(self.format.currentText())
        rl.addWidget(lbl("Nombre del archivo (opcional)"))
        self.file_prefix = QLineEdit()
        self.file_prefix.setPlaceholderText("Grabacion_sistema")
        self.file_prefix.setText(self.config.get("prefix", "Grabacion_sistema"))
        rl.addWidget(self.file_prefix)
        rl.addWidget(lbl("Carpeta de las grabaciones"))
        self.folder_display = QLineEdit()
        self.folder_display.setText(self.config.get("folder", str(RECORDINGS)))
        self.folder_display.setReadOnly(False)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder_display, 1)
        browse = QPushButton("Elegir…")
        browse.clicked.connect(self.select_folder)
        folder_row.addWidget(browse)
        rl.addLayout(folder_row)
        button_row = QHBoxLayout()
        self.record_button = QPushButton("●  Iniciar grabación")
        self.record_button.setObjectName("record")
        self.record_button.clicked.connect(self.toggle_record)
        self.record_button.setMaximumWidth(200)
        button_row.addWidget(self.record_button)
        self.open_button = QPushButton("Abrir carpeta")
        self.open_button.clicked.connect(self.open_folder)
        button_row.addWidget(self.open_button)
        rl.addLayout(button_row)
        backup_controls=QHBoxLayout()
        self.backup_record_btn=QPushButton("Guardar grabación como…")
        self.backup_record_btn.setToolTip(
            "Elige el nombre y la carpeta de destino de esta grabación, "
            "sin sobrescribir el original.")
        self.backup_record_btn.clicked.connect(
            lambda:__import__("project_flow").backup_recording(self))
        backup_controls.addWidget(self.backup_record_btn)
        self.repeat_record_btn=QPushButton("Repetir toma…")
        self.repeat_record_btn.clicked.connect(
            lambda:__import__("project_flow").repeat_project(self))
        backup_controls.addWidget(self.repeat_record_btn)
        rl.addLayout(backup_controls)
        self.current_output = lbl("Sin grabación activa", True)
        self.current_output.setWordWrap(True)
        rl.addWidget(self.current_output)
        self.record_preview = PreviewPlayer("ESCUCHAR ÚLTIMA GRABACIÓN",self)
        rl.addWidget(self.record_preview)
        self.separate_button = QPushButton("Separar audio")
        self.separate_button.setObjectName("primary")
        self.separate_button.clicked.connect(self.open_separator)
        self.midi_button = QPushButton("Audio a MIDI")
        self.midi_button.setObjectName("primary")
        self.midi_button.clicked.connect(self.open_audio_midi)
        self.library_separator_btn=QPushButton("Ver extracciones")
        self.library_separator_btn.clicked.connect(self.open_separations_library)
        self.library_midi_btn=QPushButton("Ver MIDI y Piano Roll")
        self.library_midi_btn.clicked.connect(self.open_midi_library)
        tools1=QHBoxLayout()
        tools1.addWidget(self.separate_button)
        tools1.addWidget(self.midi_button)
        rl.addLayout(tools1)
        tools2=QHBoxLayout()
        tools2.addWidget(self.library_separator_btn)
        tools2.addWidget(self.library_midi_btn)
        rl.addLayout(tools2)
        rl.addWidget(lbl("Consulta las extracciones, selecciona los MIDI y edita sus notas.", True))
        middle.addWidget(rec_card,0)
        from recording_lab import RecordingLab
        self.recording_lab=RecordingLab(self,self)
        self.recording_lab.setMinimumWidth(365)
        right.addWidget(self.recording_lab,1)
        self.monitor_scroll=None
        from ux_controls import PresetStrip
        self.record_presets=PresetStrip("monitor_grabacion",{
            "Grabación sin pérdida":{"format":"FLAC (sin pérdida)"},
            "WAV para edición":{"format":"WAV (PCM 16 bits)"},
            "MP3 compacto":{"format":"MP3 (calidad alta)"}},
            self.monitor_preset_snapshot,self.monitor_preset_apply,self)
        rl.insertWidget(0,self.record_presets)
        self.record_presets.layout().setContentsMargins(4,2,4,2)
        self.record_presets.layout().setSpacing(3)
        self.record_presets.choices.setMinimumWidth(100)
        self.record_presets.choices.setMaximumWidth(130)
        self.record_presets.name.setMinimumWidth(50)
        self.record_presets.name.setMaximumWidth(74)
        self.record_presets.save_btn.setText("+")
        self.record_presets.save_btn.setToolTip("Guardar los ajustes de grabación como preset propio.")
        self.record_presets.save_btn.setMaximumWidth(34)
        self.record_presets.delete_btn.setText("−")
        self.record_presets.delete_btn.setToolTip("Borrar el preset propio seleccionado.")
        self.record_presets.delete_btn.setMaximumWidth(34)
        self.record_presets.message.hide()
        self.record_presets.save_btn.clicked.connect(
            lambda:self.rec_hint.setText(self.record_presets.message.text()))
        self.record_presets.delete_btn.clicked.connect(
            lambda:self.rec_hint.setText(self.record_presets.message.text()))
        self._record_autosave=QTimer(self)
        self._record_autosave.setInterval(700)
        self._record_autosave.setSingleShot(True)
        self._record_autosave.timeout.connect(self.save_config)
        self.format.currentIndexChanged.connect(lambda _:self._record_autosave.start())
        self.sources.currentIndexChanged.connect(lambda _:self._record_autosave.start())
        self.sources.currentIndexChanged.connect(self._on_capture_source_selected)
        self.file_prefix.editingFinished.connect(self.save_config)
        self.folder_display.editingFinished.connect(self.save_config)
        self.show_mics.toggled.connect(lambda _:self._record_autosave.start())
        from studio_compact_ui import compact_recorder
        compact_recorder(self,rec_card,rl)

        status_card, stl = panel("ESTADO DEL SISTEMA")
        self.statusline = lbl("Inicializando…", True)
        self.statusline.setWordWrap(True)
        stl.addWidget(self.statusline)
        self.detail = lbl("La aplicación analiza el sonido sin reproducirlo otra vez.", True)
        self.detail.setWordWrap(True)
        stl.addWidget(self.detail)
        middle.addWidget(status_card,0)

        log_card, ll = panel("REGISTRO DE ACTIVIDAD")
        self.logbox = QPlainTextEdit()
        self.logbox.setReadOnly(True)
        self.logbox.setMaximumBlockCount(500)
        ll.addWidget(self.logbox, 1)
        log_card.setMaximumHeight(123)
        middle.addWidget(log_card,0)
        self.log_card=log_card
        self.log_toggle=QPushButton("Registro de actividad ▾",self)
        self.log_toggle.setToolTip("Mostrar u ocultar el registro de mensajes del motor. "
                                   "No cambia ninguna grabación.")
        self.log_toggle.clicked.connect(
            lambda:(
               log_card.setVisible(not log_card.isVisible()),
               self.log_toggle.setText("Registro de actividad ▴"
                   if log_card.isVisible() else "Registro de actividad ▾")))
        middle.addWidget(self.log_toggle,0)
        log_card.hide()
        middle.addStretch(1)
        # Los reproductores mantienen sus opciones avanzadas detrás del
        # botón Opciones, sin saturar la pantalla principal.
        self.record_preview.set_compact(True)
        self.record_preview.detail.hide()

        foot = QHBoxLayout()
        foot.addWidget(lbl("Captura original protegida · Procesamiento no destructivo", True))
        foot.addStretch()
        backend=("CoreAudio" if sys.platform=="darwin" else
                 "WASAPI" if sys.platform=="win32" else "PipeWire")
        foot.addWidget(lbl(backend+" · FFmpeg · 48 kHz", True))
        root.addLayout(foot)
        root.setSpacing(4)
        root.setContentsMargins(7,5,7,5)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(200)
        self.refresh_sources()
        self.log("Aplicación iniciada. Configuración guardada en Recuperación.")
        from workspace_ui import IntegratedWorkspace
        self.workbench=IntegratedWorkspace(self,self.tabs)
        # Si se inicia una previsualización o se sale de la pestaña
        # de captura, detener el monitor SOLO si no hay grabación.
        AudioRoute.before_preview=self.stop_monitor_for_preview
        self.tabs.currentChanged.connect(self.on_workspace_tab_changed)
        # Linux/micrófonos mantienen supervisión opt-in. La fuente
        # ScreenCaptureKit de macOS no comienza a enviar niveles hasta que
        # se inicia el motor: arrancarla automáticamente en Inicio/Monitor.
        self.mode.setText("●  DETENIDO" if self.sources.count()
                          else "●  SIN FUENTES")
        self.statusline.setText("Preparando monitor de audio del sistema…" if
             self.sources.currentData()=="macos:system-audio" else
             "Supervisión detenida. Pulsa Iniciar supervisión para activarla.")
        from studio_shell import install
        install(self)
        from project_flow import add_approval_button
        add_approval_button(self)
        from separation_review_ui import (install_review_scrolling,
                                           install_separator_scrolling)
        install_separator_scrolling(self.workbench.separator)
        install_review_scrolling(self.workbench.sep_results)
        from separation_sketch_layout import install as install_separation_sketch
        install_separation_sketch(self)
        from separation_advanced_tab import install as install_separation_advanced
        install_separation_advanced(self)
        from separation_final_layout import install as install_separation_final
        install_separation_final(self)
        from separation_professional_params import install as install_separation_params
        install_separation_params(self)
        from separation_guitar_studio import install as install_guitar_studio
        install_guitar_studio(self)
        QTimer.singleShot(120,self.workbench.separator._splitter_ratio_keeper.update)
        if __import__("os").environ.get("QT_QPA_PLATFORM")!="offscreen" and not __import__("os").environ.get("STEMMIDI_NO_STARTUP_DIALOG"):
            # No cargar un proyecto antes de ofrecer, en primer arranque,
            # las IA instalables, su tamaño y la opción de posponer.
            from model_first_run import startup as startup_with_ai
            def startup_without_document():
                # El evento Finder FileOpen puede llegar antes de terminar
                # de construir los editores: nunca mostrar el diálogo
                # modal inicial si hay un documento solicitado pendiente.
                app=QApplication.instance()
                if (getattr(app,"_incoming_projects",None) or
                        getattr(app,"_opened_document",False) or
                        any(Path(a).suffix.lower()==".stemmidi"
                            for a in sys.argv[1:])):
                    return
                startup_with_ai(
                    self,lambda:__import__("project_flow").startup(self))
            QTimer.singleShot(1000,startup_without_document)
        QTimer.singleShot(900,self.auto_start_system_monitor)

    @staticmethod
    def load_config():
        try:
            return json.loads(PREFS.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def monitor_preset_snapshot(self):
        return {"format":self.format.currentText(),
                "sample_rate":self.capture_rate.currentData(),
                "input_gain_db":self.input_gain_db,
                "input_balance":self.input_balance,
                "input_eq":dict(zip(("bass","mid","treble"),self.input_eq_values),
                                 enabled=self.input_eq_enabled),
                "show_mics":self.show_mics.isChecked()}

    def monitor_preset_apply(self,params):
        if params.get("format") and self.format.findText(params["format"])>=0:
            self.format.setCurrentText(params["format"])
        if "sample_rate" in params:
            idx=self.capture_rate.findData(params["sample_rate"])
            if idx>=0:self.capture_rate.setCurrentIndex(idx)
        self.limit_lossy_rate(self.format.currentText())
        self.set_input_processing(
            params.get("input_gain_db",self.input_gain_db),
            params.get("input_balance",self.input_balance))
        eq=params.get("input_eq")
        if isinstance(eq,dict):
            self.set_input_eq(eq.get("enabled",False),
                *(eq.get(k,0) for k in ("bass","mid","treble")))
        if "show_mics" in params:
            self.show_mics.setChecked(bool(params["show_mics"]))
        self.save_config()

    def save_config(self):
        if getattr(self,"project_dir",None) and not getattr(self,"_explicit_save",False):
            return
        prefs = {
            "format": self.format.currentText(),
            "sample_rate": self.capture_rate.currentData(),
            "input_gain_db": self.input_gain_db,
            "input_balance": self.input_balance,
            "input_eq":dict(zip(("bass","mid","treble"),self.input_eq_values),
                             enabled=self.input_eq_enabled),
            "prefix": self.file_prefix.text(),
            "folder": self.folder_display.text(),
            "projects_base":str(getattr(self,"projects_base",
                                       __import__("project_flow").PROJECTS)),
            "show_mics": self.show_mics.isChecked(),
            "midi_input": self.config.get("midi_input"),
            "midi_output": self.config.get("midi_output"),
            "source": self.sources.currentData(),
            "macos_system_audio_source_v1":bool(
                self.config.get("macos_system_audio_source_v1",False)),
            "professional_help_enabled": bool(
                getattr(getattr(self,"_context_help",None),"enabled",
                        self.config.get("professional_help_enabled",True))),
        }
        try:
            PREFS.write_text(json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            self.log(f"No se pudo guardar la configuración: {exc}")

    def log(self, message):
        t = datetime.now().strftime("%H:%M:%S")
        self.logbox.appendPlainText(f"[{t}] {message}")

    def refresh_sources(self):
        if self.worker and self.worker.isRunning():
            self.log("Detén la supervisión para actualizar las fuentes.")
            return
        selected = self.sources.currentData() or self.config.get("source") or default_monitor()
        # Las versiones antiguas tomaban automáticamente el micrófono USB
        # en macOS. Tras incorporar la captura real del audio del sistema,
        # migrar UNA VEZ la fuente predeterminada; el usuario podrá volver
        # a elegir un micro y el ajuste persistirá en siguientes arranques.
        if sys.platform=="darwin" and not self.config.get("macos_system_audio_source_v1"):
            from macos_system_audio import SYSTEM_AUDIO_SOURCE,system_audio_library
            if system_audio_library() is not None:
                selected=SYSTEM_AUDIO_SOURCE
                self.config["macos_system_audio_source_v1"]=True
        self.sources.clear()
        try:
            sources = list_sources(self.show_mics.isChecked())
        except RuntimeError as exc:
            QMessageBox.warning(self, "Servidor de audio", str(exc))
            sources = []
        for source in sources:
            self.sources.addItem(source["label"], source["name"])
        idx = self.sources.findData(selected)
        if idx < 0:
            idx = self.sources.findData(default_monitor())
        if idx >= 0:
            self.sources.setCurrentIndex(idx)
        if sys.platform=="darwin":
            message=(f"{len(sources)} fuentes CoreAudio disponibles. "
                     "Para grabar lo que suena por la salida del Mac, "
                     "selecciona Audio del sistema; para una entrada "
                     "física, selecciona el dispositivo correspondiente.")
        else:
            message=(f"{len(sources)} fuentes disponibles. "
                     "Selecciona la salida que está sonando.")
        self.statusline.setText(message)

    def set_input_processing(self, gain_db=None, balance=None):
        """Actualiza captura y medidores; no ajusta el volumen del dispositivo del sistema."""
        if gain_db is not None:
            self.input_gain_db=max(-60,min(12,int(gain_db)))
        if balance is not None:
            self.input_balance=max(-100,min(100,int(balance)))
        if self.worker is not None:
            self.worker.set_input_controls(self.input_gain_db,self.input_balance)
        home=getattr(self,"studio_home",None)
        if home is not None:
            home.sync_input_controls()
        self.save_config()

    def set_input_eq(self,enabled=True,bass_db=0,mid_db=0,treble_db=0):
        """Controles de ecualización que afectan la grabación REAL."""
        self.input_eq_enabled=bool(enabled)
        self.input_eq_values=tuple(max(-12,min(12,int(v)))
            for v in (bass_db,mid_db,treble_db))
        if self.worker is not None:
            self.worker.set_input_eq(self.input_eq_enabled,*self.input_eq_values)
        home=getattr(self,"studio_home",None)
        if home is not None:
            review=getattr(home,"record_review",None)
            if review is not None:
                review.sync_capture_eq(self.input_eq_enabled,self.input_eq_values)
            home.update_capture_diagnostics()
        self.save_config()

    def _system_capture_permission_ready(self,request=False):
        """Consulta el permiso TCC del proceso actual, sin pedirlo nunca.

        No arrancar ScreenCaptureKit si macOS informa de un permiso denegado:
        así se evitan avisos repetidos al abrir, cambiar módulo o pulsar REC.
        """
        if sys.platform!="darwin" or self.sources.currentData()!="macos:system-audio":
            self._system_audio_permission_denied=False
            return True
        from macos_system_audio import system_audio_permission_granted
        allowed=system_audio_permission_granted()
        if (not allowed and request and
                not self._screen_audio_permission_requested_this_run):
            # Only a click on Monitor or REC can open macOS's native prompt.
            # The passive startup monitor must never spam authorization.
            self._screen_audio_permission_requested_this_run=True
            from macos_system_audio import request_system_audio_permission
            requested=bool(request_system_audio_permission())
            allowed=requested or system_audio_permission_granted()
        self._system_audio_permission_denied=not allowed
        if not allowed:
            message=("macOS no reconoce el permiso de captura de audio "
                     "del sistema de esta aplicación. La autorización "
                     "depende de la firma del programa. No se modificará "
                     "el permiso guardado. Para recuperar la captura, "
                     "autoriza la aplicación firmada cuando macOS lo indique.")
            self.monitor_button.setText("Autorizar audio")
            self.monitor_button.setToolTip(
                "Pedir acceso a Grabación de pantalla y audio del sistema "
                "a macOS una sola vez tras pulsar este botón.")
            self.statusline.setText(message)
            self.mode.setText("● PERMISO DE AUDIO PENDIENTE")
            if hasattr(self,"rec_hint"):
                self.rec_hint.setText("Audio del sistema: autorización pendiente")
            if not getattr(self,"_screen_permission_notice_logged",False):
                self.log(message)
                self._screen_permission_notice_logged=True
        else:
            self._screen_permission_notice_logged=False
            if not (self.worker and self.worker.isRunning()):
                self.monitor_button.setText("Iniciar supervisión")
        return allowed

    def _on_capture_source_selected(self,*_):
        # Un cambio explícito a la fuente del sistema debe mostrar niveles
        # inmediatamente. En el arranque, diferir hasta montar las tarjetas.
        if self.sources.currentData()=="macos:system-audio":
            self._auto_monitor_suppressed=False
            QTimer.singleShot(120,self.auto_start_system_monitor)
        else:
            self._system_audio_permission_denied=False
            self._screen_permission_notice_logged=False

    def auto_start_system_monitor(self):
        if (self._auto_monitor_suppressed or self.recording or
                self.record_pending or not self.isVisible()):
            return
        if self.sources.currentData()!="macos:system-audio":
            return
        if self.worker is not None and self.worker.isRunning():
            return
        if not self._system_capture_permission_ready():
            return
        current=self.tabs.currentWidget()
        if current not in (getattr(self,"studio_home",None),
                           getattr(self,"monitor_page",None)):
            return
        self.start_monitor()
        self.log("Supervisión automática del audio del sistema activada.")

    def start_monitor(self,request_permission=False):
        # No crear un segundo capturador mientras termina el anterior.
        if self.worker is not None:
            return
        device = self.sources.currentData()
        if not device:
            QMessageBox.information(self, "Sin fuente", "No hay una fuente de audio seleccionada.")
            return
        if not self._system_capture_permission_ready(request=request_permission):
            return
        self.worker = CaptureWorker(device, self, sample_rate=self.capture_rate.currentData())
        self.worker.set_input_controls(self.input_gain_db,self.input_balance)
        self.worker.set_input_eq(self.input_eq_enabled,*self.input_eq_values)
        self.worker.levels.connect(self.on_levels)
        self.worker.live_listen_state.connect(self.on_processed_listen_state)
        self.worker.visual.connect(self.on_visual)
        self.worker.capture_state.connect(self.on_capture_state)
        self.worker.recording_state.connect(self.on_recording_state)
        self.worker.recording_finished.connect(self.on_recording_finished)
        self.worker.finished.connect(
            lambda w=self.worker:self._monitor_finished(w),
            Qt.QueuedConnection)
        self.worker.start()
        self.sources.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.show_mics.setEnabled(False)
        self.monitor_button.setText("Detener supervisión")
        self.mode.setText("●  SUPERVISANDO")
        self.statusline.setText("Conectando con la fuente…")
        self.log(f"Supervisión solicitada: {device}")

    def stop_monitor(self):
        worker = self.worker
        if worker:
            worker.stop_capture()
            if worker.isRunning():
                # Esperar 4,5 s bloqueaba exactamente el mismo hilo Qt
                # que transporta Play, Stop y la respuesta del Piano Roll.
                self.monitor_button.setEnabled(False)
                self.statusline.setText("Deteniendo captura…")
                return
        self._monitor_finished(worker)

    def _monitor_finished(self,worker):
        # Finalización natural, error o Stop manual: una sola ruta UI.
        if worker is not None and self.worker is not worker:return
        self.worker = None
        self.monitor_button.setEnabled(True)
        if worker is not None:
            worker.deleteLater()
        self.recording = False
        self.record_pending = False
        self.record_started = None
        self.sources.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self.show_mics.setEnabled(True)
        self.monitor_button.setText("Iniciar supervisión")
        self.mode.setText("●  DETENIDO")
        self.meter.set_levels(0, 0, 0, 0)
        if hasattr(self,"studio_home"):
            self.studio_home.sync_capture_levels(0.,0.,0.,0.)
            self.studio_home.clear_capture_visual()
        self.spectrum.set_bands([0]*48)
        self.oscillo.set_wave([0]*205)
        self.update_record_button()
        self.log("Supervisión detenida.")

    def toggle_monitor(self):
        if self.worker and self.worker.isRunning():
            self._auto_monitor_suppressed=True
            self.stop_monitor()
        else:
            self._auto_monitor_suppressed=False
            self.start_monitor(request_permission=True)

    def stop_monitor_for_preview(self):
        if (self.worker and self.worker.isRunning()
                and not self.recording and not self.record_pending):
            self.stop_monitor()
            self.log("Supervisión detenida para permitir la escucha de archivos.")

    def on_workspace_tab_changed(self,index):
        # Se mantiene la supervisión durante la grabación real.
        current=self.tabs.widget(index)
        if current not in (getattr(self,"monitor_page",None),
                           getattr(self,"studio_home",None)):
            self.stop_monitor_for_preview()
        else:
            QTimer.singleShot(140,self.auto_start_system_monitor)

    def select_folder(self):
        if getattr(self,"project_dir",None):
            QMessageBox.information(self,"Carpeta del proyecto",
                "Las grabaciones van dentro del proyecto activo. "
                "Puedes escoger otro directorio al crear un nuevo proyecto.")
            return
        current = self.folder_display.text()
        folder = file_dialogs.get_existing_directory(self, "Seleccionar carpeta de grabación", current)
        if folder:
            self.folder_display.setText(folder)
            self.save_config()

    def open_separator(self):
        self.workbench.select_separation_source(self.last_file)

    def open_audio_midi(self):
        self.workbench.select_midi_source(self.last_file)

    def open_separations_library(self):
        self.workbench.focus_separation_results()

    def open_midi_library(self):
        self.workbench.focus_midi_results()

    def open_results_library(self,kind,folder=None,file=None):
        self.workbench.open_saved_library(kind)

    def open_folder(self):
        folder = Path(self.folder_display.text()).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, 'Error de carpeta', str(exc))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def limit_lossy_rate(self,format_name):
        """No prometer un archivo de alta resolución en códecs limitados."""
        opus="Opus" in str(format_name)
        lossy=any(k in str(format_name) for k in ("MP3","AAC","Opus"))
        current=self.capture_rate.currentData()
        if lossy and (current>48000 or (opus and current!=48000)):
            idx=self.capture_rate.findData(48000)
            if idx>=0:
                was=self.capture_rate.blockSignals(True)
                self.capture_rate.setCurrentIndex(idx)
                self.capture_rate.blockSignals(was)
        self.capture_rate.setToolTip(
            "Compresión con pérdidas: salida a 44,1/48 kHz según códec."
            if lossy else
            "Frecuencia solicitada al sistema de captura. Si la fuente original "
            "es de menor frecuencia, el sistema puede remuestrear; no genera "
            "información ni calidad adicionales.")

    def next_filename(self):
        from project_flow import project_directory,slug_name
        project=project_directory(self)
        if not project:
            raise ValueError("Crea un proyecto antes de grabar")
        from project_flow import recording_directory
        folder,redirected=recording_directory(project)
        self._recording_redirected=redirected
        self._recording_destination=folder
        prefix=slug_name(self.file_prefix.text().strip() or self.project_name or "Grabacion")
        ext, _ = FORMAT_OPTIONS[self.format.currentText()]
        name = prefix + "_" + datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        result = folder / (name + "." + ext)
        n = 2
        while result.exists():
            result = folder / (f"{name}_{n}.{ext}")
            n += 1
        return result

    def toggle_record(self):
        if self.record_pending:
            return
        if self.recording:
            self.record_pending = True
            self.record_button.setEnabled(False)
            self.rec_hint.setText("Finalizando archivo…")
            self.worker.request_stop_recording()
            return
        from project_flow import ensure_recording_project,slug_name
        if not self._system_capture_permission_ready(request=True):
            return
        if not ensure_recording_project(self):
            return
        # Cada grabación tiene nombre propio y no reemplaza tomas anteriores.
        suggestion=self.file_prefix.text().strip() or self.project_name or "Grabacion"
        name,ok=__import__("PySide6.QtWidgets",
            fromlist=["QInputDialog"]).QInputDialog.getText(
            self,"Nombre de la grabación",
            "Pon nombre a esta toma (el programa añadirá fecha y hora):",
            text=str(suggestion))
        if not ok:return
        if not name.strip():
            QMessageBox.information(self,"Nombre necesario",
                "Escribe un nombre para identificar la grabación.")
            return
        self.file_prefix.setText(slug_name(name))
        # Si la supervisión existente usa otra frecuencia, reabrir la fuente
        # antes de la nueva grabación, sin modificar ningún archivo anterior.
        if (self.worker and self.worker.isRunning() and not self.recording
            and self.worker.sample_rate!=self.capture_rate.currentData()):
            self.stop_monitor()
        if not self.worker or not self.worker.isRunning():
            self.start_monitor(request_permission=True)
        if not self.worker or not self.worker.isRunning():
            return
        try:
            file = self.next_filename()
        except OSError as exc:
            QMessageBox.critical(self, "Error de carpeta", str(exc))
            return
        if self.worker.request_recording(file, self.format.currentText()):
            self.record_pending = True
            self.update_record_button()
            if getattr(self,"_recording_redirected",False):
                self.rec_hint.setText("Grabando en trabajos: proyecto de solo lectura")
                self.log("Proyecto de solo lectura; toma protegida en: "+str(file))
            else:
                self.rec_hint.setText("Preparando grabación…")
            self.save_config()

    def update_record_button(self):
        self.record_button.setEnabled(not self.record_pending)
        if self.recording:
            self.record_button.setText("■  Detener grabación")
            self.record_button.setObjectName("stop")
        else:
            self.record_button.setText("●  Iniciar grabación")
            self.record_button.setObjectName("record")
        self.record_button.style().unpolish(self.record_button)
        self.record_button.style().polish(self.record_button)
        for x in (self.format, self.capture_rate, self.file_prefix):
            x.setEnabled(not self.recording and not self.record_pending)
        self.folder_display.setReadOnly(
            bool(getattr(self,"project_dir",None)))
        self.folder_display.setEnabled(not self.recording and not self.record_pending)

    def on_recording_state(self, active, path):
        self.recording = active
        self.record_pending = False
        self.update_record_button()
        if active:
            self.record_started = time.monotonic()
            self.current_output.setText(path)
            self.rec_hint.setText("● GRABANDO · destino externo" if
                getattr(self,"_recording_redirected",False) else "●  GRABANDO")
            self.mode.setText("●  GRABANDO")
            self.log(f"Grabando: {path}")
        else:
            self.record_started = None
            self.rec_hint.setText("Grabación finalizada")
            self.mode.setText("●  SUPERVISANDO" if self.worker and self.worker.isRunning() else "●  DETENIDO")
            self.log("Codificación terminada.")

    def on_recording_finished(self, path, success, message):
        if success:
            self.last_file = path
            self.record_preview.load(path)
            self.log(f"Guardado: {Path(path).name} ({message})")
            self.current_output.setText(f"Guardado: {path}")
            if getattr(self,"_recording_redirected",False):
                # El proyecto activo sigue siendo solo lectura: no mentir
                # sobre la persistencia ni ejecutar efectos dentro de él.
                if str(path) not in self.project_recordings:
                    self.project_recordings.append(str(path))
                self.rec_hint.setText("Toma guardada en disco alternativo")
                self.current_output.setText("Guardada FUERA del proyecto: "+str(path))
                self.log("RECUPERADA FUERA DEL PROYECTO: "+str(path))
                self.log("El proyecto activo sigue en solo lectura; "
                         "abre un proyecto escribible para guardar y procesar.")
                self.studio_home.refresh(force=True)
                # Previsualización disponible, pero no iniciar el
                # procesamiento automático hacia el proyecto bloqueado.
                try:self.recording_lab.set_source(path)
                except (OSError,ValueError):pass
            else:
                try:
                    from project_flow import register_recording
                    register_recording(self,path)
                except (OSError,ValueError) as exc:
                    self.log("Grabación guardada, pero el proyecto necesita revisión: "+str(exc))
                    QMessageBox.warning(self,"Proyecto no actualizado",
                        "La grabación está guardada correctamente. No se pudo "
                        "actualizar el proyecto: "+str(exc))
                # Procesar solo después de finalizar el original.
                self.recording_lab.on_recording_finished(path,True)
        else:
            self.log(f"ERROR: {message}")
            self.rec_hint.setText("Error al guardar")
            self.current_output.setText(message)
            QMessageBox.warning(self, "Grabación no completada", message)

    def on_capture_state(self, active, message):
        # ScreenCaptureKit puede rechazar la identidad aun con un antiguo
        # interruptor activado. No relanzar el capturador en bucle.
        if (not active and self.sources.currentData()=="macos:system-audio"
                and ("-3801" in str(message) or "TCC" in str(message))):
            self._system_audio_permission_denied=True
            self._auto_monitor_suppressed=True
            message=("macOS ha denegado la captura del sistema a esta "
                     "versión de StemMIDI. Vuelve a autorizar la instalación "
                     "actual una vez y reinicia el programa. Puedes grabar "
                     "mientras tanto desde una entrada USB.")
        self.statusline.setText(message)
        if not active:
            self.meter.set_levels(0,0,0,0)
            if hasattr(self,"studio_home"):
                self.studio_home.sync_capture_levels(0.,0.,0.,0.)
                self.studio_home.clear_capture_visual()
        if not active and message != "Supervisión detenida":
            self.log(message)

    @staticmethod
    def dbfs(value):
        if value < 1e-7:
            return "−∞"
        return f"{20 * __import__('math').log10(value):.1f}"

    def on_levels(self, l, r, lp, rp):
        self.meter.set_levels(l, r, lp, rp)
        self.level_left.setText(f"L: {self.dbfs(lp)} dBFS")
        self.level_right.setText(f"R: {self.dbfs(rp)} dBFS")
        if hasattr(self,"studio_home"):
            self.studio_home.sync_capture_levels(l,r,lp,rp)

    def on_processed_listen_state(self,active,message):
        home=getattr(self,"studio_home",None)
        if home is not None:
            home.on_processed_listen_state(active,message)

    def on_visual(self, bands, wave):
        self.spectrum.set_bands(bands)
        self.oscillo.set_wave(wave)
        home=getattr(self,"studio_home",None)
        if home is not None:
            home.sync_capture_visual(bands,wave)

    def tick(self):
        if self.recording and self.record_started is not None:
            # El motor envía PCM estéreo float32le (4 bytes/muestra),
            # NO 16 bits. Usar la frecuencia real elegida en esta toma.
            # Los bytes solo aumentan cuando se escribe audio: las pausas
            # quedan excluidas y el reloj coincide con el archivo final.
            from audio_engine import recorded_seconds
            worker=self.worker
            bytes_done=getattr(worker,"_rec_bytes",0) if worker else 0
            rate=getattr(worker,"sample_rate",48000) if worker else 48000
            secs=int(recorded_seconds(bytes_done,rate))
            h, rem = divmod(secs, 3600)
            m, s = divmod(rem, 60)
            self.clock.setText(f"{h:02}:{m:02}:{s:02}")
        elif not self.record_pending:
            self.clock.setText("00:00:00")

    def closeEvent(self, event):
        converter=getattr(getattr(self,"studio_home",None),"midi_to_audio",None)
        if converter is not None and converter.busy:
            QMessageBox.information(self,"MIDI a audio en curso",
                "Finaliza o cancela la conversión MIDI a audio antes de salir.")
            event.ignore()
            return
        from PySide6.QtCore import QProcess
        work=getattr(self,"workbench",None)
        if work is not None:
            if (work.converter.tempo_job is not None
                and work.converter.tempo_job.state()!=QProcess.NotRunning):
                QMessageBox.information(self,"Análisis del tempo en curso",
                    "Finaliza el análisis de BPM antes de cerrar el programa.")
                event.ignore();return
            if work.separator.busy or (work.converter.process is not None
                and work.converter.process.state()!=QProcess.NotRunning):
                QMessageBox.information(self,"Trabajo en curso",
                    "Termina o cancela el procesamiento de audio/MIDI antes de cerrar.")
                event.ignore();return
            if work.mixer is not None and work.mixer.process is not None and work.mixer.process.state()!=QProcess.NotRunning:
                QMessageBox.information(self,"Mezcla en curso",
                    "Finaliza o cancela la exportación antes de cerrar.")
                event.ignore();return
        separator = getattr(self, "separator_dialog", None)
        if separator is not None:
            sep_midi = getattr(separator, "midi_dialog", None)
            sep_mix = getattr(separator, "mixer", None)
            if (separator.busy
                or (sep_midi is not None and sep_midi.process is not None
                    and sep_midi.process.state() != QProcess.NotRunning)
                or (sep_mix is not None and sep_mix.process is not None
                    and sep_mix.process.state() != QProcess.NotRunning)):
                QMessageBox.information(self, "Proceso musical en curso",
                                        "Finaliza o cancela la separación, conversión MIDI o mezcla antes de cerrar.")
                event.ignore()
                return
        midi = getattr(self, "midi_dialog", None)
        if midi is not None and midi.process is not None and midi.process.state() != QProcess.NotRunning:
            QMessageBox.information(self, "Conversión MIDI en curso",
                                    "Finaliza o cancela la conversión MIDI antes de cerrar la aplicación.")
            event.ignore()
            return
        if (getattr(self,"recording_lab",None) is not None
                and self.recording_lab.process is not None):
            QMessageBox.information(self,"Laboratorio procesando",
                "Finaliza o cancela el laboratorio antes de cerrar. "
                "Así se mantiene protegida la toma original.")
            event.ignore()
            return
        # El cierre no puede abandonar silenciosamente motores que estaban
        # en pestañas o ventanas flotantes fuera de los controles anteriores.
        for module in (getattr(self,"drum_module",None),
                       getattr(self,"vocal_module",None)):
            if module is not None:
                proc=getattr(module,"process",None)
                if proc is not None and proc.state()!=QProcess.NotRunning:
                    QMessageBox.information(self,"Operación en curso",
                        "Cancela o termina el procesamiento del módulo antes de salir.")
                    event.ignore()
                    return
        if self.recording or self.record_pending:
            ans = QMessageBox.question(
                self, "Finalizar grabación",
                "Hay una grabación en curso. ¿Finalizarla y cerrar la aplicación?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                event.ignore()
                return
        # Antes de cualquier limpieza o parada de audio, proteger el
        # proyecto activo. «Cancelar» y los errores de guardado no tocan la
        # sesión ni el estado de reproducción.
        from project_exit_guard import confirm_exit
        if not confirm_exit(self):
            event.ignore()
            return
        # Consent has been recorded. Close the visible interface before resource
        # teardown, and restore it if a final guard cannot complete.
        import project_exit_guard
        self.hide()
        if not getattr(project_exit_guard,"shutdown_director",lambda main:True)(self):
            self.show()
            QMessageBox.warning(self,"Motor ocupado","El director todavía está finalizando. Vuelve a intentar salir.")
            event.ignore()
            return
        seq=getattr(getattr(self,"composer_tab",None),"_midi_sequence_dialog",None)
        if seq is not None:seq.close_for_project_switch()
        # El descarte irreversible se ejecuta DESPUÉS de terminar motores y
        # ventanas. Si el cierre falla, la sesión no se pierde por accidente.
        if work is not None:
            work.sep_results.preview.stop()
            work.midi_results.preview.stop()
            work.piano.preview.stop()
        # Desacoplar no puede dejar ventanas de nivel superior vivas al cerrar:
        # Qt mantendría su bucle de eventos y parecería que hay que forzar el cierre.
        home=getattr(self,"studio_home",None)
        if home is not None:
            manager=getattr(home,"_floating_manager",None)
            if manager is not None:manager.shutdown()
        converter=getattr(getattr(self,"studio_home",None),"midi_to_audio",None)
        if converter is not None:converter.close_cleanup()
        global_midi=getattr(self,"studio_midi_transport",None)
        if global_midi is not None:global_midi.cleanup()
        self.record_preview.cleanup()
        self.recording_lab.close_cleanup()
        home=getattr(self,"studio_home",None)
        if home is not None:
            home.heartbeat.stop()
            home.player.cleanup()
            # El cierre histórico limpiaba las ondas generales, pero NO
            # las 6 ondas de batería ni las ondas dinámicas de resultados.
            # Evitar que sobrevivan procesos ffmpeg al destruir los widgets.
            from studio_home import WaveCanvas
            for canvas in home.findChildren(WaveCanvas):
                canvas.cancel_decode()
        if AudioRoute.before_preview==self.stop_monitor_for_preview:
            AudioRoute.before_preview=None
        if getattr(self,"_exit_decision",None)=="save":
            self._explicit_save=True
            try:self.save_config()
            finally:self._explicit_save=False
        if self.worker:
            self.worker.stop_capture()
            if not self.worker.wait(10000):
                self.show()
                QMessageBox.warning(self, "Captura ocupada",
                                    "El motor todavía está finalizando. Prueba a cerrar de nuevo.")
                event.ignore()
                return
        # No escribir preferencias de la sesión descartada.
        if work is not None and getattr(self,"_exit_decision",None)=="save":
            work.converter.save_preferences()
            work.separator.save_preferences()
        if home is not None and getattr(home,"record_review",None) is not None:
            home.record_review.cleanup()
        # Defensa final para procesos auxiliares que pertenecen a paneles
        # dinámicos. No se ejecuta hasta que el usuario haya confirmado
        # la salida y se hayan protegido/guardado sus datos.
        # Some independently docked workbench panels own their own
        # top-level QWidget, which is NOT a QObject descendant of main.
        # Closing the main window must clean those FFmpeg wave decoders
        # as well, or Qt destroys still-running child QProcesses.
        from PySide6.QtWidgets import QApplication
        from studio_home import WaveCanvas
        roots=QApplication.topLevelWidgets()
        for root in roots:
            for canvas in root.findChildren(WaveCanvas):
                try:canvas.cancel_decode()
                except RuntimeError:pass
        pending=[]
        for root in (*roots,QApplication.instance()):
            for process in root.findChildren(QProcess):
                try:
                    if process.state()!=QProcess.NotRunning and process not in pending:
                        process.blockSignals(True)
                        process.kill()
                        pending.append(process)
                except RuntimeError:pass
        deadline=time.monotonic()+1.8
        for process in pending:
            try:
                if process.state()!=QProcess.NotRunning:
                    process.waitForFinished(max(1,int((deadline-time.monotonic())*1000)))
            except RuntimeError:pass
        # R100: el proyecto puede no tener nombre y algunos módulos han
        # autoescrito preferencias ANTES del diálogo. Salir sin guardar
        # revierte esas escrituras al último Guardar explícito.
        # Se aplica al final, tras cancelar temporizadores y limpiar motores.
        decision=getattr(self,"_exit_decision",None)
        if decision=="discard":
            try:
                self._record_autosave.stop()
                from project_transaction import discard
                discard(self)
                self._preference_session_guard.rollback()
            except (OSError,ValueError) as exc:
                self.show()
                QMessageBox.warning(self,"No se pudo descartar la sesión",str(exc))
                event.ignore()
                return
        elif decision in ("save","save_as"):
            self._preference_session_guard.confirm_saved()
        from project_checkpoint import cleanup
        try:
            cleanup(self)
        except OSError as exc:
            self.show()
            QMessageBox.warning(self,"Recuperación pendiente",str(exc))
            event.ignore()
            return
        # Cerrar el trabajador Qt del metrónomo ANTES de destruir los
        # widgets del Piano Roll. aboutToQuit sigue siendo respaldo, pero
        # QMainWindow.close() también debe terminar sin QThread huérfanos.
        piano_tab=getattr(self,"piano_roll_pro_tab",None)
        recorder=getattr(piano_tab,"recorder",None) if piano_tab else None
        if recorder is not None:
            recorder.close()
        event.accept()


if __name__ == "__main__":
    if "--stemmidi-audio-worker" in sys.argv:
        # Qt y la IA no ejecutan el motor de reproducción MIDI/CoreAudio.
        from isolated_audio_runtime import run_audio_worker
        try:
            code = run_audio_worker()
        except BaseException as error:
            print("El proceso de audio falló: " + str(error),
                  file=sys.stderr, flush=True)
            code = 2
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    if "--stemmidi-director-worker" in sys.argv:
        # La GUI y el audio permanecen fuera de este proceso de cálculo.
        from director_isolated_runtime import run_worker
        try:
            index = sys.argv.index("--stemmidi-director-worker")
            exit_code = run_worker(sys.argv[index + 1], sys.argv[index + 2])
        except BaseException as error:
            print("No se pudo iniciar el cálculo aislado: " + str(error),
                  file=sys.stderr, flush=True)
            exit_code = 2
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(exit_code)
    if "--stemmidi-neural-train" in sys.argv:
        # Separate low-priority local process. It cannot see the GUI,
        # cannot upload corpus files, and leaves only a Review candidate.
        from neural_music_learning import train_registered
        try:
            sys.exit(train_registered())
        except (OSError,ValueError,PermissionError,RuntimeError) as error:
            print("ENTRENAMIENTO NO EJECUTADO:",str(error),flush=True)
            sys.exit(2)
    if "--stemmidi-render" in sys.argv:
        from midi_offline_render import cli
        sys.exit(cli())
    if "--stemmidi-intro-child" in sys.argv:
        # Single-purpose multimedia process. It never creates the Studio
        # window, writes project data or asks for permissions. If FFmpeg
        # hangs during teardown, os._exit closes it without affecting
        # the GUI process that is concurrently building the actual window.
        from intro_video import IntroVideo
        from PySide6.QtCore import QTimer
        app=QApplication([sys.argv[0]])
        app.setApplicationName("StemMIDI Studio - Intro")
        dialog=IntroVideo()
        # También en producción: comprobar que el hijo pintó fotogramas,
        # y no declarar una intro invisible como si se hubiera reproducido.
        frames=[0]
        def observe_frame(frame):
            if frame.isValid():frames[0]+=1
        dialog.screen_video.videoSink().videoFrameChanged.connect(observe_frame)
        # Optional forensic probe; inactive during normal application use.
        probe=os.environ.get("STEMMIDI_INTRO_QA_LOG")
        if probe:
            import time
            ended=[False]
            start=time.monotonic()
            def observe_state(status):
                if status==dialog.player.MediaStatus.EndOfMedia:
                    ended[0]=True
            dialog.player.mediaStatusChanged.connect(observe_state)
        dialog.start()
        QTimer.singleShot(16100,dialog.accept)
        dialog.exec()
        if probe:
            import json
            try:
                Path(probe).write_text(json.dumps({
                    "frames":frames[0],"end_of_media":ended[0],
                    "elapsed_s":round(time.monotonic()-start,3),
                    "duration_ms":dialog.player.duration(),
                    "position_ms":dialog.player.position(),
                    "error":dialog.player.errorString(),
                }))
            except OSError:pass
        # Retorno 2 = no hubo vídeo visible; el padre puede usar FFplay.
        os._exit(0 if frames[0]>0 else 2)
    from intro_video import start_external_intro,finish_external_intro,play_intro
    # Launch the APPROVED intro in its own FFplay process. In parallel,
    # construct all tabs while the full 11.375-second VIDEO is visible.
    # This prevents the audio-only/zero-size Qt fullscreen problem and
    # removes serial "intro time + GUI construction time" from startup.
    intro_process=start_external_intro()
    intro_played=os.environ.get("STEMMIDI_INTRO_PLAYED")=="1"
    # macOS: el arranque simultáneo de Qt podía quitar el foco al hijo
    # que reproduce el vídeo. Mostrar la intro COMPLETA primero y
    # construir después la ventana principal, sin competir por Cocoa.
    if sys.platform=="darwin" and intro_process is not None:
        intro_played=finish_external_intro(intro_process)
        intro_process=None
        if not intro_played:
            # Respaldo externo seguro: nunca decodificar el vídeo dentro
            # de la GUI principal. No saltarse el MP4 si Qt no dio fotogramas.
            from intro_video import play_external_intro
            intro_played=play_external_intro()
    app=StemMIDIApplication(sys.argv)
    app.setApplicationName("StemMIDI Studio")
    app.setStyle("Fusion")
    from studio_shell import STYLE_STUDIO
    from neon_identity import NEON_GLOBAL_CSS
    from pathlib import Path
    check=Path(__file__).resolve().parent/"assets/check_white.svg"
    app.setStyleSheet(STYLE_STUDIO+NEON_GLOBAL_CSS+
        "\nQCheckBox::indicator:checked {image:url('"+str(check)+"');}\n")
    window=MonitorWindow()
    from neural_music_learning import IdleNeuralTrainingService
    trainer=IdleNeuralTrainingService(window)
    window._neural_training_service=trainer
    app.aboutToQuit.connect(trainer.shutdown)
    if intro_process is not None:
        if not finish_external_intro(intro_process):
            # The Debian fallback stays unchanged. On macOS, no video
            # decoder may ever execute inside the GUI process again.
            if sys.platform!="darwin":
                play_intro()
    elif not intro_played and sys.platform!="darwin":
        play_intro()
    # Al terminar el vídeo, la aplicación debe quedar abierta y delante.
    # Una activación diferida permite a Cocoa retirar el proceso intro.
    window.show()
    app.bind_main_window(window)
    def _activate_main_after_intro():
        if window.isMinimized():
            window.showNormal()
        window.raise_()
        window.activateWindow()
        app.setActiveWindow(window)
    QTimer.singleShot(0, _activate_main_after_intro)
    sys.exit(app.exec())
