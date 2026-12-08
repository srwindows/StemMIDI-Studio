"""Reflow V466's real controls without replacing their signal connections."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QScrollArea,
 QTabWidget,QLabel,QComboBox,QSpinBox,QSlider,QPushButton,QPlainTextEdit,QCheckBox,
 QGroupBox,QSizePolicy,QLayout,QToolButton)
def scroll_page():
 page=QWidget(); outer=QVBoxLayout(page);outer.setContentsMargins(0,0,0,0)
 scroll=QScrollArea(page);scroll.setObjectName("directorAdvancedScroll");scroll.setWidgetResizable(True)
 scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
 contents=QWidget();contents.setObjectName("directorAdvancedScrollContents");lay=QVBoxLayout(contents);lay.setContentsMargins(10,8,10,8);lay.setSpacing(7)
 lay.setSizeConstraint(QLayout.SetMinimumSize)
 scroll.setWidget(contents);outer.addWidget(scroll)
 return page,lay
def add_item(dest,item):
 if item.widget() is not None:dest.addWidget(item.widget())
 elif item.layout() is not None:
  line=item.layout();line.setParent(None);dest.addLayout(line)
 # Original stretches intentionally omitted.
def label_of(item):
 line=item.layout()
 if line and line.count() and isinstance(line.itemAt(0).widget(),QLabel):return line.itemAt(0).widget().text()
 return ''
def tune_row(line,advanced=False):
 if not line:return
 line.setSpacing(8)
 if isinstance(line,QHBoxLayout):
  first=line.itemAt(0).widget() if line.count() else None
  if isinstance(first,QLabel) and not first.wordWrap() and advanced:
   first.setFixedWidth(174);first.setAlignment(Qt.AlignLeft|Qt.AlignVCenter)
  for i in range(line.count()):
   item=line.itemAt(i);w=item.widget()
   if isinstance(w,QComboBox):
    w.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);w.setMinimumContentsLength(12)
    w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.setMinimumWidth(140);w.setMaximumWidth(16777215);line.setStretch(i,2)
   elif isinstance(w,QPushButton):
    w.setMinimumHeight(30);w.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed);line.setStretch(i,0)
   elif isinstance(w,QSlider):
    w.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);w.setMinimumWidth(90);line.setStretch(i,2)
   elif isinstance(w,QSpinBox):
    w.setMinimumHeight(28);w.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
   if item.layout():tune_row(item.layout(),False)
def reflow_advanced(w):
 from PySide6.QtCore import QTimer
 from director_compact_controls import combo_width,cluster,compact_button,skin_control
 from PySide6.QtWidgets import QFrame
 root=w.layout()
 old=[]
 def collect(lay):
  while lay.count():
   item=lay.takeAt(0)
   if item.widget() is not None:old.append(item.widget())
   elif item.layout() is not None:collect(item.layout())
 collect(root)
 # Keep the original connected controls; rebuild only the view hierarchy.
 named={id(v):k for k,v in vars(w).items() if isinstance(v,QWidget)}
 for k,v in vars(w).items():
  if isinstance(v,QWidget):v.setObjectName("advanced_"+k)
 used=set()
 bounded=[]
 def put(grid,widget,row,col,span=1,width=None):
  used.add(id(widget))
  widget.setMinimumWidth(0);widget.setMaximumWidth(16777215)
  if isinstance(widget,(QComboBox,QSpinBox,QPushButton)):
   widget.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
   widget.setFixedHeight(25)
   if width:
    widget.setFixedWidth(width);bounded.append((widget,width))
   if isinstance(widget,QComboBox):
    # The application's global ComboPolisher must not override this grid.
    widget.setProperty("preserveComboWidth",True)
    widget.setMinimumContentsLength(8)
    widget.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    widget.setToolTip(widget.currentText());widget.view().setMinimumWidth(330)
    widget.currentTextChanged.connect(widget.setToolTip)
  elif isinstance(widget,QLabel):
   widget.setAlignment(Qt.AlignLeft|Qt.AlignVCenter)
   widget.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Minimum)
  grid.addWidget(widget,row,col,1,span,Qt.AlignLeft if width else Qt.Alignment())
 def label(t,header=False):
  l=QLabel(t);l.setAlignment(Qt.AlignLeft|Qt.AlignVCenter)
  if header:l.setStyleSheet("color:#a7d6ef;font-size:12px;font-weight:700;")
  return l
 def section(lay,title):
  box=QGroupBox(title);box.setObjectName("advancedGroup")
  grid=QGridLayout(box);grid.setContentsMargins(11,9,11,8);grid.setHorizontalSpacing(8);grid.setVerticalSpacing(5)
  lay.addWidget(box);return grid
 def page(scroll=True):
  if scroll:pg,lay=scroll_page()
  else:
   pg=QWidget();outer=QVBoxLayout(pg);outer.setContentsMargins(0,0,0,0)
   panel=QWidget(pg);panel.setObjectName("directorAdvancedScrollContents");lay=QVBoxLayout(panel);outer.addWidget(panel,1)
  lay.setContentsMargins(8,7,8,7);lay.setSpacing(7)
  # A left-anchored, width-bounded form rather than equal distributed columns.
  return pg,lay
 def field(g,row,col,title,widget,width):
  g.addWidget(label(title),row,col)
  put(g,widget,row,col+1,width=width)
 def summary(g,widget,row,cols):
  widget.setWordWrap(True);widget.setMinimumHeight(0);widget.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred);widget.setStyleSheet("color:#9bc9e0;font-size:11px;min-height:0px;padding:0px;")
  put(g,widget,row,0,cols);widget.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred);summaries.append(widget)
 tabs=QTabWidget(w);tabs.setObjectName("directorAdvancedSections");w.layout_sections=tabs
 common,c=page(False);special,sp=page();results,r=page()
 tabs.addTab(common,"Composición");tabs.addTab(special,"Especialistas");tabs.addTab(results,"Resultados y revisión")
 summaries=[]
 def packed(g,row,col,title,widget,cap=190):
  used.add(id(widget))
  if isinstance(widget,QComboBox):combo_width(widget,cap)
  elif isinstance(widget,QSpinBox):skin_control(widget);widget.setFixedWidth(72)
  lab=label(title);lab.setBuddy(widget);g.addWidget(cluster(lab,widget),row,col,Qt.AlignLeft)
 def paired(g,row,col,title,widget,cap=190):
  used.add(id(widget))
  if isinstance(widget,QComboBox):combo_width(widget,cap)
  else:skin_control(widget);widget.setFixedWidth(72)
  lab=label(title);lab.setBuddy(widget);g.addWidget(lab,row,col,Qt.AlignRight|Qt.AlignVCenter);g.addWidget(widget,row,col+1,Qt.AlignLeft)
 g=section(c,"01 · Género y motor");w.route_reset_grid=g
 paired(g,0,0,"Género",w.catalog_genre,150);paired(g,0,3,"Estilo",w.catalog_style,185)
 paired(g,1,0,"Fusionar con",w.fusion_genre,150);paired(g,1,3,"Estilo fusión",w.fusion_style,185)
 paired(g,2,0,"Motor",w.engine_choice,205);paired(g,2,3,"Proporción",w.fusion_share)
 g.setColumnMinimumWidth(2,12);g.setColumnStretch(5,1);g.setRowStretch(6,1)
 summary(g,w.catalog_info,3,6)
 intro=[x for x in old if isinstance(x,QLabel) and x.text().startswith("Motor experimental:")]
 if intro:
  summary(g,intro[0],4,6)
  intro[0].setToolTip(intro[0].text());intro[0].setText('Motor experimental · el candidato nuevo requiere aprobación.')
 # The original prompt is the central editor, not a field inside a scroll page.
 # It remains visible when changing settings or loading specialist examples.
 promptbox=QGroupBox("PROMPT · Instrucciones");promptbox.setObjectName("advancedGroup")
 pg=QGridLayout(promptbox);pg.setContentsMargins(8,9,8,7);pg.setHorizontalSpacing(8);pg.setVerticalSpacing(4)
 w.prompt.setMinimumHeight(132);w.prompt.setMaximumHeight(16777215)
 w.prompt.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
 w.prompt.setPlaceholderText("Escribe aquí la composición: género, estilo, tonalidad, instrumentos, tempo, compases, estructura, interpretación…")
 w.prompt.setAccessibleName("Prompt de composición musical")
 used.add(id(w.preset_panel));pg.addWidget(w.preset_panel,0,0,1,2)
 put(pg,w.prompt,1,0,2);pg.setRowStretch(1,1)
 pg.addWidget(label("Emoción (prueba)"),2,0,1,2);put(pg,w.trial_emotion,3,0,2);put(pg,w.trial_emotion_button,4,0,2);put(pg,w.trial_drum_button,5,0,2);pg.setColumnStretch(1,1)
 trial=[x for x in old if isinstance(x,QLabel) and x.text().startswith("Pruebas V466:")]
 if trial:summary(pg,trial[0],6,2)
 g=section(c,"02 · Planificación y revisión");w.planning_reset_grid=g
 # Two aligned rows avoid clipped combo frames on smaller pane widths.
 paired(g,0,0,"Autocrítica",w.critique_choice,190);paired(g,0,2,"Planificación",w.planning_choice,185)
 g.setColumnStretch(4,1);g.setRowStretch(0,1);g.setRowStretch(1,1)
 summary(g,w.critique_summary,2,5);summary(g,w.planning_summary,3,5)
 g=section(c,"03 · Melodía, armonía y expresión");w.expression_reset_grid=g
 for j,(title,key) in enumerate((("Melodía","melodic"),("Tensión","tension"),("Identidad","identity"),("Expresión","expression"))):
  row=j*2
  ch=getattr(w,key+"_choice");preset=getattr(w,key+"_presets");btn=getattr(w,"load_"+key)
  for obj in (ch,preset,btn):used.add(id(obj))
  combo_width(ch,180);combo_width(preset,218);compact_button(btn)
  lab=label(title);lab.setBuddy(ch)
  g.addWidget(lab,row,0,Qt.AlignRight|Qt.AlignVCenter);g.addWidget(ch,row,1,Qt.AlignLeft);g.addWidget(preset,row,2,Qt.AlignLeft);g.addWidget(btn,row,3,Qt.AlignLeft)
  if j<3:summary(g,getattr(w,key+"_summary"),row+1,4)
 paired(g,7,0,"Tempo / rubato",w.rubato_choice,160)
 g.addWidget(cluster(label("Dinámica"),w.dynamic_choice),7,2,1,2,Qt.AlignLeft);used.add(id(w.dynamic_choice));combo_width(w.dynamic_choice,155)
 paired(g,8,0,"Respiración",w.breath_choice,180)
 summary(g,w.expression_summary,9,4);g.setColumnStretch(4,1)
 for row in (0,2,4,6,7,8):g.setRowStretch(row,1)
 from cocomposer_panel import CoComposer
 from PySide6.QtWidgets import QSplitter,QMenu
 from pathlib import Path
 import os,json
 w.cocomposer=CoComposer(w);co=w.cocomposer
 common_outer=common.layout();old_content=common_outer.takeAt(0).widget()
 groups=[w.route_reset_grid.parentWidget(),w.planning_reset_grid.parentWidget(),w.expression_reset_grid.parentWidget()]
 def splitter(orientation,name,children):
  sp=QSplitter(orientation,common);sp.setObjectName(name);sp.setHandleWidth(9);sp.setChildrenCollapsible(False)
  for child in children:
   child.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred);sp.addWidget(child)
  sp.setStyleSheet('QSplitter::handle{background:#0a1b30;border:2px solid #0a1b30;border-radius:3px;} QSplitter::handle:hover{background:#426b8c;}')
  return sp
 top_left=splitter(Qt.Vertical,'compositionSettingsLeft',groups[:2])
 upper=splitter(Qt.Horizontal,'compositionSettingsUpper',[top_left,groups[2]])
 lower=splitter(Qt.Horizontal,'compositionSettingsLower',[co.arrangement_panel,co])
 vertical=splitter(Qt.Vertical,'coVerticalSplitter',[upper,lower]);common_outer.addWidget(vertical,1)
 w.composition_splitters=[vertical,upper,top_left,lower]
 w.composition_modules=groups+[co.arrangement_panel,co]
 old_content.hide()
 # All panels remain visible, including when resizing the separators.
 statepath=Path(os.environ['STEMMIDI_WORKSPACE'])/'director_layout_panels_v4.json'
 loaded=[False]
 def current():return [sp.sizes() for sp in w.composition_splitters]
 def persist():
  if not loaded[0]:return
  try:
   data=current()
   if all(all(v>0 for v in x) for x in data):statepath.write_text(json.dumps(data))
  except OSError:pass
 def apply_sizes(data):
  for sp,sizes in zip(w.composition_splitters,data):sp.setSizes(sizes)
 def defaults():
  apply_sizes([[305,320],[600,595],[191,105],[600,595]])
 def show_all():
  defaults();persist()
 for splitter_widget in w.composition_splitters:splitter_widget.splitterMoved.connect(lambda *_:persist())
 def startup():
  if loaded[0]:return
  defaults()
  try:
   data=json.loads(statepath.read_text())
   if len(data)==4 and all(len(x)==2 and all(type(v)==int and v>0 for v in x) for x in data):apply_sizes(data)
  except (OSError,ValueError,TypeError):pass
  loaded[0]=True
 QTimer.singleShot(350,startup);QTimer.singleShot(550,lambda:defaults() if not statepath.exists() else None)
 expand=QToolButton(tabs);expand.setText('Restaurar distribución');expand.setToolTip('Restaurar tamaños de los módulos; puedes ajustar los separadores sin ocultarlos');expand.clicked.connect(show_all);expand.setFixedHeight(24);tabs.setCornerWidget(expand,Qt.TopRightCorner);w.composition_expand=expand;w.restore_composition_layout=expand
 tabs.currentChanged.connect(lambda i:expand.setVisible(i==0))
 from specialist_controls import SpecialistController,SpecialistLED
 specialist_bar=QHBoxLayout();specialist_bar.setSpacing(8);sp.addLayout(specialist_bar)
 w.specialist_led=SpecialistLED();w.specialist_led.setObjectName('specialistLED');specialist_bar.addWidget(w.specialist_led)
 w.specialist_state=QLabel('Automático · control por prompt');specialist_bar.addWidget(w.specialist_state);specialist_bar.addStretch()
 g=section(sp,"Especialistas por género · motor y ejemplos")
 specialist_group=g.parentWidget()

 for col,t in enumerate(("Género","Motor / técnica","Ejemplo musical","Acción")):g.addWidget(label(t,True),0,col)
 specs=(("Rock","rock"),("Baladas","ballad"),("Jazz","jazz"),("Flamenco","flamenco"),("Blues","blues"),("Funk / Soul","groove"),("Country / Folk","roots"),("Afrocubano","afrocuban"),("Tropical","tropical"),("Bolero / Brasil","brazil"),("Rioplatense","tango"),("Reggae / Ska / Dub","reggae"),("Electrónica / Ambient","electronic"),("Hip hop / Rap / Trap / Reguetón","urban"))
 for i,(title,key) in enumerate(specs):
  row=1+i*2;l=label(title);l.setFixedWidth(112);l.setWordWrap(True);g.addWidget(l,row,0)
  put(g,getattr(w,key+"_choice"),row,1,width=225)
  put(g,getattr(w,key+"_presets"),row,2,width=None)
  put(g,getattr(w,"load_"+key),row,3,width=70)
  summary(g,getattr(w,key+"_summary"),row+1,5)
 g.setColumnStretch(4,1)
 g=section(sp,"Combinaciones")
 put(g,w.joint_presets,0,0,width=360);put(g,w.load_joint,0,1,width=170);g.setColumnStretch(2,1)
 w.specialist_reset_bar=specialist_bar;w.prompt_reset_grid=pg
 w.specialist_controller=SpecialistController(w,(specialist_group,g.parentWidget()))
 sp.addStretch(1)
 # Return to the familiar horizontal groups while keeping selected-file actions.
 # Compact buttons size to their captions, never expand to the panel width.
 result_rows=[]
 def actions(grid,buttons,row,span=1):
  for col,btn in enumerate(buttons):
   used.add(id(btn));btn.setProperty("allowStretch",True)
   btn.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed);btn.setFixedHeight(27)
   btn.setMinimumWidth(0);btn.setMaximumWidth(16777215)
   btn.setFixedWidth(btn.fontMetrics().horizontalAdvance(btn.text())+20)
   grid.addWidget(btn,row,col,1,1,Qt.AlignLeft)
  grid.setColumnStretch(len(buttons),1)
  result_rows.append((grid,buttons,row))
 g=section(r,"01 · Resultado de la composición")
 actions(g,(w.open_midi,w.open_audio),0)
 g=section(r,"02 · Pistas y voz")
 actions(g,(w.extra_audio["bass_wav"],w.extra_audio["voice_wav"]),0)
 actions(g,(w.extra_audio["voice_mix"],w.extra_audio["voice_midi"]),1)
 g=section(r,"03 · Evaluación de la muestra")
 w.rating_comment.setFixedHeight(100)
 w.rating_comment.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
 put(g,w.rating_comment,0,0,4);actions(g,tuple(w.rate_buttons),1)
 g=section(r,"04 · Preferencias del compositor")
 actions(g,(w.promote_button,w.rollback_button),0)
 summary(g,w.memory_summary,1,3)
 results.findChild(QScrollArea).setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
 r.setContentsMargins(4,7,4,7)
 for grid,buttons,row in result_rows:grid.setContentsMargins(5,9,5,7)
 r.addStretch(1)
 from PySide6.QtWidgets import QSplitter
 root.setContentsMargins(8,5,8,5);root.setSpacing(5)
 # Keep title, prompt, parameters and footer distinct. Splitter is user-resizable.
 title=next((x for x in old if isinstance(x,QLabel) and x.text().startswith("Director neuronal consolidado")),None)
 if title is not None:
  used.add(id(title));title.setStyleSheet("font-weight:700;color:#9be5ff;");root.addWidget(title)
 split=QSplitter(Qt.Horizontal,w);split.setObjectName("advancedPromptSplitter")
 from director_transport import DirectorTransport
 w.transport=DirectorTransport(w)
 right=QSplitter(Qt.Vertical,w);right.setObjectName("directorHistorySplitter");right.setChildrenCollapsible(True);right.setHandleWidth(7)
 right.addWidget(w.history_panel);right.addWidget(w.cocomposer.history_panel);right.setStretchFactor(0,3);right.setStretchFactor(1,2);right.setSizes([420,250]);w.history_splitter=right
 split.addWidget(promptbox);split.addWidget(tabs);split.addWidget(right);w.history_panel.setObjectName("advancedGroup");used.add(id(w.history_panel));split.setChildrenCollapsible(True);split.setCollapsible(1,False)
 split.setHandleWidth(7);split.setStretchFactor(0,1);split.setStretchFactor(1,7);split.setStretchFactor(2,2);promptbox.setMinimumWidth(240);tabs.setMinimumWidth(850);w.history_panel.setMinimumWidth(0);right.setMinimumWidth(260);split.setSizes([245,1205,415])
 w.prompt_splitter=split;root.addWidget(split,1)
 outerpath=statepath.with_name('director_layout_columns_v4.json')
 def save_columns():
  try:outerpath.write_text(json.dumps([split.sizes(),right.sizes()]))
  except OSError:pass
 def restore_columns():
  try:
   data=json.loads(outerpath.read_text());assert len(data)==2
   if len(data[0])==3 and len(data[1])==2:split.setSizes(data[0]);right.setSizes(data[1])
  except (OSError,ValueError,TypeError,AssertionError):pass
 def show_columns():
  if 0 in split.sizes():split.setSizes([245,1205,415])
  if 0 in right.sizes():right.setSizes([420,250])
  save_columns()
 split.splitterMoved.connect(lambda *_:save_columns());right.splitterMoved.connect(lambda *_:save_columns());expand.clicked.connect(show_columns)
 QTimer.singleShot(600,restore_columns)
 # Fit the original two-column forms into the actual middle pane. Keep full
 # captions available in dropdowns/tooltips; widths increase with the splitter.
 def adapt_middle():
  if not w.isVisible():return
  available=max(390,tabs.width()-46)
  if getattr(w,'_last_adaptive_width',None)==available:return
  w._last_adaptive_width=available
  # The specialist grid is the widest: label + two combos + action.
  ratio=min(1.0,max(0.48,(available-218)/455))
  for widget,original in bounded:
   if isinstance(widget,QComboBox) and special.isAncestorOf(widget):
    if widget is w.joint_presets:width=min(original,max(160,available-196))
    elif w.route_reset_grid.parentWidget().isAncestorOf(widget):width=max(92,min(original,(available-270)//3))
    else:width=max(102,round(original*ratio))
    if widget.width()!=width or widget.minimumWidth()!=width:widget.setFixedWidth(width)
  # Buttons retain their own labels, paired as in the original arrangement.
  for grid,buttons,row in result_rows:
   # Same uniform 265/175px buttons as the earlier UI whenever space permits.
   # Narrow windows use compact text-sized buttons without a horizontal scroll.
   n=len(buttons);budget=max(0,tabs.width()-58-6*(n-1))
   desired=min(265 if n==2 else 175,budget//n)
   minimum=[b.fontMetrics().horizontalAdvance(b.text())+10 for b in buttons]
   widths=[max(m,desired) for m in minimum]
   while sum(widths)>budget and any(w>m for w,m in zip(widths,minimum)):
    i=max(range(n),key=lambda j:widths[j]-minimum[j]);widths[i]-=1
   for btn,width in zip(buttons,widths):
    if btn.minimumWidth()!=width:btn.setFixedWidth(width)
 split.splitterMoved.connect(lambda *_:adapt_middle())
 adaptive_timer=QTimer(w);adaptive_timer.setInterval(300);adaptive_timer.timeout.connect(adapt_middle);adaptive_timer.start();w._layout_adaptive_timer=adaptive_timer
 QTimer.singleShot(0,adapt_middle)
 foot=QGridLayout();foot.setContentsMargins(2,0,2,0);foot.setHorizontalSpacing(8);foot.setVerticalSpacing(4)
 field(foot,0,0,"Semilla",w.seed,118);put(foot,w.vary_seed,0,2)
 put(foot,w.free_structure,0,3);put(foot,w.generate,0,4,width=194);put(foot,w.cancel,0,5,width=105);put(foot,w.learn,0,6,width=248);foot.setColumnStretch(7,1)
 put(foot,w.evolution_mode,1,0,3);put(foot,w.evolution_info,1,3,4)
 put(foot,w.status,2,0,8);root.addLayout(foot)
 w.generate.setStyleSheet("background:#146b62;color:white;border:1px solid #55dfc8;border-radius:4px;padding:3px 8px;font-weight:700;")
 # Explicit layout styles scoped to the advanced panel only.
 w.setObjectName("advancedPanel");w.setStyleSheet("""
 QGroupBox#advancedGroup{border:1px solid #356c91;border-radius:5px;margin-top:13px;background:#10263e;color:#bce9fa;font-size:12px;font-weight:600;}
 QGroupBox#advancedGroup::title{subcontrol-origin:margin;subcontrol-position:top left;left:8px;padding:0 5px;}
 QWidget#advancedPanel,QWidget#directorAdvancedScrollContents,QScrollArea#directorAdvancedScroll{background:#07192f;}
 QSplitter#advancedPromptSplitter::handle{background:#345d80;border-radius:2px;}
 QToolButton{background:#164a83;color:#e6f7ff;border:1px solid #4384b5;border-radius:4px;padding:3px 7px;font-size:12px;} QToolButton:hover{background:#2366a6;} QToolButton::menu-indicator{image:none;}
 QComboBox,QSpinBox,QPushButton{font-size:12px;min-height:0px;padding:2px 6px;}
 QComboBox{padding-right:22px;}
 QComboBox::drop-down{width:20px;subcontrol-origin:padding;subcontrol-position:top right;border-left:1px solid #335d80;}
 QComboBox::down-arrow{image:url("__ADVANCED_DROPDOWN_ARROW__");width:10px;height:7px;}
 QLabel{font-size:12px;background:transparent;color:#bce9fa;}
 QTabBar::tab{min-height:19px;padding:5px 10px;}
 QTableWidget{background:#102842;alternate-background-color:#142f4b;color:#e2f4ff;gridline-color:#315775;selection-background-color:#175d84;selection-color:white;border:1px solid #5281a0;font-size:12px;}
 QHeaderView::section{background:#163853;color:#d1eaff;border:1px solid #375d80;padding:3px;font-size:11px;}
 QPlainTextEdit{font-size:12px;background:#142b45;color:#e2f4ff;border:1px solid #5281a0;border-radius:4px;padding:6px;}
 """.replace("__ADVANCED_DROPDOWN_ARROW__",str(__import__("pathlib").Path(__file__).resolve().parent/"assets"/"advanced_dropdown_arrow.svg")))
 # Empty diagnostic labels consume no space, but reappear when engines populate them.
 def sync():
  for lab in summaries:
   wanted=bool(lab.text().strip())
   if lab.isHidden()==wanted:lab.setVisible(wanted)
 timer=QTimer(w);timer.setInterval(250);timer.timeout.connect(sync);timer.start();w._layout_summary_timer=timer;sync()
 # Verify every original interactive control remains represented in the new view.
 original_controls=[x for x in old if isinstance(x,(QComboBox,QSpinBox,QPushButton,QPlainTextEdit,QSlider,QCheckBox))]
 missing=[named.get(id(x),x.objectName() or type(x).__name__) for x in original_controls if id(x) not in used]
 if missing:raise RuntimeError("Controles no colocados: "+str(missing))
 for x in old:
  if id(x) not in used:x.hide()
 w._layout_control_count=len(original_controls)
def compact_role(page):
 groups=page.findChildren(QGroupBox)
 if not groups:return
 panel=groups[0];lay=panel.layout();old=[]
 while lay.count():old.append(lay.takeAt(0))
 grid=QGridLayout();grid.setHorizontalSpacing(14);grid.setVerticalSpacing(8)
 controls=[];actions=[]
 for item in old:
  line=item.layout()
  if line and line.count()==2 and isinstance(line.itemAt(0).widget(),QLabel):
   a=line.takeAt(0).widget();b=line.takeAt(0).widget()
   a.setMinimumWidth(0);a.setMaximumWidth(16777215);a.setAlignment(Qt.AlignLeft|Qt.AlignVCenter)
   a.setWordWrap(True);controls.append((a,b))
  else:actions.append(item)
 # Two equal columns; original widgets remain synchronized to piano roll.
 for k,(a,b) in enumerate(controls):
  row=k//2;col=(k%2)*2
  grid.addWidget(a,row,col)
  if isinstance(b,QComboBox):
   b.setMinimumWidth(140);b.setMaximumWidth(16777215);b.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
   b.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
  elif isinstance(b,QSlider):
   b.setMinimumWidth(90);b.setMaximumWidth(16777215);b.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
   # Numeric readout beside slider.
   wrap=QWidget();h=QHBoxLayout(wrap);h.setContentsMargins(0,0,0,0);h.setSpacing(6)
   value=QLabel(str(b.value()));value.setMinimumWidth(38);value.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
   b.valueChanged.connect(lambda v,l=value:l.setText(str(v)));h.addWidget(b,1);h.addWidget(value);b=wrap
  grid.addWidget(b,row,col+1)
 grid.setColumnStretch(1,1);grid.setColumnStretch(3,1)
 lay.addLayout(grid)
 for item in actions:
  if item.layout():tune_row(item.layout())
  add_item(lay,item)
 lay.setSpacing(12);lay.setContentsMargins(12,14,12,10)
def compact_dialog(d):
 # Combine three generator pages without changing their model bindings.
 from director_generators_layout import combine
 combine(d)
 from song_history_layout import reflow_song
 reflow_song(d)
 # Keep the actual indicator accurate: V466 is a separate advanced motor.
 d.setMinimumSize(780,520)
 d.setStyleSheet(d.styleSheet()+"""
 QDialog#stemMIDICompositionDirectorWindow QLabel {font-size:12px;}
 QDialog#stemMIDICompositionDirectorWindow QComboBox,
 QDialog#stemMIDICompositionDirectorWindow QSpinBox {font-size:12px;min-height:25px;padding:3px 6px;}
 QDialog#stemMIDICompositionDirectorWindow QPushButton {font-size:12px;min-height:26px;padding:4px 8px;}
 QDialog#stemMIDICompositionDirectorWindow QPlainTextEdit {font-size:12px;}
 QDialog#stemMIDICompositionDirectorWindow QTabBar::tab {padding:7px 12px;font-size:12px;}
 """)
