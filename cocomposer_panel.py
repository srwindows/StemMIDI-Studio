"""Compact reference-composition panel for Director avanzado."""
from pathlib import Path
import os,json,time,uuid,shutil,queue
from PySide6.QtCore import Qt,QTimer,QSignalBlocker
from PySide6.QtWidgets import (QWidget,QFrame,QLabel,QPushButton,QComboBox,QSpinBox,QCheckBox,QRadioButton,QButtonGroup,QVBoxLayout,QHBoxLayout,QGridLayout,QSizePolicy,QDialog,QListWidget,QListWidgetItem,QDialogButtonBox,QApplication,QPlainTextEdit,QMessageBox,QLineEdit,QStackedWidget,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QMenu,QSlider)
from director_compact_controls import combo_width,compact_button,skin_control
import mido
import cocomposer_midi as cm
P=__import__("pathlib").Path(__import__("os").environ["STEMMIDI_ENGINE_ROOT"]).resolve()
class DropLabel(QLabel):
 def __init__(self,callback):
  super().__init__('Arrastra aquí tu archivo MIDI');self.cb=callback;self.setAcceptDrops(True);self.setObjectName('coDrop');self.setMinimumWidth(100);self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);self.setFixedHeight(24)
 def dragEnterEvent(self,e):
  urls=e.mimeData().urls()
  if len(urls)==1 and urls[0].isLocalFile() and Path(urls[0].toLocalFile()).suffix.lower() in ('.mid','.midi','.kar'):e.acceptProposedAction()
 def dropEvent(self,e):
  self.cb(Path(e.mimeData().urls()[0].toLocalFile()));e.acceptProposedAction()
DIALOG_STYLE="""
QDialog{background:#101F38;color:#E6F7FF;}
QLabel{color:#DAEBFB;background:transparent;}
QListWidget,QPlainTextEdit,QLineEdit{background:#142A46;color:#E6F7FF;border:1px solid #3878B8;border-radius:4px;padding:4px;}
QListWidget::item{min-height:24px;padding:3px;color:#E6F7FF;}
QListWidget::item:alternate{background:#192F4E;}
QListWidget::item:selected{background:#2366A6;color:#FFFFFF;}
QListWidget::indicator{width:15px;height:15px;border:1px solid #6EA7DA;border-radius:3px;background:#101F38;}
QListWidget::indicator:checked{background:#52D8BC;border:3px solid #164A83;}
QPushButton{background:#164A83;color:#E6F7FF;border:1px solid #3878B8;border-radius:4px;padding:5px 12px;}
QPushButton:hover{background:#2366A6;}
"""
class CoComposer(QWidget):
 def __init__(self,page):
  super().__init__(page);self.page=page;self.setObjectName('coComposer');self.setAttribute(Qt.WA_StyledBackground,True);self.base=None;self.data=None;self.analysis=None;self.name='';self.port=None;self.messages=[];self.selected=[];self.backend=None;self.preview=None;self.rec_phase="idle";self.last_midi_at=None;self.result_id=None;self.co_pending=False
  from director_midi_monitor import InputMonitor
  self.monitor=InputMonitor();self.monitor.director_recording=True;self.monitor_error='';self.listen_port=None;self.listen_name=None;self._direct_midi=False;self._midi_capture=queue.SimpleQueue();self._monitor_retry_at=0.;self._monitor_route=None;self._route_check_at=0.
  self.names=[r['name'] for r in json.loads((P.parent/'intensive_v430_full_style_engine/INSTRUMENTS_V430.json').read_text())['programs']]+['Batería GM']
  self.root=QVBoxLayout(self);self.root.setContentsMargins(12,10,12,10);self.root.setSpacing(7)
  def title(text):
   x=QLabel(text);x.setObjectName('coTitle');self.root.addWidget(x)
  def row():
   h=QHBoxLayout();h.setSpacing(7);self.root.addLayout(h);return h
  def button(text,cb,name=''):
   b=QPushButton(text);b.setObjectName(name or 'coButton');b.setProperty('allowStretch',True);b.setMinimumWidth(0);b.setFixedHeight(24 if name!='coGenerate' else 26);b.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed);b.clicked.connect(cb);compact_button(b);return b
  title('04 · CO-COMPOSITOR — COMPOSICIÓN ASISTIDA')
  h=row();self.drop=DropLabel(self.load_path);h.addWidget(self.drop,1);self.load=button('Cargar MIDI',self.pick);self.analyze_btn=button('Analizar',self.analyze)
  h=row();self.saved_bases=button('Bases…',self.pick_base);self.saved_bases.setToolTip('Bases guardadas');self.base_save=button('Guardar base…',self.save_base);self.base_save.setToolTip('Guardar base MIDI');self.base_open=button('Piano Roll',self.open_base);self.base_open.setToolTip('Base al Piano Roll');h.addWidget(self.load);h.addWidget(self.analyze_btn);h.addWidget(self.saved_bases);h.addWidget(self.base_save);h.addWidget(self.base_open);h.addStretch()
  cards=QGridLayout();cards.setSpacing(7);self.root.addLayout(cards);self.cards={}
  for i,(key,name) in enumerate([('key','Tonalidad'),('tempo','Tempo'),('meter','Compás'),('bars','Duración'),('instruments','Instrumentos'),('chords','Acordes')]):
   box=QFrame();box.setObjectName('coCard');v=QVBoxLayout(box);v.setContentsMargins(8,5,8,5);v.setSpacing(3)
   lab=QLabel(name);lab.setObjectName('coCaption');v.addWidget(lab);val=QLabel('—');val.setObjectName('coValue');val.setMinimumWidth(0);val.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);val.setWordWrap(True);v.addWidget(val,1);self.cards[key]=val;cards.addWidget(box,i//3,i%3)
  for i in range(3):cards.setColumnStretch(i,1)
  self.detail=QLabel('Carga un MIDI o graba una interpretación.');self.detail.setObjectName('coDetail');self.detail.setWordWrap(True);self.root.addWidget(self.detail)
  def divider():
   line=QFrame();line.setObjectName('coDivider');line.setFrameShape(QFrame.HLine);self.root.addWidget(line)
  base_root=self.root;self.recording_panel=QWidget(page);self.recording_panel.setObjectName("coComposer");self.recording_panel.setMinimumWidth(405);self.root=QVBoxLayout(self.recording_panel);self.root.setContentsMargins(6,3,6,3);self.root.setSpacing(3);h=row();lab=QLabel('GRABACIÓN MIDI EXTERNA');lab.setObjectName('coTitle');h.addWidget(lab);self.training=button('Entrenamiento musical…',self.training_dialog);self.training.setToolTip('Aprender de tus interpretaciones MIDI por género, estilo e instrumento');h.addWidget(self.training);h.addStretch()
  h=row();h.addWidget(QLabel('Entrada MIDI'));self.input=QComboBox();self.input.setProperty('preserveComboWidth',True);self.input.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);self.input.setMinimumContentsLength(8);combo_width(self.input,240);h.addWidget(self.input);self.refresh=button('↻',self.refresh_ports);self.refresh.setToolTip('Actualizar entradas MIDI');h.addWidget(self.refresh);h.addStretch()
  h=row();h.addWidget(QLabel('Instrumento'));self.instrument=QComboBox();self.instrument.setProperty('preserveComboWidth',True);self.instrument.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);self.instrument.setMinimumContentsLength(8)
  for i,n in enumerate(self.names):self.instrument.addItem(n,i)
  combo_width(self.instrument,240);h.addWidget(self.instrument);h.addStretch()
  h=row();h.addWidget(QLabel('BPM'));self.bpm=QSpinBox();self.bpm.setRange(20,300);self.bpm.setValue(120);self.bpm.setFixedWidth(63);h.addWidget(self.bpm);self.bpm_slider=QSlider(Qt.Horizontal);self.bpm_slider.setRange(self.bpm.minimum(),self.bpm.maximum());self.bpm_slider.setValue(self.bpm.value());self.bpm_slider.setFixedWidth(76);self.bpm_slider.valueChanged.connect(self.bpm.setValue);self.bpm.valueChanged.connect(self.bpm_slider.setValue);h.addWidget(self.bpm_slider);h.addWidget(QLabel('Compás'));self.meter=QComboBox();self.meter.setProperty('preserveComboWidth',True)
  for x in ('4/4','3/4','2/4','6/8','9/8','12/8','5/4','7/8'):self.meter.addItem(x,tuple(map(int,x.split('/'))))
  self.meter.setFixedWidth(65);h.addWidget(self.meter);h.addStretch();h=row();h.addWidget(QLabel('Compases'));self.bars=QSpinBox();self.bars.setRange(1,256);self.bars.setValue(8);self.bars.setFixedWidth(63);h.addWidget(self.bars);self.bars_slider=QSlider(Qt.Horizontal);self.bars_slider.setRange(self.bars.minimum(),self.bars.maximum());self.bars_slider.setValue(self.bars.value());self.bars_slider.setFixedWidth(76);self.bars_slider.valueChanged.connect(self.bars.setValue);self.bars.valueChanged.connect(self.bars_slider.setValue);h.addWidget(self.bars_slider);h.addStretch()
  self.rec=button('● REC',self.record,'coRecord');self.stop=button('■',self.end_record);self.stop.setToolTip('Detener grabación');self.play=button('▶ Escuchar base',self.play_base);self.play.setToolTip('Preescuchar base musical');self.rec.hide();self.stop.hide();self.play.hide()
  self.loop=QCheckBox('Bucle');self.loop.setToolTip('Repetir la preescucha de la base');self.click=QCheckBox('Metrónomo');self.click.setChecked(True);self.count=QCheckBox('Preconteo');self.count.setChecked(True);
  self.clock=QLabel('001 : 01 : 000');self.clock.setObjectName('coClock');
  self.root=base_root
  self.arrangement_panel=QWidget(page);self.arrangement_panel.setObjectName("coComposer");left=QVBoxLayout(self.arrangement_panel);left.setContentsMargins(11,9,11,9);left.setSpacing(7)
  caprow=QHBoxLayout();caption=QLabel('DIRECCIÓN DEL ARREGLO');self.direction_title=caption;caption.setObjectName('coTitle');caption.setMinimumWidth(185);caprow.addWidget(caption);caprow.addStretch();self.reset_arrangement=button('Restablecer',self.reset_direction);caprow.addWidget(self.reset_arrangement);left.addLayout(caprow)
  def leftrow():
   h=QHBoxLayout();h.setSpacing(4);left.addLayout(h);return h
  direction=QVBoxLayout();direction.setSpacing(7);left.addLayout(direction);self.mode_widget=QWidget();modes=QGridLayout(self.mode_widget);modes.setContentsMargins(5,3,5,3);modes.setHorizontalSpacing(12);modes.setColumnStretch(3,1);modes.setVerticalSpacing(6);self.mode_widget.setSizePolicy(QSizePolicy.Minimum,QSizePolicy.Preferred);direction.addWidget(self.mode_widget,0,Qt.AlignTop);self.group=QButtonGroup(self);self.modes={}
  for i,(k,n) in enumerate([('song','Crear una canción completa'),('melody','Crear una melodía'),('reharmonize','Rearmonizar la base'),('accompaniment','Generar acompañamientos'),('continue','Continuar la composición'),('variation','Crear variaciones')]):
   rb=QRadioButton(n);rb.setObjectName('coMode_'+k);self.group.addButton(rb);self.modes[k]=rb;modes.addWidget(rb,i%2,i//2,Qt.AlignLeft)
  self.modes['song'].setChecked(True)
  from cocomposer_direction import DirectionControls
  self.direction=DirectionControls(self);self.direction.setObjectName('coDirectionSettings');self.direction.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred);direction.addWidget(self.direction,1)
  for k,rb in self.modes.items():rb.toggled.connect(lambda on,key=k:self.direction.show_mode(key) if on else None)
  h=leftrow();self.choose=button('Instrumentos…',self.pick_instruments);h.addWidget(self.choose);self.selection=QLabel('Automático / según prompt');self.selection.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);self.selection.setObjectName('coDetail');h.addWidget(self.selection,1)
  self.protect=QCheckBox('Proteger las pistas originales');self.protect.setChecked(True);self.protect.setToolTip('Si desmarcas esta opción se exportan solamente las nuevas pistas; el original nunca se sobrescribe.');h.addWidget(self.protect);
  display=QFrame();display.setObjectName('coDisplay');display.setMinimumHeight(54);dv=QVBoxLayout(display);dv.setContentsMargins(9,7,9,7);dv.setSpacing(5);self.root.addWidget(display,1)
  self.result_label=QLabel('RESULTADO · Pendiente');self.result_label.setObjectName('coDisplayTitle');self.result_label.setWordWrap(True);dv.addWidget(self.result_label)
  self.display_info=QLabel('Carga o graba una base musical');self.display_info.setObjectName('coDisplayText');self.display_info.setWordWrap(True);dv.addWidget(self.display_info);dv.addStretch()
  self.generate=button('Generar sobre la base musical',self.submit,'coGenerate');self.generate.setToolTip("Generar sobre la base musical")
  h=row();h.addWidget(self.generate);self.listen_result=button('▶ Resultado',self.play_result);self.open_result_btn=button('Resultado a Piano Roll',self.open_result);h.addWidget(self.listen_result,0,Qt.AlignLeft);h.addWidget(self.open_result_btn,0,Qt.AlignLeft);h.addStretch()
  hist=QFrame();hist.setObjectName('coHistory');hist.setMinimumWidth(180);self.history_panel=hist;hv=QVBoxLayout(hist);hv.setContentsMargins(5,3,5,3);hv.setSpacing(3)
  ht=QLabel('Grabaciones externas / bases MIDI');ht.setObjectName('coTitle');hv.addWidget(ht)
  self.base_history=QTableWidget(0,2);self.base_history.setHorizontalHeaderLabels(['Base / grabación','Fecha y hora']);self.base_history.verticalHeader().hide();self.base_history.verticalHeader().setDefaultSectionSize(22);self.base_history.setSelectionBehavior(QAbstractItemView.SelectRows);self.base_history.setSelectionMode(QAbstractItemView.ExtendedSelection);self.base_history.setEditTriggers(QAbstractItemView.NoEditTriggers);self.base_history.setAlternatingRowColors(True);self.base_history.setMinimumHeight(88);self.base_history.setMinimumWidth(0);self.base_history.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch);self.base_history.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeToContents);self.base_history.setContextMenuPolicy(Qt.CustomContextMenu);self.base_history.customContextMenuRequested.connect(self.history_menu);self.base_history.cellDoubleClicked.connect(lambda *_:self.history_use());hv.addWidget(self.base_history,1)
  self.history_status=QLabel('Sin grabaciones');self.history_status.setObjectName('coDetail');self.history_status.setWordWrap(True);hv.addWidget(self.history_status)
  hh=QHBoxLayout();hh.setSpacing(3);hv.addLayout(hh);self.history_use_btn=button('Usar',self.history_use);self.history_save_btn=button('Guardar…',self.history_save);self.history_delete_btn=button('Eliminar…',self.history_delete)
  for b in (self.history_use_btn,self.history_save_btn,self.history_delete_btn):hh.addWidget(b)
  hh.addStretch();self.base_history.itemSelectionChanged.connect(self.history_controls)
  for w in (self.input,self.instrument,self.bpm,self.meter,self.bars):skin_control(w,25)
  self.timer=QTimer(self);self.timer.setInterval(20);self.timer.setTimerType(Qt.PreciseTimer);self.timer.timeout.connect(self.poll);self.listen_timer=QTimer(self);self.listen_timer.setInterval(25);self.listen_timer.setTimerType(Qt.PreciseTimer);self.listen_timer.timeout.connect(self.listen);self.listen_timer.start();self._known_ports=None;self._preferred_port=None;self._port_return_prompt=None;self.refresh_ports();self.input.currentIndexChanged.connect(self.remember_port);self.input.activated.connect(self.remember_port);self.port_timer=QTimer(self);self.port_timer.setInterval(1500);self.port_timer.timeout.connect(self.poll_ports);self.port_timer.start();self.restore_base();self.refresh_base_history();self.update_controls()
  for w in (self.input,self.instrument,self.page.catalog_genre,self.page.catalog_style,self.page.fusion_genre,self.page.fusion_style,self.page.engine_choice):
   w.currentIndexChanged.connect(self.clear_diagnostic)
  self.protect.toggled.connect(self.clear_diagnostic)
  for w in self.modes.values():w.toggled.connect(self.clear_diagnostic)
  self.setStyleSheet("""
  *[coError="true"]{border:2px solid #ff6666;}
  QWidget#coComposer{background:#10263e;border:1px solid #4c799b;border-radius:5px;}
  QWidget#coComposer QLabel{color:#DAEBFB;background:transparent;}
  QWidget#coComposer QComboBox,QWidget#coComposer QSpinBox{background:#142A46;color:#E6F7FF;border:1px solid #3878B8;border-radius:4px;padding:2px 4px;}
  QWidget#coComposer QComboBox QAbstractItemView{background:#142A46;color:#E6F7FF;selection-background-color:#2366A6;}
  QWidget#coComposer QLabel#coTitle{color:#80E6E3;font-weight:700;font-size:12px;}
  QWidget#coComposer QLabel#coDrop{background:#101F38;border:1px solid #3878B8;border-radius:4px;color:#B9D9FA;padding:3px;}
  QFrame#coHistory{background:#101F38;border:1px solid #3878B8;border-radius:5px;}\n  QTableWidget{background:#142A46;alternate-background-color:#192F4E;color:#E6F7FF;gridline-color:#28527C;selection-background-color:#2366A6;selection-color:#FFFFFF;border:1px solid #3878B8;font-size:11px;}\n  QHeaderView::section{background:#164A83;color:#E6F7FF;padding:3px;border:1px solid #3878B8;font-size:10px;}\n  QStackedWidget#coDirectionSettings{background:#132944;border:1px solid #315b83;border-radius:4px;}
  QLabel#coStructureSummary{color:#C4E6F6;font-size:12px;}
  QFrame#coDisplay{background:#08192C;border:1px solid #3878B8;border-radius:5px;}
  QWidget#coComposer QLabel#coDisplayTitle{color:#80E6E3;font-weight:700;font-size:12px;}
  QWidget#coComposer QLabel#coDisplayText{color:#DCEFFC;font-family:Menlo;font-size:11px;}
  QFrame#coCard{background:#172e49;border:1px solid #355d7c;border-radius:5px;}
  QLabel#coSubheading{color:#9bd7ec;font-weight:700;font-size:12px;}
  QWidget#coComposer QLabel#coCaption{color:#A6C5E5;font-size:10px;}
  QWidget#coComposer QLabel#coValue{color:#E6F7FF;font-weight:600;font-size:12px;}
  QWidget#coComposer QLabel#coDetail{color:#A6C5E5;font-size:11px;}
  QWidget#coComposer QLabel#coClock{color:#80E6E3;font-weight:700;font-family:Menlo;font-size:12px;}
  QFrame#coDivider{color:#3878B8;background:#3878B8;max-height:1px;}
  QPushButton#coButton{background:#164A83;color:#E6F7FF;border:1px solid #3878B8;border-radius:4px;padding:1px 6px;min-height:18px;}
  QPushButton#coButton:hover{background:#2366A6;}
  QPushButton#coRecord{background:#47263B;color:#FF7777;border:1px solid #A45268;border-radius:4px;min-height:18px;padding:1px 6px;font-weight:700;}
  QPushButton#coGenerate{background:#087E72;color:white;border:1px solid #52D8BC;border-radius:4px;font-weight:700;padding:2px;min-height:20px;}
  QPushButton#coGenerate:hover{background:#11978A;}
  QPushButton:disabled{color:#66809B;background:#16283D;border-color:#334C64;}
  QRadioButton,QCheckBox{color:#DAEBFB;font-size:12px;spacing:5px;}
  QRadioButton::indicator{width:13px;height:13px;border:1px solid #5289B3;border-radius:7px;background:#101F38;}
  QRadioButton::indicator:checked{background:#52D8BC;border:3px solid #23485B;}
  """)
  self.recording_panel.setStyleSheet(self.styleSheet());self.arrangement_panel.setStyleSheet(self.styleSheet())
 def update_controls(self,busy=False):
  recording=self.port is not None
  for w in (self.load,self.analyze_btn,self.refresh,self.input,self.instrument,self.bpm,self.bpm_slider,self.meter,self.bars,self.bars_slider,self.click,self.count,self.loop,self.choose,self.protect,*self.modes.values()):w.setEnabled(not busy and not recording)
  self.saved_bases.setEnabled(not busy and not recording);self.base_save.setEnabled(not busy and not recording and self.base is not None);self.base_open.setEnabled(not busy and not recording and self.base is not None);self.listen_result.setEnabled(not busy and not recording and self.result_id in self.page.history_entries);self.open_result_btn.setEnabled(self.listen_result.isEnabled())
  self.base_history.setEnabled(not busy and not recording);self.history_controls();self.training.setEnabled(not busy and not recording and self.page.session is not None)
  self.analyze_btn.setEnabled(not busy and not recording and self.data is not None);self.rec.setEnabled(not busy and not recording and self.input.currentData() is not None);self.stop.setEnabled(recording);self.play.setEnabled(not busy and not recording and self.base is not None);self.generate.setEnabled(not busy and not recording and self.analysis is not None and self.page.session is not None and not self.direction.learning);self.direction.setEnabled(not busy and not recording);self.reset_arrangement.setEnabled(not busy and not recording)
 def port_preferences(self):
  return Path(os.environ['STEMMIDI_WORKSPACE']).resolve()/'director_midi_input.json'
 def shared_port_preference(self):
  return self.port_preferences().parent/'secuenciador_entrada_midi.json'
 def project_port_preference(self):
  root=getattr(self.page.tab.main,'project_dir',None)
  return Path(root).resolve()/'compositor'/'secuenciador'/'entrada_midi.json' if root else None
 @staticmethod
 def stored_port(path,key):
  if path is None:return None
  try:
   val=json.loads(path.read_text()).get(key)
   return val if isinstance(val,str) and val else None
  except (OSError,ValueError,TypeError,AttributeError):return None
 def preferred_port(self):
  return self.stored_port(self.project_port_preference(),'entrada') or self.stored_port(self.shared_port_preference(),'entrada') or self.stored_port(self.port_preferences(),'input')
 def remember_port(self,*_):
  name=self.input.currentData()
  if not isinstance(name,str) or not name:return
  self._preferred_port=name
  try:
   if self.stored_port(self.port_preferences(),'input')!=name:self.atomic_json(self.port_preferences(),{'input':name})
   for path in (self.project_port_preference(),self.shared_port_preference()):
    if path:
     path.parent.mkdir(parents=True,exist_ok=True)
     if self.stored_port(path,'entrada')!=name:self.atomic_json(path,{'entrada':name,'explicit':True})
  except OSError as ex:self.detail.setText('No se pudo recordar la entrada MIDI: '+str(ex))
 def poll_ports(self):
  if self.recording_panel.isVisible() and self.port is None and not self.page.job and hasattr(self.backend,'get_input_names'):self.refresh_ports()
 def showEvent(self,event):
  super().showEvent(event)
  if hasattr(self,'_known_ports') and self.port is None:self.refresh_ports()
 def offer_port(self,name):
  if self._port_return_prompt:return
  box=QMessageBox(QMessageBox.Question,'Entrada MIDI recuperada',f'Se ha conectado «{name}». ¿Quieres volver a usarla o mantener «{self.input.currentText()}»?',parent=self)
  use=box.addButton('Usar entrada guardada',QMessageBox.AcceptRole)
  box.addButton('Mantener entrada actual',QMessageBox.RejectRole);box.setDefaultButton(use)
  self._port_return_prompt=box
  def done(_):
   if box.clickedButton() is use and self.port is None and self.input.findData(name)>=0:
    self.input.setCurrentIndex(self.input.findData(name));self.remember_port()
   self._port_return_prompt=None;box.deleteLater()
  box.finished.connect(done);box.open()
 def refresh_ports(self):
  if self.port:return
  old=self.input.currentData();before=self._known_ports;preferred=self.preferred_port()
  if preferred!=self._preferred_port:before=None;self._preferred_port=preferred
  try:
   if self.backend is None:self.backend=mido.Backend('mido.backends.rtmidi',load=True)
   ports=list(dict.fromkeys(self.backend.get_input_names()))
  except Exception as ex:
   if before is None:self.detail.setText('MIDI externo: '+str(ex))
   return
  if ports==before:return
  self._known_ports=ports
  returning=before is not None and preferred in ports and preferred not in before
  target=(preferred if preferred in ports else (ports[0] if ports else None)) if before is None else (old if old in ports else (preferred if preferred in ports else (ports[0] if ports else None)))
  with QSignalBlocker(self.input):
   self.input.clear()
   for name in ports:self.input.addItem(name,name)
   if target:self.input.setCurrentIndex(self.input.findData(target))
   else:self.input.addItem('Sin teclado detectado',None)
  if old!=target:self.close_listen()
  if returning and target!=preferred and self.recording_panel.isVisible():self.offer_port(preferred)
  if hasattr(self,'timer'):self.update_controls()
 def pick(self):
  from file_dialogs import get_open_file_name
  path,_=get_open_file_name(self,'Cargar MIDI de referencia','','MIDI (*.mid *.midi *.kar)')
  if path:self.load_path(Path(path))
 def load_path(self,path):
  if self.port or self.page.job:return
  try:
   if path.stat().st_size>32*1024*1024:raise ValueError('MIDI demasiado grande.')
   self.accept_data(path.read_bytes(),path.name)
  except Exception as ex:self.detail.setText('No se pudo cargar: '+str(ex))
 def accept_data(self,data,name,remember=True):
  self.clear_diagnostic()
  a=cm.analyze(data)
  workspace=Path(os.environ['STEMMIDI_WORKSPACE']).resolve();root=workspace/'cocomposer_sources';root.mkdir(exist_ok=True)
  dest=root/(a['sha']+'.mid')
  if not dest.exists():
   tmp=root/(uuid.uuid4().hex+'.tmp');tmp.write_bytes(data);os.replace(tmp,dest)
  if cm.digest(dest.read_bytes())!=a['sha']:raise ValueError('La copia de la base no coincide.')
  self.result_id=None;self.result_label.setText("RESULTADO · Pendiente");self.base=dest;self.data=data;self.name=name;self.analysis=a;self.drop.setText(name);self.drop.setToolTip(name)
  self.show_analysis();self.display_info.setText(f"BASE · {a['bars']} compases  |  {a['notes']} notas  |  {a['bpm']} BPM");self.update_controls()
  if remember:
   self.remember_base();self.refresh_base_history();self.base_history.clearSelection()
   for i in range(self.base_history.rowCount()):
    if self.base_history.item(i,0).data(Qt.UserRole)==str(self.base):self.base_history.selectRow(i);break
   self.detail.setText('✓ Base guardada y analizada · '+self.detail.text())
 def analyze(self):
  if self.data is None:return
  try:
   self.analysis=cm.analyze(self.data);self.show_analysis();self.detail.setText('✓ Análisis actualizado · '+self.detail.text());self.analysis_dialog()
  except Exception as ex:self.detail.setText(str(ex))
 def show_analysis(self):
  a=self.analysis;key=cm.NAMES[a['tonic']]+' '+a['mode'].replace(' natural','') if a['tonal'] else 'Sin tonalidad'
  chords=[]
  for z in a['chords']:
   if z and (not chords or z!=chords[-1]):chords.append(z)
  names=', '.join(self.names[p] for p in a['programs'])
  vals={'key':key,'tempo':str(a['bpm'])+' BPM'+(' · variable' if a['tempo_changes']>1 else ''),'meter':'/'.join(map(str,a['meter']))+(' · variable' if a['meter_changes']>1 else ''),'bars':str(a['bars'])+' compases','instruments':names,'chords':' · '.join(cm.chord_name(x) for x in chords[:8]) or 'Sin acordes'}
  for k,v in vals.items():self.cards[k].setText(v);self.cards[k].setToolTip(v)
  self.cards['chords'].setToolTip('Por compás: '+' | '.join(str(i+1)+': '+cm.chord_name(z) for i,z in enumerate(a['chords'])))
  self.detail.setText(f"{a['notes']} notas · {len(a['programs'])} instrumentos · "+('tonalidad orientativa; revisar posibles ambigüedades' if a['confidence']<.08 else 'análisis de armonía por pulso')+'.')
  self.bpm.setValue(max(20,min(300,a['bpm'])));ix=self.meter.findData(tuple(a['meter']))
  if ix>=0:self.meter.setCurrentIndex(ix)
 def source_root(self):
  return Path(os.environ['STEMMIDI_WORKSPACE']).resolve()/'cocomposer_sources'
 def atomic_json(self,path,value):
  tmp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
  try:tmp.write_text(json.dumps(value,ensure_ascii=False));os.replace(tmp,path)
  finally:tmp.unlink(missing_ok=True)
 def remember_base(self):
  root=self.source_root();meta=root/(self.analysis['sha']+'.json');self.atomic_json(meta,{'name':self.name,'sha':self.analysis['sha'],'recorded_at':self.base.stat().st_mtime,'notes':self.analysis['notes'],'bars':self.analysis['bars']})
  self.atomic_json(root/'current.json',{'sha':self.analysis['sha'],'name':self.name})
 def base_name(self,path):
  try:return json.loads(path.with_suffix('.json').read_text())['name']
  except (OSError,ValueError,KeyError):
   for e in self.page.history_entries.values():
    try:
     info=json.loads(Path(e['answer']['result']).read_text())['request'].get('cocomposer',{})
     if info.get('source_sha')==path.stem:return info['source_name']
    except (OSError,ValueError,KeyError):pass
   return 'Base MIDI '+time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(path.stat().st_mtime))
 def refresh_base_history(self):
  if not hasattr(self,'base_history'):return
  table=self.base_history;selected={p.stem for p in self.history_paths()};table.blockSignals(True)
  paths=sorted(self.source_root().glob('*.mid'),key=lambda p:p.stat().st_mtime,reverse=True);table.setRowCount(len(paths))
  for i,path in enumerate(paths):
   name=self.base_name(path);date=time.strftime('%d/%m/%y %H:%M:%S',time.localtime(path.stat().st_mtime))
   item=QTableWidgetItem(name);item.setData(Qt.UserRole,str(path));item.setToolTip(name+' · '+date);table.setItem(i,0,item);table.setItem(i,1,QTableWidgetItem(date))
   if path.stem in selected or (not selected and path==self.base):
    from PySide6.QtCore import QItemSelectionModel
    table.selectionModel().select(table.model().index(i,0),QItemSelectionModel.Select|QItemSelectionModel.Rows)
  table.blockSignals(False);self.history_controls()
 def history_paths(self):
  return [Path(self.base_history.item(i.row(),0).data(Qt.UserRole)) for i in self.base_history.selectionModel().selectedRows() if self.base_history.item(i.row(),0)]
 def history_controls(self):
  paths=self.history_paths();enabled=self.base_history.isEnabled()
  self.history_use_btn.setEnabled(enabled and len(paths)==1);self.history_save_btn.setEnabled(enabled and bool(paths));self.history_delete_btn.setEnabled(enabled and bool(paths))
  self.history_status.setText(f'{self.base_history.rowCount()} grabaciones / bases · {len(paths)} seleccionadas')
 def history_use(self):
  paths=self.history_paths()
  if len(paths)!=1 or self.port or self.page.job:return
  try:self.accept_data(paths[0].read_bytes(),self.base_name(paths[0]));self.restore_result()
  except (OSError,ValueError) as ex:QMessageBox.warning(self,'Usar base MIDI',str(ex))
 def history_save(self):
  paths=self.history_paths()
  if not paths or self.port or self.page.job:return
  try:
   from history_midi_export import export_selected_midis
   saved=export_selected_midis(self,[(p,self.base_name(p)) for p in paths])
   if saved:self.history_status.setText(f'{len(saved)} MIDI guardados.')
  except (OSError,ValueError) as ex:QMessageBox.warning(self,'Guardar MIDI',str(ex))
 def history_delete(self):
  paths=self.history_paths()
  if not paths or self.port or self.page.job:return
  if QMessageBox.question(self,'Eliminar bases MIDI',f'¿Eliminar {len(paths)} bases del historial? Las composiciones generadas se conservan.',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
  root=self.source_root();trash=root.parent/'cocomposer_sources_trash';trash.mkdir(exist_ok=True)
  self.page.stop_preview()
  try:
   for path in paths:
    if path.parent!=root or not path.is_file():continue
    batch=trash/(path.stem+'_'+uuid.uuid4().hex);batch.mkdir()
    for item in (path,path.with_suffix('.json')):
     if item.exists():shutil.move(str(item),str(batch/item.name))
  except OSError as ex:QMessageBox.warning(self,'Eliminar bases MIDI',str(ex))
  finally:
   if self.base is not None and not self.base.exists():
    (root/'current.json').unlink(missing_ok=True);self.base=self.data=self.analysis=self.result_id=None;self.name='';self.drop.setText('Arrastra aquí tu archivo MIDI');self.drop.setToolTip('')
    for card in self.cards.values():card.setText('—');card.setToolTip('')
    self.result_label.setText('RESULTADO · Pendiente');self.display_info.setText('Carga o graba una base musical');self.detail.setText('Selecciona una base o graba una interpretación.')
   self.refresh_base_history();self.update_controls()
 def history_menu(self,pos):
  table=self.base_history;idx=table.indexAt(pos)
  if not idx.isValid():return
  if idx.row() not in [i.row() for i in table.selectionModel().selectedRows()]:table.selectRow(idx.row())
  menu=QMenu(self);use=menu.addAction('Usar base seleccionada');use.setEnabled(len(self.history_paths())==1);save=menu.addAction('Guardar MIDI seleccionado(s)…');train=menu.addAction('Entrenar con la selección…');delete=menu.addAction('Eliminar seleccionado(s)…')
  action=menu.exec(table.viewport().mapToGlobal(pos))
  if action==use:self.history_use()
  elif action==save:self.history_save()
  elif action==train:self.training_dialog()
  elif action==delete:self.history_delete()
 def restore_base(self):
  root=self.source_root()
  try:
   try:
    state=json.loads((root/'current.json').read_text());path=root/(state['sha']+'.mid')
    if path.parent!=root or not path.is_file():raise ValueError('Base ausente')
   except (OSError,ValueError,KeyError):
    path=max(root.glob('*.mid'),key=lambda p:p.stat().st_mtime,default=None)
   if path:
    self.accept_data(path.read_bytes(),self.base_name(path));self.restore_result()
  except (OSError,ValueError,KeyError) as ex:self.detail.setText('No se pudo recuperar la base: '+str(ex))
 def pick_base(self):
  paths=sorted(self.source_root().glob('*.mid'),key=lambda p:p.stat().st_mtime,reverse=True)
  if not paths:QMessageBox.information(self,'Bases guardadas','Todavía no hay ninguna base grabada o importada.');return
  dlg=QDialog(self);dlg.setStyleSheet(DIALOG_STYLE);dlg.setWindowTitle('Bases MIDI guardadas');dlg.resize(550,350);lay=QVBoxLayout(dlg);lst=QListWidget();lay.addWidget(lst)
  for path in paths:
   item=QListWidgetItem(self.base_name(path));item.setToolTip(str(path));lst.addItem(item)
  lst.setCurrentRow(0);bb=QDialogButtonBox(QDialogButtonBox.Open|QDialogButtonBox.Cancel);bb.accepted.connect(dlg.accept);bb.rejected.connect(dlg.reject);lay.addWidget(bb);lst.itemDoubleClicked.connect(lambda *_:dlg.accept())
  if dlg.exec() and lst.currentRow()>=0:
   path=paths[lst.currentRow()];self.accept_data(path.read_bytes(),self.base_name(path));self.restore_result()
 def analysis_dialog(self):
  a=self.analysis;dlg=QDialog(self);dlg.setStyleSheet(DIALOG_STYLE);dlg.setWindowTitle('Análisis de la base · '+self.name);dlg.resize(650,540);lay=QVBoxLayout(dlg)
  head=QLabel(' · '.join(self.cards[k].text() for k in ('key','tempo','meter','bars','instruments'))+f" · {a['notes']} notas");head.setWordWrap(True);lay.addWidget(head)
  view=QPlainTextEdit();view.setReadOnly(True)
  lines=['Acordes estimados por compás y pulso (no una transcripción exacta).','']
  for i,(lo,hi,num,den) in enumerate(a['boundaries']):
   pulses=' | '.join(cm.chord_name(z) for x,y,z in a['pulses'] if lo<=x<hi)
   lines.append(f"{i+1:03d} · {num}/{den} · {cm.chord_name(a['chords'][i])} · {a['density'][i]} notas · {pulses}")
  view.setPlainText('\n'.join(lines));lay.addWidget(view);bb=QDialogButtonBox(QDialogButtonBox.Close);bb.rejected.connect(dlg.reject);lay.addWidget(bb);dlg.exec()
 def save_base(self):
  if not self.base:return
  try:
   from history_midi_export import export_selected_midi
   saved=export_selected_midi(self,self.base,self.name)
   if saved:self.detail.setText('✓ Base MIDI guardada: '+str(saved));self.detail.setToolTip(str(saved))
  except (OSError,ValueError,KeyError) as ex:QMessageBox.warning(self,'Guardar base MIDI',str(ex))
 def open_base(self):
  if not self.base:return
  self.page.stop_preview()
  if self.page.tab.piano.insert_generated_midi(self.base):self.detail.setText('✓ Base abierta en Piano Roll · original protegido.')
 def restore_result(self):
  self.result_id=None;self.result_label.setText('RESULTADO · Pendiente')
  for e in self.page.history_entries.values():
   try:
    a=e['answer'];r=json.loads(Path(a['result']).read_text());co=r['request'].get('cocomposer',{})
    if co.get('source_sha')==self.analysis['sha']:
     self.generation_done(a,co);break
   except (OSError,ValueError,KeyError):pass
  self.update_controls()
 def generation_done(self,answer,co):
  self.co_pending=False;self.result_id=answer['artifact_id']
  self.result_label.setText('✓ RESULTADO · Listo')
  entry=self.page.history_entries.get(self.result_id,{})
  self.display_info.setText(f"{entry.get('bars','—')} compases  |  {answer['notes']} notas (+{co['added_notes']})  |  {entry.get('bpm','—')} BPM  |  {'Base protegida' if co['protected'] else 'Solo arreglo'}")
  if co.get('tempo_requested') is not None or co.get('performance_speed',1)!=1:
   self.display_info.setText(self.display_info.text()+f"\nRejilla: {co['tempo_source']} → {co.get('tempo_requested') or co['tempo_source']} BPM · Velocidad: {co.get('performance_speed',1):.0%}")
  self.result_label.setToolTip('Guardado en Composiciones generadas, a la derecha.')
  self.update_controls()
 def clear_diagnostic(self,*_):
  for w in (self.drop,self.choose,self.protect,self.page.engine_choice,self.page.catalog_genre,self.page.fusion_genre,self.direction,self.direction.song_total,*[widget for pair in self.direction.routes.values() for widget in pair]):
   if w.property('coError'):
    w.setStyleSheet(w.property('coOriginalStyle') or '');w.setToolTip(w.property('coOriginalTooltip') or '');w.setProperty('coError',False);w.style().unpolish(w);w.style().polish(w)
 def generation_failed(self,message):
  self.co_pending=False;self.clear_diagnostic();self.result_label.setText('RESULTADO · Error')
  msg=str(message);low=msg.casefold()
  if any(k in low for k in ('instrument','canal','programa','batería')):field=self.choose;area='Instrumentos';fix='Revisa los instrumentos seleccionados y los canales libres.'
  elif any(k in low for k in ('compases','duración','duracion','sección','seccion')):field=self.direction.song_total if self.direction.current=='song' else self.direction;area='Dirección del arreglo';fix='Revisa las duraciones y la estructura de la modalidad.'
  elif any(k in low for k in ('estilo','género','fusion','fusión','motor')):field=self.direction.routes[self.direction.current][0];area='Género / estilo del arreglo';fix='Comprueba el género, estilo y fusión de esta modalidad, y el motor V467.'
  elif any(k in low for k in ('base','referencia','analiz','midi')):field=self.drop;area='Base musical';fix='Selecciona una grabación válida y vuelve a analizarla.'
  else:field=self.direction;area='Motor de arreglo';fix='Revisa el detalle técnico; la base y los resultados anteriores se conservan.'
  field.setProperty('coOriginalStyle',field.styleSheet());field.setProperty('coOriginalTooltip',field.toolTip());field.setProperty('coError',True);field.setStyleSheet(field.styleSheet()+'\n'+field.metaObject().className()+'{border:2px solid #ff6666;}');field.style().unpolish(field);field.style().polish(field)
  field.setToolTip(area+': '+msg+'\n'+fix);self.display_info.setText(area+' · '+msg+'\nSolución: '+fix);self.display_info.setToolTip(self.display_info.text());self.update_controls()
 def reset_direction(self):
  self.direction.reset();self.clear_diagnostic()
 def toggle_learning(self):
  on=not self.direction.learning;self.direction.set_learning(on);self.mode_widget.setVisible(not on);self.protect.setVisible(not on);self.generate.setVisible(not on)
  self.direction_title.setText('REVISAR APRENDIZAJE' if on else 'DIRECCIÓN DEL ARREGLO');self.page.learn.setText('Volver a Dirección del arreglo' if on else 'Revisar aprendizaje (motor libre)');self.update_controls()

 def select_result(self):
  if self.result_id not in self.page.history_entries:return False
  self.page.refresh_history(self.result_id);self.page.library_selected();return bool(self.page.answer and self.page.answer['artifact_id']==self.result_id)
 def play_result(self):
  if self.select_result():self.page.play()
 def open_result(self):
  if self.select_result():self.page.import_result()
 def pick_instruments(self):
  dlg=QDialog(self);dlg.setStyleSheet(DIALOG_STYLE);dlg.setWindowTitle('Instrumentos que añadirá el CoCompositor');dlg.resize(490,540);lay=QVBoxLayout(dlg);lst=QListWidget();lst.setAlternatingRowColors(True);lay.addWidget(QLabel('Marca los instrumentos. Sin selección: según prompt y estilo.'));search=QLineEdit();search.setPlaceholderText('Buscar instrumento por nombre o número…');lay.addWidget(search);lay.addWidget(lst)
  for i,n in enumerate(self.names):
   item=QListWidgetItem(f'{i+1:03d} · {n}' if i<128 else 'Batería GM');item.setFlags(item.flags()|Qt.ItemIsUserCheckable);item.setCheckState(Qt.Checked if i in self.selected else Qt.Unchecked);lst.addItem(item)
  search.textChanged.connect(lambda text:[lst.item(i).setHidden(text.casefold() not in lst.item(i).text().casefold()) for i in range(lst.count())])
  bb=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);bb.button(QDialogButtonBox.Ok).setText('Aplicar');bb.button(QDialogButtonBox.Cancel).setText('Cancelar');bb.accepted.connect(dlg.accept);bb.rejected.connect(dlg.reject);lay.addWidget(bb)
  if dlg.exec():
   self.selected=[i for i in range(lst.count()) if lst.item(i).checkState()==Qt.Checked];t=', '.join(self.names[i] for i in self.selected) or 'Automático / según prompt';self.selection.setText(t);self.selection.setToolTip(t);self.clear_diagnostic()
 def training_dialog(self):
  if self.page.session is None:return
  from keyboard_training_window import TrainingWindow
  w=getattr(self,'_training_window',None)
  if w is None:w=TrainingWindow(self);self._training_window=w
  w.update_takes();w.refresh();w.show();w.raise_();w.activateWindow()
 def close_listen(self):
  port=self.listen_port;self.listen_port=None;self.listen_name=None
  if port is not None:
   try:port.close()
   except Exception:pass
   self._direct_midi=False
  if not self.port:self.monitor.stop()
 def open_monitor(self,program):
  try:
   from preview_player import AudioRoute
   self.monitor.start(program);self._monitor_route=(AudioRoute.selector_id(),AudioRoute.current_id());self._route_check_at=time.monotonic()+.5;self.monitor_error=''
  except Exception as ex:self.monitor_error='Monitor MIDI: '+str(ex);self.detail.setText(self.monitor_error)
 def direct_midi(self,msg):
  # CoreMIDI callback: no GUI work, no audio initialization, no polling delay.
  stamp=time.monotonic();self.monitor.send(msg)
  if self.port is not None:self._midi_capture.put((stamp,msg))
 def open_midi_port(self,name):
  try:
   port=self.backend.open_input(name,callback=self.direct_midi);self._direct_midi=True;return port
  except TypeError:
   # Alternative/test MIDI backends without callbacks retain precise polling.
   self._direct_midi=False;return self.backend.open_input(name)
 def listen(self):
  if self.port:return
  tr=getattr(self.page,'transport',None);name=self.input.currentData()
  if not self.recording_panel.isVisible() or not name or self.page.job or (tr and tr.is_playing()):
   if self.listen_port is not None or self.monitor.running:self.close_listen()
   return
  try:
   from preview_player import AudioRoute
   program=self.instrument.currentData();wanted=(128,0) if program==128 else (0,program)
   if self.listen_name!=name:
    self.close_listen()
    self.open_monitor(program)
    self.listen_port=self.open_midi_port(name);self.listen_name=name
   if self.listen_port is None:return
   now=time.monotonic();route_changed=False
   if now>=self._route_check_at:
    self._route_check_at=now+.5
    route_changed=self._monitor_route!=(AudioRoute.selector_id(),AudioRoute.current_id())
   if (not self.monitor.running or self.monitor.key[-2:]!=wanted or route_changed) and now>=self._monitor_retry_at:
    self._monitor_retry_at=time.monotonic()+1.;self.open_monitor(program)
   if not self._direct_midi:
    for m in self.listen_port.iter_pending():self.monitor.send(m)
  except Exception as ex:
   self.close_listen();self.detail.setText('Monitor MIDI: '+str(ex))
 def record(self):
  if self.port or self.page.job:return
  if self.input.currentData() is None:
   self.detail.setText('No se reciben notas MIDI. Conecta un teclado MIDI externo y selecciona su entrada.');return
  try:
   self.page.stop_preview()
   name=self.input.currentData()
   # Transfer the already-open physical port and PCM stream; do not break the
   # live audio path by closing and re-opening CoreMIDI/CoreAudio at REC.
   if self.listen_port is not None and self.listen_name==name:
    self.port=self.listen_port;self.listen_port=None;self.listen_name=None
   else:
    self.close_listen();self.open_monitor(self.instrument.currentData());self.port=self.open_midi_port(name)
   program=self.instrument.currentData();wanted=(128,0) if program==128 else (0,program)
   if not self.monitor.running or self.monitor.key[-2:]!=wanted:self.open_monitor(program)
   self._monitor_retry_at=0.
   self._midi_capture=queue.SimpleQueue();self.messages=[];self.record_note_count=0;self.rec_time=time.monotonic()
   self.rec_bpm=self.bpm.value();self.rec_meter=self.meter.currentData();self.rec_program=self.instrument.currentData();self.rec_bars=self.bars.value()
   self.beat_seconds=60/self.rec_bpm*4/self.rec_meter[1]
   n=getattr(self,'count_bars',None);pre=(n.value() if n is not None else 1)*self.rec_meter[0] if self.count.isChecked() else 0
   self.start=self.rec_time+pre*self.beat_seconds;self.rec_phase='count' if pre else 'waiting';self.last_beat=-999;self.last_midi_at=None
   self.page.busy(False);self.page.generate.setEnabled(False);self.result_label.setText('GRABACIÓN MIDI');self.timer.start()
   self.detail.setText('Preconteo…' if pre else 'Esperando notas MIDI…')
  except Exception as ex:
   self.abort_record();self.detail.setText('No se reciben notas MIDI. Conecta un teclado MIDI externo. '+str(ex))
 def poll(self):
  if self.port is None:return
  try:
   now=time.monotonic();elapsed=now-self.start
   timed=[]
   if self._direct_midi:
    while True:
     try:timed.append(self._midi_capture.get_nowait())
     except queue.Empty:break
   else:timed=[(now,m) for m in self.port.iter_pending()]
   incoming=[m for _,m in timed]
   if incoming and not self.monitor.running and now>=self._monitor_retry_at:
    self._monitor_retry_at=now+1.;self.open_monitor(self.rec_program)
   if not self._direct_midi:
    for msg in incoming:self.monitor.send(msg)
   notes=[m for m in incoming if m.type=='note_on' and m.velocity>0]
   if elapsed>=0 and self.rec_phase in ('count','waiting'):
    self.rec_phase='waiting'
    if notes:
     self.start=next((t for t,m in timed if m.type=='note_on' and m.velocity>0),now);elapsed=max(0,now-self.start);self.rec_phase='recording';self.last_beat=-999
    else:
     # The metronome can guide the performer before the first note.
     # Waiting never advances the recording timeline or creates an empty take.
     if self.click.isChecked():
      waiting_beat=int(max(0,elapsed)//self.beat_seconds)
      if waiting_beat!=self.last_beat:
       self.last_beat=waiting_beat;transport=getattr(self.page,'transport',None)
       if transport:transport.metro_tick(waiting_beat%self.rec_meter[0]==0)
     self.detail.setText('No se reciben notas MIDI. Conecta un teclado MIDI externo y toca una nota.')
     self.clock.setText('001 : 01 : 000');return
   beat=int(elapsed//self.beat_seconds)
   if beat!=self.last_beat:
    self.last_beat=beat
    if self.click.isChecked() or self.rec_phase=='count':
     transport=getattr(self.page,'transport',None)
     if transport:transport.metro_tick(beat%self.rec_meter[0]==0)
   if self.rec_phase=='count':
    self.clock.setText(f'CLAQUETA {beat%self.rec_meter[0]+1:02d}/{self.rec_meter[0]:02d}');return
   total=self.rec_bars*self.rec_meter[0]
   tick=max(0,min(round(elapsed*self.rec_bpm/60*480),round(total*480*4/self.rec_meter[1])))
   for stamp,msg in timed:
    event_tick=max(0,min(round((stamp-self.start)*self.rec_bpm/60*480),round(total*480*4/self.rec_meter[1])))
    self.messages.append((event_tick,msg.copy()))
    if msg.type=='note_on' and msg.velocity>0:self.record_note_count+=1;self.last_midi_at=now
   self.display_info.setText(f'Grabando · {self.instrument.currentText()} · {self.record_note_count} notas')
   self.clock.setText(f'{min(self.rec_bars,beat//self.rec_meter[0]+1):03d} : {beat%self.rec_meter[0]+1:02d} : {int(elapsed/self.beat_seconds%1*480*4/self.rec_meter[1]):03d}')
   if beat>=total:self.end_record()
   elif self.last_midi_at is not None and now-self.last_midi_at>max(3.,2*self.rec_meter[0]*self.beat_seconds):
    self.detail.setText('Sin notas MIDI recientes · comprueba el teclado externo; la toma continúa.')
   else:self.detail.setText(self.monitor_error or 'Grabando…')
  except Exception as ex:
   if self.record_note_count:self.end_record()
   else:self.abort_record()
   self.detail.setText('No se reciben notas MIDI. Comprueba el teclado externo. '+str(ex))
 def abort_record(self):
  self.timer.stop();self.rec_phase='idle';self.monitor.stop()
  if self.port is not None:
   port=self.port;self.port=None
   try:port.close()
   except Exception:pass
  self._direct_midi=False;self._midi_capture=queue.SimpleQueue();self.update_controls();self.page.busy(bool(self.page.job))
 def end_record(self):
  if self.port is None:return
  tick=max(1,min(round(max(0,time.monotonic()-self.start)*self.rec_bpm/60*480),round(self.rec_bars*480*4*self.rec_meter[0]/self.rec_meter[1])))
  count=self.record_note_count;self.abort_record()
  if not count:
   self.detail.setText('No se reciben notas MIDI. Conecta un teclado MIDI externo. No se ha guardado una toma vacía.');return
  try:self.accept_data(cm.save_recording(self.messages,480,self.rec_bpm,self.rec_meter,tick,self.rec_program,take_id=uuid.uuid4().hex),'Interpretación MIDI '+time.strftime('%H:%M:%S'))
  except Exception as ex:self.detail.setText('Grabación no incorporada: '+str(ex));self.generation_failed(self.detail.text())
 def play_base(self):
  if hasattr(self.page,'transport'):return self.page.transport.play_base()
  if not self.base:return
  self.page.stop_preview()
  from director_preview import DirectorPreview
  player=DirectorPreview(self.page.dialog);player.player.director_sound=self.page.transport.sound;self.page._result_preview=player
  player.finished.connect(lambda *_:setattr(self.page,'_result_preview',None) if getattr(self.page,'_result_preview',None) is player else None)
  player.show()
  if not player.load(self.base,autoplay=True):self.page.stop_preview();return
  # PreviewPlayer supplies a media player; use native loop API when available.
  if self.loop.isChecked():
   from PySide6.QtMultimedia import QMediaPlayer
   for obj in player.findChildren(QMediaPlayer):obj.setLoops(QMediaPlayer.Infinite)
  player.raise_()
 def submit(self):
  if not self.analysis or self.page.job or self.port:return
  self.clear_diagnostic()
  if self.direction.learning:return
  if self.page.engine_choice.currentData()!='catalog':self.generation_failed('Selecciona el motor V467.');return
  k=next(k for k,w in self.modes.items() if w.isChecked())
  if k=='song':
   from arrangement_structure import validate
   try:validate(self.direction.values(k))
   except ValueError as ex:self.generation_failed(str(ex));return
   if self.direction.values(k)['total']<self.analysis['bars']:self.generation_failed('La duración es inferior a la base. Aumenta los compases de las secciones en Dirección del arreglo hasta cubrir toda la base.');return
  self.co_pending=True;self.result_label.setText('RESULTADO · Generando…');self.display_info.setText(self.modes[k].text()+' · '+self.name);self.result_id=None
  self.page.request('generate',extra={'cocomposer':{'source':str(self.base),'sha':self.analysis['sha'],'name':self.name,'mode':k,'protect':self.protect.isChecked(),'programs':self.selected,'arrangement':self.direction.values(k),'genre':self.direction.genre_for(k),'style':self.direction.style_for(k),'use_fusion':self.direction.fusion_for(k)}})
  if not self.page.job:self.generation_failed(self.page.status.text())
 def close_input(self):
  if self.port:self.end_record()
  self.close_listen()
