from PySide6.QtCore import Qt
"""Synchronize the advanced director's displayed and effective settings."""
import re
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QPushButton
from catalog_router import candidates,exact,header,fold
from specialist_controls import SPECS,split_header,example_route,explicit_value,clean_directives,clause
FIELDS={
 'critique':('critique_choice','autocrítica','corregir','corregir'),
 'planning':('planning_choice','planificación','global','global'),
 'melody':('melodic_choice','melodía','development','desarrollo'),
 'tension':('tension_choice','tensión','expressive','expresiva'),
 'identity':('identity_choice','identidad','reinforced','reforzada'),
 'expression':('expression_choice','expresión','coordinated','coordinada'),
 'rubato':('rubato_choice','rubato','soft','suave'),
 'dynamics':('dynamic_choice','dinámica','phrase','fraseo'),
 'breathing':('breath_choice','respiración','phrase','fraseo')}
EXAMPLES=('melodic','tension','identity','expression')
ROUTE=('catalog_genre','catalog_style','fusion_genre','fusion_style','engine_choice','fusion_share')
FUSION=re.compile(r'^\s*Fusión A:\s*([^;]+);\s*Subgénero A:\s*([^;]+);\s*Fusión B:\s*([^;]+);\s*Subgénero B:\s*([^;]+);\s*Fusión avanzada:\s*(\d+)/(\d+);\s*',re.I)
def clean_header(text):
 try:return split_header(text)[1]
 except ValueError:return text
def leading_style(text):
 # Only a style declaration at the start is replaced by manual route selection.
 # Instrument names, tonalities, lyric clauses and free instructions are retained.
 base=fold(text)
 for lo,hi,opts in sorted(candidates(text)):
  prefix=base[:lo].strip()
  if not re.fullmatch(r'(?:una? cancion(?: de)?|composicion(?: de)?|tema(?: de)?|genero:|estilo:)?',prefix):continue
  rest=text[hi:]
  if rest and not re.match(r'\s*(?:[,;]|\d|de\s+\d|a\s+\d|en\s+|con\s+|solo\b|$)',rest,re.I):continue
  return re.sub(r'^de\s+(?=\d)', '',text[hi:].lstrip(' ,;'),flags=re.I)
 return text
def canonical(p,raw,strict=False):
 g=p.catalog_genre.currentData();s=p.catalog_style.currentData()
 b=p.fusion_genre.currentData();bs=p.fusion_style.currentData()
 body=clean_header(raw)
 if b and (not g or (g,s)==(b,bs) or g==b and not(s and bs)):
  if strict:raise ValueError('Selecciona dos estilos distintos; si son del mismo género, elige dos subgéneros.')
  return raw
 if g:
  body=leading_style(body)
  if b:
   w=p.fusion_share.value()
   return f'Fusión A: {g}; Subgénero A: {s or "General"}; Fusión B: {b}; Subgénero B: {bs or "General"}; Fusión avanzada: {w}/{100-w}; '+body
  return header(g,s)+body
 return body
def directive(text,label):
 return re.search(r'(?i)(?<!\w)'+re.escape(label)+r'\s*:\s*([^;]+)(?:;|$)',text)
def replace_directive(text,label,value):
 existing=directive(text,label)
 if existing and value and fold(existing[1].strip())==fold(value):return text
 text=re.sub(r'(?i)(?<!\w)'+re.escape(label)+r'\s*:[^;]*(?:;|$)\s*','',text).strip(' ;')
 return text+('; ' if text and value else '')+(label+': '+value+';' if value else '')
def effective(p,strict=False):
 raw=p.prompt.toPlainText()
 return canonical(p,raw,strict)
def set_data(combo,value):
 idx=combo.findData(value)
 combo.setCurrentIndex(max(0,idx))
class PromptSync:
 def __init__(self,p):
  self.p=p;self.lock=False;self.examples={};self.baseline={}
  self.timer=QTimer(p);self.timer.setSingleShot(True);self.timer.setInterval(350);self.timer.timeout.connect(self.from_text)
  p.prompt.textChanged.connect(self.changed)
  for name in ROUTE:
   w=getattr(p,name)
   if name=='fusion_share':w.valueChanged.connect(self.route_changed)
   else:w.activated.connect(self.route_changed)
  for key,(name,label,active,val) in FIELDS.items():
   getattr(p,name).activated.connect(lambda _,k=key:self.tech_changed(k))
  for c in (p.generic_preset,p.personal_preset):c.currentIndexChanged.connect(lambda _,box=c:p.load_library_preset(box))
  for grid,group,row,span in ((p.route_reset_grid,'route',5,6),(p.planning_reset_grid,'planning',1,1),(p.expression_reset_grid,'expression',8,2),(p.prompt_reset_grid,'prompt',7,2)):
   btn=QPushButton('Restablecer');__import__('director_compact_controls').compact_button(btn);btn.setToolTip('Recuperar los valores originales de esta zona o del último preset cargado');btn.clicked.connect(lambda _,k=group:self.reset(k));grid.addWidget(btn,row,3 if group=="planning" else 2 if group=="expression" else 0,1,1 if group in ("planning","expression") else span,Qt.AlignLeft)
  btn=QPushButton('Restablecer especialistas');btn.clicked.connect(lambda:self.reset('specialists'));p.specialist_reset_bar.addWidget(btn)
  self.restore(getattr(p,'_restored_specialist_state',{}))
  self.capture()
 def changed(self):
  if not self.lock:self.timer.start()
 def write(self,text):
  p=self.p
  if p.prompt.toPlainText()!=text:
   old=self.lock;self.lock=True
   try:
    cursor=p.prompt.textCursor();pos=cursor.position();before=p.prompt.toPlainText();p.prompt.setPlainText(text)
    cursor=p.prompt.textCursor();cursor.setPosition(max(0,min(len(text),pos+len(text)-len(before))));p.prompt.setTextCursor(cursor)
   finally:self.lock=old
  self.timer.stop()
 def route_changed(self,*args):
  if self.lock or self.p.job:return
  self.timer.stop()
  p=self.p;old=p.prompt.toPlainText()
  if p.fusion_genre.currentData() and not p.catalog_genre.currentData():
   try:g,s=example_route(clean_header(old));set_data(p.catalog_genre,g);set_data(p.catalog_style,s)
   except ValueError:pass
  self.write(canonical(p,old))
  p.specialist_controller.sync()
 def from_text(self,preset=False):
  if self.lock or self.p.job:return
  self.timer.stop();p=self.p;raw=p.prompt.toPlainText();self.lock=True
  try:
   try:
    pair,body=split_header(raw)
    if pair:
     set_data(p.catalog_genre,pair[0][0]);set_data(p.catalog_style,pair[0][1])
     set_data(p.fusion_genre,pair[1][0] if len(pair)==2 else None)
     if len(pair)==2:
      set_data(p.fusion_style,pair[1][1]);f=FUSION.match(raw)
      if f:p.fusion_share.setValue(int(f[5]))
    else:
     clean=raw
     for k in SPECS:clean=clean_directives(clean,k)
     if preset and re.search(r'\bsolo piano\b',fold(clean)) and not candidates(clean):g,s='baladas','piano'
     else:g,s=example_route(clean)
     if preset or (g,s)!=(p.catalog_genre.currentData(),p.catalog_style.currentData()):
      set_data(p.catalog_genre,g);set_data(p.catalog_style,s);set_data(p.fusion_genre,None)
   except ValueError:pass
   for key,(name,label,active,val) in FIELDS.items():
    match=directive(raw,label)
    if match:
     combo=getattr(p,name);set_data(combo,active if fold(match[1].strip())==fold(val) else match[1].strip())
   # Text editing is authoritative: synchronize selectors without rewriting the editor.
   if preset:self.write(canonical(p,raw))
   p.specialist_controller.sync()
  finally:self.lock=False
 def flush(self):
  if self.timer.isActive():self.from_text()
  self.p.specialist_controller.sync()
 def tech_changed(self,key):
  if self.lock or self.p.job:return
  name,label,active,val=FIELDS[key];p=self.p
  self.write(replace_directive(canonical(p,p.prompt.toPlainText()),label,val if getattr(p,name).currentData()==active else None))
 def load_example(self,key):
  p=self.p;box=getattr(p,key+'_presets');v=box.currentData()
  if not v or p.job:return
  # The selected reference contributes its specific technique, never an unrelated main genre.
  self.timer.stop()
  if key=='melodic':keys=['melody']
  elif key=='identity':keys=['identity']
  elif key=='tension':keys=['tension'] if v.get('tension') else []
  else:keys=[k for k,flag in (('expression','expression'),('rubato','rubato'),('dynamics','dynamics'),('breathing','breathing')) if v.get(flag)]
  raw=canonical(p,p.prompt.toPlainText())
  if key=='tension' and not v.get('tension'):
   m=directive(v['prompt'],'cadencias')
   old=directive(raw,'cadencias')
   if m and old and fold(old[1])!=fold(m[1]):
    p.status.setText('Ya hay otras cadencias explícitas. Restablece esta zona o edita las cadencias para cambiarlas.');return
   if m:raw=replace_directive(raw,'cadencias',m[1].strip())
  for k in keys:
   name,label,active,val=FIELDS[k];set_data(getattr(p,name),active);raw=replace_directive(raw,label,val)
  self.examples[key]=box.currentText()
  self.write(raw);p.draft_timer.start()
  p.status.setText('Aplicado: '+box.currentText()+' · técnica añadida al prompt; se conservan los demás ajustes.')
 def state(self):
  return dict(technique_examples=dict(self.examples))
 def restore(self,draft):
  self.timer.stop();p=self.p;self.lock=True
  try:
   self.examples=dict(draft.get('technique_examples') or {})
   for key in EXAMPLES:
    box=getattr(p,key+'_presets');box.setCurrentIndex(max(0,box.findText(self.examples.get(key,''))))
   raw=p.prompt.toPlainText()
   for name,label,active,val in FIELDS.values():
    if getattr(p,name).currentData()==active:raw=replace_directive(raw,label,val)
   # Preserve literal text, including a deliberately empty editor, across reopening.
   self.write(draft['editor_prompt'] if isinstance(draft.get('editor_prompt'),str) else canonical(p,raw))
  finally:self.lock=False
 def capture(self):
  p=self.p
  self.baseline={'route':[(n,getattr(p,n).value() if n=='fusion_share' else getattr(p,n).currentData()) for n in ROUTE],
   'fields':{k:getattr(p,v[0]).currentData() for k,v in FIELDS.items()},'prompt':p.prompt.toPlainText(),
   'examples':dict(self.examples),'special':p.specialist_controller.state(),
   'special_values':{k:getattr(p,k+'_choice').currentData() for k in SPECS}}
 def reset(self,group):
  p=self.p
  if p.job or not self.baseline:return
  self.timer.stop();self.lock=True
  try:
   raw=p.prompt.toPlainText();b=self.baseline
   if group=='route':
    for name,value in b['route']:
     w=getattr(p,name)
     if name=='fusion_share':w.setValue(value)
     else:set_data(w,value)
    raw=canonical(p,raw)
   elif group in ('planning','expression'):
    keys=('critique','planning') if group=='planning' else tuple(k for k in FIELDS if k not in ('critique','planning'))
    for k in keys:
     name,label,active,val=FIELDS[k];value=b['fields'][k];set_data(getattr(p,name),value);raw=replace_directive(raw,label,val if value==active else None)
    if group=='expression':
     m=directive(b['prompt'],'cadencias');raw=replace_directive(raw,'cadencias',m[1].strip() if m else None)
     self.examples=dict(b['examples'])
     for k in EXAMPLES:
      box=getattr(p,k+'_presets');box.setCurrentIndex(max(0,box.findText(self.examples.get(k,''))))
   elif group=='specialists':
    for k in SPECS:
     raw=clean_directives(raw,k);value=explicit_value(b['prompt'],k)
     if value:raw=raw.rstrip(' ;')+'; '+clause(k,value)
     set_data(getattr(p,k+'_choice'),b['special_values'][k])
    p.specialist_controller.restore(b['special'])
   else:
    body=clean_header(b['prompt'])
    for _,label,_,_ in FIELDS.values():
     m=directive(raw,label);body=replace_directive(body,label,m[1].strip() if m else None)
    m=directive(raw,'cadencias');body=replace_directive(body,'cadencias',m[1].strip() if m else None)
    for k in SPECS:
     body=clean_directives(body,k);value=explicit_value(raw,k)
     if value:body=body.rstrip(' ;')+'; '+clause(k,value)
    raw=canonical(p,body)
   self.write(raw);p.specialist_controller.sync();p.draft_timer.start()
  finally:self.lock=False
  p.status.setText('Zona restablecida. Se conservan las demás zonas y las composiciones guardadas.')

