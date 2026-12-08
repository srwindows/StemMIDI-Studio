"""Panel independiente de guitarras: interfaz, descarga verificada, proceso local y resultados."""
from __future__ import annotations
import hashlib, json, os, shutil, subprocess, sys, threading
from pathlib import Path
from urllib.request import urlopen, Request
from PySide6.QtCore import Qt, QProcess, QProcessEnvironment, QTimer, Signal, QObject
from PySide6.QtWidgets import (QWidget, QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QComboBox, QPushButton, QCheckBox, QLineEdit, QFileDialog, QMessageBox,
    QProgressBar, QScrollArea, QDoubleSpinBox, QSpinBox, QGroupBox, QSizePolicy, QSlider, QFrame, QToolButton, QPlainTextEdit)
from studio_workspace_cards import SectionCard
from studio_paths import workspace_root,resource_root,ia_executable,ia_python,worker_script
from audio_import_gui import DropPathEdit
from separation_engine_parameters import command_flags
from preview_player import PreviewPlayer
from widgets import StereoMeter
from guitar_vu_widgets import GuitarHorizontalStereoVU

ROOT=workspace_root(__file__)
if sys.platform=='darwin' and getattr(sys,'frozen',False) and not os.environ.get('STEMMIDI_WORKSPACE'):
    # Datos persistentes fuera del .app firmado, nunca escribir en Resources.
    ROOT=Path.home()/'Library/Application Support/StemMIDI Studio'
HOME=ROOT/'modelos'
# Fuentes verificables; los tamaños son de pesos (no de audio ni dependencias).
BASE='https://huggingface.co/noblebarkrr/BS-Roformer-MVSep-Mega-53-stems/resolve/main/v1/'
LEAD='https://huggingface.co/dshdaaf/separation-models/resolve/main/GUITAR/GUITAR-Mel-Roformer_lead_rhythm_by_Dry_Paint_Dealer_Undr/'
MODELS={
 'electric':{'title':'MVSep Mega 53 · Eléctrica','size':77600000,
  'weight':'bs_mega_53stem_electric-guitar_mvsep.ckpt',
  'yaml':'bs_mega_53stem_electric-guitar_mvsep_config.yaml',
  'base':BASE,'stem':'electric-guitar','outputs':['Guitarra eléctrica','Resto']},
 'acoustic':{'title':'MVSep Mega 53 · Acústica','size':77600000,
  'weight':'bs_mega_53stem_acoustic-guitar_mvsep.ckpt',
  'yaml':'bs_mega_53stem_acoustic-guitar_mvsep_config.yaml',
  'base':BASE,'stem':'acoustic-guitar','outputs':['Guitarra acústica','Resto']},
 'lead':{'title':'Mel-Band · Solista / Rítmica','size':337000000,
  'weight':'model_mel_band_roformer_ep_72_sdr_3.2232.ckpt',
  'yaml':'config_mel_band_roformer_Lead_Rhythm_Guitar.yaml',
  'base':LEAD,'stem':'lead','outputs':['Solista','Rítmica']},
}
LARGE_MODELS={
 'mega53_full':{'title':'MVSep Mega 53 · 53 stems completos',
   'size':4110000000,'url':'https://huggingface.co/noblebarkrr/BS-Roformer-MVSep-Mega-53-stems/tree/main/v1',
   'repo':'noblebarkrr/BS-Roformer-MVSep-Mega-53-stems','gated':False},
 'sam_small':{'title':'SAM Audio Small · requiere licencia y acceso',
   'size':5100000000,'url':'https://huggingface.co/facebook/sam-audio-small',
   'repo':'facebook/sam-audio-small','gated':True},
 'sam_base':{'title':'SAM Audio Base · requiere licencia y acceso',
   'size':7730000000,'url':'https://huggingface.co/facebook/sam-audio-base',
   'repo':'facebook/sam-audio-base','gated':True},
 'sam_large':{'title':'SAM Audio Large · requiere licencia y acceso',
   'size':14900000000,'url':'https://huggingface.co/facebook/sam-audio-large',
   'repo':'facebook/sam-audio-large','gated':True},
}
PRESETS_BY_MODEL={
 'electric':{'Rock rápido':(1,2),'Rock equilibrado':(2,3),
             'Ataque definido':(4,4),'Rock máximo':(8,4)},
 'acoustic':{'Acústica rápida':(1,2),'Acústica natural':(2,3),
             'Cuerdas detalladas':(4,4),'Acústica máxima':(8,4)},
 'lead':{'Solista rápido':(1,2),'Lead / Rhythm':(2,3),
         'Solista definido':(4,4),'Lead máximo':(8,4)},
}

class Events(QObject):
    progress=Signal(str)
    downloaded=Signal(str,str)
    analyzed=Signal(object)
    preview_ready=Signal(int,str,str)
    music_ready=Signal(object)


class ParameterSlider(QWidget):
    """Compact label + genuine live slider + numeric edit, no separated labels."""
    changed=Signal(int)
    def __init__(self,title,low,high,default,helptext='',parent=None):
        super().__init__(parent)
        self.setMaximumWidth(500)
        line=QHBoxLayout(self);line.setContentsMargins(0,1,0,1);line.setSpacing(6)
        lab=QLabel(title);lab.setMinimumWidth(90);lab.setMaximumWidth(104)
        lab.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        self.slider=QSlider(Qt.Horizontal)
        self.slider.setRange(low,high)
        self.slider.setMinimumWidth(90)
        self.slider.setMaximumWidth(245)
        self.spin=QSpinBox();self.spin.setRange(low,high);self.spin.setFixedWidth(58)
        self.slider.valueChanged.connect(self.spin.setValue)
        self.spin.valueChanged.connect(self.slider.setValue)
        self.spin.valueChanged.connect(self.changed.emit)
        line.addWidget(lab)
        line.addWidget(self.slider,1)
        line.addWidget(self.spin)
        self.setToolTip(helptext)
        lab.setToolTip(helptext)
        self.setValue(default)
    def value(self):return self.spin.value()
    def setValue(self,value):self.spin.setValue(int(value))
    def blockControllers(self,blocked):
        self.slider.blockSignals(blocked);self.spin.blockSignals(blocked)

class GuitarStudioWindow(QDialog):
    """Mac window. Enter in a model combo must never accept/close the dialog."""
    def accept(self):
        # No automatic accept after selecting an item in a combo.
        return
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Return,Qt.Key_Enter,Qt.Key_Escape):
            event.accept()
            return
        super().keyPressEvent(event)

class GuitarAudioDropFrame(QFrame):
    """Fuente del separador: aceptar un audio soltado sobre la tarjeta."""
    fileDropped=Signal(str)
    SUPPORTED={'.wav','.flac','.mp3','.m4a','.ogg','.aiff','.aif',
               '.aac','.opus','.wma'}
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def _source(self,event):
        mime=event.mimeData()
        if mime is None or not mime.hasUrls():return None
        urls=mime.urls()
        if len(urls)!=1 or not urls[0].isLocalFile():return None
        path=Path(urls[0].toLocalFile())
        if not path.is_file() or path.suffix.lower() not in self.SUPPORTED:
            return None
        return path.resolve()

    def dragEnterEvent(self,event):
        path=self._source(event)
        if path:
            event.setDropAction(Qt.CopyAction);event.accept()
        else:event.ignore()

    def dragMoveEvent(self,event):
        self.dragEnterEvent(event)

    def dropEvent(self,event):
        path=self._source(event)
        if path:
            self.fileDropped.emit(str(path))
            event.setDropAction(Qt.CopyAction);event.accept()
        else:event.ignore()


class GuitarPanel(QWidget):

    def __init__(self,sep,host,parent=None):
        super().__init__(parent)
        self.sep=sep
        self.host=host
        self.process=None
        self._process_log=[]
        self.outputs=[]
        self.rows=[]
        self.meter_data={}
        self.playing=False
        self._fullscreen=None
        self._history=[]
        self._history_index=-1
        self._restoring=False
        self._preset_model=None
        self._compact=True
        self._preview_active=[]
        self.preview_generation=0
        self.preview_active=[]
        self.preview_mix=None
        self._music_results={}
        self._music_pending=set()
        self._collapsed=False
        self.events=Events(self)
        self.events.progress.connect(self.status_message)
        self.events.downloaded.connect(self._download_finished)
        self.events.analyzed.connect(self._analyzed)
        self.events.preview_ready.connect(self._preview_ready)
        self.events.music_ready.connect(self._music_ready)

        self.root=QGridLayout(self)
        self.root.setContentsMargins(4,4,4,4)
        self.root.setHorizontalSpacing(8)
        self.root.setVerticalSpacing(6)

        def card():
            w=QFrame(self)
            w.setFrameShape(QFrame.NoFrame)
            w.setObjectName('guitarStudioCard')
            w.setStyleSheet(
                'QFrame#guitarStudioCard {'
                'background:qlineargradient(x1:0,y1:0,x2:0,y2:1,'
                'stop:0 #0b3057,stop:0.08 #071f3e,stop:1 #04162f);'
                'border:1px solid #1875b6;border-radius:6px;}')
            return w

        # HEADER · Compact and expanded views use the same live widgets.
        self.header_card=card()
        header=QHBoxLayout(self.header_card)
        header.setContentsMargins(5,3,5,3);header.setSpacing(5)
        self.red_dot=QToolButton(self.header_card)
        self.yellow_dot=QToolButton(self.header_card)
        self.green_dot=QToolButton(self.header_card)
        for button,color,edge in ((self.red_dot,'#ff5e57','#b63a34'),
                                 (self.yellow_dot,'#ffbf2f','#c18e16'),
                                 (self.green_dot,'#28c840','#158d2a')):
            button.setFixedSize(13,13)
            button.setStyleSheet('QToolButton{border:1px solid '+edge+
               ';border-radius:6px;background:'+color+';}'
               'QToolButton:pressed{background:'+edge+';}')
            button.setCursor(Qt.PointingHandCursor)
            header.addWidget(button,0)
        self.red_dot.setToolTip('Cerrar la vista ampliada o plegar el módulo')
        self.yellow_dot.setToolTip('Minimizar o restaurar el módulo')
        self.green_dot.setToolTip('Maximizar la separación de guitarras')
        self.red_dot.clicked.connect(self._close_or_fold)
        self.yellow_dot.clicked.connect(self._minimize_or_restore)
        self.green_dot.clicked.connect(self.toggle_fullscreen)
        self.header_title=QLabel('SEPARACIÓN DE GUITARRAS')
        self.header_title.setStyleSheet('font-weight:700;color:#9bdeff;')
        self.header_title.setVisible(False)
        self.model=QComboBox()
        self.model.setMaximumWidth(330)
        self.model.setMinimumWidth(170)
        for key,info in MODELS.items():
            self.model.addItem(info['title'],key)
        self.expand=QPushButton('Ampliar / Maximizar')
        self.expand.setMaximumWidth(145)
        self.expand.clicked.connect(self.toggle_fullscreen)
        header.addWidget(self.header_title)
        header.addWidget(QLabel('Modelo'))
        header.addWidget(self.model,1)
        header.addWidget(self.expand)
        header.addStretch(1)

        # SOURCE + OPTIONAL LARGE MODEL CATALOGUE
        self.source_card=GuitarAudioDropFrame(self)
        self.source_card.setObjectName('guitarStudioCard')
        self.source_card.setStyleSheet(
            'QFrame#guitarStudioCard {'
            'background:qlineargradient(x1:0,y1:0,x2:0,y2:1,'
            'stop:0 #0b3057,stop:0.08 #071f3e,stop:1 #04162f);'
            'border:1px solid #1875b6;border-radius:6px;}')
        self.source_card.fileDropped.connect(self._on_audio_drop)
        source_layout=QVBoxLayout(self.source_card)
        source_layout.setContentsMargins(5,2,5,2)
        source_layout.setSpacing(2)
        self.source_title=QLabel('01 · ORIGEN Y MODELOS')
        self.source_title.setStyleSheet('color:#92dfff;font-weight:700;')
        source_heading=QHBoxLayout()
        source_heading.setSpacing(10)
        source_heading.addWidget(self.source_title)
        self.state=QLabel('')
        self.state.setStyleSheet('color:#a8dcf3;')
        source_heading.addWidget(self.state,1)
        source_layout.addLayout(source_heading)
        source_line=QHBoxLayout()
        source_line.setSpacing(5)
        self.path=DropPathEdit('file')
        self.path.imported=self._on_audio_drop
        self.path.setPlaceholderText('Audio de origen para separar guitarras')
        self.path.setMaximumWidth(650)
        self.path.setText(sep.file_edit.text().strip())
        browse=QPushButton('Archivo…')
        browse.setMaximumWidth(91)
        browse.clicked.connect(self.choose_audio)
        source_line.addWidget(QLabel('Fuente'))
        source_line.addWidget(self.path,1)
        source_line.addWidget(browse)
        source_layout.addLayout(source_line)
        self.download_row=QWidget(self.source_card)
        download=QHBoxLayout(self.download_row)
        download.setContentsMargins(0,0,0,0)
        download.setSpacing(5)
        self.download_menu=QComboBox()
        self.download_menu.addItem('Modelos grandes · descargas oficiales…',None)
        for key,info in LARGE_MODELS.items():
            self.download_menu.addItem('%s (≈%.2f GB)'%
                (info['title'],info['size']/1e9),key)
        self.download_menu.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.download_menu.setMinimumContentsLength(8)
        self.download_menu.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.download_menu.setMaximumWidth(290)
        self.download_menu.setMinimumWidth(130)
        self.download_menu.setToolTip('Descargas oficiales sujetas a comprobación de espacio. SAM requiere acceso autorizado.')
        self.install_btn=QPushButton('Instalar')
        self.install_btn.setMaximumWidth(90)
        self.install_btn.clicked.connect(self.install_selected)
        download.addWidget(QLabel('Opcionales'))
        download.addWidget(self.download_menu,1)
        download.addWidget(self.install_btn)
        download.addStretch(1)
        source_layout.addWidget(self.download_row)
        # Capacidad del checkpoint, no una promesa de separación de guitarristas.
        self.capability_card=QFrame(self.source_card)
        self.capability_card.setObjectName('guitarOutputsInfo')
        self.capability_card.setStyleSheet(
            'QFrame#guitarOutputsInfo{background:#0a2b49;'
            'border:1px solid #26618e;border-radius:4px;}')
        capacity=QVBoxLayout(self.capability_card)
        capacity.setContentsMargins(5,4,5,4);capacity.setSpacing(3)
        self.cap_title=QLabel('QUÉ GUITARRAS Y CUÁNTAS PISTAS')
        self.cap_title.setStyleSheet('font-weight:700;color:#a5dffa;')
        capacity.addWidget(self.cap_title)
        self.cap_summary=QLabel('')
        self.cap_summary.setWordWrap(True)
        self.cap_summary.setStyleSheet('color:#dbf2ff;')
        capacity.addWidget(self.cap_summary)
        mode_row=QHBoxLayout();mode_row.setSpacing(5)
        mode_row.addWidget(QLabel('Entregar'))
        self.cap_mode=QComboBox()
        self.cap_mode.setMinimumWidth(0)
        self.cap_mode.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.cap_mode.setMaximumWidth(335)
        mode_row.addWidget(self.cap_mode,1)
        capacity.addLayout(mode_row)
        self.cap_detail=QLabel('')
        self.cap_detail.setWordWrap(True)
        self.cap_detail.setStyleSheet('color:#b4cde4;')
        capacity.addWidget(self.cap_detail)
        source_layout.addWidget(self.capability_card)
        self.cap_mode.currentIndexChanged.connect(self._update_capabilities)

        # EDITABLE INFERENCE: slider and exact number always side by side.
        self.params_card=card()
        params=QVBoxLayout(self.params_card)
        params.setContentsMargins(5,3,5,3);params.setSpacing(2)
        self.params_title=QLabel('02 · AJUSTES DE INFERENCIA')
        self.params_title.setStyleSheet('color:#92dfff;font-weight:700;')
        params.addWidget(self.params_title)
        self.preset_row=QWidget(self.params_card)
        preset_line=QHBoxLayout(self.preset_row)
        preset_line.setContentsMargins(0,0,0,0);preset_line.setSpacing(6)
        self.preset=QComboBox()
        self.preset.setMaximumWidth(240)
        preset_line.addWidget(QLabel('Preset'))
        preset_line.addWidget(self.preset)
        preset_line.addStretch(1)
        params.addWidget(self.preset_row)

        self.overlap=ParameterSlider('Solapamiento',1,8,2,
            'Superposición de bloques (num_overlap). Más detalle implica más CPU.')
        self.infer_batch=ParameterSlider('Lote IA',1,12,1,
            'batch_size de YAML; el motor actual procesa bloques secuencialmente.')
        self.batch=ParameterSlider('Hilos CPU',1,4,3,
            'Hilos de ejecución OMP. No es batch_size.')
        self.chunk_control=ParameterSlider('Bloque (s)',1,30,20,
            'Longitud del segmento en segundos. BS-RoFormer y Mel-Band tienen tamaños de origen distintos.')
        self.post_gain=ParameterSlider('Ganancia salida',-12,12,0,
            'Procesado posterior real, en decibelios. 0 dB conserva la señal original del stem.')
        self.highpass=ParameterSlider('Filtro paso alto',0,160,0,
            'Procesado posterior real, Hz; valor 0 significa desactivado.')
        self.out_sample_rate=QComboBox()
        self.out_sample_rate.addItem('44.100 Hz · nativo',44100)
        self.out_sample_rate.addItem('48.000 Hz',48000)
        self.out_sample_rate.setMaximumWidth(205)
        self.output_options=QWidget(self.params_card)
        output_line=QHBoxLayout(self.output_options)
        output_line.setContentsMargins(1,0,1,0)
        output_line.setSpacing(6)
        output_line.addWidget(QLabel('Frecuencia de salida'))
        output_line.addWidget(self.out_sample_rate)
        output_line.addStretch(1)
        self.output_title=QLabel('03 · PROCESADO DE SALIDA (NO ES PARÁMETRO IA)')
        self.output_title.setStyleSheet('color:#95cce4;font-weight:700;')
        for widget in (self.overlap,self.infer_batch,self.batch,self.chunk_control):
            params.addWidget(widget)
        self.infer_batch.setToolTip('El modelo declara batch_size, pero este motor procesa bloques secuencialmente; se muestra sin edición para no ofrecer ajustes inertes.')
        self.infer_batch.setEnabled(False)
        params.addWidget(self.output_title)
        params.addWidget(self.post_gain)
        params.addWidget(self.highpass)
        params.addWidget(self.output_options)
        self.chunk=QComboBox()
        self.chunk.addItem('10 segundos',441000)
        self.chunk.addItem('20 segundos (original)',882000)
        self.chunk.setCurrentIndex(1)
        self.chunk.hide()
        self.normalize=QCheckBox('Normalizar entrada · BS-RoFormer')
        self.normalize.setToolTip('Activar normalización de nivel antes de la inferencia (no modifica el original).')
        params.addWidget(self.normalize)
        self.format_row=QWidget(self.params_card)
        fmt_line=QHBoxLayout(self.format_row)
        fmt_line.setContentsMargins(0,0,0,0)
        fmt_line.setSpacing(6)
        self.out_fmt=QComboBox()
        self.out_fmt.addItems(['WAV sin pérdida','FLAC sin pérdida'])
        self.out_fmt.setMaximumWidth(195)
        fmt_line.addWidget(QLabel('Formato'))
        fmt_line.addWidget(self.out_fmt)
        fmt_line.addStretch(1)
        params.addWidget(self.format_row)
        self.spec_title=QLabel('DATOS DEL MODELO (SOLO LECTURA)')
        self.spec_title.setStyleSheet('color:#95cce4;font-weight:650;')
        self.spec=QLabel('')
        self.spec.setWordWrap(True)
        self.spec.setMaximumWidth(470)
        self.spec.setStyleSheet('color:#a1afc6;')
        params.addWidget(self.spec_title)
        params.addWidget(self.spec)
        self.audit_btn=QPushButton('Ver todos los parámetros del checkpoint')
        self.audit_btn.setMaximumWidth(350)
        self.audit_btn.setToolTip(
            'Fichero YAML completo: distingue ajustes de inferencia de arquitectura '
            'y entrenamiento fijos. No modificar pesos ni parámetros incompatibles.')
        self.yaml_view=QPlainTextEdit()
        self.yaml_view.setReadOnly(True)
        self.yaml_view.setFixedHeight(240)
        self.yaml_view.setMaximumWidth(485)
        self.yaml_view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.yaml_view.setStyleSheet(
            'QPlainTextEdit{font-family:monospace;font-size:11px;'
            'color:#cfe8fd;background:#0a1b31;border:1px solid #256a92;}')
        self.audit_btn.clicked.connect(self._toggle_audit)
        params.addWidget(self.audit_btn)
        params.addWidget(self.yaml_view)
        self.yaml_view.hide()
        params.addStretch(1)
        # Los controles originales se recolocan en dos columnas SOLO en
        # la ventana ampliada: se conservan señales, presets e historial.
        self.param_columns=QWidget(self.params_card)
        self.param_columns_row=QHBoxLayout(self.param_columns)
        self.param_columns_row.setContentsMargins(0,0,0,0)
        self.param_columns_row.setSpacing(11)
        self.param_left=QWidget(self.param_columns)
        self.param_right=QWidget(self.param_columns)
        self.param_left_layout=QVBoxLayout(self.param_left)
        self.param_right_layout=QVBoxLayout(self.param_right)
        for lay in (self.param_left_layout,self.param_right_layout):
            lay.setContentsMargins(0,0,0,0)
            lay.setSpacing(2)
        self.param_columns_row.addWidget(self.param_left,1)
        self.param_columns_row.addWidget(self.param_right,1)
        self._audit_open=False

        # ACTION STRIP; undo/redo/reset appear only in the expanded mode.
        self.actions_card=card()
        actions=QGridLayout(self.actions_card)
        actions.setContentsMargins(4,3,4,3)
        actions.setHorizontalSpacing(6)
        actions.setVerticalSpacing(4)
        self.run=QPushButton('Separar guitarras')
        self.run.setObjectName('primary')
        self.run.setMinimumWidth(143);self.run.setMaximumWidth(182)
        self.run.clicked.connect(self.start)
        self.cancel=QPushButton('Cancelar')
        self.cancel.setMaximumWidth(97);self.cancel.setEnabled(False)
        self.cancel.clicked.connect(self.stop)
        self.undo_btn=QPushButton('↶ Deshacer')
        self.redo_btn=QPushButton('↷ Rehacer')
        self.reset_btn=QPushButton('Restablecer')
        for b in (self.undo_btn,self.redo_btn,self.reset_btn):
            b.setMaximumWidth(106)
        self.undo_btn.clicked.connect(self.undo_settings)
        self.redo_btn.clicked.connect(self.redo_settings)
        self.reset_btn.clicked.connect(self.reset_settings)
        actions.addWidget(self.run,0,0)
        actions.addWidget(self.cancel,0,1)
        # Barra de acciones en una sola línea para aprovechar la altura.
        actions.addWidget(self.undo_btn,0,2)
        actions.addWidget(self.redo_btn,0,3)
        actions.addWidget(self.reset_btn,0,4)
        actions.setColumnStretch(5,1)

        # RESULTS · Large proportional area with signal-specific peak meter.
        self.results_card=card()
        result_body=QVBoxLayout(self.results_card)
        result_body.setContentsMargins(5,4,5,4);result_body.setSpacing(5)
        result_header=QHBoxLayout();result_header.setSpacing(5)
        result_caption=QLabel('STEMS GENERADOS · PREESCUCHA SELECTIVA')
        self.result_caption=result_caption
        result_caption.setStyleSheet('color:#9bdeff;font-weight:700;')
        self.result_count=QLabel('0 pistas')
        self.all_btn=QPushButton('Marcar todos')
        self.all_btn.setMaximumWidth(115)
        self.all_btn.clicked.connect(self.mark_all)
        result_header.addWidget(result_caption)
        result_header.addWidget(self.result_count)
        result_header.addStretch(1)
        result_header.addWidget(self.all_btn)
        result_body.addLayout(result_header)
        self.progress=QProgressBar()
        self.progress.setRange(0,100)
        self.progress.setValue(0)
        self.progress.setMaximumHeight(20)
        self.progress.setTextVisible(True)
        self.progress.setFormat('Sin proceso activo')
        self.results=QWidget()
        self.result_layout=QVBoxLayout(self.results)
        self.result_layout.setContentsMargins(5,5,5,5)
        self.result_layout.setSpacing(8)
        self.empty=QLabel('Sin resultados. Ejecuta la separación para generar stems.')
        self.result_layout.addWidget(self.empty)
        self.results_scroll=QScrollArea()
        self.results_scroll.setWidgetResizable(True)
        self.results_scroll.setWidget(self.results)
        self.results_scroll.setMinimumHeight(150)
        self.results_scroll.setFrameShape(QFrame.StyledPanel)
        result_body.addWidget(self.results_scroll,1)

        # Zona única entre los ajustes/resultados y el transporte.
        # DOS PANELES EN PARALELO, A LO ANCHO DE TODA LA VENTANA:
        #   izquierda: ACTIVIDAD DEL MOTOR;
        #   derecha: PROGRESO GENERAL + PROGRESO INDIVIDUAL.
        # Ninguno está en el panel derecho de STEMS GENERADOS.
        self.motor_card=card()
        self.motor_card.setObjectName('guitarMotorProgressCentral')
        self.motor_split=QHBoxLayout(self.motor_card)
        self.motor_split.setContentsMargins(5,4,5,4)
        self.motor_split.setSpacing(9)

        self.motor_activity_card=QFrame(self.motor_card)
        self.motor_activity_card.setObjectName('guitarActivityPanel')
        self.motor_activity_card.setStyleSheet(
            'QFrame#guitarActivityPanel{background:#081d31;'
            'border:1px solid #2587b5;border-radius:6px;}')
        activity=QVBoxLayout(self.motor_activity_card)
        activity.setContentsMargins(8,5,8,5)
        activity.setSpacing(3)
        activity_title=QLabel('ACTIVIDAD DEL MOTOR · REGISTRO EN VIVO')
        activity_title.setStyleSheet('color:#9bdeff;font-weight:700;')
        activity.addWidget(activity_title)
        self.message=QLabel('Motor local · Sin ejecución en nube')
        self.message.setObjectName('guitarMotorLiveStatus')
        self.message.setStyleSheet('color:#addcef;')
        self.message.setWordWrap(True)
        activity.addWidget(self.message)
        self.motor_log=QPlainTextEdit(self.motor_activity_card)
        self.motor_log.setObjectName('guitarMotorActivityLog')
        self.motor_log.setReadOnly(True)
        self.motor_log.setMaximumBlockCount(250)
        self.motor_log.setMinimumHeight(54)
        self.motor_log.setStyleSheet(
            'QPlainTextEdit{font-family:Menlo,monospace;font-size:10px;'
            'color:#b5e4f8;background:#061829;border:1px solid #24739f;'
            'border-radius:5px;}')
        self.motor_log.setPlaceholderText(
            'Actividad en directo de RoFormer, exportación y verificación.')
        activity.addWidget(self.motor_log,1)

        self.motor_progress_card=QFrame(self.motor_card)
        self.motor_progress_card.setObjectName('guitarProgressPanel')
        self.motor_progress_card.setStyleSheet(
            'QFrame#guitarProgressPanel{background:#081d31;'
            'border:1px solid #2587b5;border-radius:6px;}')
        progress_layout=QVBoxLayout(self.motor_progress_card)
        progress_layout.setContentsMargins(8,5,8,5)
        progress_layout.setSpacing(4)
        title=QLabel('PROGRESO GENERAL · SEPARACIÓN DE GUITARRAS')
        title.setStyleSheet('color:#9bdeff;font-weight:700;')
        progress_layout.addWidget(title)
        self.motor_stage=QLabel('Sin proceso activo')
        self.motor_stage.setStyleSheet('color:#a7d7ed;')
        self.motor_stage.setWordWrap(True)
        progress_layout.addWidget(self.motor_stage)
        progress_layout.addWidget(self.progress)
        self.stem_progress_title=QLabel('PROGRESO INDIVIDUAL · ARCHIVOS QUE SE GENERAN')
        self.stem_progress_title.setStyleSheet('color:#9bdeff;font-weight:700;')
        progress_layout.addWidget(self.stem_progress_title)
        self.stem_progress_container=QWidget(self.motor_progress_card)
        self.stem_progress_layout=QVBoxLayout(self.stem_progress_container)
        self.stem_progress_layout.setContentsMargins(1,0,1,0)
        self.stem_progress_layout.setSpacing(3)
        progress_layout.addWidget(self.stem_progress_container)
        progress_layout.addStretch(1)

        self.motor_split.addWidget(self.motor_activity_card,1)
        self.motor_split.addWidget(self.motor_progress_card,1)
        self._stem_progress_rows=[]
        self._processed_chunks=0
        self._total_chunks=0
        self._verified_stems=set()
        self._stdout_tail=''
        self._prepared_fraction=0.
        self._file_work={}
        self._planned_output_count=0
        self._progress_error=None
        self.motor_card.setMinimumHeight(155)

        # R97 · UNA SOLA FILA, SEGÚN EL BOCETO:
        # Play · Pausa · Stop · barra interactiva · VU estéreo L/R · LCD musical.
        # El reproductor PreviewPlayer se conserva como motor; se mueven sus
        # controles REALES (incluido su slider de seek) a esta fila.
        self.preview_card=card()
        self.preview_card.setFixedHeight(79)
        player_layout=QVBoxLayout(self.preview_card)
        player_layout.setContentsMargins(5,4,5,4)
        player_layout.setSpacing(0)
        self.transport_shell=QFrame(self.preview_card)
        self.transport_shell.setObjectName('guitarNeonTransportR97')
        self.transport_shell.setStyleSheet(
            'QFrame#guitarNeonTransportR97{'
            'background:qlineargradient(x1:0,y1:0,x2:0,y2:1,'
            'stop:0 #123956,stop:.45 #0a2843,stop:1 #04182d);'
            'border:1px solid #27a8db;border-radius:9px;}')
        player_layout.addWidget(self.transport_shell)
        self.transport_line=QHBoxLayout(self.transport_shell)
        self.transport_line.setContentsMargins(9,5,9,5)
        self.transport_line.setSpacing(8)

        self.preview=PreviewPlayer('PREESCUCHA DE GUITARRAS',self)
        self.preview.set_compact(True)
        self.preview._compact_settings_popup=True
        self.preview._measured_vu.meter.hide()
        self.preview.playStateChanged.connect(self._playing_changed)
        # No reproducir y pausar con el mismo botón.
        self.preview.play_button.clicked.disconnect(self.preview.play_pause)
        self.preview.play_button.clicked.connect(self._transport_play)
        self.pause_btn=QPushButton('Ⅱ',self.transport_shell)
        self.pause_btn.clicked.connect(self._pause_resume)
        self.pause_btn.setToolTip('Pausar o continuar donde se detuvo')

        button_box=QWidget(self.transport_shell)
        button_box.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        button_row=QHBoxLayout(button_box)
        button_row.setContentsMargins(0,0,0,0)
        button_row.setSpacing(6)
        self.transport_buttons=(
            self.preview.play_button,self.pause_btn,self.preview.stop_button)
        for button,glyph,tip,primary in (
                (self.preview.play_button,'▶','Reproducir / continuar',True),
                (self.pause_btn,'Ⅱ','Pausar / reanudar',False),
                (self.preview.stop_button,'■','Detener y volver al inicio',False)):
            button.setParent(button_box)
            button.setObjectName('guitarNeon3DPlay' if primary
                                 else 'guitarNeon3DButton')
            button.setText(glyph)
            button.setToolTip(tip)
            button.setFixedSize(46,44)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(
                'QPushButton{font-family:Menlo;font-size:23px;font-weight:800;'
                'color:'+('#b5ffd1' if primary else '#d0f6ff')+';'
                'border:1px solid '+('#44eab7' if primary else '#48a7dc')+';'
                'border-top:2px solid #8fdfff;border-bottom:2px solid #06213b;'
                'border-radius:9px;'
                'background:qlineargradient(x1:0,y1:0,x2:0,y2:1,'
                'stop:0 '+('#2a9c86' if primary else '#2b729e')+','
                'stop:.45 '+('#086e71' if primary else '#10547c')+','
                'stop:1 '+('#073b4b' if primary else '#082d4c')+');}'
                'QPushButton:hover{border:2px solid #91ffff;'
                'background:#236e9e;}'
                'QPushButton:pressed{border-top:2px solid #042c41;'
                'border-bottom:2px solid #8ffaff;'
                'background:#073d5a;}'
                'QPushButton:disabled{color:#53758b;border-color:#2d556a;'
                'background:#10283e;}')
            button_row.addWidget(button)
            button.show()
        self.transport_line.addWidget(button_box,0)

        # Mismo deslizador de PreviewPlayer: seek por arrastre y posición real.
        self.preview.slider.setParent(self.transport_shell)
        self.preview.slider.setMinimumWidth(100)
        self.preview.slider.setMaximumWidth(16777215)
        self.preview.slider.setMinimumHeight(30)
        self.preview.slider.setSizePolicy(
            QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.preview.slider.setToolTip(
            'Arrastra la posición de reproducción; salto inmediato al soltar')
        self.preview.slider.setStyleSheet(
            'QSlider::groove:horizontal{height:8px;border-radius:4px;'
            'background:#0c4266;border:1px solid #2278ab;}'
            'QSlider::sub-page:horizontal{height:8px;border-radius:4px;'
            'background:qlineargradient(x1:0,y1:0,x2:0,y2:0,'
            'stop:0 #08cba5,stop:1 #17aaff);}'
            'QSlider::handle:horizontal{width:17px;height:17px;'
            'margin:-6px 0;background:#53ecff;'
            'border:2px solid #b9ffff;border-radius:8px;}')
        self.transport_line.addWidget(self.preview.slider,3)
        self.preview.slider.show()

        # Vúmetro estéreo HORIZONTAL ~200×40 px, dos líneas finas.
        self.master_vu=GuitarHorizontalStereoVU(self.transport_shell)
        self.master_vu.setFixedHeight(41)
        self.transport_line.addWidget(self.master_vu,0)

        # Un solo display agrupado, no seis paneles de extremo a extremo.
        self.music_display=QFrame(self.transport_shell)
        self.music_display.setObjectName('guitarNeonLCD')
        self.music_display.setStyleSheet(
            'QFrame#guitarNeonLCD{background:#071e31;'
            'border:1px solid #2187b6;border-radius:6px;}')
        self.music_display.setFixedHeight(53)
        self.music_display.setMinimumWidth(250)
        self.music_display.setMaximumWidth(560)
        self.music_display.setSizePolicy(
            QSizePolicy.Expanding,QSizePolicy.Fixed)
        display_line=QHBoxLayout(self.music_display)
        display_line.setContentsMargins(4,3,4,3)
        display_line.setSpacing(2)
        self.music_values={}
        fields=(
            ('TONALIDAD','#99efeb',3),
            ('ACORDES','#aaf0e7',2),
            ('BPM','#c7ff8e',2),
            ('COMPÁS','#7ce5ff',2),
            ('DURACIÓN','#e5c6ff',3),
            ('POSICIÓN','#73ddff',3))
        for name,color,weight in fields:
            cell=QWidget(self.music_display)
            cell.setMinimumWidth(0)
            cell.setSizePolicy(
                QSizePolicy.Ignored,QSizePolicy.Expanding)
            stack=QVBoxLayout(cell)
            stack.setContentsMargins(1,0,1,0)
            stack.setSpacing(0)
            cap=QLabel(name)
            cap.setAlignment(Qt.AlignCenter)
            cap.setStyleSheet(
                'font-family:Menlo;font-size:8px;font-weight:700;'
                'color:#6bb5d1;')
            value=QLabel('00:00.0' if name=='POSICIÓN' else '—')
            value.setAlignment(Qt.AlignCenter)
            value.setMinimumWidth(0)
            value.setSizePolicy(
                QSizePolicy.Ignored,QSizePolicy.Expanding)
            value.setStyleSheet(
                'font-family:Menlo;font-size:18px;font-weight:800;'
                'color:'+color+';')
            value.setToolTip(
                'Dato estimado o medido; — si no hay datos suficientes')
            stack.addWidget(cap,0)
            stack.addWidget(value,1)
            display_line.addWidget(cell,weight)
            self.music_values[name]=value
        self.transport_line.addWidget(self.music_display,0)

        # Acceso discreto a volumen/velocidad/salida; no se pierden ajustes.
        self.settings_btn=QToolButton(self.transport_shell)
        self.settings_btn.setText('⚙')
        self.settings_btn.setFixedSize(25,36)
        self.settings_btn.setCursor(Qt.PointingHandCursor)
        self.settings_btn.setToolTip('Opciones de escucha: volumen, velocidad y salida')
        self.settings_btn.setStyleSheet(
            'QToolButton{border:none;background:transparent;'
            'font-size:18px;color:#81c5e6;}'
            'QToolButton:hover{color:#d9ffff;}')
        self.settings_btn.clicked.connect(self.preview._open_compact_settings)
        # Opciones discretas junto al transporte; el LCD cierra la fila.
        self.transport_line.insertWidget(1,self.settings_btn,0)

        # PreviewPlayer opera oculto pero no se destruye: mantiene audio,
        # QMediaPlayer, ruta, mezcla, conexión de seek y estado temporal.
        self.preview.hide()
        self.master_peak=QLabel('Picos L/R: -∞ / -∞ dBFS',self.preview_card)
        self.music_note=QLabel(
            'Análisis musical local: esperando selección',self.preview_card)
        self.master_peak.hide()
        self.music_note.hide()
        # Acciones de entrega pertenecen a STEMS.
        # NO crear pie bajo el transporte: "Motor local" vive dentro
        # del panel ACTIVIDAD DEL MOTOR encima de él.
        bottom=QHBoxLayout();bottom.setSpacing(8)
        self.remove_btn=QPushButton('Eliminar marcados')
        self.save_btn=QPushButton('Guardar → Resultados')
        self.remove_btn.clicked.connect(self.remove_marked)
        self.save_btn.clicked.connect(self.save_marked)
        for button,bg,edge in (
             (self.save_btn,'#036eb5','#00345b'),
             (self.remove_btn,'#842555','#370b27')):
            button.setMinimumHeight(30)
            button.setMaximumWidth(210)
            button.setStyleSheet(
                'QPushButton {color:#e9f9ff;font-weight:650;'
                'border:1px solid #65bfff;border-bottom:3px solid '+edge+';'
                'border-radius:6px;padding:3px 9px;'
                'background:qlineargradient(x1:0,y1:0,x2:0,y2:1,'
                'stop:0 #318bc5,stop:0.14 '+bg+',stop:1 '+edge+');}'
                'QPushButton:hover {border-color:#d9f5ff;}'
                'QPushButton:pressed {border-bottom:1px solid '+edge+';'
                'padding-top:5px;background:'+edge+';}')
        bottom.addWidget(self.remove_btn)
        bottom.addWidget(self.save_btn)
        bottom.addStretch(1)
        # Los botones se anclan dentro del panel STEMS GENERADOS,
        # después del área desplazable, no en el pie de la ventana.
        result_body.addLayout(bottom)
        self.model.currentIndexChanged.connect(self.refresh)
        self.preset.currentIndexChanged.connect(self.apply_preset)
        for w in (self.overlap,self.infer_batch,self.batch,self.chunk_control,
                  self.post_gain,self.highpass):
            w.changed.connect(self._settings_changed)
        self.out_sample_rate.currentIndexChanged.connect(self._settings_changed)
        self.normalize.toggled.connect(self._settings_changed)
        self.out_fmt.currentIndexChanged.connect(self._settings_changed)
        self.meter_timer=QTimer(self)
        self.meter_timer.timeout.connect(self.update_meters)
        self.meter_timer.start(80)
        self._record_timer=QTimer(self)
        self._record_timer.setSingleShot(True)
        self._record_timer.setInterval(220)
        self._record_timer.timeout.connect(self._commit_history)
        self.left_group=QWidget(self)
        self.left_group.setMaximumWidth(980)
        self.left_layout=QVBoxLayout(self.left_group)
        # Results and motor activity share the right column in expanded view.
        # Keeping the motor card outside the left scroll prevents its log
        # from being clipped under the transport when inference is active.
        self.right_group=QWidget(self)
        self.right_layout=QVBoxLayout(self.right_group)
        self.right_layout.setContentsMargins(0,0,0,0)
        self.right_layout.setSpacing(6)
        self.left_layout.setContentsMargins(0,0,0,0)
        self.left_layout.setSpacing(5)
        self.left_scroll=QScrollArea(self)
        self.left_scroll.setObjectName('guitarSettingsScroll')
        self.left_scroll.setWidgetResizable(True)
        self.left_scroll.setFrameShape(QFrame.NoFrame)
        self.left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.left_scroll.setWidget(self.left_group)
        self._catalog_models={}
        self.download_menu.currentIndexChanged.connect(self._optional_button_state)
        self._refresh_catalog_models()
        self._apply_arrangement(False)
        self.refresh()
        self._commit_history()

    def _arrange_parameter_panels(self,expanded):
        """Dos columnas reales en modo ampliado; una sola en compacto."""
        sections_left=(self.preset_row,self.overlap,self.infer_batch,
                       self.batch,self.chunk_control,self.normalize)
        sections_right=(self.output_title,self.post_gain,self.highpass,
                        self.output_options,self.format_row,self.spec_title,
                        self.spec,self.audit_btn,self.yaml_view)
        param_layout=self.params_card.layout()
        # Retirar todos los items sin destruir ningún control/signal.
        for layout in (param_layout,self.param_left_layout,self.param_right_layout):
            while layout.count():
                item=layout.takeAt(0)
                widget=item.widget()
                if widget is not None:
                    widget.setParent(self.params_card)
        param_layout.addWidget(self.params_title)
        if expanded:
            for control in sections_left:
                self.param_left_layout.addWidget(control)
            self.param_left_layout.addStretch(1)
            for control in sections_right:
                self.param_right_layout.addWidget(control)
            self.param_right_layout.addStretch(1)
            param_layout.addWidget(self.param_columns,1)
            self.param_columns.show()
            self.param_left.show()
            self.param_right.show()
        else:
            self.param_columns.hide()
            for control in sections_left+sections_right:
                param_layout.addWidget(control)
            param_layout.addStretch(1)
        # Reparentar un QWidget lo oculta; restaurar visibilidad real.
        for control in sections_left+sections_right:
            control.show()
        self.params_title.show()
        self.yaml_view.setVisible(expanded and self._audit_open)

    def _apply_arrangement(self,expanded):
        # The same widgets and signals exist in both views: different layouts,
        # not two inconsistent duplicate dialogs.
        self._compact=not expanded
        self._arrange_parameter_panels(expanded)
        sections=(self.header_card,self.source_card,self.params_card,
                  self.actions_card,self.motor_card,self.results_card,
                  self.preview_card)
        for section in sections:
            self.root.removeWidget(section)
            self.left_layout.removeWidget(section)
            self.right_layout.removeWidget(section)
        self.root.removeWidget(self.left_scroll)
        self.root.removeWidget(self.right_group)
        while self.right_layout.count():
            self.right_layout.takeAt(0)
        while self.left_layout.count():
            item=self.left_layout.takeAt(0)
            if item.widget():item.widget().setParent(self)
        self.root.setColumnStretch(0,1)
        # 25% menos de anchura para Resultados (antes ~2/3):
        # aproximadamente 50/50, con todo ese ancho recuperado para ajustes.
        self.root.setColumnStretch(1,0 if not expanded else 1)
        for i in range(7):self.root.setRowStretch(i,0)
        self.result_caption.setText(
            'STEMS GENERADOS · PREESCUCHA SELECTIVA' if expanded
            else 'STEMS GENERADOS')
        self.download_row.setVisible(expanded)
        self.state.setVisible(expanded)
        self.capability_card.setMinimumHeight(93 if expanded else 59)
        self.all_btn.setMaximumWidth(115 if expanded else 95)
        # Un ancho real limitado evita que el combobox de descargas
        # se dibuje por encima del botón Instalar en tarjetas estrechas.
        self.download_menu.setMinimumWidth(0)
        self.download_menu.setFixedWidth(280 if expanded else 190)
        self.install_btn.setFixedWidth(80 if expanded else 69)
        self.model.setMinimumWidth(170 if expanded else 125)
        self.model.setMaximumWidth(330 if expanded else 210)
        self.expand.setMaximumWidth(145 if expanded else 120)
        self.preview.play_button.setText('▶')
        self.preview.stop_button.setText('■')
        self.pause_btn.setText('Ⅱ')
        for button in self.transport_buttons:
            button.setFixedSize(46 if expanded else 31,44 if expanded else 36)
        self.preview.slider.setMinimumWidth(95 if expanded else 60)
        self.preview.slider.setMaximumWidth(16777215)
        self.master_vu.setFixedWidth(225 if expanded else 125)
        # LCD de anchura controlada; el espacio libre se destina al seek.
        self.music_display.setFixedWidth(450 if expanded else 185)
        for control in (self.infer_batch,self.chunk_control,self.format_row,
                        self.output_title,self.post_gain,self.highpass,
                        self.output_options,self.cap_title,self.cap_detail,
                        self.audit_btn):
            control.setVisible(expanded)
        self.yaml_view.setVisible(expanded and self._audit_open)
        self.music_display.setVisible(True)
        self.music_note.setVisible(False)
        self.master_peak.setVisible(False)
        self.preview_card.setFixedHeight(79 if expanded else 70)
        self.motor_card.setMinimumHeight(204 if expanded else 105)
        self.motor_card.setMaximumHeight(270 if expanded else 136)
        self.motor_log.setMinimumHeight(92 if expanded else 36)
        self.motor_log.setMaximumHeight(220 if expanded else 67)
        # Compact view keeps the two real bars visible but frees enough
        # vertical space for the transport within the 655px parent module.
        self.motor_stage.setVisible(expanded)
        self.stem_progress_title.setVisible(expanded)
        self.normalize.setVisible(expanded and self.current_key()!='lead')
        if expanded:
            self.root.setContentsMargins(12,8,12,7)
            self.root.addWidget(self.header_card,0,0,1,2)
            self.left_layout.addWidget(self.source_card)
            self.left_layout.addWidget(self.params_card)
            self.left_layout.addWidget(self.actions_card)
            self.left_layout.addStretch(1)
            self.root.addWidget(self.left_scroll,1,0)
            self.root.addWidget(self.results_card,1,1)
            # El hueco inferior es una sola fila que ocupa AMBAS columnas,
            # dividida en actividad y progreso, inmediatamente antes de Play.
            self.root.addWidget(self.motor_card,2,0,1,2)
            self.root.addWidget(self.preview_card,3,0,1,2)
            self.root.setRowStretch(1,1)
            self.left_group.show()
            self.left_scroll.show()
            self.right_group.hide()
            self.results_scroll.setMinimumHeight(190)
            self.header_title.setVisible(True)
            self.source_title.setVisible(True)
            self.params_title.setVisible(True)
            # La ficha extensa está disponible mediante «Ver configuración».
            # No ocupar altura fija de la mesa de trabajo con datos estáticos.
            self.spec_title.setVisible(False)
            self.spec.setVisible(False)
        else:
            self.left_scroll.hide()
            self.left_group.hide()
            self.right_group.hide()
            self.root.setContentsMargins(4,3,4,3)
            self.root.addWidget(self.header_card,0,0,1,2)
            self.root.addWidget(self.source_card,1,0,1,2)
            self.root.addWidget(self.params_card,2,0,1,2)
            self.root.addWidget(self.actions_card,3,0,1,2)
            self.root.addWidget(self.results_card,4,0,1,2)
            self.root.addWidget(self.motor_card,5,0,1,2)
            self.root.addWidget(self.preview_card,6,0,1,2)
            self.root.setRowStretch(4,1)
            self.results_scroll.setMinimumHeight(62)
            self.header_title.setVisible(False)
            self.source_title.setVisible(False)
            self.params_title.setVisible(False)
            self.spec_title.setVisible(False)
            self.spec.setVisible(False)
        for section in sections:
            section.show()
        for button in (self.undo_btn,self.redo_btn,self.reset_btn):
            button.setVisible(expanded)
        self._update_history_buttons()
        self.root.invalidate()

    def _snapshot(self):
        return {'model':self.current_key(),
                'extract':self.cap_mode.currentData() or 'both',
                'overlap':self.overlap.value(),
                'batch':self.batch.value(),'infer_batch':self.infer_batch.value(),
                'chunk_seconds':self.chunk_control.value(),
                'normalize':self.normalize.isChecked(),
                'gain':self.post_gain.value(),
                'highpass':self.highpass.value(),
                'sample_rate':self.out_sample_rate.currentData(),
                'out_fmt':self.out_fmt.currentIndex(),
                'preset':self.preset.currentText()}

    def _settings_changed(self,*_):
        if not self._restoring:self._record_timer.start()

    def _commit_history(self):
        if self._restoring:return
        snap=self._snapshot()
        if self._history_index>=0 and self._history[self._history_index]==snap:return
        del self._history[self._history_index+1:]
        self._history.append(snap)
        if len(self._history)>70:self._history.pop(0)
        self._history_index=len(self._history)-1
        self._update_history_buttons()

    def _update_history_buttons(self):
        if not hasattr(self,'undo_btn'):return
        self.undo_btn.setEnabled(self._history_index>0)
        self.redo_btn.setEnabled(self._history_index<len(self._history)-1)

    def _restore_snapshot(self,snap):
        self._record_timer.stop()
        self._restoring=True
        try:
            self.model.setCurrentIndex(self.model.findData(snap['model']))
            if self._preset_model!=snap['model']:self.refresh()
            index=self.cap_mode.findData(snap.get('extract','both'))
            if index>=0:self.cap_mode.setCurrentIndex(index)
            for name in ('overlap','batch','infer_batch'):
                getattr(self,name).setValue(snap[name])
            self.chunk_control.setValue(snap['chunk_seconds'])
            self.normalize.setChecked(snap['normalize'])
            self.post_gain.setValue(snap.get('gain',0))
            self.highpass.setValue(snap.get('highpass',0))
            self.out_sample_rate.setCurrentIndex(
                max(0,self.out_sample_rate.findData(snap.get('sample_rate',44100))))
            self.out_fmt.setCurrentIndex(snap['out_fmt'])
            ix=self.preset.findText(snap['preset'])
            if ix>=0:self.preset.setCurrentIndex(ix)
        finally:self._restoring=False

    def undo_settings(self):
        self._record_timer.stop()
        self._commit_history()
        if self._history_index>0:
            self._history_index-=1
            self._restore_snapshot(self._history[self._history_index])
            self._update_history_buttons()

    def redo_settings(self):
        if self._history_index<len(self._history)-1:
            self._history_index+=1
            self._restore_snapshot(self._history[self._history_index])
            self._update_history_buttons()

    def reset_settings(self):
        self._record_timer.stop()
        self._commit_history()  # reset también es deshacible
        self._restoring=True
        try:
            self.model.setCurrentIndex(0)
            self._preset_model=None
            self.refresh()
            self.preset.setCurrentIndex(1)
            self.apply_preset()
            self.cap_mode.setCurrentIndex(0)
            self.normalize.setChecked(False)
            self.post_gain.setValue(0)
            self.highpass.setValue(0)
            self.out_sample_rate.setCurrentIndex(0)
            self.out_fmt.setCurrentIndex(0)
        finally:self._restoring=False
        self._commit_history()

    def status_message(self,message):
        self.message.setText(str(message)[:160])
    def current_key(self):return self.model.currentData()

    def _catalog_available(self):
        """Detect paired local Mega53 models without restarting the app."""
        base=HOME/'MVSEP_Mega53_completo'/'v1'
        found={}
        if not base.is_dir():return found
        for weight in sorted(base.glob('bs_mega_53stem_*_mvsep.ckpt')):
            yaml=weight.with_name(weight.stem+'_config.yaml')
            if not (weight.is_file() and weight.stat().st_size>1_000_000
                    and yaml.is_file() and yaml.stat().st_size>100):
                continue
            stem=weight.stem.removeprefix('bs_mega_53stem_').removesuffix('_mvsep')
            key='mega53:'+stem
            found[key]={'title':'Mega53 · '+stem.replace('-',' ').title(),
                        'weight':str(weight.resolve()),'yaml':str(yaml.resolve()),
                        'size':weight.stat().st_size,'stem':stem,
                        'outputs':[stem.replace('-',' ').title(),'Resto']}
        return found

    def _refresh_catalog_models(self):
        available=self._catalog_available()
        self._catalog_models=available
        key=self.current_key()
        blocked=self.model.blockSignals(True)
        try:
            for i in reversed(range(self.model.count())):
                saved=self.model.itemData(i)
                if isinstance(saved,str) and saved.startswith('mega53:') and saved not in available:
                    self.model.removeItem(i)
            for ident,info in available.items():
                MODELS[ident]=info
                if self.model.findData(ident)<0:
                    self.model.addItem(info['title'],ident)
            index=self.model.findData(key)
            if index>=0:self.model.setCurrentIndex(index)
        finally:self.model.blockSignals(blocked)
        self._optional_button_state()
        return len(available)

    def _optional_button_state(self,*_):
        if self.download_menu.currentData()=='mega53_full':
            count=len(getattr(self,'_catalog_models',{}))
            self.install_btn.setText('Abrir (%d)'%count if count>=53 else
                                     'Completar' if count else 'Instalar')
        else:
            self.install_btn.setText('Instalar')

    def _open_catalog_selector(self):
        count=self._refresh_catalog_models()
        if not count:
            QMessageBox.warning(self,'Catálogo Mega53',
                'No hay modelos utilizables: faltan pesos o configuraciones.')
            return False
        from PySide6.QtWidgets import QInputDialog
        names=[MODELS[k]['title'] for k in sorted(self._catalog_models)]
        selected,ok=QInputDialog.getItem(self,'Modelos Mega53',
            'Elige el modelo que quieres abrir (%d disponibles):'%count,
            names,0,False)
        if not ok:return False
        key=next((k for k in self._catalog_models if MODELS[k]['title']==selected),None)
        index=self.model.findData(key)
        if index<0:return False
        self.model.setCurrentIndex(index)
        self.refresh()
        self.status_message('Modelo listo sin reiniciar: '+selected)
        return True

    def model_files(self,key):
        info=MODELS[key]
        return [HOME/info['weight'],HOME/info['yaml']]
    def installed(self,key):
        a,b=self.model_files(key)
        return a.is_file() and a.stat().st_size>=MODELS[key]['size']*.85 and b.is_file() and b.stat().st_size>100

    def _update_capabilities(self,*_):
        key=self.current_key()
        if not key:return
        mode=self.cap_mode.currentData() or 'both'
        two=(mode=='both')
        if key=='electric':
            kind='guitarras eléctricas'
            outputs=('Eléctrica','Resto de la mezcla')
        elif key=='acoustic':
            kind='guitarras acústicas'
            outputs=('Acústica','Resto de la mezcla')
        elif key=='lead':
            kind='guitarras solistas y acompañamientos rítmicos'
            outputs=('Solista','Rítmica')
        else:
            kind=MODELS[key]['stem'].replace('-',' ')
            outputs=(kind.title(),'Resto de la mezcla')
        chosen=(outputs if two else (outputs[0],) if mode=='target' else (outputs[1],))
        n_guitars=(len(chosen) if key=='lead' else int(mode!='other'))
        if isinstance(key,str) and key.startswith('mega53:'):
            summary='%d archivo(s) · Fuente objetivo: %s'%(len(chosen),' + '.join(chosen))
        else:
            summary='%d archivo(s) · %d grupo(s) de guitarra: %s'%(
                len(chosen),n_guitars,' + '.join(chosen))
        self.cap_summary.setText(summary)
        if key=='lead':
            self.cap_detail.setText(
                'Lead: solista. Rhythm: rítmica/posible resto. '
                'No separa guitarristas individuales.')
            self.cap_detail.setToolTip(
                'Distingue solistas y acompañamientos agrupados por función. '
                'Rhythm puede contener señal residual; no separa músicos individuales.')
        else:
            self.cap_detail.setText(
                'Modelo %s: el resto contiene las otras fuentes. '
                'No separa guitarristas individuales.'%kind.capitalize())
            self.cap_detail.setToolTip(
                'Las guitarras de esta categoría se agrupan. El archivo Resto '
                'contiene otras fuentes sonoras y no es una segunda guitarra.')
        self.cap_mode.setToolTip(
            'Elige los archivos a entregar; no cambia el número de guitarristas '
            'que reconoce la red neuronal.')
        if not self._restoring:
            self._settings_changed()
            self._show_planned_stems()

    def _toggle_audit(self):
        self._audit_open=not self._audit_open
        self.yaml_view.setVisible(not self._compact and self._audit_open)
        self.audit_btn.setToolTip(
            'Muestra todo el YAML real del checkpoint. Los parámetros de '
            'arquitectura y entrenamiento no deben editarse.')

    def _set_capability_model(self,key):
        if getattr(self,'_cap_model',None)==key:return
        self._cap_model=key
        self.cap_mode.blockSignals(True)
        self.cap_mode.clear()
        if key=='electric':
            items=[('Eléctrica + resto (2 archivos)','both'),
                   ('Solo eléctrica (1 archivo)','target'),
                   ('Solo resto (1 archivo)','other')]
        elif key=='acoustic':
            items=[('Acústica + resto (2 archivos)','both'),
                   ('Solo acústica (1 archivo)','target'),
                   ('Solo resto (1 archivo)','other')]
        elif key=='lead':
            items=[('Solista + rítmica (2 archivos)','both'),
                   ('Solo solista (1 archivo)','target'),
                   ('Solo rítmica (1 archivo)','other')]
        else:
            title=MODELS[key]['stem'].replace('-',' ').title()
            items=[(title+' + resto (2 archivos)','both'),
                   ('Solo '+title+' (1 archivo)','target'),
                   ('Solo resto (1 archivo)','other')]
        for name,mode in items:self.cap_mode.addItem(name,mode)
        self.cap_mode.blockSignals(False)
        self._update_capabilities()

    def refresh(self,*_):
        key=self.current_key()
        if not key:return
        was_restoring=self._restoring
        self._restoring=True
        try:
            if self._preset_model!=key:
                self._preset_model=key
                self.preset.clear()
                self.preset.addItems(PRESETS_BY_MODEL[key if key in PRESETS_BY_MODEL else 'electric'].keys())
                self.preset.setCurrentIndex(1)
                self._preset_defaults(key)
            self._set_capability_model(key)
            config=HOME/MODELS[key]['yaml']
            try:
                import re
                raw=config.read_text(encoding='utf-8')
                inf=re.search(r'(?ms)^inference:\s*\n(.*?)(?=^[^ #\s][^:]*:|\Z)',raw)
                count=len(re.findall(r'(?m)^  [\w-]+:',inf.group(1))) if inf else 0
                self.yaml_view.setPlainText(raw)
                self.audit_btn.setText(
                    'Ver configuración completa · %d parámetros de inferencia'%count)
            except (OSError,UnicodeError):
                self.yaml_view.setPlainText('No se pudo leer el YAML del modelo.')
                self.audit_btn.setText('Configuración no disponible')
            bs=key!='lead'
            self.normalize.setVisible(bs and not self._compact)
            self.chunk_control.slider.setMaximum(30 if bs else 9)
            self.chunk_control.spin.setMaximum(30 if bs else 9)
            dim='1101' if bs else '256'
            seg=882000 if bs else 132300
            self.spec.setText(
                ('BS-RoFormer' if bs else 'Mel-Band RoFormer')+
                ' · 44.100 Hz · Estéreo · bloque nativo '+
                ('20 s' if bs else '3 s')+' · '+
                ('77,6 MB' if bs else '337 MB')+
                ' · dim_t '+dim+' fijo. Más datos en «Ver configuración».')
            self.state.setText(('Instalado' if self.installed(key) else 'No instalado')
              +' · '+MODELS[key]['title'])
            self.model.setToolTip(self.state.text()+' · '+self.cap_detail.text())
            self._sync_chunk()
        finally:self._restoring=was_restoring
        if not was_restoring:
            self._settings_changed()
            self._show_planned_stems()

    def _preset_defaults(self,key):
        self.overlap.setValue(2)
        self.batch.setValue(3)
        self.infer_batch.setValue(1 if key!='lead' else 2)
        self.chunk_control.setValue(20 if key!='lead' else 3)
        self.normalize.setChecked(False)

    def _sync_chunk(self):
        seconds=self.chunk_control.value()
        samples=int(seconds*44100)
        ix=self.chunk.findData(samples)
        if ix>=0:self.chunk.setCurrentIndex(ix)
        else:
            self.chunk.addItem('%d segundos'%seconds,samples)
            self.chunk.setCurrentIndex(self.chunk.count()-1)

    def _on_audio_drop(self,path):
        """Finder/Resultados: aceptar el archivo real sin iniciar IA automáticamente."""
        file=Path(path).expanduser()
        if not file.is_file() or file.suffix.lower() not in (
                '.wav','.flac','.mp3','.m4a','.ogg','.aiff','.aif',
                '.aac','.opus','.wma'):
            self.status_message('Arrastra un archivo de audio compatible.')
            return
        path=str(file.resolve())
        self.path.setText(path)
        self.sep.on_import_selected(path)

    def choose_audio(self):
        from audio_import_gui import pick_audio
        path,_=QFileDialog.getOpenFileName(self,'Audio para separación de guitarras',
                                            str(Path.home()),'Audio (*.wav *.flac *.mp3 *.m4a *.ogg *.aiff *.aif);;Todos (*)')
        if path:self._on_audio_drop(path)

    def apply_preset(self,*_):
        key=self.current_key()
        if not key or self.preset.currentText() not in PRESETS_BY_MODEL[key if key in PRESETS_BY_MODEL else 'electric']:return
        overlap,threads=PRESETS_BY_MODEL[key if key in PRESETS_BY_MODEL else 'electric'][self.preset.currentText()]
        prior=self._restoring
        self._restoring=True
        try:
            self.overlap.setValue(overlap)
            self.batch.setValue(threads)
            self.infer_batch.setValue(1 if key!='lead' else 2)
            self.chunk_control.setValue(20 if key!='lead' else 3)
            self.normalize.setChecked(False)
        finally:self._restoring=prior
        if not prior:self._settings_changed()
    def install_selected(self):
        key=self.download_menu.currentData()
        if not key or key not in LARGE_MODELS:
            QMessageBox.information(self,'Modelo grande','Selecciona un modelo del catálogo.')
            return
        info=LARGE_MODELS[key]
        HOME.mkdir(parents=True,exist_ok=True)
        if key=='mega53_full' and len(self._catalog_available())>=53:
            self._open_catalog_selector()
            return
        # Comprobación previa a toda descarga o solicitud de autorización.
        free=shutil.disk_usage(HOME).free
        required=int(info['size']*1.20)+1024**3
        if free<required:
            QMessageBox.warning(self,'Espacio insuficiente',
                '%s requiere aprox. %.2f GiB, incluida reserva de trabajo. '
                'Disponibles %.2f GiB. No se inicia la descarga.'%
                (info['title'],required/1024**3,free/1024**3))
            return
        if info['gated']:
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            if QMessageBox.information(self,'Acceso autorizado necesario',
                'Este modelo de SAM Audio exige aceptar la licencia y '
                'obtener acceso autorizado en Hugging Face. También requiere '
                'un motor SAM Audio compatible, preferiblemente con GPU CUDA. '
                'No puede instalarse ni ejecutarse directamente con el motor '
                'RoFormer de StemMIDI. Se abrirá la página oficial de acceso.',
                QMessageBox.Open|QMessageBox.Cancel)==QMessageBox.Open:
                QDesktopServices.openUrl(QUrl(info['url']))
            return
        dest=HOME/'MVSEP_Mega53_completo'
        if dest.is_dir() and len(self._catalog_available())>=53:
            self._open_catalog_selector()
            return
        if QMessageBox.question(self,'Descargar catálogo completo',
            '¿Descargar el catálogo MVSep Mega53 de unos 4,11 GB a %s? '
            'La descarga no sustituye los tres modelos de guitarra instalados.'%dest,
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            return
        self.install_btn.setEnabled(False)
        self.status_message('Descargando catálogo Mega53; comprobado espacio libre.')
        def worker():
            try:
                api='https://huggingface.co/api/models/'+info['repo']+'/tree/main/v1?recursive=true'
                with urlopen(Request(api,headers={'User-Agent':'StemMIDI-Studio/1.1'}),
                             timeout=45) as response:
                    catalog=json.load(response)
                entries=[x for x in catalog if x.get('type')=='file' and
                         x.get('path','').endswith(('.ckpt','.yaml')) and
                         x.get('path','').startswith('v1/')]
                if not entries:
                    raise RuntimeError('El repositorio no contiene el catálogo esperado.')
                # Recalcular espacio con la cantidad exacta publicada antes de transferir.
                remaining=sum(int(x.get('size',0)) for x in entries)
                if remaining>0 and shutil.disk_usage(HOME).free<remaining+1024**3:
                    raise OSError('Espacio insuficiente para el catálogo real.')
                for x in entries:
                    relative=x['path']
                    dst=dest/relative
                    dst.parent.mkdir(parents=True,exist_ok=True)
                    size=int(x.get('size',0))
                    if dst.is_file() and size>0 and dst.stat().st_size==size:
                        continue
                    url='https://huggingface.co/'+info['repo']+'/resolve/main/'+relative+'?download=true'
                    temp=dst.with_suffix(dst.suffix+'.part')
                    req=Request(url,headers={'User-Agent':'StemMIDI-Studio/1.1'})
                    with urlopen(req,timeout=60) as response,temp.open('wb') as out:
                        while True:
                            block=response.read(1024*1024)
                            if not block:break
                            out.write(block)
                    if size>0 and temp.stat().st_size!=size:
                        raise IOError('Descarga incompleta: '+relative)
                    os.replace(temp,dst)
                self.events.downloaded.emit(key,'')
            except Exception as exc:
                self.events.downloaded.emit(key,str(exc))
        threading.Thread(target=worker,daemon=True).start()
    def _register(self,key):
        from external_model_import import MANIFEST,records
        info=MODELS[key]
        old=records()
        filename=info['weight']
        entry={'filename':filename,'files':[filename,info['yaml']],'family':'MDXC',
               'config':info['yaml'],'role':'general','stems':[info['stem'],'instrumental'],
               'voice_type':None,'display':info['title'],'catalog_known':False}
        old[filename]=entry
        temp=MANIFEST.with_suffix('.tmp')
        temp.write_text(json.dumps(old,ensure_ascii=False,indent=2),encoding='utf8')
        os.replace(temp,MANIFEST)
    def _download_finished(self,key,error):
        self.install_btn.setEnabled(True);self._refresh_catalog_models();self.refresh()
        if error:
            QMessageBox.warning(self,'Instalación fallida',error)
            self.status_message('No instalado: '+error)
        else:
            self.status_message('Catálogo descargado: '+LARGE_MODELS[key]['title'])
            if key=='mega53_full':self._open_catalog_selector()
    def _show_planned_stems(self):
        """Show the requested output bars BEFORE starting, even at 0%."""
        if self.process is not None and self.process.state()!=QProcess.NotRunning:
            return
        key=self.current_key()
        if not key or key not in MODELS:
            return
        mode=self.cap_mode.currentData() or 'both'
        signature=(key,mode)
        if getattr(self,'_planned_stems_signature',None)==signature:
            return
        self._planned_stems_signature=signature
        self._init_motor_progress(MODELS[key],mode,starting=False)

    def _init_motor_progress(self,info,mode,starting=True):
        """Show the selected files; percentages require real engine events."""
        while self.stem_progress_layout.count():
            item=self.stem_progress_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._stem_progress_rows=[]
        outputs=list(info['outputs'])
        if mode=='target':outputs=outputs[:1]
        elif mode=='other':outputs=outputs[1:]
        for label in outputs:
            line=QWidget(self.stem_progress_container)
            row=QHBoxLayout(line)
            row.setContentsMargins(0,0,0,0);row.setSpacing(5)
            name=QLabel(str(label))
            name.setMinimumWidth(85)
            name.setMaximumWidth(154)
            bar=QProgressBar()
            bar.setRange(0,100)
            bar.setValue(0)
            bar.setFormat('0% · aún no se escribe')
            bar.setMaximumHeight(17)
            bar.setTextVisible(True)
            status=QLabel('Pendiente')
            status.setMinimumWidth(88)
            status.setMaximumWidth(150)
            row.addWidget(name)
            row.addWidget(bar,1)
            row.addWidget(status)
            self.stem_progress_layout.addWidget(line)
            self._stem_progress_rows.append((label,bar,status))
        # NUNCA se activa el modo indeterminado (0,0). Qt mostraba
        # una franja que viajaba de izquierda a derecha sin medir trabajo.
        self.progress.setRange(0,100)
        self.progress.setValue(0)
        self.progress.setFormat('0% · sin trabajo confirmado')
        self._processed_chunks=0
        self._total_chunks=0
        self._verified_stems=set()
        self._stdout_tail=''
        self._prepared_fraction=0.
        self._file_work={}
        self._progress_error=None
        self._planned_output_count=(
            2 if self.cap_mode.currentData() in ('both','other') else 1)
        self.motor_stage.setText(
            'Preparando audio y cargando el modelo' if starting
            else 'Listo: %d archivo(s) previstos, aún sin procesar' %
                 len(self._stem_progress_rows))
        if starting:
            self.motor_log.clear()

    def _stem_index(self,name):
        """Solo los stems solicitados tienen barra; el resto es interno."""
        lower=name.casefold()
        residual=('_resto' in lower or '_rhythm' in lower
                  or '_instrumental' in lower)
        mode=self.cap_mode.currentData() or 'both'
        if mode=='target' and residual:return None
        if mode=='other' and not residual:return None
        if mode=='both':
            index=1 if residual else 0
        else:
            index=0
        return index if index<len(self._stem_progress_rows) else None

    def _update_measured_total(self):
        """Porcentaje de unidades físicas completadas, nunca tiempo estimado.

        Una unidad es la decodificación verificada de la fuente,
        un bloque de inferencia Torch o un pase de escritura de un stem.
        La operación global sólo llega al 100% al verificar los archivos.
        """
        if not self._total_chunks:
            # Aún se desconoce el trabajo de la IA. No fingir porcentaje.
            self.progress.setRange(0,100)
            self.progress.setValue(0)
            self.progress.setFormat('0% · esperando total de bloques IA')
            return
        total=1+self._total_chunks+self._planned_output_count
        done=self._prepared_fraction+min(self._processed_chunks,self._total_chunks)
        done+=sum(self._file_work.values())
        percent=min(99,max(0,int(100*done/max(1,total))))
        self.progress.setRange(0,100)
        self.progress.setValue(percent)
        self.progress.setFormat(
            f'{percent}% medido · IA {self._processed_chunks}/{self._total_chunks}'
            f' · stems {len(self._verified_stems)}/{len(self._stem_progress_rows)}')

    def _motor_event(self,line):
        """Leer exclusivamente muestras, chunks y archivos CONFIRMADOS."""
        parts=line.strip().split('|')
        if len(parts)<3 or parts[0]!='STEMMIDI_GUITAR_PROGRESS':
            return False
        kind=parts[1]
        if kind=='stage':
            stage=parts[2]
            descriptions={
                'preparacion':'Decodificando entrada; esperando datos FFmpeg',
                'escritura':'Inferencia finalizada; generando archivos',
                'sin_contadores_ia':'El motor no publica bloques; porcentaje IA desconocido',
            }
            self.motor_stage.setText(descriptions.get(stage,stage))
            return True

        if kind=='prep' and len(parts)>=4:
            try:
                done,total=int(parts[2]),int(parts[3])
            except ValueError:
                return True
            if total<=0 or done<0 or done>total:return True
            self._prepared_fraction=max(self._prepared_fraction,done/total)
            if not self._total_chunks:
                self.motor_stage.setText(
                    f'Preparación real: {100*done//total}% '
                    f'· {done/1000:.1f}/{total/1000:.1f} s decodificados')
            self._update_measured_total()
            return True

        if kind=='plan':
            try:total=int(parts[2])
            except ValueError:return True
            if total<=0:return True
            self._total_chunks=total
            self.motor_stage.setText(f'Inferencia IA: 0 de {total} bloques reales')
            self._update_measured_total()
            return True

        if kind=='chunk' and len(parts)>=4:
            try:
                completed,total=int(parts[2]),int(parts[3])
            except ValueError:return True
            if total<1 or completed<0 or completed>total:return True
            self._total_chunks=total
            self._processed_chunks=max(self._processed_chunks,completed)
            self.motor_stage.setText(
                f'Inferencia real: {completed}/{total} bloques IA finalizados')
            # No subir los stems: todavía NO se ha escrito ni una muestra.
            self._update_measured_total()
            return True

        if kind=='write' and len(parts)>=7:
            name=parts[2]
            try:
                done,total,pass_no,passes=map(int,parts[3:7])
            except ValueError:return True
            if total<1 or done<0 or done>total:
                return True
            if passes<1 or not 1<=pass_no<=passes:return True
            progress=min(1.,max(0.,(pass_no-1+done/total)/passes))
            # Preservar el máximo físico alcanzado en pasadas anteriores.
            key=Path(name).stem
            self._file_work[key]=max(self._file_work.get(key,0.),progress)
            index=self._stem_index(name)
            if index is not None:
                _,bar,status=self._stem_progress_rows[index]
                if status.text()!='Verificado':
                    measured=min(99,int(progress*100))
                    bar.setRange(0,100)
                    bar.setValue(max(bar.value(),measured))
                    bar.setFormat(f'{bar.value()}% · audio escrito')
                    status.setText(f'Escribiendo {pass_no}/{passes}')
            self.motor_stage.setText('Escritura de audio: '+name)
            self._update_measured_total()
            return True

        if kind=='file':
            name=parts[2]
            produced=getattr(self,'output_dir',None)
            file=(produced/name if produced is not None else None)
            if file is None or not file.is_file() or file.stat().st_size<1024:
                self.motor_log.appendPlainText('No verificado: '+name)
                return True
            self._verified_stems.add(name)
            self._file_work[Path(name).stem]=1.
            index=self._stem_index(name)
            if index is not None:
                _,bar,status=self._stem_progress_rows[index]
                bar.setRange(0,100)
                bar.setValue(100)
                bar.setFormat('100% · archivo comprobado')
                status.setText('Verificado')
            self._update_measured_total()
            self.motor_log.appendPlainText('Stem comprobado: '+name)
            return True
        return True

    def _freeze_progress(self,code,message):
        """En error, NUNCA se deja una barra animada ni un falso 100%."""
        self._progress_error=code
        for _,bar,status in self._stem_progress_rows:
            bar.setRange(0,100)
            if status.text()!='Verificado':
                status.setText('No terminado')
                bar.setFormat(f'{bar.value()}% real · interrumpido')
        self.progress.setRange(0,100)
        self.progress.setFormat(
            f'{self.progress.value()}% confirmado · {message}')

    def _motor_line(self,line):
        line=line.strip()
        if not line:return
        if self._motor_event(line):return
        # TQDM uses CR updates; display the latest actual message.
        self.motor_log.appendPlainText(line[-350:])
        self.status_message(line[-160:])

    def start(self):
        key=self.current_key();info=MODELS[key]
        path=Path(self.path.text().strip()).expanduser()
        if not path.is_file():
            QMessageBox.warning(self,'Fuente','Selecciona primero un archivo de audio.');return
        if not self.installed(key):
            QMessageBox.warning(self,'Modelo no instalado','Instala primero '+info['title']);return
        from studio_paths import ia_python
        PYTHON=ia_python(__file__)
        script=worker_script(__file__,'guitar_model_runner.py')
        bundled=resource_root(__file__)/'guitar_runtime'
        default_runtime=(bundled if bundled.is_dir() else
            Path.home()/'Library/Application Support/StemMIDI Studio/guitar_runtime')
        runtime=Path(os.environ.get('STEMMIDI_GUITAR_RUNTIME',str(default_runtime)))
        arch=('melband-roformer-infer' if key=='lead' else 'bs-roformer-infer')
        if not PYTHON.is_file() or not script.is_file() or not (runtime/arch/'src').is_dir():
            QMessageBox.warning(self,'Motor ausente','Falta el motor específico RoFormer local.');return
        if self.sep.busy:
            QMessageBox.warning(self,'Separador ocupado','Termina la separación general antes de empezar otra.');return
        out=ROOT/'pistas_separadas'/'guitarras'
        out.mkdir(parents=True,exist_ok=True)
        import datetime
        self.output_dir=out/(path.stem[:55]+'_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
        self.output_dir.mkdir()
        self._process_log=[]
        self._init_motor_progress(info,self.cap_mode.currentData() or 'both')
        self.motor_log.appendPlainText('Modelo: '+info['title'])
        self.motor_log.appendPlainText('Fuente: '+path.name)
        command=[str(PYTHON),'-B',str(script),'--key',('electric' if key.startswith('mega53:') else key),
             '--model_path',str(HOME/info['weight']),
             '--config_path',str(HOME/info['yaml']),
             '--input',str(path),'--output_dir',str(self.output_dir),
             '--overlap',str(self.overlap.value()),'--batch',str(self.infer_batch.value()),
             '--chunk',str(self.chunk_control.value()*44100),
             '--format','flac' if self.out_fmt.currentIndex()==1 else 'wav',
             '--normalize','1' if self.normalize.isChecked() else '0',
             '--gain-db',str(self.post_gain.value()),
             '--highpass',str(self.highpass.value()),
             '--sample-rate',str(self.out_sample_rate.currentData()),
             '--extract',str(self.cap_mode.currentData() or 'both')]
        self.process=QProcess(self)
        env=QProcessEnvironment.systemEnvironment()
        env.insert('OMP_NUM_THREADS',str(self.batch.value()))
        env.insert('PYTHONUNBUFFERED','1')
        env.insert('STEMMIDI_GUITAR_RUNTIME',str(runtime))
        env.insert('STEMMIDI_FFMPEG',self._ffmpeg())
        self.process.setProcessEnvironment(env)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.finished)
        self._stop_requested=False
        self.run.setEnabled(False);self.cancel.setEnabled(True)
        self.status_message('Separando '+info['title']+'…')
        self.process.start(command[0],command[1:])
    def read_output(self):
        if self.process is None:return
        output=bytes(self.process.readAllStandardOutput()).decode('utf8','replace')
        if not output:return
        self._process_log.extend(output.replace('\r','\n').splitlines())
        self._process_log=self._process_log[-400:]
        if getattr(self,'output_dir',None) is not None:
            with (self.output_dir/'registro_guitarras.log').open('a',encoding='utf8') as log:
                log.write(output)
        # Also mirror raw logs to the original activity module.
        registro=self.sep.activity_info.get('log')
        if registro is not None and hasattr(registro,'appendPlainText'):
            registro.appendPlainText(output.rstrip())
        content=self._stdout_tail+output.replace('\r','\n')
        parts=content.split('\n')
        self._stdout_tail=parts.pop()
        for line in parts:self._motor_line(line)
    def stop(self):
        if self.process is not None and self.process.state()!=QProcess.NotRunning:
            self._stop_requested=True
            self.process.kill();self.status_message('Proceso cancelado.')
    def finished(self,code,status):
        self.read_output()
        if self._stdout_tail:
            self._motor_line(self._stdout_tail)
            self._stdout_tail=''
        self.run.setEnabled(True);self.cancel.setEnabled(False)
        if code or status==QProcess.CrashExit:
            last=self._process_log[-1] if self._process_log else 'Consultar registro del motor.'
            label=('Cancelado' if getattr(self,'_stop_requested',False) else 'Fallido')
            self._freeze_progress(code,label.lower())
            self.motor_stage.setText('%s · código %d'%(label,code))
            self.motor_log.appendPlainText('Error %s: %s'%(code,last))
            self.status_message('Error %s: %s'%(code,last))
            return
        files=sorted(p for p in self.output_dir.iterdir()
                     if p.is_file() and p.suffix.lower() in ('.wav','.flac','.mp3')
                     and p.stat().st_size>=1024)
        expected=len(self._stem_progress_rows)
        if len(files)!=expected:
            message='Se esperaban %d stems, pero hay %d verificados.'%(expected,len(files))
            self._freeze_progress(0,'archivos incompletos')
            self.motor_stage.setText('Separación incompleta · '+message)
            self.motor_log.appendPlainText(message)
            self.status_message(message)
            if files:self.set_outputs(files)
            return
        for item in files:
            if item.name not in self._verified_stems:
                self._motor_event('STEMMIDI_GUITAR_PROGRESS|file|'+item.name)
        self.progress.setRange(0,100)
        self.progress.setValue(100)
        self.progress.setFormat('100%% · %d archivos verificados'%len(files))
        self.motor_stage.setText('Finalizado: %d stems comprobados'%len(files))
        self.motor_log.appendPlainText('Completado · %d archivos de audio verificados.'%len(files))
        self.set_outputs(files)
        self.status_message('%d pistas generadas en %s'%(len(files),self.output_dir))
    def set_outputs(self,files):
        self.preview.stop()
        self.preview_generation+=1
        while self.result_layout.count():
            item=self.result_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.rows=[];self.outputs=list(files);self.meter_data={}
        self._music_results.clear()
        self._music_pending.clear()
        self.result_count.setText('%d pistas'%len(files))
        if not files:
            self.result_layout.addWidget(QLabel('Sin resultados de guitarra.'))
        for path in files:
            bar=QFrame(self.results)
            bar.setObjectName('guitarStemRow')
            bar.setMinimumHeight(77)
            bar.setStyleSheet('QFrame#guitarStemRow {'
                'background:#092442;border:1px solid #174c79;border-radius:5px;}')
            line=QHBoxLayout(bar);line.setContentsMargins(10,5,10,5);line.setSpacing(12)
            check=QCheckBox(path.stem);check.setChecked(True);check.setToolTip(str(path))
            check.setMinimumHeight(28)
            check.toggled.connect(self.on_preview_selection_changed)
            meter=StereoMeter(bar)
            meter.setMinimumHeight(58)
            meter.setMaximumHeight(65)
            meter.setMinimumWidth(170)
            meter.setMaximumWidth(300)
            meter.setToolTip('Vúmetro de picos estéreo L/R en tiempo real; solo pista marcada')
            line.addWidget(check,3);line.addWidget(meter,2)
            self.result_layout.addWidget(bar)
            self.rows.append((bar,check,meter))
        self.result_layout.addStretch(1)
        self.analyze_meters(files)
        self._analyze_music_files(files)
        self.prepare_preview()
    def marked(self):
        return [path for path,(_,check,_) in zip(self.outputs,self.rows) if check.isChecked()]
    def mark_all(self):
        if not self.rows:return
        value=not all(check.isChecked() for _,check,_ in self.rows)
        for _,check,_ in self.rows:
            was_blocked=check.blockSignals(True)
            check.setChecked(value)
            check.blockSignals(was_blocked)
        self.prepare_preview(preserve_transport=True)
    def remove_marked(self):
        files=self.marked()
        if not files:return
        if QMessageBox.warning(self,'Confirmar eliminación',
           'Eliminar definitivamente %d archivo(s) generado(s)?'%len(files),
           QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        errors=[]
        for path in files:
            try:path.unlink()
            except OSError as exc:errors.append(str(exc))
        self.set_outputs([p for p in self.outputs if p.is_file()])
        if errors:QMessageBox.warning(self,'No se pudieron borrar todos','\n'.join(errors))
    def save_marked(self):
        files=self.marked()
        if not files:
            QMessageBox.information(self,'Resultados','Selecciona al menos un stem.');return
        workspace=self.host.workbench
        if not workspace.prepare_task('separaciones'):return
        storage=workspace.separation_storage
        try:
            stage=storage.processing_folder
            for path in files:
                shutil.copy2(path,stage/path.name)
            storage.set_separation(stage)
            storage.save_paths(workspace.sep_results.save_directory,
                               [stage/path.name for path in files])
        except (OSError,ValueError) as exc:
            QMessageBox.warning(self,'Error guardando resultados',str(exc));return
        workspace.sep_results.populate()
        workspace.open_saved_library('separaciones')
        self.status_message('%d pistas guardadas y enviadas a Resultados.'%len(files))

    def _ffmpeg(self):
        from console_audio_engine import ffmpeg_executable
        executable=ffmpeg_executable()
        # El ffmpeg integrado tiene prioridad: nunca depender de Homebrew.
        candidates=[
            os.environ.get('STEMMIDI_FFMPEG'),
            str(resource_root(__file__)/'vendor/native/bin/ffmpeg'),
            executable,
            str(Path(__file__).resolve().parents[3]/'StemMIDI_macOS_1.1.0/native/bin/ffmpeg'),
        ]
        for candidate in candidates:
            if candidate and ((Path(candidate).is_file() and os.access(candidate,os.X_OK))
                              or shutil.which(candidate)):
                return str(candidate)
        return executable

    def analyze_meters(self,files):
        ffmpeg=self._ffmpeg()
        def worker():
            import numpy as np
            for path in files:
                if not path.is_file():continue
                process=None
                try:
                    from audio_import import probe_audio
                    info=probe_audio(path);block=max(1,round(info["rate"]/10))*8
                    cmd=[ffmpeg,'-nostdin','-hide_banner','-loglevel','error',
                         '-i',str(path),'-map','0:a:0','-ac','2']
                    if info["channels"]==1:cmd+=["-af","pan=stereo|c0=c0|c1=c0"]
                    cmd+=['-f','f32le','pipe:1']
                    process=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                    peaks=[]
                    while True:
                        raw=process.stdout.read(block)
                        if not raw:break
                        floats=np.frombuffer(raw,dtype='<f4')
                        stereo=floats[:(len(floats)//2)*2].reshape(-1,2)
                        if stereo.size:
                            maxima=np.max(np.abs(stereo),axis=0)
                            peaks.append((float(maxima[0]),float(maxima[1])))
                    if process.wait(timeout=15)!=0:
                        raise RuntimeError('FFmpeg no pudo medir este stem')
                    self.events.analyzed.emit((str(path),peaks))
                except (OSError,ValueError,subprocess.SubprocessError,RuntimeError) as exc:
                    self.events.progress.emit('Medición estéreo no disponible: '+str(exc))
                finally:
                    if process is not None and process.poll() is None:process.kill()
        threading.Thread(target=worker,daemon=True).start()

    def _analyzed(self,data):
        path,values=data
        if Path(path) in self.outputs or (self.preview_mix is not None and str(self.preview_mix)==path):
            self.meter_data[path]=values

    def on_preview_selection_changed(self,*_):
        """Cambiar Mute/Solo sin detener el transporte ni perder la posición."""
        self.prepare_preview(preserve_transport=True)

    def _activate_preview_source(self,path,preserve_transport=False):
        """Cambiar el audio en la posición actual; reanudar automáticamente."""
        path=Path(path)
        was_playing=bool(preserve_transport and self.playing)
        was_paused=bool(preserve_transport and self.preview._paused)
        position=(max(0,int(self.preview._position()))
                  if preserve_transport and self.preview._prepared is not None else 0)
        self.preview_mix=path
        if (self.preview._prepared is not None
                and Path(self.preview._prepared).resolve()==path.resolve()):
            return
        if not self.preview.load(str(path)):
            return
        if was_playing:
            self.preview._start_audio(position)
        elif was_paused:
            self.preview._set_clock(position)
        self._refresh_music_display()

    def prepare_preview(self,*_,preserve_transport=False):
        files=self.marked()
        # La mezcla nueva se renderiza mientras sigue sonando la anterior.
        # Solo al terminar se conmuta, sin requerir pulsar Play otra vez.
        self.preview_active=list(files)
        self._refresh_music_display()
        self.preview_generation+=1
        generation=self.preview_generation
        if not files:
            self.preview.stop()
            self.playing=False
            self.preview.clear()
            self.status_message('Marca al menos una pista para preescuchar.')
            return
        if len(files)==1:
            self._activate_preview_source(files[0],preserve_transport)
            return
        self.status_message('Preparando mezcla temporal de los stems marcados…')
        ffmpeg=self._ffmpeg()
        dest=ROOT/'previsualizaciones_temporales'
        dest.mkdir(parents=True,exist_ok=True)
        output=dest/('guitarras_preescucha_'+str(generation)+'.flac')
        def worker():
            try:
                command=[ffmpeg,'-nostdin','-hide_banner','-loglevel','error','-y']
                for f in files:command+=['-i',str(f)]
                inputs=''.join('[%d:a]'%i for i in range(len(files)))
                command+=['-filter_complex',inputs+
                   'amix=inputs=%d:duration=longest:normalize=0,alimiter=limit=0.95:attack=5:release=60:level=false:latency=true[a]'%len(files),
                   '-map','[a]','-c:a','flac',str(output)]
                subprocess.run(command,stdout=subprocess.PIPE,
                   stderr=subprocess.PIPE,timeout=240,check=True)
                self.events.preview_ready.emit(generation,str(output),'')
            except (OSError,subprocess.SubprocessError) as exc:
                self.events.preview_ready.emit(generation,'',str(exc))
        threading.Thread(target=worker,daemon=True).start()

    def _preview_ready(self,generation,path,error):
        if generation!=self.preview_generation:return
        if error:
            self.status_message('No se pudo preparar la preescucha: '+error)
            return
        # Mientras FFmpeg preparaba la mezcla no se interrumpió el audio
        # anterior. Conmutar ahora al mismo instante de la canción.
        self._activate_preview_source(path,True)
        self.analyze_meters([self.preview_mix])
        self._analyze_music_files([self.preview_mix])
        self._refresh_music_display()
        self.status_message('Preescucha preparada: %d stems marcados.'%len(self.preview_active))

    @staticmethod
    def _dbfs(value):
        import math
        return 20*math.log10(max(float(value),1e-9))

    def _transport_play(self):
        """Reproducir o reanudar; el botón Play nunca pausa."""
        if self.preview._prepared is None:
            return
        if not self.playing:
            self.preview.play_pause()
        self.preview.play_button.setText('▶')

    def _pause_resume(self):
        """Pausa/reanuda manteniendo la posición, sin crear un segundo Play."""
        if self.preview._prepared is None:
            return
        if self.playing or self.preview._paused:
            self.preview.play_pause()
        self.preview.play_button.setText('▶')

    def _playing_changed(self,playing):
        self.playing=bool(playing)
        self.preview.play_button.setText('▶')
        self.preview.stop_button.setText('■')
        self.pause_btn.setText('▶' if self.preview._paused else 'Ⅱ')
        self.pause_btn.setToolTip(
            'Continuar' if self.preview._paused else 'Pausar')

    def update_meters(self):
        # El tema adaptativo de la aplicación vuelve a limitar a 230 px
        # el slider del reproductor oculto. Restablecer el ancho flexible
        # del seek visible preserva la distribución compacta y ampliada.
        if self.preview.slider.maximumWidth()<1000:
            self.preview.slider.setMaximumWidth(10000)
        # El botón Pausa no debe parecer disponible hasta que haya señal.
        pause_ready=bool(self.preview._prepared is not None and
                         (self.playing or self.preview._paused))
        if self.pause_btn.isEnabled()!=pause_ready:
            self.pause_btn.setEnabled(pause_ready)
        position_ms=max(0,int(self.preview._current_ms))
        self.music_values['POSICIÓN'].setText(
            '%02d:%02d.%01d'%(
                position_ms//60000,(position_ms//1000)%60,
                (position_ms//100)%10))
        if not self.playing:
            for _,_,meter in self.rows:
                meter.set_levels(0,0,0,0)
            self.master_vu.set_levels(0,0)
            self.master_peak.setText('Picos L/R: -∞ / -∞ dBFS')
            return
        position=max(0,int(self.preview._current_ms)//100)
        for file,(_,check,meter) in zip(self.outputs,self.rows):
            levels=self.meter_data.get(str(file),())
            l,r=(levels[position] if check.isChecked() and position<len(levels) else (0.,0.))
            gain=self.preview.volume.value()/100.
            l*=gain;r*=gain
            meter.set_levels(l,r,l,r)
        mixed=self.meter_data.get(str(self.preview_mix),()) if self.preview_mix else ()
        left,right=mixed[position] if position<len(mixed) else (0.,0.)
        gain=self.preview.volume.value()/100.
        left*=gain;right*=gain
        self.master_vu.set_levels(left,right)
        self.master_peak.setText('Picos L/R: %.1f / %.1f dBFS'%
            (self._dbfs(left),self._dbfs(right)) if max(left,right)>1e-5
             else 'Picos L/R: -∞ / -∞ dBFS')
        self.master_vu.setToolTip(self.master_peak.text())

    def _analyze_music_files(self,files):
        exe=ia_python(__file__)
        script=worker_script(__file__,'guitar_music_analysis.py')
        if not exe.is_file() or not script.is_file():
            self.music_note.setText('Analizador musical no disponible')
            return
        for path in files:
            path=Path(path).resolve()
            key=str(path)
            if key in self._music_pending or key in self._music_results:continue
            self._music_pending.add(key)
            def analyze(target=path):
                try:
                    cmd=[str(exe),'-B',str(script),str(target),
                         '--ffmpeg',self._ffmpeg()]
                    out=subprocess.run(cmd,stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,check=True,timeout=220)
                    data=json.loads(out.stdout.decode('utf8','replace').strip().splitlines()[-1])
                    if not isinstance(data,dict):
                        raise ValueError('Formato del analizador inesperado')
                    data['path']=str(target)
                except (OSError,ValueError,IndexError,subprocess.SubprocessError) as exc:
                    data={'path':str(target),'tonality':None,'chords':None,
                          'bpm':None,'meter':None,'duration':None,'note':str(exc)[:120]}
                self.events.music_ready.emit(data)
            threading.Thread(target=analyze,daemon=True).start()

    def _music_ready(self,data):
        path=data.get('path')
        if not path:return
        self._music_pending.discard(path)
        self._music_results[path]=data
        self._refresh_music_display()

    @staticmethod
    def _format_time(seconds):
        if seconds is None:return '—'
        seconds=max(0,int(round(float(seconds))))
        return '%02d:%02d:%02d'%(seconds//3600,(seconds//60)%60,seconds%60)

    def _refresh_music_display(self):
        selection=self.marked()
        chosen=(selection[0] if len(selection)==1 else
                self.preview_mix if len(selection)>1 else None)
        data=self._music_results.get(str(Path(chosen).resolve())) if chosen else None
        if not selection:
            self.music_note.setText('Marca uno o varios stems para analizar su música')
        elif data is None:
            self.music_note.setText('Analizando música localmente…' if
                chosen is not None and str(Path(chosen).resolve()) in self._music_pending
                else 'Preparando el análisis musical…')
        else:
            self.music_note.setText(data.get('note') or 'Datos musicales estimados')
        fields={
            'TONALIDAD':data.get('tonality') if data else None,
            'ACORDES':str(data['chords']) if data and data.get('chords') is not None else None,
            'BPM':str(data['bpm']) if data and data.get('bpm') is not None else None,
            'COMPÁS':data.get('meter') if data else None,
            'DURACIÓN':self._format_time(data.get('duration')) if data else '—'}
        for label,value in fields.items():
            self.music_values[label].setText(
                str(value) if value is not None else '—')
        self.music_display.setToolTip(self.music_note.text())

    def _fold_embedded(self):
        if self._fullscreen is not None:
            self._fullscreen.close()
            return
        self._collapsed=not self._collapsed
        cards=(self.source_card,self.params_card,self.actions_card,
               self.results_card,self.motor_card,self.preview_card)
        for card in cards:card.setVisible(not self._collapsed)
        self.expand.setText('Abrir guitarras' if self._collapsed else 'Ampliar / Maximizar')
        self.sep._final_reflow()

    def _close_or_fold(self):
        if self._fullscreen is not None:self._fullscreen.close()
        else:self._fold_embedded()

    def _minimize_or_restore(self):
        if self._fullscreen is not None:self._fullscreen.showMinimized()
        else:self._fold_embedded()

    def toggle_fullscreen(self):
        if self._fullscreen is not None:
            self._fullscreen.close()
            return
        if self._collapsed:
            self._fold_embedded()
        # Standard titled macOS window: close (red), minimize (yellow), zoom (green).
        flags=(Qt.Window|Qt.WindowTitleHint|Qt.WindowSystemMenuHint|
               Qt.WindowMinimizeButtonHint|Qt.WindowMaximizeButtonHint|
               Qt.WindowCloseButtonHint)
        dialog=GuitarStudioWindow(self.host,flags)
        dialog.setWindowTitle('StemMIDI Studio · Separación profesional de guitarras')
        dialog.setAttribute(Qt.WA_DeleteOnClose,False)
        dialog.setMinimumSize(870,610)
        layout=QVBoxLayout(dialog);layout.setContentsMargins(2,2,2,2)
        self.host_card.body.removeWidget(self)
        self.setParent(dialog)
        layout.addWidget(self)
        self._fullscreen=dialog
        # Prevent QPushButton.autoDefault from treating Return as a click.
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        self.expand.setText('Volver al módulo')
        self._collapsed=False
        self._apply_arrangement(True)
        dialog.finished.connect(self._restore)
        dialog.showMaximized()

    def _restore(self,*_):
        dialog=self._fullscreen
        if dialog is None:return
        self._fullscreen=None
        layout=dialog.layout()
        if layout is not None:layout.removeWidget(self)
        self.setParent(self.host_card)
        self.host_card.body.addWidget(self,1)
        self._apply_arrangement(False)
        self.expand.setText('Ampliar / Maximizar')
        self.show()
        dialog.deleteLater()
        QTimer.singleShot(0,self.sep._final_reflow)

def install(main):
    sep=main.workbench.separator
    entry,selection,preview,activity=sep._dashboard_main_cards
    # Los controles son los ORIGINALES: ninguna casilla pierde su señal.
    from PySide6.QtWidgets import QSizePolicy
    grid=sep._selection_grid
    holder=grid.parentWidget()
    selection.body.removeWidget(holder)
    holder.setParent(sep._setup_frame)
    setup=sep._setup_frame.layout()
    # Calidad/Formato ocupaban toda la fila y tapaban las nuevas casillas.
    for w in (sep.quality,sep.export_fmt,sep.dest_edit):
        setup.removeWidget(w)
    labels={w.text():w for w in sep._setup_frame.findChildren(QLabel)}
    for title,reduced in (('Tipo de separación','Tipo'),('Archivo de audio','Audio')):
        if title in labels:
            labels[title].setToolTip(title)
            labels[title].setText(reduced)
    if 'Destino' in labels:
        setup.removeWidget(labels['Destino'])
    folder=next((w for w in sep._setup_frame.findChildren(QPushButton)
                 if w.text().startswith('Carpeta')),None)
    if folder:setup.removeWidget(folder)
    setup.addWidget(sep.quality,2,1,1,2)
    setup.addWidget(sep.export_fmt,3,1,1,2)
    setup.addWidget(holder,2,3,3,2)
    holder.setMinimumWidth(120)
    holder.setMaximumWidth(147)
    for lbl in holder.findChildren(QLabel):
        if lbl.text()=='INSTRUMENTOS':lbl.setText('Pistas')
    grid.setHorizontalSpacing(3)
    grid.setVerticalSpacing(2)
    for w in sep.stem_checks.values():
        w.setMinimumWidth(0)
        w.setMaximumWidth(100)
    if 'Destino' in labels:
        setup.addWidget(labels['Destino'],5,0)
    setup.addWidget(sep.dest_edit,5,1,1,3)
    if folder:
        folder.setMaximumWidth(72)
        setup.addWidget(folder,5,4)
    selection.body.removeWidget(sep.stem_parameters_btn)
    sep.stem_parameters_btn.setParent(sep._setup_frame)
    sep.stem_parameters_btn.setMaximumHeight(27)
    setup.addWidget(sep.stem_parameters_btn,6,1,1,4)
    selection.body.removeWidget(sep.stem_note)
    sep.stem_note.hide()
    holder.setToolTip('Marca los instrumentos que quieras extraer con el separador general.')
    sep.source_preview.set_compact(True)
    for label in sep.findChildren(QLabel):
        if label.text()=='SEPARACIÓN DE PISTAS' or label.text().startswith(
            'Extrae instrumentos de una mezcla grabada.'):
            label.hide()
    # El contenedor de origen puede ser QScrollArea sin layout propio.
    first=sep.layout().itemAt(0).widget()
    sep_root=first.layout() if first is not None else None
    if sep_root is not None:
        sep_root.setContentsMargins(8,4,8,4)
        sep_root.setSpacing(5)
    sep.presets.setFixedHeight(36)
    sep._setup_frame.setMinimumHeight(0)
    sep._setup_frame.setFixedHeight(210)
    sep._setup_frame.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
    entry.setMinimumHeight(0)
    selection.heading.setText('02 · SEPARACIÓN DE GUITARRAS')
    panel=GuitarPanel(sep,main,selection)
    panel.host_card=selection
    selection.body.addWidget(panel,1)
    sep._guitar_panel=panel
    # La ventana de guitarras ocupa toda la columna derecha de trabajo.
    # Las otras tarjetas se apilan a la izquierda, sin huecos de 300px.
    board=sep._dashboard_board
    original=sep._final_reflow
    def reflow():
        original()
        if panel._fullscreen is None:
            # La reparación responsiva anterior reasigna anchos tras crear el
            # panel. Reaplicar aquí mantiene Opcionales e Instalar separados.
            panel.download_menu.setFixedWidth(190)
            panel.install_btn.setFixedWidth(69)
        for card in (entry,selection,preview,activity):
            board.removeWidget(card)
        if sep.width()<780:
            # El separador comparte el espacio con la pestaña Resultados:
            # una segunda columna de 200px dejaría inoperativo el estudio.
            board.addWidget(entry,0,0,1,2)
            board.addWidget(selection,1,0,1,2)
            board.addWidget(preview,2,0,1,2)
            board.addWidget(activity,3,0,1,2)
            board.setColumnStretch(0,1)
            board.setColumnStretch(1,0)
            for row in range(4):board.setRowStretch(row,0)
            entry.setFixedHeight(335)
            selection.setFixedHeight(74 if panel._collapsed else 655)
            preview.setFixedHeight(163)
            activity.setFixedHeight(151)
            board.invalidate()
            return
        # Los hints antiguos contienen anchos de diálogos flotantes que no
        # deben imponer al grid más ancho que el panel real.
        entry.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        selection.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        board.addWidget(entry,0,0)
        board.addWidget(preview,1,0)
        board.addWidget(activity,2,0)
        board.addWidget(selection,0,1,3,1)
        board.setColumnStretch(0,44)
        board.setColumnStretch(1,56)
        for row in range(4):board.setRowStretch(row,0)
        entry.setFixedHeight(335)
        preview.setFixedHeight(163)
        activity.setFixedHeight(151)
        selection.setMinimumHeight(0)
        selection.setFixedHeight(74 if panel._collapsed else 655)
        selection.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        board.invalidate()
    sep._final_reflow=reflow
    sep._adaptive_dashboard.update=reflow
    splitter=main.workbench.separation_tab
    splitter.setStretchFactor(0,73)
    splitter.setStretchFactor(1,27)
    splitter.setChildrenCollapsible(False)
    right=splitter.widget(1)
    # La lista y su transporte necesitan 370px útiles. Con márgenes,
    # evitar que QSplitter vuelva a encogerlos a ~260px al redimensionar.
    right.setMinimumWidth(410)
    # El título original excedía la anchura de la tarjeta reducida.
    for title in right.findChildren(QLabel):
        if 'PISTAS SEPARADAS · REVISIÓN Y ENTREGA' in title.text():
            title.setText('PISTAS SEPARADAS · RESULTADOS')
    # Ajustar también el contenido REAL de la tarjeta de Resultados.
    # Tenía 500 px de anchura forzada dentro de una columna de 323 px.
    review=main.workbench.sep_results
    for widget in (review,review._review_content,review._review_list_area,
                   review.viewport,review.container,review.preview):
        widget.setMinimumWidth(0)
        widget.setSizePolicy(QSizePolicy.Ignored,
            QSizePolicy.Fixed if widget is review.preview else QSizePolicy.Expanding)
    for button in (review.remove_selected_btn,review.save_selected):
        button.setMinimumWidth(0)
        button.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
    def fit_right():
        cap=max(230,right.width()-23)
        review._review_content.setFixedWidth(cap)
        review.preview.setFixedWidth(max(170,cap-78))
        review._review_list_area.setMaximumWidth(max(160,cap-14))
        review.viewport.setMaximumWidth(max(160,cap-14))
        review.container.setMaximumWidth(max(160,cap-14))
        for button in (review.remove_selected_btn,review.save_selected):
            button.setMaximumWidth(max(92,(cap-16)//2))
        review._review_content.layout().invalidate()
    keeper=getattr(sep,'_splitter_ratio_keeper',None)
    def prefer_work_area():
        usable=max(1,splitter.width()-splitter.handleWidth())
        # Con 1100 px los controles de Resultados exigen ~346 px útiles.
        # Mantener >=385 px para evitar truncarlos tras los márgenes.
        target=max(410,min(455,round(usable*.29)))
        if usable>750:
            splitter.setSizes([max(350,usable-target),target])
        fit_right()
    if keeper is not None:
        keeper.update=prefer_work_area
    splitter.splitterMoved.connect(lambda *_:QTimer.singleShot(0,fit_right))
    QTimer.singleShot(0,prefer_work_area)
    QTimer.singleShot(500,prefer_work_area)
    QTimer.singleShot(1500,fit_right)
    QTimer.singleShot(0,reflow)
    QTimer.singleShot(350,reflow)
    QTimer.singleShot(1500,reflow)
