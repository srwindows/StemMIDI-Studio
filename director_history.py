"""Personal composition history and reusable prompt presets; scoped to the active workspace."""
from pathlib import Path
from datetime import datetime
import contextlib,hashlib,json,os,re,sqlite3,wave
from PySide6.QtCore import Qt,QSignalBlocker,Signal
from PySide6.QtWidgets import (QGroupBox,QVBoxLayout,QGridLayout,QLabel,QComboBox,QPushButton,
 QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QMenu,QMessageBox,QInputDialog,QSizePolicy,QWidget,QTreeWidget,QTreeWidgetItem,QWidgetAction)
from history_selection import HistoryTable, selected_ids, context_row
P=__import__("pathlib").Path(__import__("os").environ["STEMMIDI_ENGINE_ROOT"]).resolve()
FILES={'midi':'composition.mid','wav':'composition.wav','result':'result.json','bass_wav':'bajo_808.wav','voice_wav':'voz_guia.wav','voice_mix':'mezcla_con_voz.wav','voice_midi':'voz_melodia.mid'}
GENERIC=[
 ('Punk · 64 compases','Una canción punk de 64 compases, 4/4;',42000),
 ('Rock · banda','Rock, 64 compases, 4/4, a 120 BPM;',42),
 ('Piano solo · balada','Una canción solo piano de 64 compases, a 75 BPM, en La menor;',42),
 ('Jazz · combo','Género: Jazz; Subgénero: General; 32 compases; 4/4; 110 BPM; programa GM 1; programa GM 33; programa GM 66; batería;',42),
 ('Pop · canción completa','Pop, 64 compases, 4/4, a 105 BPM;',42),
 ('Blues · 12 compases','Blues, 12 compases, 4/4, a 96 BPM;',42),
 ('Reggae · 64 compases','Reggae, 64 compases, 4/4, a 90 BPM;',42),
]
def generic_presets():
 from catalog_router import CAT,header
 entries=list(GENERIC)
 tempos={'Pop':105,'Rock':120,'Jazz':116,'Blues':96,'Flamenco':108,'baladas':75,'Hip hop y rap':92,'Electrónica':125,'Reggae':90,'Metal':145,'Punk':155}
 for g,styles in sorted(CAT.items(),key=lambda x:x[0].casefold()):
  bpm=tempos.get(g,108);meter='4/4'
  entries.append((g+' · General',header(g,None)+f'32 compases; {meter}; {bpm} BPM;',1000+len(entries)))
  for st in sorted((s for s in styles if s!='General'),key=str.casefold):
   style_meter,style_bpm=meter,bpm
   if g=='Flamenco':
    from flamenco_catalog import PALOS
    if st in PALOS:
     config=PALOS[st];style_meter='/'.join(map(str,config['meter']));style_bpm=config['bpm']
   if g=='Tango' and st=='Milonga rioplatense':style_meter='2/4'
   if g=='Tango' and st=='Vals criollo rioplatense':style_meter='3/4'
   entries.append((g+' · '+st,header(g,st)+f'32 compases; {style_meter}; {style_bpm} BPM;',1000+len(entries)))
 pairs=[('Pop','baladas'),('Rock','Blues'),('Jazz','Blues'),('Rock','Flamenco'),('Pop','Jazz'),('Pop','Rock'),('Jazz','baladas'),('Rock','Metal'),('Pop','Hip hop y rap'),('Reggae','Hip hop y rap'),('Flamenco','baladas'),('Pop','Electrónica')]
 for g,h in pairs+[(h,g) for g,h in pairs]:
  if g not in CAT or h not in CAT:continue
  for share in (60,80):
   entries.append((f'Fusión · {g} + {h} · {share}/{100-share}',f'Fusión A: {g}; Subgénero A: General; Fusión B: {h}; Subgénero B: General; Fusión avanzada: {share}/{100-share}; 64 compases; 4/4; {tempos.get(g,105)} BPM;',1000+len(entries)))
 # Cross-listed ballads retain their catalog-backed musical style.
 for g,style in [('Rock','rock'),('Pop','pop')]:
  if g in CAT and style in CAT.get('baladas',{}):
   entries.append((g+' · Balada de '+g.lower(),header('baladas',style)+'64 compases; 4/4; 75 BPM;',1000+len(entries)))
 return entries
def preset_genre(name):
 if name.startswith('Fusión · '):return name.split(' · ')[1].split(' + ')[0]
 return {'Piano solo':'baladas'}.get(name.split(' · ')[0],name.split(' · ')[0])
class PresetTree(QPushButton):
 currentIndexChanged=Signal(int)
 def __init__(self,entries,parent=None):
  super().__init__('Presets por género',parent);self._entries=[('Selecciona un preset',None)]+[(n,{'prompt':p,'seed':s,'engine':'catalog','vary_seed':True}) for n,p,s in entries];self._index=0
  menu=QMenu(self);self.tree=QTreeWidget(menu);self.tree.setHeaderHidden(True);self.tree.setMinimumSize(340,420);self.tree.setRootIsDecorated(True);self.tree.setUniformRowHeights(True)
  action=QWidgetAction(menu);action.setDefaultWidget(self.tree);menu.addAction(action);self.setMenu(menu)
  roots={};branches={}
  for i,(name,draft) in enumerate(self._entries[1:],1):
   g=preset_genre(name)
   if g not in roots:roots[g]=QTreeWidgetItem(self.tree,[g])
   root=roots[g];label=name.split(' · ',1)[1]
   if name.startswith('Fusión · '):
    if g not in branches:branches[g]=QTreeWidgetItem(root,['Fusiones (predomina '+g+')'])
    root=branches[g];label=label.split(' + ',1)[1]
   item=QTreeWidgetItem(root,[label]);item.setData(0,Qt.UserRole,i);item.setToolTip(0,draft['prompt'])
  self.tree.sortItems(0,Qt.AscendingOrder);self.tree.collapseAll()
  self.tree.itemClicked.connect(self._clicked);self.tree.itemActivated.connect(self._clicked)
  self.setMinimumWidth(95);self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
  self.setToolTip('Abre un género y elige su estilo o fusión. Los presets aplican parámetros reales.')
 def _clicked(self,item,*_):
  i=item.data(0,Qt.UserRole)
  if i is not None:
   if i==self._index:self.currentIndexChanged.emit(i)
   else:self.setCurrentIndex(i)
   self.menu().hide()
  else:item.setExpanded(not item.isExpanded())
 def count(self):return len(self._entries)
 def itemText(self,i):return self._entries[i][0]
 def itemData(self,i):return self._entries[i][1]
 def findText(self,name):return next((i for i,(n,_) in enumerate(self._entries) if n==name),-1)
 def currentText(self):return self.itemText(self._index)
 def currentData(self):return self.itemData(self._index)
 def setCurrentIndex(self,i):
  if 0<=i<self.count() and i!=self._index:
   self._index=i;self.fit_caption();self.currentIndexChanged.emit(i)
 def resizeEvent(self,e):
  super().resizeEvent(e)
  if hasattr(self,'_entries'):self.fit_caption()
 def fit_caption(self):
  caption=self.currentText() if self._index else 'Presets por género'
  self.setText(self.fontMetrics().elidedText(caption,Qt.ElideRight,max(35,self.width()-25)))
  self.setToolTip(caption+' · Abre un género para elegir sus estilos o fusiones.')
def encode(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def valid_id(i):return isinstance(i,str) and re.fullmatch('[a-f0-9]{32}',i)
def root_for(i):
 if not valid_id(i):raise ValueError('Identificador inválido')
 base=Path(os.environ['STEMMIDI_WORKSPACE']).resolve()/'director_generated'
 root=base/i
 # Only migrate legacy artifacts that are already indexed by this workspace.
 if not root.exists() and (P/'generated'/i).is_dir():base=P/'generated';root=base/i
 if base.is_symlink() or root.is_symlink() or root.resolve().parent!=base.resolve():raise ValueError('Ruta inválida')
 return root
def reconstruct(i,files):
 root=root_for(i);ans={'artifact_id':i,'active':'V465 experimental','decision':'candidato técnico V466'}
 for k,h in files.items():
  if k not in FILES or not isinstance(h,str) or not re.fullmatch('[a-f0-9]{64}',h):raise ValueError('Registro inválido')
  f=root/FILES[k]
  if f.is_symlink() or not f.is_file():raise ValueError('Archivo ausente')
  ans.update({k:str(f),k+'_sha':h})
 if not all(k in ans for k in ('midi','wav','result')):raise ValueError('Registro incompleto')
 return ans
def describe(a,verify=True):
 from integration import checked_artifact
 f=checked_artifact(a,'result') if verify else Path(a['result'])
 q=json.loads(f.read_text());r=q.get('request') or {}
 styles=r.get('styles') or []
 if not styles:
  # Legacy response formats vary; only report data actually present.
  genre=r.get('genre') or q.get('genre') or 'Sin género identificado'
  style=r.get('style') or q.get('style') or 'General'
 else:
  genre=' + '.join(str(g) for g,s in styles)
  style=' + '.join(str(s or 'General') for g,s in styles)
 bpm=q.get('bpm') or r.get('bpm');meter=q.get('meter') or r.get('meter')
 bars=r.get('bars') or q.get('bars')
 notes=q.get('notes') or a.get('notes') or (q.get('validation') or {}).get('stats',{}).get('notes')
 duration=(q.get('audio') or {}).get('seconds')
 if duration is None:
  try:
   with wave.open(str(a['wav']),'rb') as w:duration=w.getnframes()/w.getframerate()
  except (OSError,wave.Error,KeyError,ZeroDivisionError):pass
 if not all(x is not None for x in (bpm,meter,bars,notes)):
  try:
   import mido
   m=mido.MidiFile(a['midi']);events=[msg for t in m.tracks for msg in t];ts=[(x.numerator,x.denominator) for x in events if x.type=='time_signature'];tm=[x.tempo for x in events if x.type=='set_tempo'];meter=meter or (ts[0] if ts else (4,4));bpm=bpm or round(mido.tempo2bpm(tm[0] if tm else 500000));notes=notes or sum(x.type=='note_on' and x.velocity>0 for x in events)
   if not bars:bars=round(max(sum(x.time for x in t) for t in m.tracks)/(m.ticks_per_beat*4*meter[0]/meter[1]))
  except (OSError,ValueError,TypeError,AttributeError):pass
 a=dict(a,notes=notes)
 return {'answer':a,'created':f.stat().st_mtime,'genre':genre,'style':style,'bpm':bpm,'meter':meter,'bars':bars,'duration':duration,'notes':notes,'seed':q.get('seed',r.get('seed')),'prompt':q.get('prompt') or r.get('prompt') or ''}
class Store:
 def __init__(self,workspace):
  self.workspace=Path(workspace).resolve();self.path=self.workspace/'director_library.sqlite3'
  with self.db() as d:
   d.executescript('CREATE TABLE IF NOT EXISTS entries(id TEXT PRIMARY KEY, payload TEXT NOT NULL, created REAL NOT NULL, deleted INTEGER NOT NULL DEFAULT 0); CREATE TABLE IF NOT EXISTS presets(name TEXT PRIMARY KEY COLLATE NOCASE, draft TEXT NOT NULL);')
 @contextlib.contextmanager
 def db(self):
  if self.path.is_symlink():raise ValueError('Registro inválido')
  with contextlib.closing(sqlite3.connect(self.path,timeout=5)) as d:
   with d:yield d
 def add(self,a):
  i=a['artifact_id'];root_for(i)
  with self.db() as d:
   if d.execute('SELECT 1 FROM entries WHERE id=?',(i,)).fetchone():return
   e=describe(a)
   d.execute('INSERT INTO entries(id,payload,created) VALUES(?,?,?)',(i,encode(e),e['created']))
 def migrate(self,last=None):
  # Only artifacts registered by this exact workspace; never scan global QA output.
  db=self.workspace/'learning'/'learning_v441.sqlite3'
  if db.is_file() and not db.is_symlink():
   with contextlib.closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=5)) as d:
    rows=d.execute('SELECT id,payload,hash FROM artifacts').fetchall()
   with self.db() as d:known={r[0] for r in d.execute('SELECT id FROM entries')}
   for i,payload,digest in rows:
    if i in known:continue
    try:
     z=json.loads(payload)
     if hashlib.sha256(encode(z).encode()).hexdigest()!=digest:continue
     self.add(reconstruct(i,z['files']))
    except (OSError,ValueError,TypeError,KeyError):continue
  if last:
   try:self.add(last)
   except (OSError,ValueError,TypeError,KeyError):pass
 def entries(self):
  with self.db() as d:rows=d.execute('SELECT payload FROM entries WHERE deleted=0 ORDER BY created DESC,id DESC').fetchall()
  return [json.loads(row[0]) for row in rows if root_for(json.loads(row[0])['answer']['artifact_id']).is_dir()]
 def remove(self,i):return self.remove_many([i])
 def remove_many(self,ids):
  ids=list(dict.fromkeys(ids))
  if not ids:return
  trash=self.workspace/'director_history_trash';trash.mkdir(exist_ok=True)
  if trash.is_symlink() or trash.resolve().parent!=self.workspace:raise ValueError('Papelera no válida')
  moves=[(root_for(i),trash/i,i) for i in ids];moved=[]
  with self.db() as d:
   d.execute('BEGIN IMMEDIATE')
   for root,dest,i in moves:
    if not d.execute('SELECT 1 FROM entries WHERE id=? AND deleted=0',(i,)).fetchone():raise ValueError('Composición no registrada')
    if dest.exists() or dest.is_symlink() or not root.is_dir():raise ValueError('Archivo no disponible')
   try:
    for root,dest,i in moves:os.rename(root,dest);moved.append((root,dest))
    d.executemany('UPDATE entries SET deleted=1 WHERE id=?',[(i,) for i in ids]);d.commit()
   except BaseException:
    for root,dest in reversed(moved):os.rename(dest,root)
    d.rollback();raise
 def presets(self):
  with self.db() as d:return [(n,json.loads(p)) for n,p in d.execute('SELECT name,draft FROM presets ORDER BY name COLLATE NOCASE')]
 def save_preset(self,name,draft,replace=False):
  if not name.strip() or len(name)>100 or not draft['prompt'].strip() or len(draft['prompt'])>2000:raise ValueError('Nombre o prompt no válido')
  with self.db() as d:
   if replace:d.execute('INSERT INTO presets VALUES(?,?) ON CONFLICT(name) DO UPDATE SET draft=excluded.draft',(name.strip(),encode(draft)))
   else:d.execute('INSERT INTO presets VALUES(?,?)',(name.strip(),encode(draft)))
 def remove_preset(self,name):
  with self.db() as d:d.execute('DELETE FROM presets WHERE name=?',(name,))
class HistoryMixin:
 def build_library(self):
  self.history_store=None;self.history_entries={};self._history_sync=False
  self.preset_panel=QWidget(self);pg=QGridLayout(self.preset_panel);pg.setContentsMargins(0,0,0,0);pg.setSpacing(3)
  self._generic_entries=generic_presets();self.generic_preset=PresetTree(self._generic_entries,self)
  self.preset_active=QLabel('Preset activo: —');self.preset_active.setWordWrap(True);self.preset_active.setStyleSheet('color:#8de9dd;');pg.addWidget(self.preset_active,4,0,1,2)
  self.personal_preset=QComboBox();self.personal_preset.addItem('Mis presets',None)
  for row,combo,load in [(1,self.generic_preset,lambda:self.load_library_preset(self.generic_preset)),(2,self.personal_preset,lambda:self.load_library_preset(self.personal_preset))]:
   if isinstance(combo,QComboBox):combo.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
   if isinstance(combo,QComboBox):combo.setProperty('preserveComboWidth',True);combo.setMinimumContentsLength(8);combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);combo.view().setMinimumWidth(250)
   btn=QPushButton('Cargar');btn.clicked.connect(load);pg.addWidget(combo,row,0);pg.addWidget(btn,row,1)
  self.save_personal=QPushButton('Guardar preset');self.save_personal.clicked.connect(self.save_library_preset);self.delete_personal=QPushButton('Eliminar preset');self.delete_personal.clicked.connect(lambda:self.delete_library_preset());self.delete_personal.setToolTip('Eliminar el preset personal seleccionado');self.personal_preset.currentIndexChanged.connect(lambda _:self.sync_preset_delete());self.personal_preset.setContextMenuPolicy(Qt.CustomContextMenu);self.personal_preset.customContextMenuRequested.connect(self.personal_preset_menu);self.personal_preset.view().viewport().setContextMenuPolicy(Qt.CustomContextMenu);self.personal_preset.view().viewport().customContextMenuRequested.connect(self.personal_popup_menu);self.sync_preset_delete();pg.addWidget(self.save_personal,3,0);pg.addWidget(self.delete_personal,3,1);pg.setColumnStretch(0,1)
  # Fixed control rows and bounded multiline status; a long preset must
  # never take height away from the tree, load and personal preset buttons.
  from director_compact_controls import skin_control
  for control in self.preset_panel.findChildren(QPushButton)+self.preset_panel.findChildren(QComboBox):
   skin_control(control,25)
  pg.setVerticalSpacing(5)
  for row in (1,2,3):pg.setRowMinimumHeight(row,25)
  self.preset_active.setFixedHeight(65)
  self.preset_active.setAlignment(Qt.AlignLeft|Qt.AlignTop)
  self.preset_panel.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
  self.preset_panel.setFixedHeight(155)
  self.history_panel=QGroupBox('Composiciones generadas',self);self.history_panel.setObjectName('advancedGroup')
  h=QVBoxLayout(self.history_panel);h.setContentsMargins(6,9,6,6);h.setSpacing(5)
  self.history_table=HistoryTable(0,8,self.history_panel);t=self.history_table
  t.setHorizontalHeaderLabels(['Nombre','Fecha y hora','BPM','Dur.','Comp.','Estilo','Métrica','Notas'])
  t.setSelectionBehavior(QAbstractItemView.SelectRows);t.setSelectionMode(QAbstractItemView.ExtendedSelection);t.setEditTriggers(QAbstractItemView.NoEditTriggers);t.setAlternatingRowColors(True);t.verticalHeader().hide();t.verticalHeader().setDefaultSectionSize(26)
  t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive);t.horizontalHeader().setMinimumSectionSize(35);t.horizontalHeader().setStretchLastSection(False)
  for i,width in enumerate((65,110,36,45,47,60,47,40)):t.setColumnWidth(i,width)
  for i in (0,5):t.horizontalHeader().setSectionResizeMode(i,QHeaderView.Stretch)
  t.setSortingEnabled(True);t.sortItems(1,Qt.DescendingOrder);t.setContextMenuPolicy(Qt.CustomContextMenu);t.customContextMenuRequested.connect(self.library_menu);t.itemSelectionChanged.connect(self.library_selected);t.itemDoubleClicked.connect(lambda *_:self.import_result())
  h.addWidget(t,1);self.history_info=QLabel('Selecciona una composición para abrirla o escucharla.');self.history_info.setWordWrap(True);h.addWidget(self.history_info)
  self.history_panel.setMinimumWidth(590);self.history_panel.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
 def init_library(self,workspace,last):
  try:
   self.history_store=Store(workspace);self.history_store.migrate(last);self.refresh_presets();self.refresh_history(self.answer['artifact_id'] if self.answer else None)
  except (OSError,ValueError,sqlite3.Error,TypeError,KeyError) as e:
   self.history_store=None;self.history_info.setText('Historial no disponible: '+str(e))
 def refresh_history(self,selected=None):
  if self.history_store is None:return
  self._history_sync=True
  try:
   entries=self.history_store.entries();self.history_entries={e['answer']['artifact_id']:e for e in entries}
   t=self.history_table;t.setSortingEnabled(False);t.setRowCount(len(entries));t.clearSelection();t.setCurrentItem(None)
   for row,e in enumerate(entries):
    i=e['answer']['artifact_id'];dur=e['duration'];meter=e['meter'];seconds=round(dur) if dur is not None else None
    vals=[e['genre'][:1].upper()+e['genre'][1:],datetime.fromtimestamp(e['created']).strftime('%Y-%m-%d %H:%M:%S'),e['bpm'],f'{seconds//60}:{seconds%60:02d}' if seconds is not None else None,e['bars'],e['style'],f'{meter[0]}/{meter[1]}' if meter else None,e['notes']]
    for col,val in enumerate(vals):
     item=QTableWidgetItem();item.setData(Qt.DisplayRole,val if val is not None else '—');item.setData(Qt.UserRole,i);item.setToolTip(f"{e['genre']} · {datetime.fromtimestamp(e['created']):%Y-%m-%d %H:%M:%S}\n{e['prompt']}\nSemilla: {e.get('seed') if e.get('seed') is not None else 'no registrada'}")
     if col in (2,3,4,6,7):item.setTextAlignment(Qt.AlignCenter)
     t.setItem(row,col,item)
   t.setSortingEnabled(True)
   if selected:
    for row in range(t.rowCount()):
     if t.item(row,0).data(Qt.UserRole)==selected:t.selectRow(row);break
   self.history_info.setText(f'{len(entries)} composiciones guardadas · Cmd/Ctrl o Mayús para seleccionar varias · clic derecho para guardar o eliminar.')
  finally:self._history_sync=False
 def clear_library_selection(self):
  self._history_sync=True
  try:self.history_table.clearSelection();self.history_table.setCurrentItem(None)
  finally:self._history_sync=False
 def selected_ids(self):return selected_ids(self.history_table)
 def selected_id(self):
  ids=self.selected_ids()
  return ids[0] if len(ids)==1 else None
 def library_selected(self):
  if self._history_sync or self.job or self.stopping:return
  ids=self.selected_ids();i=self.selected_id();e=self.history_entries.get(i)
  self.stop_preview();previous=(self.answer or {}).get('artifact_id');self.answer=e['answer'] if e else None
  if previous!=i:
   for name in ('critique','planning','melodic','tension','expression','identity','rock','ballad','jazz','flamenco','blues','groove','roots','afrocuban','tropical','brazil','tango','reggae','electronic','urban'):
    getattr(self,name+'_summary').clear()
  if self.answer:
   self.rating_comment.clear();self.status.setText('MIDI seleccionado: '+e['genre']+' · '+datetime.fromtimestamp(e['created']).strftime('%Y-%m-%d %H:%M'))
  elif len(ids)>1:self.status.setText(f'{len(ids)} MIDI seleccionados · clic derecho para guardar o eliminar.')
  else:self.status.setText('Selecciona una composición del historial.')
  if hasattr(self.dialog,'transport_header'):self.dialog.transport_header.update_badge()
  self.busy(False)
 def library_menu(self,pos):
  if self.job or self.stopping or not context_row(self.history_table,pos):return
  n=len(self.selected_ids())
  menu=QMenu(self);op=menu.addAction('Abrir MIDI seleccionado en Piano Roll');listen=menu.addAction('Escuchar composición seleccionada')
  op.setEnabled(n==1);listen.setEnabled(n==1)
  vary=menu.addAction('Variar esta composición…');extend=menu.addAction('Continuar esta composición…');vary.setEnabled(n==1);extend.setEnabled(n==1)
  save=menu.addAction('Guardar MIDI…' if n==1 else f'Guardar {n} MIDI seleccionados…')
  delete=menu.addAction('Eliminar composición…' if n==1 else f'Eliminar {n} composiciones…')
  action=menu.exec(self.history_table.viewport().mapToGlobal(pos))
  if action==op:self.import_result()
  elif action==listen:self.play()
  elif action==vary:self.set_evolution('variation')
  elif action==extend:self.set_evolution('continue')
  elif action==save:self.save_library_midi()
  elif action==delete:self.delete_library_entry()
 def save_library_midi(self):
  ids=self.selected_ids()
  if not ids or self.job or self.stopping:return False
  try:
   from integration import checked_artifact
   from history_midi_export import export_selected_midis
   items=[]
   for i in ids:
    e=self.history_entries[i];source=checked_artifact(e['answer'],'midi')
    name=f"{e['genre']}_{datetime.fromtimestamp(e['created']):%Y-%m-%d_%H-%M-%S}"
    items.append((source,name))
   saved=export_selected_midis(self,items)
   if saved:self.status.setText('MIDI guardado: '+str(saved[0]) if len(saved)==1 else f'{len(saved)} MIDI guardados en {saved[0].parent}')
   return bool(saved)
  except (OSError,ValueError,TypeError,KeyError) as ex:self.status.setText('No se pudo guardar MIDI: '+str(ex));return False
 def delete_library_entry(self,confirm=True):
  ids=self.selected_ids()
  if not ids or self.job or self.stopping:return False
  try:
   roots=[root_for(i).resolve() for i in ids]
   piano=getattr(self.tab,'piano',None)
   refs=[getattr(piano,'current_path',None)]+[s.get('path') for s in list(getattr(piano,'history',[]))+list(getattr(piano,'future',[])) if isinstance(s,dict)]
   if any(r and any(Path(r).resolve().is_relative_to(root) for root in roots) for r in refs):
    self.status.setText('No se ha eliminado nada: el Piano Roll o su historial utiliza una composición seleccionada.');return False
   n=len(ids);e=self.history_entries[ids[0]]
   msg=f"¿Enviar {e['genre']} del {datetime.fromtimestamp(e['created']):%d/%m/%Y %H:%M} a la papelera de composiciones?" if n==1 else f'¿Enviar las {n} composiciones seleccionadas a la papelera?'
   if confirm and QMessageBox.question(self,'Eliminar composiciones',msg+' No se eliminan copias exportadas.',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return False
   self.stop_preview();self.history_store.remove_many(ids)
  except (OSError,ValueError,sqlite3.Error,KeyError) as ex:self.status.setText('No se pudo eliminar: '+str(ex));return False
  if self.session and (self.session.data.get('last') or {}).get('artifact_id') in ids:self.journal(last=None,result_valid=False)
  self.answer=None;self.refresh_history();self.busy(False);self.status.setText(f'{len(ids)} composición(es) enviada(s) a la papelera.');return True
 def sync_preset_delete(self):
  self.delete_personal.setEnabled(bool(self.personal_preset.currentData()))
 def personal_preset_menu(self,pos):
  if self.job or self.stopping or not self.personal_preset.currentData():return
  menu=QMenu(self);delete=menu.addAction('Eliminar preset personal…')
  if menu.exec(self.personal_preset.mapToGlobal(pos))==delete:self.delete_library_preset()
 def personal_popup_menu(self,pos):
  view=self.personal_preset.view();idx=view.indexAt(pos)
  if not idx.isValid() or idx.row()==0 or self.job or self.stopping:return
  location=view.viewport().mapToGlobal(pos)
  self.personal_preset.setCurrentIndex(idx.row());self.personal_preset.hidePopup()
  menu=QMenu(self);delete=menu.addAction('Eliminar preset personal…')
  if menu.exec(location)==delete:self.delete_library_preset()
 def refresh_presets(self):
  with QSignalBlocker(self.personal_preset):
   self.personal_preset.clear();self.personal_preset.addItem('Mis presets',None)
   if self.history_store:
    for name,draft in self.history_store.presets():self.personal_preset.addItem(name,draft)
  self.sync_preset_delete()
 def load_library_preset(self,combo):
  draft=combo.currentData()
  if not draft:return False
  if self.job or self.stopping:
   self.status.setText('Espera a que termine la generación para cargar un preset.');return False
  sync=getattr(self,'prompt_sync',None)
  if sync:sync.timer.stop();sync.lock=True
  try:
   self.restore_draft(draft)
   if hasattr(self,'cocomposer') and 'arrangement_preset' in draft:self.cocomposer.direction.restore_preset(draft['arrangement_preset'])
  finally:
   if sync:sync.lock=False
  if sync:
   if combo is self.generic_preset:sync.from_text(preset=True)
   sync.capture()
  if hasattr(self,'cocomposer') and 'arrangement_preset' not in draft:
   self.cocomposer.direction.follow_catalog_route()
  self.save_draft()
  prompt=self.selected_prompt();parts=[self.catalog_genre.currentText(),self.catalog_style.currentText()]
  if self.fusion_genre.currentData():parts.append('+'+self.fusion_genre.currentText())
  for regex in (r'\b\d+\s*BPM',r'\b\d+\s*compases',r'\b\d{1,2}/(?:2|4|8|16)\b'):
   m=re.search(regex,prompt,re.I)
   if m:parts.append(m[0])
  self.preset_active.setText('Preset activo: '+combo.currentText()+'\n'+' · '.join(parts));self.preset_active.setToolTip(prompt)
  self.status.setText('Preset cargado: '+combo.currentText()+' · se aplicará al generar; la base MIDI conserva su tempo.');return True
 def save_library_preset(self,name=None):
  if self.history_store is None or self.job or self.stopping:return False
  if name is None or isinstance(name,bool):
   name,ok=QInputDialog.getText(self,'Guardar preset personal','Nombre del preset:')
   if not ok:return False
  name=name.strip()
  try:
   draft=self.draft()
   if hasattr(self,'cocomposer'):draft['arrangement_preset']=self.cocomposer.direction.preset()
   exists=any(n.casefold()==name.casefold() for n,_ in self.history_store.presets())
   if exists and QMessageBox.question(self,'Actualizar preset',f'¿Reemplazar el preset «{name}»?')!=QMessageBox.Yes:return False
   self.history_store.save_preset(name,draft,exists);self.refresh_presets();self.personal_preset.setCurrentIndex(next(i for i in range(self.personal_preset.count()) if self.personal_preset.itemText(i).casefold()==name.casefold()));self.status.setText('Preset personal guardado: '+name);return True
  except (OSError,ValueError,sqlite3.Error) as e:self.status.setText('No se pudo guardar el preset: '+str(e));return False
 def delete_library_preset(self,confirm=True):
  if self.history_store is None or not self.personal_preset.currentData() or self.job or self.stopping:return False
  name=self.personal_preset.currentText()
  if confirm and QMessageBox.question(self,'Eliminar preset',f'¿Eliminar «{name}» de tus presets?')!=QMessageBox.Yes:return False
  try:self.history_store.remove_preset(name);self.refresh_presets();self.status.setText('Preset eliminado: '+name);return True
  except (OSError,ValueError,sqlite3.Error) as e:self.status.setText('No se pudo eliminar el preset: '+str(e));return False
