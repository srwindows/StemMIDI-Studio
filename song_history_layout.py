"""Persistent MIDI snapshots from the coordinated-song generator, independent of project saves."""
import hashlib,json,os,re,uuid,shutil
from datetime import datetime
from pathlib import Path
import mido
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget,QGroupBox,QVBoxLayout,QHBoxLayout,QLabel,
 QSplitter,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QPushButton,
 QMenu,QMessageBox,QSizePolicy,QScrollArea,QComboBox,QGridLayout)

from history_selection import HistoryTable, selected_ids, context_row

def digest(path):
 with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

class SongStore:
 def __init__(self,workspace):
  self.workspace=Path(workspace).resolve()
  self.root=self.workspace/'song_generated'
  self.trash=self.workspace/'song_generated_trash'
  self.root.mkdir(parents=True,exist_ok=True)
  if self.root.is_symlink() or self.root.resolve().parent!=self.workspace:raise ValueError('Ruta de historial inválida')
 def save(self,editor,metadata,result):
  from piano_roll import export_file
  now=datetime.now().astimezone()
  ident=uuid.uuid4().hex
  label=re.sub(r'[^\w-]+','_',metadata['genre'],flags=re.UNICODE).strip('_')[:45] or 'MIDI'
  name=f'{label}_{now:%Y-%m-%d_%H-%M-%S}_{ident[:8]}.mid'
  tmp=self.root/('.pending-'+ident);target=self.root/ident
  tmp.mkdir()
  try:
   path=tmp/name
   export_file(editor.midi,editor.tracks,path)
   midi=mido.MidiFile(str(path))
   notes=sum(1 for track in midi.tracks for msg in track if msg.type=='note_on' and msg.velocity>0)
   if not notes:raise ValueError('El resultado no contiene notas')
   info=dict(metadata,id=ident,created=now.isoformat(),filename=name,sha256=digest(path),
     bars=int(result['bars']),duration=float(midi.length),notes=notes)
   (tmp/'metadata.json').write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8')
   for f in tmp.iterdir():
    with f.open('rb') as stream:os.fsync(stream.fileno())
   os.replace(tmp,target)
   return ident
  except BaseException:
   shutil.rmtree(tmp,ignore_errors=True);raise
 def entries(self):
  rows=[];invalid=0
  for folder in self.root.iterdir():
   if not re.fullmatch('[a-f0-9]{32}',folder.name):continue
   try:
    if folder.is_symlink() or not folder.is_dir():raise ValueError()
    e=json.loads((folder/'metadata.json').read_text(encoding='utf-8'))
    if e['id']!=folder.name:raise ValueError()
    self.path(e,verify=False)
    for key in ('genre','style','created','bpm','duration','bars','meter','notes','role'):e[key]
    datetime.fromisoformat(e['created'])
    rows.append(e)
   except (OSError,ValueError,TypeError,KeyError):invalid+=1
  return sorted(rows,key=lambda e:e['created'],reverse=True),invalid
 def path(self,e,verify=True):
  ident=e['id'];name=e['filename']
  if not re.fullmatch('[a-f0-9]{32}',ident) or Path(name).name!=name or not name.endswith('.mid'):raise ValueError('Nombre de MIDI inválido')
  folder=self.root/ident;p=folder/name
  if folder.is_symlink() or p.is_symlink() or not p.is_file():raise ValueError('MIDI ausente o no válido')
  if verify and digest(p)!=e['sha256']:raise ValueError('El MIDI ha cambiado desde su generación')
  return p
 def remove(self,e):return self.remove_many([e])
 def remove_many(self,entries):
  self.trash.mkdir(exist_ok=True)
  if self.trash.is_symlink() or self.trash.resolve().parent!=self.workspace:raise ValueError('Papelera inválida')
  moves=[(self.path(e,verify=False).parent,self.trash/e['id']) for e in entries];moved=[]
  if any(dest.exists() or dest.is_symlink() for _,dest in moves):raise ValueError('Archivo ya presente en la papelera')
  try:
   for src,dest in moves:os.rename(src,dest);moved.append((src,dest))
  except BaseException:
   for src,dest in reversed(moved):os.rename(dest,src)
   raise

class SongHistory(QGroupBox):
 def __init__(self,d):
  super().__init__('ARCHIVOS MIDI GENERADOS',d)
  self.d=d;self.store=None;self.entries={}
  lay=QVBoxLayout(self);lay.setContentsMargins(6,8,6,6);lay.setSpacing(5)
  self.table=t=HistoryTable(0,8,self)
  t.setObjectName('songHistoryTable');t.setStyleSheet('QTableWidget {font-size:12px;} QHeaderView::section {font-size:12px;}')
  t.setHorizontalHeaderLabels(['Nombre','Fecha y hora','BPM','Duración','Compases','Estilo','Métrica','Notas'])
  t.setSelectionBehavior(QAbstractItemView.SelectRows);t.setSelectionMode(QAbstractItemView.ExtendedSelection)
  t.setEditTriggers(QAbstractItemView.NoEditTriggers);t.setAlternatingRowColors(True);t.verticalHeader().hide()
  t.verticalHeader().setDefaultSectionSize(27)
  h=t.horizontalHeader();h.setSectionResizeMode(QHeaderView.Interactive);h.setMinimumSectionSize(40)
  for i,width in enumerate((75,132,44,61,78,78,53,52)):t.setColumnWidth(i,width)
  for i in (0,5):h.setSectionResizeMode(i,QHeaderView.Stretch)
  t.setSortingEnabled(True);t.sortItems(1,Qt.DescendingOrder)
  t.setContextMenuPolicy(Qt.CustomContextMenu);t.customContextMenuRequested.connect(self.menu)
  t.itemSelectionChanged.connect(self.sync);t.itemDoubleClicked.connect(lambda *_:self.open_selected())
  lay.addWidget(t,1)
  self.info=QLabel('');self.info.setWordWrap(True);lay.addWidget(self.info)
  self.open_button=QPushButton('Abrir MIDI seleccionado en Piano Roll');self.open_button.clicked.connect(self.open_selected)
  self.open_button.setProperty('allowStretch',True);lay.addWidget(self.open_button)
  self.setMinimumWidth(580)
  try:self.store=SongStore(os.environ['STEMMIDI_WORKSPACE']);self.refresh()
  except (OSError,ValueError,KeyError) as ex:self.info.setText('Historial no disponible: '+str(ex))
  self.sync()
 def selected_many(self):return [self.entries[i] for i in selected_ids(self.table) if i in self.entries]
 def selected(self):
  rows=self.selected_many();return rows[0] if len(rows)==1 else None
 def busy(self):
  return getattr(self.d.tab,'_isolated_director',None) is not None or getattr(getattr(self.d,'consolidated',None),'job',None) is not None
 def sync(self):
  self.open_button.setEnabled(self.selected() is not None)
 def refresh(self,ident=None):
  rows,invalid=self.store.entries();self.entries={e['id']:e for e in rows}
  t=self.table;t.setSortingEnabled(False);t.clearSelection();t.setRowCount(len(rows))
  for row,e in enumerate(rows):
   seconds=round(e['duration']);role={'drum':' · Batería','harmony':' · Acordes','melody':' · Melodía'}.get(e['role'],'')
   values=(e['genre']+role,datetime.fromisoformat(e['created']).strftime('%Y-%m-%d %H:%M'),
    e['bpm'],f'{seconds//60}:{seconds%60:02d}',e['bars'],e['style'],e['meter'],e['notes'])
   for col,value in enumerate(values):
    item=QTableWidgetItem();item.setData(Qt.DisplayRole,value);item.setData(Qt.UserRole,e['id'])
    item.setToolTip(f"{e['filename']}\n{e['style']}")
    if col in (2,3,4,6,7):item.setTextAlignment(Qt.AlignCenter)
    t.setItem(row,col,item)
  t.setSortingEnabled(True)
  if ident:
   for row in range(t.rowCount()):
    if t.item(row,0).data(Qt.UserRole)==ident:t.selectRow(row);break
  self.info.setText(f'{len(rows)} MIDI guardados · Cmd/Ctrl o Mayús para seleccionar varios · clic derecho para guardar o eliminar.'+(f' {invalid} entradas no válidas.' if invalid else ''))
  self.sync()
 def capture(self,metadata,result):
  if self.store is None:raise ValueError('Historial no disponible')
  ident=self.store.save(self.d.tab.piano,metadata,result)
  self.refresh(ident);return ident
 def open_selected(self):
  e=self.selected()
  if not e or self.busy():return False
  try:p=self.store.path(e)
  except (OSError,ValueError,KeyError) as ex:self.info.setText(str(ex));return False
  if self.d.tab.piano.insert_generated_midi(p):
   self.info.setText('MIDI abierto en Piano Roll · Deshacer disponible.');return True
  self.info.setText('No se pudo abrir el MIDI seleccionado.');return False
 def menu(self,pos):
  if self.busy() or not context_row(self.table,pos):return
  n=len(self.selected_many())
  menu=QMenu(self);op=menu.addAction('Abrir MIDI seleccionado en Piano Roll');op.setEnabled(n==1)
  save=menu.addAction('Guardar MIDI…' if n==1 else f'Guardar {n} MIDI seleccionados…')
  delete=menu.addAction('Eliminar MIDI…' if n==1 else f'Eliminar {n} MIDI seleccionados…')
  action=menu.exec(self.table.viewport().mapToGlobal(pos))
  if action==op:self.open_selected()
  elif action==save:self.save_selected()
  elif action==delete:self.delete_selected()
 def save_selected(self):
  entries=self.selected_many()
  if not entries or self.busy():return False
  try:
   from history_midi_export import export_selected_midis
   items=[(self.store.path(e),Path(e['filename']).stem) for e in entries];saved=export_selected_midis(self,items)
   if saved:self.info.setText('MIDI guardado: '+str(saved[0]) if len(saved)==1 else f'{len(saved)} MIDI guardados en {saved[0].parent}')
   return bool(saved)
  except (OSError,ValueError,TypeError,KeyError) as ex:self.info.setText('No se pudo guardar MIDI: '+str(ex));return False
 def delete_selected(self,confirm=True):
  entries=self.selected_many()
  if not entries or self.busy():return False
  try:
   paths={self.store.path(e,verify=False).resolve() for e in entries};editor=self.d.tab.piano
   refs=[getattr(editor,'current_path',None)]+[s.get('path') for s in list(getattr(editor,'history',[]))+list(getattr(editor,'future',[])) if isinstance(s,dict)]
   if any(r and Path(r).resolve() in paths for r in refs):
    self.info.setText('No se ha eliminado nada: Piano Roll o Deshacer/Rehacer utiliza un MIDI seleccionado.');return False
   n=len(entries);msg=f"¿Enviar {entries[0]['filename']} a la papelera?" if n==1 else f'¿Enviar los {n} MIDI seleccionados a la papelera?'
   if confirm and QMessageBox.question(self,'Eliminar MIDI',msg,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return False
   self.store.remove_many(entries);self.refresh();self.info.setText(f'{n} MIDI enviados a la papelera.');return True
  except (OSError,ValueError,KeyError) as ex:self.info.setText('No se pudo eliminar: '+str(ex));return False

def reflow_song(d):
 from director_generators_layout import compact_combo
 page=d.song_page;page.setObjectName('compactSongPage')
 scroll=page.findChild(QScrollArea,'directorSongScroll')
 contents=scroll.widget();layout=contents.layout();form=layout.itemAt(0).widget();blocks=form.layout()
 # Explanations remain available as tooltips rather than taking two full rows.
 for i in range(2):
  label=blocks.itemAt(i).widget();label.hide()
 form.setToolTip('\n'.join(blocks.itemAt(i).widget().text() for i in range(2)))
 blocks.setContentsMargins(4,4,4,4);blocks.setSpacing(4)
 form.setTitle('');form.setFlat(True)
 layout.setContentsMargins(2,2,2,2);layout.setSpacing(0)
 for group in form.findChildren(QGroupBox):
  group.layout().setContentsMargins(5,10,5,4);group.layout().setSpacing(3)
 for key,slider in {**d._song_sliders,**d._neural_sliders}.items():
  row=slider.parentWidget().layout();spin=d._song_controls.get(key) or {'creativity':d.neural_creativity,'density':d.neural_density}[key]
  label=row.itemAt(0).widget();label.setFixedWidth(151 if key in d._song_sliders else 132)
  slider.setProperty('allowWideSlider',True);slider.setFixedWidth(84);slider.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
  spin.setFixedSize(62 if key in d._neural_sliders else 53,22)
  row.setStretch(1,0);row.setContentsMargins(0,0,0,0);row.setSpacing(4);row.addStretch(1)
 for combo,width in ((d.song_source,150),(d.song_style,158),(d.song_substyle,172),(d.song_engine,185)):
  compact_combo(combo,width);combo.setFixedHeight(22);combo.currentTextChanged.connect(combo.setToolTip);combo.setToolTip(combo.currentText())
  parent=combo.parentWidget()
  if parent and parent.layout() and parent.layout().indexOf(combo)>=0:
   row=parent.layout();row.setStretch(row.indexOf(combo),0);row.addStretch(1)
 # Engine row keeps its buttons alongside the engine, not stretched across the window.
 for b in (d.review_engine,d.approve_neural,d.restore_neural):
  b.setProperty('allowStretch',True);b.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed);b.setFixedHeight(22)
 d.review_state.setWordWrap(True)
 # Two columns: all structure controls at left, style and motor at right.
 structure,direction,engine=[blocks.itemAt(i).widget() for i in (2,3,4)]
 for g in (structure,direction,engine):blocks.removeWidget(g)
 grid=structure.layout();rows=[]
 while grid.count():rows.append(grid.takeAt(0).widget())
 grid.setColumnStretch(0,1);grid.setColumnStretch(1,0);grid.setVerticalSpacing(2)
 for i,widget in enumerate(rows):grid.addWidget(widget,i,0)
 dg=direction.layout();ds=[]
 while dg.count():ds.append(dg.takeAt(0).widget())
 for i,widget in enumerate(ds):dg.addWidget(widget,i,0)
 dg.setColumnStretch(0,1);dg.setColumnStretch(1,0)
 # Short but complete descriptions remain readable in the narrower box.
 d.song_style_info.setWordWrap(True)
 ew=engine.layout();er=ew.itemAt(0).layout()
 er.removeWidget(d.review_engine);er.itemAt(0).widget().setFixedWidth(49)
 er.addStretch(1)
 management=ew.itemAt(1).layout()
 for button,caption in ((d.approve_neural,'Instalar modelo…'),(d.restore_neural,'Restaurar modelo…')):
  button.setToolTip(button.text()+' · '+button.toolTip());button.setText(caption)
 d.review_engine.setText('Revisar');d.review_engine.setToolTip('Revisar candidato · '+d.review_engine.toolTip())
 for button in (d.review_engine,d.approve_neural,d.restore_neural):button.setMinimumWidth(0)
 # Review/approval buttons use two uncluttered rows.
 er.addWidget(d.review_engine)
 neuron=ew.itemAt(2).layout()
 cells=[]
 while neuron.count():
  item=neuron.takeAt(0)
  if item.widget():cells.append(item.widget())
 ew.removeItem(neuron)
 for i,cell in enumerate(cells):ew.insertWidget(2+i,cell)
 right=QWidget(form);rr=QVBoxLayout(right);rr.setContentsMargins(0,0,0,0);rr.setSpacing(4)
 rr.addWidget(direction);rr.addWidget(engine);rr.addStretch(1)
 columns=QHBoxLayout();columns.setContentsMargins(0,0,0,0);columns.setSpacing(6)
 columns.addWidget(structure,1);columns.addWidget(right,1)
 blocks.addLayout(columns)
 # Keep structure preview on screen even when controls need vertical scrolling.
 layout.removeWidget(d.timeline);layout.removeWidget(d.song_status)
 while layout.count()>1:layout.takeAt(1)
 d.timeline.setMinimumHeight(170);d.timeline.setMaximumHeight(16777215)
 d.timeline.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
 d.timeline.setStyleSheet('font-size:13px;')
 d.song_status.setWordWrap(True)
 page.layout().removeWidget(scroll)
 split=QSplitter(Qt.Horizontal,page);split.setChildrenCollapsible(False)
 left=QWidget(split);left.setMinimumWidth(620)
 ll=QVBoxLayout(left);ll.setContentsMargins(0,0,0,0);ll.setSpacing(4)
 scroll.setMinimumHeight(0);scroll.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
 ll.addWidget(scroll,3)
 view=QGroupBox('ESTRUCTURA DE LA CANCIÓN',left);vl=QVBoxLayout(view);vl.setContentsMargins(5,8,5,5);vl.addWidget(d.timeline)
 ll.addWidget(view,2);ll.addWidget(d.song_status)
 d.song_history=SongHistory(d);split.addWidget(left);split.addWidget(d.song_history);split.setStretchFactor(0,1);split.setStretchFactor(1,1);split.setSizes([650,590])
 page.layout().addWidget(split,1)
 # One compact footer row frees vertical room for the plan.
 footer=d.song_actions.layout()
 buttons=(d.preview_song,d.generate_song,d.song_only_drum,d.song_only_harmony,d.song_only_melody)
 while footer.count():
  item=footer.takeAt(0);row=item.layout()
  if row:
   while row.count():row.takeAt(0)
 row=QHBoxLayout();row.setSpacing(6)
 for b in buttons:
  b.setProperty('allowStretch',True);b.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed);row.addWidget(b)
 row.addStretch(1);footer.addLayout(row);footer.setContentsMargins(4,2,4,2)
 page.setStyleSheet('QWidget#compactSongPage QComboBox, QWidget#compactSongPage QSpinBox {min-height:0px;padding:1px 4px;} QWidget#compactSongPage QPushButton {min-height:0px;padding:2px 6px;}')

