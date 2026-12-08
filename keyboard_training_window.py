"""Non-modal, parent-owned training workspace with independent controls."""
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QCheckBox,QComboBox,QSpinBox,QSlider,QPushButton,QListWidget,QListWidgetItem,QAbstractItemView,QGroupBox)
from catalog_router import CAT,candidates
import keyboard_learning as kl
LABELS={'dynamics':'Dinámica (velocidad)','articulation':'Articulaciones y duraciones','legato':'Ligaduras / continuidad de notas','harmony':'Armonía y transiciones de acordes','rhythm':'Ritmo / ataques y percusión'}
def enabled():
 try:return bool(kl.read(kl.root()/'settings.json',{}).get('enabled',False))
 except (OSError,ValueError,KeyError):return False
class TrainingWindow(QDialog):
 def __init__(self,co):
  super().__init__(co,Qt.Tool);self.co=co;self.page=co.page
  self.setObjectName('keyboardTrainingWindow');self.setWindowTitle('Reentrenamiento musical personal');self.setModal(False);self.setSizeGripEnabled(True);self.resize(780,585)
  self.setStyleSheet("""
  QDialog{background:#101F38;color:#E6F7FF;} QLabel,QCheckBox{color:#DAEBFB;}
  QGroupBox{border:1px solid #3878B8;border-radius:5px;margin-top:10px;padding:7px;font-weight:600;color:#80E6E3;}
  QGroupBox::title{subcontrol-origin:margin;left:8px;padding:0 4px;}
  QComboBox,QSpinBox,QListWidget{background:#142A46;color:#E6F7FF;border:1px solid #3878B8;border-radius:4px;padding:3px;}
  QComboBox QAbstractItemView{background:#142A46;color:#E6F7FF;selection-background-color:#2366A6;}
  QListWidget::item:selected{background:#2366A6;color:white;} QPushButton{background:#164A83;color:#E6F7FF;border:1px solid #3878B8;border-radius:4px;padding:5px 9px;}
  QPushButton:disabled{color:#66809B;background:#16283D;border-color:#334C64;}
  """)
  root=QVBoxLayout(self);root.setSpacing(7)
  self.use=QCheckBox('Utilizar perfiles personales aprobados en las próximas composiciones');self.use.setChecked(enabled());self.use.toggled.connect(self.toggle_use);root.addWidget(self.use)
  self.use.setToolTip('Desactivado: el motor original trabaja sin aplicar el aprendizaje personal. Entrenar no activa este interruptor.')
  def section(title):
   box=QGroupBox(title);root.addWidget(box);grid=QGridLayout(box);grid.setHorizontalSpacing(9);grid.setVerticalSpacing(4);return grid
  g=section('01 · Identidad musical')
  self.genre=QComboBox();self.style=QComboBox();self.instrument=QComboBox()
  for k in sorted(CAT,key=str.casefold):self.genre.addItem(k,k)
  for i,n in enumerate(co.names):self.instrument.addItem(n,i)
  for j,(label,w) in enumerate((('Género',self.genre),('Estilo / subgénero',self.style),('Instrumento',self.instrument))):g.addWidget(QLabel(label),0,j);g.addWidget(w,1,j)
  self.genre.currentIndexChanged.connect(self.styles);self.style.currentIndexChanged.connect(self.refresh);self.instrument.currentIndexChanged.connect(self.refresh)
  g=section('02 · Aspectos que aprender')
  self.dimensions={}
  for i,(k,label) in enumerate(LABELS.items()):
   c=QCheckBox(label);c.setChecked(k in ('dynamics','articulation'));c.toggled.connect(self.refresh);self.dimensions[k]=c;g.addWidget(c,i//2,i%2)
  self.dimensions['harmony'].setToolTip('Requiere grabar varios acordes simultáneos; las peticiones armónicas explícitas conservan prioridad.')
  self.dimensions['legato'].setToolTip('Aprende la conexión de ataques y la duración de las notas MIDI, sin fundir notas distintas.')
  g=section('03 · Grabación de ejemplos con teclado externo')
  self.input=QComboBox();self.sync_ports();g.addWidget(QLabel('Entrada MIDI'),0,0);g.addWidget(self.input,0,1,1,3)
  self.port_refresh=QPushButton('Actualizar');self.port_refresh.clicked.connect(self.refresh_ports);g.addWidget(self.port_refresh,0,4)
  self.bpm=QSpinBox();self.bpm.setRange(20,300);self.bpm.setValue(co.bpm.value());self.bars=QSpinBox();self.bars.setRange(1,256);self.bars.setValue(co.bars.value())
  self.meter=QComboBox()
  for i in range(co.meter.count()):self.meter.addItem(co.meter.itemText(i),co.meter.itemData(i))
  self.meter.setCurrentIndex(co.meter.currentIndex())
  for col,(txt,spin) in enumerate((('BPM',self.bpm),('Compases',self.bars))):
   row=QHBoxLayout();row.addWidget(QLabel(txt));row.addWidget(spin);slider=QSlider(Qt.Horizontal);slider.setRange(spin.minimum(),spin.maximum());slider.setValue(spin.value());slider.setMaximumWidth(130);slider.valueChanged.connect(spin.setValue);spin.valueChanged.connect(slider.setValue);row.addWidget(slider);g.addLayout(row,1,col*2,1,2)
  g.addWidget(self.meter,1,4)
  self.click=QCheckBox('Metrónomo');self.click.setChecked(co.click.isChecked());self.count=QCheckBox('Preconteo');self.count.setChecked(co.count.isChecked());g.addWidget(self.click,2,0);g.addWidget(self.count,2,1)
  self.rec=QPushButton('● Grabar toma');self.stop=QPushButton('■ Detener');self.rec.clicked.connect(self.record);self.stop.clicked.connect(co.end_record);g.addWidget(self.rec,2,2);g.addWidget(self.stop,2,3);self.clock=QLabel('001 : 01 : 000');g.addWidget(self.clock,2,4)
  root.addWidget(QLabel('04 · Tomas del historial (selección múltiple)'))
  self.takes=QListWidget();self.takes.setSelectionMode(QAbstractItemView.ExtendedSelection);self.takes.setMinimumHeight(75);self.takes.itemSelectionChanged.connect(self.refresh);root.addWidget(self.takes,1)
  self.status=QLabel();self.status.setWordWrap(True);root.addWidget(self.status)
  self.info=QLabel();self.info.setWordWrap(True);root.addWidget(self.info)
  buttons=QHBoxLayout();root.addLayout(buttons)
  self.train=QPushButton('Reentrenar selección');self.approve=QPushButton('Aprobar perfil');self.disable=QPushButton('Desactivar perfil');self.close_btn=QPushButton('Cerrar')
  for w in (self.train,self.approve,self.disable,self.close_btn):buttons.addWidget(w)
  self.train.clicked.connect(lambda:self.submit('keyboard_train'));self.approve.clicked.connect(lambda:self.submit('keyboard_promote'));self.disable.clicked.connect(lambda:self.submit('keyboard_disable'));self.close_btn.clicked.connect(self.close)
  g,st=self.page.catalog_genre.currentData(),self.page.catalog_style.currentData()
  if not g:
   for _,_,opts in candidates(self.page.prompt.toPlainText()):
    if len(opts)==1:g,st=opts[0];break
  if g in CAT:self.genre.setCurrentIndex(self.genre.findData(g))
  self.styles()
  if st and self.style.findData(st)>=0:self.style.setCurrentIndex(self.style.findData(st))
  pr=co.analysis['programs'][0] if co.analysis and len(co.analysis['programs'])==1 else co.instrument.currentData();self.instrument.setCurrentIndex(self.instrument.findData(pr))
  self._paths=None;self._snapshot=None;self._candidate=None;self.update_takes()
  self.timer=QTimer(self);self.timer.setInterval(250);self.timer.timeout.connect(self.tick);self.timer.start();self.refresh()
 def toggle_use(self,on):
  try:kl.write(kl.root()/'settings.json',{'enabled':bool(on)})
  except (OSError,ValueError) as ex:self.info.setText(str(ex))
 def styles(self,*_):
  self.style.blockSignals(True);self.style.clear();self.style.addItem('General (género)',None)
  for s in sorted(CAT[self.genre.currentData()],key=str.casefold):
   if s!='General':self.style.addItem(s,s)
  self.style.blockSignals(False);self.refresh()
 def sync_ports(self):
  self.input.clear()
  for i in range(self.co.input.count()):self.input.addItem(self.co.input.itemText(i),self.co.input.itemData(i))
  self.input.setCurrentIndex(max(0,self.input.findData(self.co.input.currentData())))
 def refresh_ports(self):
  self.co.refresh_ports();self.sync_ports()
 def record(self):
  co=self.co
  if co.port or self.page.job:return
  for own,source in ((self.input,co.input),(self.instrument,co.instrument),(self.meter,co.meter)):source.setCurrentIndex(source.findData(own.currentData()))
  co.bpm.setValue(self.bpm.value());co.bars.setValue(self.bars.value());co.click.setChecked(self.click.isChecked());co.count.setChecked(self.count.isChecked());co.record();self.tick()
 def update_takes(self):
  paths=tuple(sorted(self.co.source_root().glob('*.mid'),key=lambda p:p.stat().st_mtime,reverse=True))
  if paths==getattr(self,'_paths',None):return
  selections={i.data(Qt.UserRole) for i in self.takes.selectedItems()};previous=set(getattr(self,'_paths',None) or ());self._paths=paths
  if not selections:selections={str(p) for p in self.co.history_paths()}
  self.takes.blockSignals(True);self.takes.clear()
  for p in paths:
   item=QListWidgetItem(self.co.base_name(p));item.setData(Qt.UserRole,str(p));item.setToolTip(str(p.name));self.takes.addItem(item)
   item.setSelected(str(p) in selections or (p not in previous and p==self.co.base))
  self.takes.blockSignals(False)
 def refresh(self,*_):
  if not hasattr(self,'train') or not hasattr(self,'_paths'):return
  busy=bool(self.page.job or self.co.port);self._candidate=None
  try:
   z=kl.state(self.genre.currentData(),self.style.currentData(),self.instrument.currentData());c=z['candidate'];a=z['active'];self._candidate=c['id'] if c else None
   text=f"Tomas acumuladas: {z['samples']} · Perfil aprobado: "+('Sí' if a else 'No')
   if c:
    from keyboard_learning_options import dimensions
    text+=f"\nCandidato: {c['notes']} notas · {c['groups']} compases · "+', '.join(LABELS[x] for x in dimensions(c))
    missing=set(c.get('requested_dimensions',()))-dimensions(c)
    if missing:text+='\nSin evidencia suficiente: '+', '.join(LABELS[x] for x in missing)
   self.status.setText(text)
   self.train.setEnabled(not busy and bool(self.takes.selectedItems()) and any(c.isChecked() for c in self.dimensions.values()));self.approve.setEnabled(not busy and bool(c and (not a or a['id']!=c['id'])));self.disable.setEnabled(not busy and bool(a))
  except Exception as ex:self.status.setText(str(ex));self.train.setEnabled(False);self.approve.setEnabled(False);self.disable.setEnabled(False)
  for w in (self.genre,self.style,self.instrument,self.input,self.port_refresh,self.bpm,self.bars,self.meter,self.click,self.count,*self.dimensions.values(),self.takes,self.use):w.setEnabled(not busy)
  self.rec.setEnabled(not busy and self.input.currentData() is not None);self.stop.setEnabled(self.co.port is not None)
 def tick(self):
  if not self.isVisible():return
  self.update_takes();self.clock.setText(self.co.clock.text())
  self.info.setText(self.co.display_info.text() if self.co.port else self.page.status.text());self.refresh()
 def submit(self,action):
  if self.page.job or self.co.port:return
  z={'genre':self.genre.currentData(),'style':self.style.currentData(),'program':self.instrument.currentData()}
  if action=='keyboard_train':z.update(sources=[{'path':i.data(Qt.UserRole)} for i in self.takes.selectedItems()],dimensions=[k for k,w in self.dimensions.items() if w.isChecked()])
  elif action=='keyboard_promote':z['candidate']=self._candidate
  self.page.stop_preview();self.page.request(action,extra={'keyboard':z});self.tick()
