"""One source of truth for prompt-driven specialist selectors and explicit overrides."""
import re
from catalog_router import fold,candidates,exact
from PySide6.QtCore import QTimer,Qt,QRectF
from PySide6.QtGui import QPainter,QColor,QPen
from PySide6.QtWidgets import QPushButton
# Selector key, accepted genres, actual engine directive prefix.
SPECS={
 'rock':(('Rock',),'rock'),
 'ballad':(('baladas',),'balada'),
 'jazz':(('Jazz',),'jazz'),
 'flamenco':(('Flamenco',),'flamenco'),
 'blues':(('Blues',),'blues'),
 'groove':(('Funk','Soul'),'groove'),
 'roots':(('Country','Folk'),'acústico'),
 'afrocuban':(('Salsa',),'latino'),
 'tropical':(('Merengue','Bachata','cumbia'),'tropical'),
 'brazil':(('Bolero','Bossa nova','Samba'),'bolero brasil'),
 'tango':(('Tango',),'rioplatense'),
 'reggae':(('Reggae',),'jamaicano'),
 'electronic':(('Electrónica','New age y ambient'),'electrónico'),
 'urban':(('Hip hop y rap','Reguetón'),'urbano'),
}
def directives(key):
 prefix=fold(SPECS[key][1])
 names=[prefix+' especialista',prefix+' recursos']
 if key=='rock':names.append('rock ampliado')
 if key=='groove':names.append('groove ritmico')
 return names
# Mutually exclusive resources mirror the independent motor's parser.
EXCLUSIVE_RESOURCES={
 'afrocuban':{'clave 3-2','clave 2-3'},
 'roots':{'fingerpicking','chicken picking'},
 'reggae':{'one drop','rockers','steppers','ska'},
 'brazil':{'tresillo','cinquillo'},
 'tropical':{'derecho','majao','mambo','secciones bachata'},
 'urban':{'boom bap','medio tiempo','dembow'},
}
def merge_resources(key,current,value):
 terms=list(dict.fromkeys((current+'+'+value).split('+')))
 conflicting=set(terms)&EXCLUSIVE_RESOURCES.get(key,set())
 if len(conflicting)>1:
  raise ValueError('Técnicas incompatibles: '+', '.join(sorted(conflicting))+'. Se conservan los ajustes anteriores.')
 return '+'.join(terms)
def extract(text,key):
 names='|'.join(map(re.escape,directives(key)))
 return list(re.finditer(r'(?<!\w)('+names+r')\s*:\s*([^;]+)(?:;|$)',fold(text)))
def clause(key,value):
 p=SPECS[key][1]
 if value=='legacy':return ''
 if key=='rock' and value=='expanded':return 'rock ampliado: activado;'
 if key=='groove' and value=='joint':return 'groove rítmico: aprendido;'
 if value=='specialist':return p+' especialista: activado;'
 return p+' recursos: '+value+';'
def explicit_value(text,key):
 matches=extract(text,key)
 if not matches:return None
 for m in matches:
  n,v=m[1],m[2].strip()
  if n.endswith('recursos'):return '+'.join(x.strip() for x in v.split('+'))
  if n=='rock ampliado':return 'expanded'
  if n=='groove ritmico':return 'joint'
  if v=='activado':return 'specialist'
 return None
def clean_directives(text,key):
 # fold preserves offsets for ordinary Spanish; use original matches for exact slicing.
 for m in reversed(extract(text,key)):text=text[:m.start()]+text[m.end():]
 return text
FUSION_HEADER=re.compile(r'^\s*Fusión A: ([^;]+);\s*Subgénero A: ([^;]+);\s*Fusión B: ([^;]+);\s*Subgénero B: ([^;]+);\s*Fusión avanzada: (\d+)/(\d+);\s*',re.I)
GENRE_HEADER=re.compile(r'^\s*Género: ([^;]+);\s*Subgénero: ([^;]+);\s*',re.I)
def split_header(text):
 f=FUSION_HEADER.match(text)
 if f:return [exact(f[1],f[2]),exact(f[3],f[4])],text[f.end():]
 h=GENRE_HEADER.match(text)
 if h:return [exact(h[1],h[2])],text[h.end():]
 return [],text
def example_route(text,key=None):
 pair,body=split_header(text)
 if pair:
  if len(pair)!=1:raise ValueError('El ejemplo ya contiene una fusión; utiliza Combinaciones.')
  return pair[0]
 # Resolve longest explicit genre mention, narrowing ambiguous aliases only
 # to the specialist family when an example supplies that context.
 allowed=set(SPECS[key][0]) if key else None
 clean=body
 for k in SPECS:clean=clean_directives(clean,k)
 clean=re.sub(r'(?i)\b(?:letra vocal|voz gu[ií]a|voz interpretada|emoci[oó]n XMIDI|escala|modo)\s*:[^;]*(?:;|$)',' ',clean)
 hits=[]
 for start,end,options in candidates(clean):
  choices=[v for v in options if allowed is None or v[0] in allowed]
  if len(choices)>1:
   # An exact genre name (Salsa, Tango, Reggae...) wins over
   # its homonymous subgenre only when the token explicitly names it.
   name=fold(clean)[start:end]
   generic=[v for v in choices if v[1] is None and fold(v[0])==name]
   if len(generic)==1:choices=generic
  if len(choices)==1:hits.append(choices[0])
  elif len(choices)>1:raise ValueError('El género del ejemplo es ambiguo; selecciona género y subgénero.')
 if not hits:raise ValueError('No se reconoce el género; selecciona género y subgénero.')
 gs={x[0] for x in hits};ss={x[1] for x in hits if x[1]}
 if len(gs)!=1 or len(ss)>1:raise ValueError('Selecciona explícitamente el género y subgénero de la composición.')
 return next(iter(gs)),next(iter(ss),None)
def genre_names(text):
 try:
  explicit,body=split_header(text)
  if explicit:return {g for g,st in explicit}
 except ValueError:pass
 clean=text
 for key in SPECS:clean=clean_directives(clean,key)
 # Key/scale, lyric/emotion directives are not genre names.
 clean=re.sub(r'(?i)\b(?:letra vocal|voz gu[ií]a|voz interpretada|emoci[oó]n XMIDI|escala|modo)\s*:[^;]*(?:;|$)',' ',clean)
 clean=re.sub(r'(?i)\b(?:tonalidad\s+(?:de\s+)?|en\s+)(?:do|re|mi|fa|sol|la|si|[a-g])(?:#|b)?\s+blues\b',' ',clean)
 gs=set()
 for _,_,choices in candidates(clean):
  if len({g for g,s in choices})==1:gs.add(choices[0][0])
 if re.search(r'\breggaeton\b|\bregueton\b',fold(clean)):gs.add('Reguetón')
 if not gs and re.search(r'\b(?:solo|solamente)\s+piano\b',fold(clean)):gs.add('baladas')
 return gs
def auto_value(text,key,values,genres):
 """Infer only explicitly requested, supported techniques; no speculative experimental activation."""
 exp=explicit_value(text,key)
 if exp:return exp
 if not set(SPECS[key][0])&genres:return 'legacy'
 body=fold(text)
 # For natural language select the largest complete matching set, never add unrequested techniques.
 hits=[]
 for v in values:
  if v in ('legacy','specialist','expanded','joint') or not v:continue
  parts=v.split('+')
  def requested(term):
   for m in re.finditer(r'(?<!\w)'+re.escape(fold(term))+r'(?!\w)',body):
    before=body[max(0,m.start()-45):m.start()]
    if not re.search(r'(?:\bsin|\bno|\bevitar|\bexcluir)(?:\s+(?:el|la|los|las|usar|utilizar|ningun|ninguna))?\s*$',before):
     return True
   return False
  if all(requested(t) for t in parts):
   hits.append(v)
 return max(hits,key=lambda v:len(v.split('+')),default='legacy')
def carry_directives(text):
 return ' '.join(clause(k,explicit_value(text,k)) for k in SPECS if explicit_value(text,k))
class SpecialistLED(QPushButton):
 def __init__(self,parent=None):
  super().__init__(parent);self.setCheckable(True);self.setFixedSize(20,20)
  self.setAccessibleName('Activar ajustes manuales de especialistas')
 def paintEvent(self,event):
  painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing)
  on=self.isChecked();painter.setBrush(QColor('#12b25a' if on else '#a91d2a'))
  painter.setPen(QPen(QColor('#6f8293' if not self.isEnabled() else ('#c3ffda' if on else '#ffc0c0')),2))
  painter.drawEllipse(QRectF(3,3,14,14))
  if self.hasFocus():
   painter.setBrush(Qt.NoBrush);painter.setPen(QPen(QColor('#5adfff'),1));painter.drawEllipse(QRectF(0.5,0.5,19,19))
  painter.end()

class SpecialistController:
 def __init__(self,page,groups):
  self.page=page;self.groups=groups;self.overrides=set();self.genres=set();self.ignore=False;self._example_routes={}
  self.led=page.specialist_led
  self.led.setStyleSheet('QPushButton#specialistLED{border:2px solid #ffc0c0;border-radius:10px;background:#a91d2a;padding:0;min-height:0;} QPushButton#specialistLED:checked{border:2px solid #c3ffda;background:#12b25a;} QPushButton#specialistLED:disabled{border-color:#6f8293;}')
  self.led.setToolTip('Rojo: el prompt decide. Verde: activar ajustes manuales.')
  self.timer=QTimer(page);self.timer.setSingleShot(True);self.timer.setInterval(180);self.timer.timeout.connect(self.sync)
  page.prompt.textChanged.connect(self.timer.start)
  for w in (page.catalog_genre,page.catalog_style,page.fusion_genre,page.fusion_style):w.currentIndexChanged.connect(lambda *_:self.timer.start())
  for key in SPECS:
   combo=getattr(page,key+'_choice');combo.setItemText(0,'Motor automático')
   combo.activated.connect(lambda _,k=key:self.mark(k))
   button=getattr(page,'load_'+key)
   button.setText('Añadir')
   button.setToolTip('Añade un estilo o técnica a la composición actual. Conserva las instrucciones y el primer estilo.')
  self.led.toggled.connect(self.toggle)
  self.restore(getattr(page,'_restored_specialist_state',{}));self.update_enabled()
 def restore(self,draft):
  self.ignore=True
  try:
   self.overrides={k for k in draft.get('specialist_overrides',[]) if k in SPECS}
   self.led.blockSignals(True);self.led.setChecked(bool(draft.get('manual_specialists',False)));self.led.blockSignals(False)
   self.loaded_examples=bool(draft.get('loaded_examples',False))
  finally:self.ignore=False
  self.sync();self.update_enabled()
 def state(self):
  return dict(manual_specialists=self.led.isChecked(),specialist_overrides=sorted(self.overrides),loaded_examples=self.loaded_examples)
 def load_example(self,key,v):
  p=self.page
  if p.job or not v:return
  try:
   route=example_route(v['prompt'],key)
   raw=p.prompt.toPlainText()
   explicit,body=split_header(raw)
   g=p.catalog_genre.currentData();st=p.catalog_style.currentData()
   b=p.fusion_genre.currentData();bst=p.fusion_style.currentData()
   first=not self.loaded_examples and not self.overrides and not g and not b and not explicit and raw.strip() in ('','Pop, 32 compases, a 100 BPM','32 compases, a 100 BPM')
   if first:base=[]
   elif g:base=[(g,st)]+([(b,bst)] if b else [])
   elif explicit:base=explicit
   else:
    try:base=[example_route(raw)]
    except ValueError as exc:
     if not str(exc).startswith('No se reconoce'):raise
     base=[]
   if b and not g:raise ValueError('Selecciona el primer estilo antes de añadir otra fuente.')
   # A generic style may be refined, but no third independent source may
   # silently replace either of the two sources accepted by the engine.
   target=list(base)
   if route not in target:
    generic=next((i for i,(x,y) in enumerate(target) if x==route[0] and (y is None or route[1] is None)),None)
    if generic is not None:
     if route[1] is not None:target[generic]=route
    elif len(target)<2:target.append(route)
    else:raise ValueError('La fusión admite dos estilos. Conservados los dos actuales; elimina uno antes de añadir otro.')
   if len(target)==2 and target[0][0]==target[1][0] and not all(x[1] for x in target):raise ValueError('Para dos estilos del mismo género selecciona dos subgéneros concretos.')
   combo=getattr(p,key+'_choice');value=v.get('engine','specialist')
   current=combo.currentData()
   if current and current not in ('legacy','specialist','expanded','joint') and value not in ('legacy','specialist','expanded','joint'):
    value=merge_resources(key,current,value)
   elif key in self.overrides and current!=value and current not in (None,'legacy'):
    raise ValueError('Esta familia ya tiene otra técnica exclusiva. Cambia su selector de motor antes de añadir el ejemplo.')
   # Validate every selector before changing anything.
   if any(p.catalog_genre.findData(x[0])<0 for x in target):raise ValueError('Estilo no disponible en catálogo.')
   if first:
    _,body=split_header(v['prompt'])
   # Preserve current tempo, instruments, structure, seed and manual controls.
   p.catalog_genre.setCurrentIndex(p.catalog_genre.findData(target[0][0]));p.catalog_style.setCurrentIndex(max(0,p.catalog_style.findData(target[0][1])))
   if len(target)==2:
    p.fusion_genre.setCurrentIndex(p.fusion_genre.findData(target[1][0]));p.fusion_style.setCurrentIndex(max(0,p.fusion_style.findData(target[1][1])))
   else:p.fusion_genre.setCurrentIndex(0)
   p.prompt.setPlainText(body)
   if hasattr(p,'prompt_sync'):p.prompt_sync.route_changed()
   if first:p.seed.setValue(v['seed'])
   idx=combo.findData(value)
   if idx<0:combo.addItem('Recursos combinados: '+value.replace('+',' · '),value);idx=combo.count()-1
   combo.setCurrentIndex(idx);self.overrides.add(key);self.loaded_examples=True;self.sync();p.draft_timer.start()
   p.status.setText('Añadido: '+route[0]+(' / '+route[1] if route[1] else '')+'. '+('Dos estilos en fusión; se conservan las instrucciones de la base.' if len(target)==2 else 'Ajustes anteriores conservados.'))
  except ValueError as exc:p.status.setText(str(exc))
 def loaded(self,key=None):
  if key:self.overrides.add(key)
  self.sync();self.page.draft_timer.start()
 def mark(self,key):
  if self.led.isChecked() and not self.ignore:
   self.overrides.add(key);self.sync();self.page.draft_timer.start()
 def toggle(self,on):
  if not on:self.overrides.clear()
  self.sync();self.update_enabled();self.page.draft_timer.start()
 def update_enabled(self,busy=None):
  if busy is None:busy=bool(self.page.job)
  self.led.setEnabled(not busy)
  for g in self.groups:g.setEnabled(self.led.isChecked() and not busy)
 def sync(self):
  p=self.page;text=p.selected_prompt();self.genres=genre_names(text)
  self.ignore=True
  try:
   for k,(genres,_) in SPECS.items():
    combo=getattr(p,k+'_choice')
    if self.led.isChecked() and k in self.overrides:continue
    values=[combo.itemData(i) for i in range(combo.count())]
    value=auto_value(text,k,values,self.genres)
    idx=combo.findData(value)
    if idx<0:
     # The engine supports arbitrary valid resource combinations beyond the curated shortcuts.
     if explicit_value(text,k)==value:
      combo.addItem('Recursos del prompt: '+value.replace('+',' · '),value);idx=combo.count()-1
     else:idx=0
    combo.setCurrentIndex(idx)
    # Automatic means the effective catalog route, not an unselected genre.
    combo.setItemText(0,'Motor automático · activo' if set(genres)&self.genres else 'Motor automático')
    if not self.led.isChecked():
     box=getattr(p,k+'_presets')
     targets=[(p.catalog_genre.currentData(),p.catalog_style.currentData()),(p.fusion_genre.currentData(),p.fusion_style.currentData())]
     best=0;score=0
     if k not in self._example_routes:
      routes=[]
      for i in range(1,box.count()):
       try:rg,rs=example_route(box.itemData(i)['prompt'],k);routes.append((i,rg,rs))
       except (ValueError,KeyError,TypeError):continue
      self._example_routes[k]=routes
     for i,rg,rs in self._example_routes[k]:
      for tg,ts in targets:
       rank=3 if (rg,rs)==(tg,ts) else 1 if rg==tg and ts is None else 0
       if rank>score:best,score=i,rank
     box.setCurrentIndex(best)
   active=', '.join(sorted(self.genres)) or 'género aún no indicado'
   p.specialist_state.setText(('Manual · ajustes aplicados a la composición' if self.led.isChecked() else 'Automático · el prompt decide')+' · '+active)
  finally:self.ignore=False
 def effective(self,text):
  self.sync()
  # Explicit overrides take precedence over typed options for that family;
  # irrelevant genre controls never contaminate a different composition.
  for k,(genres,_) in SPECS.items():
   relevant=bool(set(genres)&self.genres) or bool(extract(text,k))
   if not relevant:continue
   combo=getattr(self.page,k+'_choice');value=combo.currentData()
   if self.led.isChecked() and k in self.overrides:
    text=clean_directives(text,k)
    if value!='legacy':text+='; '+clause(k,value)
   elif not extract(text,k) and value!='legacy':
    text+='; '+clause(k,value)
  return text

