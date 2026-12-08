from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QWidget,QHBoxLayout,QVBoxLayout,QLabel,QPushButton,QFileDialog,QSlider,QSpinBox,QDialog,QGridLayout,QCheckBox,QMessageBox
from director_soundfont import DEFAULT,LIMITS
class SoundBar(QWidget):
 def __init__(self,transport):
  super().__init__(transport);self.t=transport;self.s=transport.sound;outer=QVBoxLayout(self);outer.setContentsMargins(0,0,0,0);outer.setSpacing(2);row=QHBoxLayout();row.setSpacing(3);outer.addLayout(row)
  self.name=QLabel();self.name.setMinimumWidth(70);row.addWidget(self.name,1)
  b=QPushButton('SF2…');b.setToolTip('Cargar SoundFont del Director');b.clicked.connect(self.choose);row.addWidget(b)
  default=QPushButton('GM');default.setToolTip('Restaurar banco integrado');default.clicked.connect(lambda:self.change(None));row.addWidget(default);row=QHBoxLayout();row.setSpacing(3);outer.addLayout(row)
  caption=QLabel('Vol.');caption.setFixedWidth(28);row.addWidget(caption);self.gain=QSpinBox();self.gain.setRange(*LIMITS['gain']);self.gain.setSuffix(' dB');self.gain.setValue(self.s.values['gain']);self.gain.setFixedWidth(69);row.addWidget(self.gain)
  self.slider=QSlider(Qt.Horizontal);self.slider.setRange(*LIMITS['gain']);self.slider.setValue(self.gain.value());self.slider.setMinimumWidth(55);self.slider.setMaximumWidth(95);row.addWidget(self.slider)
  self.gain.valueChanged.connect(self.slider.setValue);self.slider.valueChanged.connect(self.gain.setValue);self.gain.valueChanged.connect(lambda x:self.s.set_value('gain',x))
  dsp=QPushButton('DSP…');dsp.clicked.connect(self.dsp);row.addWidget(dsp)
  self.original=QCheckBox('WAV');self.original.setToolTip('Escuchar el WAV generado original, sin sustituir su SoundFont ni aplicar DSP. Desmarcado: MIDI con el banco y DSP activos.');self.original.setChecked(self.s.original);self.original.toggled.connect(self.set_original);row.addWidget(self.original);row.addStretch(1)
  self.refresh()
 def refresh(self):
  p=self.s.bank();text=p.name if p else 'Sin banco';self.name.setText('SF2: '+text);self.name.setToolTip(str(p or '')+'\n'+self.s.notice);self.name.setMaximumWidth(16777215)
 def change(self,path):
  if self.t.co.port is not None:self.t.info.setText('Detén la grabación antes de cambiar SoundFont.');return
  try:
   self.s.set_bank(path);self.t.reset();self.t.co.monitor.stop();self.refresh();self.t.info.setText('SoundFont activo: '+self.name.text().removeprefix('SF2: '))
  except (OSError,ValueError) as ex:QMessageBox.warning(self,'SoundFont no cargado',str(ex))
 def choose(self):
  p=self.s.bank();f,_=QFileDialog.getOpenFileName(self,'Cargar SoundFont',str(p.parent if p else ''),'SoundFont (*.sf2)')
  if f:self.change(f)
 def set_original(self,value):
  self.s.original=value;self.s.save();self.t.reset()
 def dsp(self):
  d=QDialog(self);d.setWindowTitle('DSP del SoundFont · señal estéreo');layout=QVBoxLayout(d);g=QGridLayout();layout.addLayout(g);boxes={}
  tips={'compressor':'Compresor RMS estéreo con rodilla suave, ataque 12 ms, relajación 150 ms y compensación automática de ganancia.','reverb':'Reverberación estéreo difusa de 2,4 s; aumenta la mezcla de sala.','chorus':'Tres voces de retardo moduladas y desfasadas para ensanchar y engrosar el sonido.','ceiling':'Techo máximo de salida en dBFS. Solo reduce los picos que lo superan; no aumenta el volumen.'}
  for i,(key,name,suffix) in enumerate((('bass','Graves',' dB'),('mid','Medios',' dB'),('treble','Agudos',' dB'),('compressor','Compresión',' %'),('reverb','Reverberación',' %'),('chorus','Chorus',' %'),('ceiling','Limitador · techo',' dBFS'))):
   label=QLabel(name);value=QSpinBox();value.setRange(*LIMITS[key]);value.setSuffix(suffix);value.setValue(self.s.values[key]);slider=QSlider(Qt.Horizontal);slider.setRange(*LIMITS[key]);slider.setValue(value.value());slider.setMinimumWidth(160)
   value.valueChanged.connect(slider.setValue);slider.valueChanged.connect(value.setValue);value.valueChanged.connect(lambda x,k=key:self.s.set_value(k,x));g.addWidget(label,i,0);g.addWidget(value,i,1);g.addWidget(slider,i,2);boxes[key]=value
   if key in tips:
    for w in (label,value,slider):w.setToolTip(tips[key])
  reduction=QLabel('Reducción compresor: 0,0 dB · Limitador: 0,0 dB');layout.addWidget(reduction)
  def update():
   monitor=self.t.co.monitor
   if monitor.running:cr,lr=monitor.reduction
   else:
    from preview_midi_live import service
    player=service();dsp=getattr(player,'dsp',None)
    cr,lr=dsp.reduction if player.owner is self.t.player and dsp and hasattr(dsp,'reduction') else (0.,0.)
   reduction.setText(f'Reducción compresor: {cr:.1f} dB · Limitador: {lr:.1f} dB')
  timer=QTimer(d);timer.timeout.connect(update);timer.start(80)
  reset=QPushButton('Restablecer DSP');reset.clicked.connect(lambda:[box.setValue(DEFAULT[k]) for k,box in boxes.items()]);layout.addWidget(reset);close=QPushButton('Cerrar');close.clicked.connect(d.accept);layout.addWidget(close);d.exec()
