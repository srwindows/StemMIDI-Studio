"""Mode-specific compact arrangement controls, independent state per page."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QGridLayout,QHBoxLayout,QVBoxLayout,QLabel,QSpinBox,QSlider,QComboBox,QPushButton,QStackedWidget,QSizePolicy,QCheckBox
from director_compact_controls import combo_width,cluster,compact_button,skin_control
FIELDS={
'song': [('intro','Intro',4,0,32),('verses','Estrofas',2,0,8),('choruses','Estribillos',2,0,8),('bridges','Puentes',1,0,8),('solos','Solos',1,0,8),('outro','Final',4,0,32)],
'melody':[('intro','Entrada',4,0,32),('phrases','Frases',4,1,16),('choruses','Estribillos',2,0,8),('bridges','Puentes',1,0,8),('variation','Variación %',40,0,100),('expression','Expresión %',70,0,100)],
'reharmonize':[('complexity','Complejidad %',50,0,100),('substitution','Sustitución %',35,0,100),('inversions','Inversiones %',60,0,100),('extensions','Extensiones %',40,0,100),('modulations','Modulaciones',0,0,4)],
'accompaniment':[('density','Densidad %',55,0,100),('arpeggios','Arpegios %',40,0,100),('counterpoint','Contrapunto %',30,0,100),('rhythm','Ritmo %',50,0,100)],
'continue':[('additional','Compases +',16,1,128),('verses','Estrofas',1,0,8),('choruses','Estribillos',2,0,8),('bridges','Puentes',1,0,8),('outro','Final',4,0,32)],
'variation':[('count','Variaciones',3,1,12),('melodic','Melódica %',30,0,100),('harmonic','Armónica %',25,0,100),('rhythmic','Rítmica %',40,0,100)]}
class DirectionControls(QStackedWidget):
 def __init__(self,co):
  super().__init__(co);self.co=co;self.learning=False;self.current='song';self.controls={};self.pages={};self.routes={};self.route_fusions={};from arrangement_structure import DEFAULT;self.song_structure=dict(DEFAULT);self.song_lengths={};self._song_sync=False
  from catalog_router import CAT
  self.cat=CAT
  for mode,fields in FIELDS.items():
   panel=QWidget();grid=QGridLayout(panel);grid.setContentsMargins(9,7,9,7);grid.setHorizontalSpacing(9);grid.setVerticalSpacing(6);self.controls[mode]={};grid.setColumnStretch(6,1);grid.setRowStretch(10,1)
   route=QHBoxLayout();route.setSpacing(7)
   genre=QComboBox();style=QComboBox()
   for combo in (genre,style):
    combo.setProperty('preserveComboWidth',True);combo.setMinimumContentsLength(6);combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);combo.setProperty("allowStretch",True);combo.setFixedHeight(23);combo.currentTextChanged.connect(combo.setToolTip)
   for g in sorted(CAT,key=str.casefold):genre.addItem(g,g)
   self.routes[mode]=(genre,style)
   def fill_styles(*_,g=genre,st=style):
    st.clear();st.addItem('General',None)
    for label in sorted(CAT.get(g.currentData(),{}),key=str.casefold):
     if label!='General':st.addItem(label,label)
   genre.currentIndexChanged.connect(fill_styles)
   initial=co.page.catalog_genre.currentData() or 'Pop';genre.setCurrentIndex(max(0,genre.findData(initial)));fill_styles()
   style.setCurrentIndex(max(0,style.findData(co.page.catalog_style.currentData())))
   genre.currentIndexChanged.connect(co.clear_diagnostic);style.currentIndexChanged.connect(co.clear_diagnostic)
   combo_width(genre,145);combo_width(style,185);route.addWidget(QLabel('Género'));route.addWidget(genre);route.addSpacing(9);route.addWidget(QLabel('Estilo'));route.addWidget(style)
   fusion=QCheckBox('Fusión');fusion.setToolTip('Usar la fusión definida en Género y motor si coincide el género principal.');self.route_fusions[mode]=fusion;route.addSpacing(9);route.addWidget(fusion);route.addStretch(1)
   def route_changed(*_,g=genre,st=style,f=fusion):
    # A previous preset's fusion must never silently block a newly chosen route.
    if f.isChecked() and (g.currentData()!=co.page.catalog_genre.currentData() or st.currentData()!=co.page.catalog_style.currentData() or not co.page.fusion_genre.currentData()):f.setChecked(False)
   genre.currentIndexChanged.connect(route_changed);style.currentIndexChanged.connect(route_changed)
   co.page.catalog_genre.currentIndexChanged.connect(route_changed);co.page.catalog_style.currentIndexChanged.connect(route_changed);co.page.fusion_genre.currentIndexChanged.connect(route_changed)
   fusion.toggled.connect(co.clear_diagnostic)
   grid.addLayout(route,0,0,1,6)
   if mode=='song':
    table=QGridLayout();table.setHorizontalSpacing(10);table.setVerticalSpacing(7);grid.addLayout(table,1,0,1,3)
    side=QVBoxLayout();side.setSpacing(8);grid.addLayout(side,1,3,1,3)
    grid.setRowStretch(1,1)
    for col,txt in enumerate(('Sección','Cantidad','Compases')):
     h=QLabel(txt);h.setObjectName('coSubheading');table.addWidget(h,0,col,Qt.AlignLeft)
    h=QLabel('Entrada, salida y duración');h.setObjectName('coSubheading');side.addWidget(h)
   for i,(key,label,default,low,high) in enumerate(fields):
    spin=QSpinBox(panel);spin.setRange(low,high);spin.setValue(default);spin.setFixedWidth(51);spin.setProperty("allowStretch",True);skin_control(spin)
    spin.valueChanged.connect(co.clear_diagnostic);self.controls[mode][key]=spin
    if mode=='song':
     # All six section counts / lengths remain visible with their own value and slider.
     def control(box,lo,hi):
      wrap=QWidget();line=QHBoxLayout(wrap);line.setContentsMargins(0,0,0,0);line.setSpacing(5);line.addWidget(box)
      slider=QSlider(Qt.Horizontal);slider.setRange(lo,hi);slider.setValue(box.value());slider.setFixedWidth(76);slider.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed);line.addWidget(slider);wrap.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
      box.valueChanged.connect(slider.setValue);slider.valueChanged.connect(box.setValue);return wrap
     if key in ('intro','outro'):
      side.addWidget(cluster(QLabel(label+' (comp.)'),control(spin,low,high)),0,Qt.AlignLeft)
     else:
      row=i;table.addWidget(QLabel(label),row,0,Qt.AlignRight|Qt.AlignVCenter)
      table.addWidget(control(spin,low,high),row,1,Qt.AlignLeft)
      length=QSpinBox();length.setRange(1,128);length.setFixedWidth(51);skin_control(length);length.setProperty('allowStretch',True);lk={'verses':'verse_bars','choruses':'chorus_bars','bridges':'bridge_bars','solos':'solo_bars'}[key];length.setValue(self.song_structure[lk]);self.song_lengths[lk]=length;table.addWidget(control(length,1,128),row,2,Qt.AlignLeft)
      length.valueChanged.connect(self.refresh_song_total);length.valueChanged.connect(co.clear_diagnostic)
     continue
    lab=QLabel(label);lab.setBuddy(spin);lab.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
    slider=QSlider(Qt.Horizontal);slider.setRange(low,high);slider.setValue(default);slider.setFixedWidth(76);slider.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
    spin.valueChanged.connect(slider.setValue);slider.valueChanged.connect(spin.setValue)
    r=1+i//2;c=3*(i%2);grid.addWidget(cluster(lab,spin,slider),r,c,1,3,Qt.AlignLeft)
   if mode=='song':
    self.song_total=QSpinBox();self.song_total.setRange(4,256);self.song_total.setFixedWidth(57);skin_control(self.song_total);self.song_total.setProperty('allowStretch',True);self.song_total.setValue(self.song_structure['total'])
    side.addWidget(cluster(QLabel('Total'),control(self.song_total,4,256)),0,Qt.AlignLeft)
    self.structure_btn=QPushButton('Usar suma');self.structure_btn.setObjectName('coButton');self.structure_btn.setToolTip('Igualar el total solicitado a la suma de las secciones');self.structure_btn.clicked.connect(self.refresh_song_total);compact_button(self.structure_btn);side.addWidget(self.structure_btn,0,Qt.AlignLeft)
    side.addStretch()
    self.song_summary=QLabel();self.song_summary.setWordWrap(True);self.song_summary.setObjectName('coStructureSummary');grid.addWidget(self.song_summary,2,0,1,6)
    self.song_total.valueChanged.connect(self.total_changed)
    for spin in self.controls['song'].values():spin.valueChanged.connect(self.refresh_song_total)
    self.refresh_song_total()
   if mode=='accompaniment':
    self.sections=QComboBox()
    for name,value in [('Toda la base','all'),('Introducción','intro'),('Estrofas','verse'),('Estribillos','chorus'),('Puentes','bridge'),('Final','outro')]:self.sections.addItem(name,value)
    combo_width(self.sections,170);grid.addWidget(cluster(QLabel('Secciones'),self.sections),3,0,1,6,Qt.AlignLeft)
   self.pages[mode]=panel;self.addWidget(panel)
  from catalog_router import CAT
  self.cat=CAT;panel=QWidget();grid=QGridLayout(panel);grid.setContentsMargins(0,0,0,0);grid.setSpacing(3)
  self.genre=QComboBox();self.style=QComboBox();self.area=QComboBox()
  for g in sorted(CAT,key=str.casefold):self.genre.addItem(g,g)
  for name,key in [('Dinámica','dynamics'),('Articulación','articulation'),('Ligaduras','legato'),('Armonía','harmony'),('Ritmo / batería','rhythm')]:self.area.addItem(name,key)
  self.genre.currentIndexChanged.connect(self.styles)
  combo_width(self.genre,145);combo_width(self.style,190);combo_width(self.area,170);grid.addWidget(cluster(QLabel('Género'),self.genre,QLabel('Estilo'),self.style),0,0,1,4,Qt.AlignLeft)
  grid.addWidget(cluster(QLabel('Aprender'),self.area),1,0,1,4,Qt.AlignLeft)
  train=QPushButton('Reentrenar / evaluar tomas…');train.clicked.connect(self.open_training);compact_button(train);grid.addWidget(train,2,0,1,2,Qt.AlignLeft)
  review=QPushButton('Revisar preferencias globales');review.clicked.connect(lambda:co.page.request('learn'));compact_button(review);grid.addWidget(review,2,2,1,2,Qt.AlignLeft)
  self.learn_page=panel;self.addWidget(panel);self.styles();self.show_mode('song')
 def styles(self,*_):
  self.style.clear();self.style.addItem('General',None)
  for st in sorted(self.cat.get(self.genre.currentData(),{}),key=str.casefold):
   if st!='General':self.style.addItem(st,st)
 def show_mode(self,k):
  self.current=k
  if not self.learning:self.setCurrentWidget(self.pages[k])
 def set_learning(self,on):
  self.learning=bool(on)
  if on:
   g=self.co.page.catalog_genre.currentData();s=self.co.page.catalog_style.currentData()
   if self.genre.findData(g)>=0:self.genre.setCurrentIndex(self.genre.findData(g))
   if self.style.findData(s)>=0:self.style.setCurrentIndex(self.style.findData(s))
   self.setCurrentWidget(self.learn_page)
  else:self.show_mode(self.current)
 def follow_catalog_route(self):
  g=self.co.page.catalog_genre.currentData();st=self.co.page.catalog_style.currentData();fusion=bool(self.co.page.fusion_genre.currentData())
  if not g:return
  for mode,(genre,style) in self.routes.items():
   genre.setCurrentIndex(max(0,genre.findData(g)));style.setCurrentIndex(max(0,style.findData(st)));self.route_fusions[mode].setChecked(fusion)
 def genre_for(self,mode):return self.routes[mode][0].currentData()
 def style_for(self,mode):return self.routes[mode][1].currentData()
 def fusion_for(self,mode):return self.route_fusions[mode].isChecked()
 def total_changed(self,*_):
  if self._song_sync:return
  self.song_structure['total']=self.song_total.value();self.update_song_summary();self.co.clear_diagnostic()
 def refresh_song_total(self,*_):
  if self._song_sync:return
  from arrangement_structure import sections
  self.song_structure.update({k:w.value() for k,w in self.song_lengths.items()})
  try:self.song_total.setValue(sections(dict(self.song_structure,**{k:w.value() for k,w in self.controls['song'].items()}))[1])
  except ValueError:pass
  self.song_structure['total']=self.song_total.value();self.update_song_summary()
 def update_song_summary(self):
  from arrangement_structure import validate
  a=dict(self.song_structure,**{k:w.value() for k,w in self.controls['song'].items()})
  try:validate(a);msg=f'✓ Estructura válida · {a["total"]} compases';color='#80e6e3'
  except ValueError as ex:msg=str(ex);color='#ff9999'
  self.song_summary.setText(msg);self.song_summary.setStyleSheet('color:'+color);self.song_summary.setToolTip(msg)
 def set_song_structure(self,chosen):
  self._song_sync=True
  try:
   self.song_structure.update(chosen)
   for k,w in dict(self.controls['song'],**self.song_lengths).items():
    if k in chosen:w.setValue(chosen[k])
   self.song_total.setValue(self.song_structure['total'])
  finally:self._song_sync=False
  self.song_structure.update({k:w.value() for k,w in self.song_lengths.items()});self.song_structure['total']=self.song_total.value();self.update_song_summary()
 def edit_song_structure(self):
  from arrangement_structure_ui import edit_structure
  a=self.co.analysis;chosen=edit_structure(self,self.values('song'),max(4,a['bars']) if a else 4)
  if chosen:self.set_song_structure(chosen)
 def values(self,mode):
  result={k:w.value() for k,w in self.controls[mode].items()}
  if mode=='song':result=dict(self.song_structure,**result)
  if mode=='accompaniment':result['sections']=self.sections.currentData()
  return result
 def preset(self):
  return {'mode':self.current,'pages':{mode:dict(self.values(mode),genre=self.genre_for(mode),style=self.style_for(mode),fusion=self.fusion_for(mode)) for mode in FIELDS},'programs':list(self.co.selected),'protect':self.co.protect.isChecked()}
 def restore_preset(self,preset):
  if not isinstance(preset,dict):return
  for mode,widgets in self.controls.items():
   vals=preset.get('pages',{}).get(mode,{})
   if 'genre' in vals:
    g,st=self.routes[mode];g.setCurrentIndex(max(0,g.findData(vals['genre'])));st.setCurrentIndex(max(0,st.findData(vals.get('style'))));self.route_fusions[mode].setChecked(bool(vals.get('fusion',False)))
   for key,w in widgets.items():
    if key in vals and isinstance(vals[key],int):w.setValue(vals[key])
  song=preset.get('pages',{}).get('song',{});self.set_song_structure({k:v for k,v in song.items() if k in self.song_structure and type(v)==int})
  section=preset.get('pages',{}).get('accompaniment',{}).get('sections','all')
  self.sections.setCurrentIndex(max(0,self.sections.findData(section)))
  mode=preset.get('mode','song')
  if mode in self.co.modes:self.co.modes[mode].setChecked(True)
  self.co.selected=list(dict.fromkeys(p for p in preset.get('programs',[]) if type(p)==int and 0<=p<=128))
  names=', '.join(self.co.names[p] for p in self.co.selected) or 'Automático / según prompt'
  self.co.selection.setText(names);self.co.selection.setToolTip(names);self.co.protect.setChecked(bool(preset.get('protect',True)))
 def reset(self):
  if self.learning:self.genre.setCurrentIndex(0);self.styles();self.area.setCurrentIndex(0);return
  for mode,fields in FIELDS.items():
   g,st=self.routes[mode];g.setCurrentIndex(max(0,g.findData(self.co.page.catalog_genre.currentData() or 'Pop')));st.setCurrentIndex(max(0,st.findData(self.co.page.catalog_style.currentData())));self.route_fusions[mode].setChecked(False)
   for key,_,default,_,_ in fields:self.controls[mode][key].setValue(default)
  from arrangement_structure import DEFAULT
  self.set_song_structure(DEFAULT);self.sections.setCurrentIndex(0);self.co.protect.setChecked(True);self.co.selected=[];self.co.selection.setText('Automático / según prompt');self.co.selection.setToolTip('Automático / según prompt')
 def open_training(self):
  if len(self.co.selected)!=1:
   self.co.generation_failed('Para reentrenar una especialidad selecciona un instrumento concreto en Instrumentos.');return
  self.co.training_dialog();w=getattr(self.co,'_training_window',None)
  if w is None:return
  w.genre.setCurrentIndex(w.genre.findData(self.genre.currentData()));w.style.setCurrentIndex(max(0,w.style.findData(self.style.currentData())));w.instrument.setCurrentIndex(w.instrument.findData(self.co.selected[0]))
  for key,check in w.dimensions.items():check.setChecked(key==self.area.currentData())
  w.refresh()
