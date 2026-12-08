"""One playback/recording transport for the Director, using the shared audio route."""
import math,time,bisect
from pathlib import Path
import mido
from PySide6.QtCore import Qt,QTimer,Signal,QThread,Slot,QMetaObject,QEvent,QPoint,QSize,QRect,QObject
from PySide6.QtGui import QPainter,QColor,QFont
from PySide6.QtWidgets import QWidget,QHBoxLayout,QVBoxLayout,QLabel,QPushButton,QSpinBox,QSlider,QApplication,QSizePolicy,QGridLayout,QTabBar,QButtonGroup
from piano_roll import TimelineSlider


class ClickAudio(QObject):
 """Low latency CoreAudio PCM click; no QSoundEffect cross-thread GUI objects."""
 failed=Signal(str)
 def __init__(self,paths,device,rate):
  super().__init__();self.paths=tuple(paths);self.device=device;self.rate=rate;self._volume=35;self.stream=None;self.rendered=0
  import queue
  self.queue=queue.SimpleQueue();self.samples=[];self.current=None;self.offset=0
 @Slot(int)
 def volume(self,value):self._volume=value
 @Slot()
 def setup(self):
  try:
   import wave,numpy as np,sounddevice as sd
   for path in self.paths:
    with wave.open(str(path),'rb') as w:
     rate=w.getframerate();data=np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').astype(np.float32)/32768
    if self.rate!=rate:data=np.interp(np.arange(round(len(data)*self.rate/rate))*rate/self.rate,np.arange(len(data)),data).astype(np.float32)
    self.samples.append(data)
   self.stream=sd.OutputStream(device=self.device,samplerate=self.rate,channels=2,dtype='float32',blocksize=256,latency='low',callback=self.audio);self.stream.start()
  except Exception as ex:self.failed.emit(str(ex))
 def audio(self,outdata,frames,timeinfo,status):
  outdata.fill(0)
  while not self.queue.empty():
   accent=self.queue.get_nowait();self.current=self.samples[1 if accent else 0];self.offset=0;self._accent=accent
  if self.current is None:return
  size=min(frames,len(self.current)-self.offset)
  if size>0:
   outdata[:size,:]=self.current[self.offset:self.offset+size,None]*(self._volume/100*(1 if self._accent else .65));self.offset+=size;self.rendered+=size
  if self.offset>=len(self.current):self.current=None
 @Slot(bool)
 def trigger(self,accent):
  if self.stream is not None and self.samples:self.queue.put(bool(accent))
 @Slot()
 def shutdown(self):
  stream=self.stream;self.stream=None
  if stream is not None:
   try:stream.abort();stream.close()
   except Exception:pass

class MidiTimeline:
 """Map audio milliseconds to real MIDI ticks, including tempo/meter changes."""
 def __init__(self,path):
  m=mido.MidiFile(str(path));self.ppq=m.ticks_per_beat;self.times=[0.];self.ticks=[0];self.tempos=[500000];self.meter_ticks=[0];self.meters=[(4,4,1)]
  t=0;sec=0.;tempo=500000;last=0
  for msg in mido.merge_tracks(m.tracks):
   t+=msg.time;sec+=mido.tick2second(t-last,self.ppq,tempo);last=t
   if msg.type=='set_tempo':
    tempo=msg.tempo;self.times.append(sec);self.ticks.append(t);self.tempos.append(tempo)
   elif msg.type=='time_signature':
    n,d,b=self.meters[-1];span=self.ppq*4*n/d
    bar=b+math.ceil((t-self.meter_ticks[-1])/span)
    self.meter_ticks.append(t);self.meters.append((msg.numerator,msg.denominator,bar))
  self.end=t;self.duration=round(sec*1000);self.bars=max(1,self.position(max(0,t-1))[0])
 def tick(self,ms):
  sec=max(0,ms)/1000;i=bisect.bisect_right(self.times,sec)-1
  return min(self.end,self.ticks[i]+mido.second2tick(sec-self.times[i],self.ppq,self.tempos[i]))
 def position(self,tick):
  i=bisect.bisect_right(self.meter_ticks,tick)-1;n,d,b=self.meters[i];pulse=self.ppq*4/d
  off=max(0,tick-self.meter_ticks[i]);beats=int(off//pulse)
  return b+beats//n,beats%n+1,round(off%pulse),n,d

class MidiActivityGrid(QWidget):
 """Three pitch bands, timeline cells marked exclusively by incoming notes."""
 def __init__(self,parent):
  super().__init__(parent);self.cells=set();self.columns=48;self.setFixedHeight(24)
 def clear(self):self.cells.clear();self.update()
 def note(self,tick,note,total):
  cell=(min(2,note//43),min(self.columns-1,max(0,int(tick*self.columns/max(1,total)))))
  if cell not in self.cells:self.cells.add(cell);self.update()
 def paintEvent(self,event):
  p=QPainter(self);w=self.width()/self.columns;h=self.height()/3
  for row in range(3):
   for col in range(self.columns):
    p.fillRect(round(col*w),round((2-row)*h),max(1,round(w)-2),max(1,round(h)-2),QColor('#52e6c8' if (row,col) in self.cells else '#203f55'))

class TransportMeters(QWidget):
 """Real stereo RMS/peak, or actual MIDI velocity and maximum, never artificial audio."""
 def __init__(self,parent):
  super().__init__(parent);self.values=(0.,0.,0.,0.);self.shown=[0.,0.];self.held=[0.,0.];self.hold_until=[0.,0.];self._meter_at=time.monotonic();self.midi=False;self.setMinimumSize(252,68);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);self.setFixedHeight(70)
  self.setToolTip('Barra: pico actual L/R del PCM reproducido, después del volumen digital. Marca turquesa: RMS; blanca: pico retenido. Durante la entrada MIDI: salida PCM real del instrumento seleccionado.')
 def set_levels(self,values,midi=False,active=False):
  state=tuple(values);now=time.monotonic();dt=max(.001,min(.2,now-self._meter_at));self._meter_at=now
  changed=self.values!=state or self.midi!=midi;self.values=state
  if self.midi!=midi or (not active and not any(state)):
   changed=changed or any(self.shown) or any(self.held);self.shown=[0.,0.];self.held=[0.,0.];self.hold_until=[0.,0.]
  self.midi=midi
  for i in range(2):
   target=self.fraction(state[i] if midi else state[i+2])
   shown=max(target,self.shown[i]-dt*1.8) if active or any(state) else 0.
   held=self.held[i]
   if shown>=held:held=shown;self.hold_until[i]=now+.65
   elif now>self.hold_until[i]:held=max(shown,held-dt*.7)
   changed=changed or shown!=self.shown[i] or held!=self.held[i]
   self.shown[i]=shown;self.held[i]=held
  if changed:self.update()
 def fraction(self,v):
  return max(0.,min(1.,v)) if self.midi else max(0.,min(1.,(20*math.log10(max(v,1e-8))+60)/60))
 def paintEvent(self,event):
  p=QPainter(self);p.fillRect(self.rect(),QColor('#081e32'));p.setPen(QColor('#37728e'));p.drawRect(self.rect().adjusted(0,0,-1,-1))
  p.setFont(QFont('Menlo',11,QFont.Bold));p.setPen(QColor('#9fe7e7'));p.drawText(9,15,'MIDI · VELOCIDAD / PICO' if self.midi else 'AUDIO ESTÉREO · dBFS')
  left=31;right=self.width()-14;span=max(1,right-left);segments=max(36,min(84,span//7));sw=span/segments
  for idx,name in enumerate(('V','P') if self.midi else ('L','R')):
   y=18+idx*18;p.setPen(QColor('#b9e5ef'));p.drawText(10,y+12,name)
   f=self.shown[idx];pk=self.held[idx];rms=self.fraction(self.values[idx])
   for j in range(segments):
    q=(j+1)/segments
    on= j/segments<f
    color=('#39c9e2' if q<.26 else '#36edb2' if q<.70 else '#b4ed5f' if q<.82 else '#f3c95a' if q<.94 else '#f85d6c') if on else ('#153749' if q<.8 else '#3b3442')
    p.fillRect(round(left+j*sw),y,max(2,round(sw)-2),14,QColor(color))
   if not self.midi and rms>0:p.fillRect(min(right-2,round(left+rms*span)),y+2,2,10,QColor('#79e7ff'))
   if pk>0:p.fillRect(min(right-2,round(left+pk*span)),y-1,2,16,QColor('#e9ffff'))
  p.setFont(QFont('Menlo',9));p.setPen(QColor('#9ac5d5'))
  labels=(0,32,64,96,127) if self.midi else (-60,-48,-36,-24,-12,-6,0)
  for mark in labels:
   frac=mark/127 if self.midi else (mark+60)/60
   x=round(left+frac*span);p.drawLine(x,53,x,57);txt=str(mark);w=p.fontMetrics().horizontalAdvance(txt);p.drawText(max(2,min(self.width()-w-2,x-w//2)),67,txt)

class TransportNavigation(QWidget):
 currentChanged=Signal(int)
 def __init__(self,tabs,parent):
  super().__init__(parent);self.buttons=[];self.group=QButtonGroup(self);self.group.setExclusive(True)
  layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(4);self.setFixedSize(219,101);self.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
  for i in range(tabs.count()):
   b=QPushButton(tabs.tabText(i),self);b.setObjectName('directorModuleButton');b.setCheckable(True);b.setProperty('allowStretch',True);b.setFixedSize(219,31);b.setToolTip(tabs.tabToolTip(i));b.setEnabled(tabs.isTabEnabled(i));b.setAccessibleName(b.text())
   self.group.addButton(b,i);self.buttons.append(b);layout.addWidget(b)
  self.group.idClicked.connect(self.currentChanged.emit);self.setCurrentIndex(tabs.currentIndex())
  self.setStyleSheet('QPushButton#directorModuleButton{background:#153451;border:1px solid #397cb0;border-radius:4px;color:#d9f6ff;font-size:13px;font-weight:700;padding:2px 9px;min-height:0;} QPushButton#directorModuleButton:checked{background:#087fae;border-color:#58deed;color:white;}')
 def setCurrentIndex(self,i):
  if 0<=i<len(self.buttons) and not self.buttons[i].isChecked():
   self.buttons[i].setChecked(True);self.currentChanged.emit(i)
 def currentIndex(self):return self.group.checkedId()

class TransportStatus(QLabel):
 """Keep the full accessible message; elide visually only when space is tight."""
 def setText(self,text):
  super().setText(text);self.setToolTip(text)
 def paintEvent(self,event):
  p=QPainter(self);p.setPen(QColor('#b7e4f0'));p.setFont(self.font())
  text=self.text();available=max(0,self.width()-8)
  if text.startswith('Selecciona una composición o grabación') and self.fontMetrics().horizontalAdvance(text)>available:text='Selecciona a la derecha'
  p.drawText(self.rect().adjusted(5,0,-3,0),Qt.AlignLeft|Qt.AlignVCenter,self.fontMetrics().elidedText(text,Qt.ElideRight,available))

class StatusCorner(QWidget):
 def __init__(self,tabs,info):
  super().__init__(tabs);self.tabs=tabs;self.info=info;self.expand=tabs.cornerWidget(Qt.TopRightCorner);self._width=130
  layout=QHBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(3);layout.addWidget(info,1)
  tabs.setCornerWidget(self,Qt.TopRightCorner);self.expand.setParent(self);layout.addWidget(self.expand);self.expand.show();tabs.installEventFilter(self)
  self._fit_timer=QTimer(self);self._fit_timer.setSingleShot(True);self._fit_timer.timeout.connect(self.fit);self._fit_timer.start(0)
 def sizeHint(self):return QSize(self._width,25)
 def minimumSizeHint(self):return QSize(130,25)
 def fit(self):
  width=max(130,self.tabs.width()-self.tabs.tabBar().sizeHint().width()-5)
  if width!=self._width:
   self._width=width;self.updateGeometry();self.tabs.updateGeometry()
 def eventFilter(self,obj,event):
  if event.type() in (QEvent.Resize,QEvent.Show,QEvent.LayoutRequest) and hasattr(self,"_fit_timer"):self._fit_timer.start(0)
  return False

class TransportHeader(QWidget):
 """Compact vertical module selector followed by a responsive transport."""
 def __init__(self,dialog,transport):
  super().__init__(dialog);self.dialog=dialog;self.tabs=dialog.pages;self.transport=transport;self.setFixedHeight(151);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
  layout=QHBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(16)
  self.bar=TransportNavigation(self.tabs,self);layout.addWidget(self.bar,0,Qt.AlignLeft|Qt.AlignVCenter);layout.addWidget(transport,1,Qt.AlignVCenter)
  original=self.tabs.tabBar();original.hide();self.bar.currentChanged.connect(self.tabs.setCurrentIndex);self.tabs.currentChanged.connect(self.changed)
  self.changed(self.tabs.currentIndex())
 def changed(self,index):
  self.bar.setCurrentIndex(index);self.transport.show();self.tabs.tabBar().hide();self.update_badge()

 def update_badge(self):
  d=self.dialog;p=self.transport.page
  if self.tabs.currentWidget() is not p:
   d._update_engine();return
  title='● V467 · HÍBRIDO';tip='El Director avanzado combina perfiles estadísticos, modelos neuronales validados y reglas musicales. El resultado indica qué modelos intervinieron.'
  if p.answer:
   try:
    import json
    from integration import checked_artifact
    q=json.loads(checked_artifact(p.answer,'result').read_text());req=q['request'];trace=req.get('engine_trace');drum=bool(req.get('punk_neural_drum_metrics'));harm=bool(q.get('neural_harmony_used'))
    if trace:
     candidates=trace.get('candidate_models',[]);harm=any(x.get('neural_harmony_used') for x in candidates);drum=any(x.get('neural_drums') for x in candidates)
     title='● ARREGLO · HÍBRIDO' if harm or drum else '● ARREGLO · SIMBÓLICO'
     tip='Arreglo condicionado por la armonía original. Candidatos: '+str(len(candidates))+' · armonía neuronal: '+str(sum(bool(x.get('neural_harmony_used')) for x in candidates))+' · batería neuronal: '+str(sum(bool(x.get('neural_drums')) for x in candidates))+'.'
    elif 'neural_harmony_used' in q:
     title='● V467 · HÍBRIDO' if harm or drum else '● V467 · SIMBÓLICO'
     tip='Resultado seleccionado: armonía neuronal '+('sí' if harm else 'no')+'; batería neuronal '+('sí' if drum else 'no')+'.'
   except (OSError,ValueError,KeyError,TypeError):pass
  d.model_badge.setText(title);d.model_badge.setToolTip(tip);d.model_badge.setStyleSheet('color:#55ffe0;font-weight:800')
def install_header(dialog):
 dialog.transport_header=TransportHeader(dialog,dialog.consolidated.transport)
 root=dialog.layout();root.insertWidget(root.indexOf(dialog.pages),dialog.transport_header)
 dialog.pages.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding);root.setStretch(root.indexOf(dialog.pages),1);root.setAlignment(dialog.pages,Qt.Alignment());root.setAlignment(Qt.Alignment());dialog.consolidated.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
 dialog.consolidated.transport_status_corner=StatusCorner(dialog.consolidated.layout_sections,dialog.consolidated.transport.info)

class DirectorTransport(QWidget):
 click_signal=Signal(bool);volume_signal=Signal(int)
 def __init__(self,page):
  super().__init__(page);self.page=page;self.co=page.cocomposer;self.source='generated';self.player=None;self.key=None;self.timeline=None;self._last_click=None;self._click_thread=None;self._click_audio=None;self._dragging=False
  from director_soundfont import SoundSettings
  self.sound=SoundSettings();self.co.monitor.settings=self.sound
  self._capturing=False;self._grid_index=0;self._velocity=0.;self._velocity_peak=0.;self._velocity_at=0.
  self.setObjectName('directorTransport');self.setFixedHeight(151);self.setMinimumWidth(855);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);box=QVBoxLayout(self);box.setContentsMargins(7,3,7,3);box.setSpacing(0)
  row=QHBoxLayout();row.setSpacing(12);box.addLayout(row)
  controls=QGridLayout();controls.setSpacing(4);row.addLayout(controls)
  def button(text,tip,fn,r,c):
   b=QPushButton(text,self);b.setToolTip(tip);b.setAccessibleName(tip);b.setProperty('allowStretch',True);b.setFixedSize(48,41);b.setStyleSheet("font-size:17px;font-weight:700;padding:0px;");b.clicked.connect(fn);controls.addWidget(b,r,c);return b
  self.first=button('▮◀','Volver al principio',lambda:self.seek(0),0,0)
  self.back=button('◀◀','Retroceder un compás',lambda:self.step(-1),0,1)
  self.forward=button('▶▶','Avanzar un compás',lambda:self.step(1),0,2)
  self.loop=button('↻','Bucle',lambda checked:self.co.loop.setChecked(checked),0,3);self.loop.setCheckable(True);self.loop.setChecked(self.co.loop.isChecked());self.co.loop.toggled.connect(self.loop.setChecked)
  self.play=button('▶','Reproducir selección',self.play_selection,1,0)
  self.pause=button('Ⅱ','Pausar reproducción',self.pause_playback,1,1)
  self.stop=button('■','Detener reproducción o grabación',self.stop_all,1,2)
  self.rec=button('●','Grabar teclado MIDI externo',self.record,1,3);self.rec.setStyleSheet('QPushButton{color:#ff7676;background:#45253b;border:1px solid #a75468;border-radius:4px;font-size:19px;padding:0;}')
  for widget in (self.co.loop,self.co.click,self.co.count):
   widget.setParent(self);widget.hide()
  self.co.click.setChecked(False);self.co.count.setChecked(False)
  self.co.count_bars=QSpinBox(self);self.co.count_bars.setRange(1,4);self.co.count_bars.setValue(1);self.co.count_bars.hide()
  self.volume=QSlider(Qt.Horizontal,self);self.volume.setRange(0,100);self.volume.setValue(35);self.volume.valueChanged.connect(self.volume_signal.emit);self.volume.hide()
  panel=QWidget(self);panel.setObjectName('directorLCD');panel.setMinimumWidth(345);panel.setMaximumWidth(430);panel.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);lcd=QVBoxLayout(panel);lcd.setContentsMargins(8,2,8,3);lcd.setSpacing(1);row.addWidget(panel,1)
  readings=QHBoxLayout();readings.setSpacing(5);lcd.addLayout(readings);digits=QVBoxLayout();digits.setSpacing(0);readings.addLayout(digits,1)
  clock=QHBoxLayout();clock.setSpacing(3);digits.addLayout(clock)
  self.display=QLabel('00:00:00:00');self.display.setObjectName('directorTransportDisplay');self.display.setMinimumWidth(180);clock.addWidget(self.display)
  clock.addStretch(1);self.tempo_label=QLabel('120 BPM · 4/4');self.tempo_label.setObjectName('directorLCDTempo');tempo_box=QVBoxLayout();tempo_box.setSpacing(0);tempo_box.addWidget(self.tempo_label);self.rec_tempo_label=QLabel('GRAB. 120 BPM · 4/4');self.rec_tempo_label.setObjectName('directorLCDTempo');tempo_box.addWidget(self.rec_tempo_label);clock.addLayout(tempo_box)
  self.record_lamp=QLabel('R');self.record_lamp.setAlignment(Qt.AlignCenter);self.record_lamp.setFixedSize(25,25);lamps=QVBoxLayout();lamps.setSpacing(3);lamps.addWidget(self.record_lamp);readings.addLayout(lamps)
  self.metronome=QPushButton('♩',panel);self.metronome.setObjectName('directorMetronome');self.metronome.setCheckable(True);self.metronome.setFixedSize(25,25);self.metronome.setToolTip('Metrónomo · activar/desactivar');self.metronome.setAccessibleName('Metrónomo');self.metronome.setStyleSheet('QPushButton#directorMetronome{font-size:17px;padding:0;min-height:0;min-width:0;} QPushButton#directorMetronome:checked{background:#0d967c;color:white;border:1px solid #7bffe5;}');lamps.addWidget(self.metronome);self.metronome.setChecked(self.co.click.isChecked());self.metronome.toggled.connect(self.co.click.setChecked);self.co.click.toggled.connect(self.metronome.setChecked);self.metronome.toggled.connect(self.metro_enabled)
  fields=QHBoxLayout();fields.setSpacing(6);digits.addLayout(fields)
  for name,attr in (('Total','total_label'),('Compás','bar_label'),('Pulso','beat_label'),('Div.','division_label'),('Ticks','ticks_label')):
   field=QVBoxLayout();field.setSpacing(0);caption=QLabel(name);caption.setObjectName('directorLCDCaption');field.addWidget(caption);value=QLabel('001');value.setObjectName('directorLCDNumber');field.addWidget(value);setattr(self,attr,value);fields.addLayout(field,1)
  self.grid=MidiActivityGrid(panel);lcd.addWidget(self.grid)
  row.addWidget(self.co.recording_panel,1);self.co.recording_panel.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
  meterbox=QVBoxLayout();meterbox.setSpacing(1);row.addLayout(meterbox,2);self.meters=TransportMeters(self);meterbox.addWidget(self.meters,1)
  from director_soundfont_ui import SoundBar
  self.sound_bar=SoundBar(self);meterbox.addWidget(self.sound_bar)
  self.progress=TimelineSlider(Qt.Horizontal,panel);self.progress.setProperty('allowWideSlider',True);self.progress.setRange(0,10000);self.progress.setFixedHeight(12);self.progress.setMinimumWidth(300);self.progress.setMaximumWidth(16777215);self.progress.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);self.progress.setToolTip('Posición musical; arrastra para navegar durante la reproducción');lcd.addWidget(self.progress);self.progress.sliderPressed.connect(self.drag_start);self.progress.sliderReleased.connect(self.drag_end)
  self.info=TransportStatus('Selecciona una composición o grabación a la derecha',self);self.info.setMinimumWidth(0);self.info.setFixedHeight(25);self.info.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
  self.phase_label=QLabel(self);self.phase_label.hide()
  self.setStyleSheet('QWidget#directorTransport{background:#102a43;border:1px solid #4a8db4;border-radius:5px;} QWidget#directorLCD{background:#061624;border:1px solid #2f718c;border-radius:4px;} QLabel#directorTransportDisplay{color:#77ffee;font:700 25px Menlo;} QLabel#directorLCDNumber{color:#77ffee;font:700 17px Menlo;} QLabel#directorLCDCaption{color:#a0ccd9;font-size:10px;} QLabel#directorLCDTempo{color:#b0e9e6;font:600 10px Menlo;} QPushButton:checked{background:#176f79;border:1px solid #69e9d4;} QSlider::groove:horizontal{height:5px;background:#244f70;} QSlider::sub-page:horizontal{background:#53cfe0;} QSlider::handle:horizontal{background:#58e5db;width:10px;margin:-3px 0;border-radius:4px;}')
  page.history_table.itemSelectionChanged.connect(self.selected_generated);page.history_table.itemClicked.connect(lambda *_:self.selected_generated())
  self.co.base_history.itemSelectionChanged.connect(self.selected_recording);self.co.base_history.itemClicked.connect(lambda *_:self.selected_recording())
  self.timer=QTimer(self);self.timer.setInterval(60);self.timer.timeout.connect(self.refresh);self.timer.start()
  self.meter_timer=QTimer(self);self.meter_timer.setTimerType(Qt.PreciseTimer);self.meter_timer.setInterval(25);self.meter_timer.timeout.connect(self.refresh_audio_meter);self.meter_timer.start()
  self._meter_position=None;self._meter_clock=0.
  self.co.bpm.valueChanged.connect(lambda _:self.refresh());self.co.meter.currentIndexChanged.connect(lambda _:self.refresh());self.co.bars.valueChanged.connect(lambda _:self.refresh())
  QApplication.instance().aboutToQuit.connect(self.shutdown)
  self.refresh()
 def selected_generated(self):
  if not self.page.selected_id():
   if self.source=='generated' and not self.page._history_sync:self.reset()
   return
  self.source='generated'
  self.co.base_history.blockSignals(True);self.co.base_history.clearSelection();self.co.base_history.blockSignals(False);self.co.history_controls()
  if self.key and self.key!=('generated',self.page.selected_id()):self.reset()
  if not self.page._history_sync:self.page.busy(bool(self.page.job))
  self.info.setText('Composición seleccionada · '+self.page.history_entries.get(self.page.selected_id(),{}).get('genre','MIDI'))
 def selected_recording(self):
  paths=self.co.history_paths()
  if not paths:return
  self.source='recording';self.page.clear_library_selection();self.page.answer=None
  if self.key and self.key!=('recording',str(paths[0])):self.reset()
  self.page.busy(bool(self.page.job));self.page.dialog.transport_header.update_badge();self.info.setText('Grabación seleccionada · '+self.co.base_name(paths[0]))
 def selected_midi(self):
  from integration import checked_artifact
  if self.source=='recording':
   paths=self.co.history_paths()
   if len(paths)==1 and paths[0].is_file():return paths[0]
   return None
  return checked_artifact(self.page.answer,'midi') if self.page.answer else None
 def selected_target(self):
  from integration import checked_artifact
  if self.source=='recording':
   p=self.selected_midi()
   return (('recording',str(p)),p,p) if p else (None,None,None)
  a=self.page.answer
  if not a:return None,None,None
  mid=checked_artifact(a,'midi')
  return ('generated',a['artifact_id']),checked_artifact(a,'wav') if self.sound.original else mid,mid
 def ensure_player(self):
  if self.player is None:
   from director_preview import DirectorAudioPlayer
   self.player=DirectorAudioPlayer('TRANSPORTE DIRECTOR',self);self.player.director_sound=self.sound;self.player.hide()
  return self.player
 def load_selection(self):
  try:
   key,path,mid=self.selected_target()
   if not path:self.info.setText('Selecciona un único MIDI en el historial');return False
   if key==self.key and self.player and self.player._origin:return True
   self.page.stop_preview();self.timeline=MidiTimeline(mid);p=self.ensure_player()
   p.director_recording=key[0]=="recording"
   if not p.load(path,False):return False
   self.key=key;self._last_click=None
   if not p._duration_ms:p._set_duration(self.timeline.duration)
   self.info.setText('Seleccionado · '+path.name);return True
  except (OSError,ValueError,TypeError,KeyError,EOFError) as ex:
   self.reset();self.info.setText('No se puede reproducir: '+str(ex));return False
 def is_playing(self):
  p=self.player
  return bool(p and not p._paused and (p._live_midi is not None or p._qt_active or p._play_process is not None or p._pending_play))
 def play_selection(self):
  if self.co.port:return False
  self.co.close_listen()
  if not self.load_selection():return False
  if not self.is_playing():
   if self.player._duration_ms>0 and self.player._current_ms>=self.player._duration_ms-50:self.seek(0)
   self.player.play_pause()
  return True
 def play_base(self):
  if not self.co.base:return False
  for i in range(self.co.base_history.rowCount()):
   if self.co.base_history.item(i,0).data(Qt.UserRole)==str(self.co.base):
    self.co.base_history.selectRow(i);self.selected_recording();break
  return self.play_selection()
 def pause_playback(self):
  if self.is_playing() and self.player and not self.player._pending_play:self.player.play_pause()
 def stop_all(self):
  if self.co.port:self.co.end_record()
  if self.player:self.player.stop()
  self._last_click=None;self.refresh()
 def reset(self):
  if self.player:self.player.clear()
  self.key=None;self.timeline=None;self._last_click=None
 def record(self):
  if self.co.port:return
  self.reset();self.co.record()
  if self.co.port:
   self.grid.clear();self._grid_index=0;self._capturing=True;self._velocity=0.;self._velocity_peak=0.;self._velocity_at=0.
  self.refresh()
 def seek(self,ms):
  if self.co.port:return
  if not self.player or self.key is None:
   if not self.load_selection():return
  p=self.player;p.slider.setValue(max(0,min(p._duration_ms,int(ms))));p.drag_finish();self._last_click=None;self.refresh()
 def step(self,direction):
  if self.co.port:return
  if not self.player or self.key is None:
   if not self.load_selection():return
  p=self.player;tl=self.timeline
  if tl:
   tick=tl.tick(p._current_ms);_,_,_,n,d=tl.position(tick);tempo=tl.tempos[bisect.bisect_right(tl.ticks,tick)-1];length=mido.tick2second(tl.ppq*4*n/d,tl.ppq,tempo)*1000
  else:length=240000/max(20,self.co.bpm.value())
  self.seek(p._current_ms+direction*length)
 def drag_start(self):self._dragging=True
 def drag_end(self):
  self._dragging=False
  if self.co.port:return
  if not self.load_selection():return
  self.seek(self.player._duration_ms*self.progress.value()/10000)
 def metro_enabled(self,enabled):
  self._last_click=None
  if enabled:self.ensure_click_audio()
  else:self.release_click_audio()
 def ensure_click_audio(self):
  if not self._click_thread:
   from preview_midi_live import MidiAudition
   from preview_player import AudioRoute
   try:device,rate=MidiAudition.route(AudioRoute.selector_id())
   except Exception as ex:self.metro_error(str(ex));return
   self._click_thread=QThread(self);self._click_audio=ClickAudio(self.page.tab.recorder._beeps,device,rate);self._click_audio.failed.connect(self.metro_error)
   self._click_audio._volume=self.volume.value();self._click_audio.moveToThread(self._click_thread);self._click_thread.started.connect(self._click_audio.setup);self._click_thread.finished.connect(self._click_audio.deleteLater);self.click_signal.connect(self._click_audio.trigger);self.volume_signal.connect(self._click_audio.volume);self._click_thread.start()
 @Slot(str)
 def metro_error(self,message):self.info.setText('Metrónomo: '+message)
 def metro_tick(self,accent):
  self.ensure_click_audio();self.click_signal.emit(accent)
 def release_click_audio(self):
  if self._click_thread:
   QMetaObject.invokeMethod(self._click_audio,'shutdown',Qt.BlockingQueuedConnection);self._click_thread.quit();self._click_thread.wait();self._click_thread=None;self._click_audio=None
 def shutdown(self):
  self.reset();self.release_click_audio()
 def refresh_audio_meter(self):
  if self.co.port is not None or self.co.monitor.running:
   self.meters.set_levels(self.co.monitor.levels,active=True);return
  p=self.player
  if not p or not self.is_playing() or p._pending_play:
   self._meter_position=None;self.meters.set_levels((0.,0.,0.,0.));return
  now=time.monotonic();position=p._position()
  # Qt's native position can be quantized. Interpolate the actual PCM cursor
  # between native position notifications, bounded to one notification interval.
  if self._meter_position!=position:
   self._meter_position=position;self._meter_clock=now
  elif p._qt_active and not p._paused:
   position+=min(100.,max(0.,(now-self._meter_clock)*1000))*float(p.speed.currentData() or 1.)
  self.meters.set_levels(p._live_midi.levels if p._live_midi is not None else p._measured_vu.sample_at(position),active=True)
 def refresh(self):
  c=self.co;recording=c.port is not None;busy=bool(self.page.job);now=time.monotonic()
  if not self.isVisible() and not recording and not self.is_playing() and not self._capturing:return
  was_capturing=self._capturing
  if was_capturing:
   total_ticks=round(c.rec_bars*480*4*c.rec_meter[0]/c.rec_meter[1])
   for tick,msg in c.messages[self._grid_index:]:
    if msg.type=='note_on' and msg.velocity>0:
     self.grid.note(tick,msg.note,total_ticks);self._velocity=msg.velocity/127;self._velocity_peak=max(self._velocity_peak,self._velocity);self._velocity_at=now
   self._grid_index=len(c.messages)
   if not recording:self._capturing=False
  bar=beat=division=1;sub=0;ms=0;progress=0.;total=c.bars.value();bpm=c.bpm.value();n,d=c.meter.currentData();ppq=480;phase='';levels=(0.,0.,0.,0.)
  if recording:
   total=c.rec_bars;bpm=c.rec_bpm;n,d=c.rec_meter;phase=c.rec_phase;elapsed=now-c.start
   if phase=='count':
    beat=int(math.floor(elapsed/c.beat_seconds))%n+1;phase='CLAQUETA'
   elif phase=='waiting':phase='ESPERANDO MIDI'
   else:
    ms=max(0,round(elapsed*1000));pulse=max(0,elapsed/c.beat_seconds);beats=int(pulse);bar=min(total,beats//n+1);beat=beats%n+1;sub=int(pulse%1*480*4/d);progress=max(0,min(1,pulse/(total*n)));phase='GRABANDO'
   velocity=self._velocity*max(0.,1-(now-self._velocity_at)/.35);peak=self._velocity_peak
   levels=(velocity,peak,velocity,peak);self.info.setText(c.detail.text())
  elif self.player and self.key and self.timeline and (self.is_playing() or self.player._paused or self.player._current_ms>0):
   p=self.player;tl=self.timeline;ms=p._position() if self.is_playing() else p._current_ms;tick=tl.tick(ms);bar,beat,sub,n,d=tl.position(tick);total=tl.bars;ppq=tl.ppq
   bpm=mido.tempo2bpm(tl.tempos[bisect.bisect_right(tl.ticks,tick)-1]);progress=min(1,ms/max(1,p._duration_ms))
   self.info.setText(p.status.text()+' · '+p.filename.text())
   if self.is_playing() and not p._pending_play:levels=p._measured_vu.sample_at(ms)
   if self.is_playing() and c.click.isChecked() and (bar,beat)!=self._last_click:self._last_click=(bar,beat);self.metro_tick(beat==1)
   if c.loop.isChecked() and not self.is_playing() and ms>0 and ms>=p._duration_ms-50:self.seek(0);self.play_selection()
  elif c.detail.text().startswith('No se reciben notas MIDI'):self.info.setText(c.detail.text())
  # Position is independent of MIDI occupancy.
  division=int(sub//max(1,ppq/4))+1
  ticks=int(sub%max(1,ppq/4));seconds,frame=divmod(max(0,int(ms))*30//1000,30);minutes,sec=divmod(seconds,60);hour,minute=divmod(minutes,60)
  self.display.setText(f'{hour:02d}:{minute:02d}:{sec:02d}:{frame:02d}')
  for label,data in ((self.bar_label,f'{min(bar,total):03d}'),(self.total_label,f'{total:03d}'),(self.beat_label,f'{beat:02d}'),(self.division_label,f'{division:02d}'),(self.ticks_label,f'{ticks:03d}'),(self.tempo_label,f'{bpm:.0f} BPM · {n}/{d}'),(self.phase_label,phase)):
   if label.text()!=data:label.setText(data)
  blink=recording and int(now*2)%2==0
  if self.record_lamp.property('lit')!=blink:
   self.record_lamp.setProperty('lit',blink);self.record_lamp.setStyleSheet('font:bold 17px Menlo;border-radius:4px;background:'+('#ed364d;color:#fff' if blink else '#331c29;color:#89505c')+';')
  rec_n,rec_d=c.meter.currentData();rec_txt=f'GRAB. {c.bpm.value()} BPM · {rec_n}/{rec_d}'
  if self.rec_tempo_label.text()!=rec_txt:self.rec_tempo_label.setText(rec_txt)
  # Recording is always shown explicitly; playback retains the real source tempo.
  self.rec_tempo_label.setVisible(bool(not recording and self.player and (self.is_playing() or self.player._paused or self.player._current_ms>0)))
  if recording or c.monitor.running:self.meters.set_levels(c.monitor.levels,active=True)
  elif not self.is_playing():self.meters.set_levels((0.,0.,0.,0.))
  else:self.refresh_audio_meter()
  if not self._dragging:self.progress.setValue(round(progress*10000))
  for b in (self.first,self.back,self.play,self.pause,self.forward,self.progress):b.setEnabled(not recording and not busy)
  self.rec.setEnabled(not recording and not busy);self.stop.setEnabled(recording or bool(self.key));c.count_bars.setEnabled(not recording and not busy)
