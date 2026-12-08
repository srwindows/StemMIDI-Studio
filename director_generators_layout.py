"""Compact single-tab view of the original three director engines.

All controls stay connected to their original sources. The shared drum panel is
returned to the Piano Roll with its original size constraints and row contents.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
 QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QGroupBox,QScrollArea,QLabel,
 QComboBox,QSlider,QSpinBox,QPushButton,QCheckBox,QSizePolicy,QLayout)

def compact_combo(w,width):
 w.setProperty('preserveComboWidth',True)
 w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
 w.setMinimumContentsLength(8)
 w.setFixedWidth(width);w.setFixedHeight(25)
 w.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
 w.view().setMinimumWidth(max(300,width))
 if not w.toolTip():w.setToolTip(w.currentText())

def slider_pair(slider,parent,width=105,readout=None):
 slider.setFixedWidth(width);slider.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
 slider.setProperty('allowWideSlider',True)
 spin=QSpinBox(parent);spin.setObjectName(slider.objectName()+'_compactValue')
 spin.setRange(slider.minimum(),slider.maximum());spin.setSingleStep(slider.singleStep())
 spin.setValue(slider.value());spin.setKeyboardTracking(False);spin.setAlignment(Qt.AlignCenter)
 spin.setFixedWidth(58 if readout is None or '%' not in readout.text() else 66);spin.setFixedHeight(25)
 if readout is not None and '%' in readout.text():spin.setSuffix(' %')
 spin.setToolTip(slider.toolTip() or 'Valor del deslizante')
 slider.valueChanged.connect(spin.setValue);spin.valueChanged.connect(slider.setValue)
 spin.setEnabled(slider.isEnabled())
 return spin

def role_panel(page):
 panel=page.findChildren(QGroupBox)[0]
 old=panel.layout();items=[]
 while old.count():items.append(old.takeAt(0))
 fields=[];actions=[]
 for item in items:
  line=item.layout()
  if line and line.count()==2 and isinstance(line.itemAt(0).widget(),QLabel):
   a=line.takeAt(0).widget();b=line.takeAt(0).widget();fields.append((a,b))
  elif line:
   while line.count():
    x=line.takeAt(0).widget()
    if x is not None:actions.append(x)
  elif item.widget():actions.append(item.widget())
 grid=QGridLayout();grid.setHorizontalSpacing(13);grid.setVerticalSpacing(2)
 for k,(label,control) in enumerate(fields):
  # Align fields in two compact columns within their own section.
  cell=QWidget(panel);h=QHBoxLayout(cell);h.setContentsMargins(0,0,0,0);h.setSpacing(4)
  label.setFixedWidth(112);label.setWordWrap(False);label.setAlignment(Qt.AlignLeft|Qt.AlignVCenter)
  if label.text()=='Familia de instrumento':label.setToolTip(label.text());label.setText('Familia instr.')
  h.addWidget(label)
  if isinstance(control,QComboBox):
   compact_combo(control,185 if control.objectName() in ('director_chord_voice','director_melody_instrument') else 160)
   control.setToolTip(control.currentText());control.currentTextChanged.connect(control.setToolTip)
   h.addWidget(control)
  elif isinstance(control,QSlider):h.addWidget(control);h.addWidget(slider_pair(control,cell,98))
  else:
   control.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed);h.addWidget(control)
  h.addStretch(1);grid.addWidget(cell,k//2,k%2)
 for col in range(2):grid.setColumnStretch(col,1)
 old.setContentsMargins(7,5,7,5);old.setSpacing(4);old.addLayout(grid);old.addStretch(1)
 # All three actions fit in one compact row without stretching the buttons.
 first=QHBoxLayout();first.setSpacing(5)
 for i,b in enumerate(actions):
  if i==2:b.setToolTip(b.text());b.setText('Sección completa (3 motores)')
  b.setProperty('allowStretch',True);b.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
  b.setMinimumWidth(b.fontMetrics().horizontalAdvance(b.text())+18);first.addWidget(b)
 first.addStretch(1);old.addLayout(first)
 return panel

class DrumCompact:
 def __init__(self,d):
  self.d=d;self.panel=d.tab.drum_ai_panel;self.state=[];self.rows=[];self.spins=[]
  layout=self.panel.layout();self.original_margins=layout.contentsMargins();self.original_spacing=layout.spacing()
  layout.setContentsMargins(7,4,7,4);layout.setSpacing(4)
  combo_width={'pianoDrumAIEngine':195,'pianoDrumKitGroup':145,'pianoDrumKitPreset':170,
   'pianoDrumAIStyle':155,'pianoDrumAIPattern':200,'pianoDrumAIFollow':110,'pianoDrumSection':110}
  for i in range(layout.count()):
   row=layout.itemAt(i).layout()
   if not isinstance(row,QHBoxLayout):continue
   items=[row.itemAt(j).widget() for j in range(row.count())]
   stretches=[row.stretch(j) for j in range(row.count())];spacing=row.spacing()
   self.rows.append((row,stretches,spacing));row.setSpacing(5)
   for w in items:
    if w is None:continue
    self.state.append((w,w.minimumSize(),w.maximumSize(),w.sizePolicy(),w.property('preserveComboWidth'),w.property('allowWideSlider'),w.property('allowStretch'),w.isHidden(),w.sizeAdjustPolicy() if isinstance(w,QComboBox) else None,w.minimumContentsLength() if isinstance(w,QComboBox) else None,w.view().minimumWidth() if isinstance(w,QComboBox) else None))
   for j,w in enumerate(items):
    if w is None:continue
    row.setStretch(row.indexOf(w),0)
    if isinstance(w,QComboBox):compact_combo(w,combo_width.get(w.objectName(),155))
    elif isinstance(w,QSlider):
     readout=items[j+1] if j+1<len(items) and isinstance(items[j+1],QLabel) else None
     if readout is not None and readout.text().strip().replace('%','').strip().isdigit():
      readout.hide();spin=slider_pair(w,self.panel,100,readout)
      self.spins.append((row,w,readout,spin));row.insertWidget(row.indexOf(readout)+1,spin)
     else:w.setFixedWidth(100);w.setProperty('allowWideSlider',True)
    elif isinstance(w,QPushButton):
     w.setProperty('allowStretch',True);w.setMinimumWidth(w.fontMetrics().horizontalAdvance(w.text())+18);w.setMaximumWidth(w.minimumWidth()+16);w.setFixedHeight(25)
    elif isinstance(w,QLabel):
     w.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Preferred)
   # Do not allow surplus width to separate label, slider and value.
   row.addStretch(1)
  # Co-locate short existing rows, preserving original QWidget and signal
  # identities.  The original dock arrangement is reinstated on close.
  self.outer=[];self.merged=[]
  while layout.count():
   item=layout.takeAt(0);v=item.widget() or item.layout()
   if item.layout():v.setParent(None)
   self.outer.append(v)
  assert len(self.outer)==10,[type(x).__name__ for x in self.outer]
  for indices in ((0,1),(2,6),(3,7),(4,9),(5,),(8,)):
   line=QHBoxLayout();line.setContentsMargins(0,0,0,0);line.setSpacing(9)
   for i in indices:
    item=self.outer[i]
    if isinstance(item,QWidget):line.addWidget(item)
    else:line.addLayout(item)
   line.addStretch(1);layout.addLayout(line);self.merged.append(line)
 def restore(self):
  layout=self.panel.layout()
  for line in self.merged:
   layout.removeItem(line)
   while line.count():
    item=line.takeAt(0)
    if item.layout():item.layout().setParent(None)
   line.setParent(None)
  for item in self.outer:
   if isinstance(item,QWidget):layout.addWidget(item)
   else:layout.addLayout(item)
  self.merged.clear();self.outer.clear()

  for row,slider,label,spin in self.spins:
   try:slider.valueChanged.disconnect(spin.setValue);spin.valueChanged.disconnect(slider.setValue)
   except (RuntimeError,TypeError):pass
   row.removeWidget(spin);spin.hide();spin.setParent(self.d);spin.deleteLater()
  for row,stretches,spacing in self.rows:
   row.takeAt(row.count()-1)
   row.setSpacing(spacing)
   for j,v in enumerate(stretches):row.setStretch(j,v)
  for w,minimum,maximum,policy,combo,wide,stretch,hidden,adjust,contents,view_width in self.state:
   w.setMinimumSize(0,0);w.setMaximumSize(16777215,16777215)
   w.setMaximumSize(maximum);w.setMinimumSize(minimum);w.setSizePolicy(policy)
   w.setProperty('preserveComboWidth',combo);w.setProperty('allowWideSlider',wide);w.setProperty('allowStretch',stretch)
   if adjust is not None:w.setSizeAdjustPolicy(adjust);w.setMinimumContentsLength(contents);w.view().setMinimumWidth(view_width)
   w.setVisible(not hidden)
  self.panel.layout().setContentsMargins(self.original_margins);self.panel.layout().setSpacing(self.original_spacing)
  self.spins.clear();self.rows.clear();self.state.clear()

def compact_engine(group):
 lay=group.layout();lay.setContentsMargins(7,7,7,7);lay.setSpacing(4)
 for i in range(lay.count()):
  row=lay.itemAt(i).layout()
  if not isinstance(row,QHBoxLayout):continue
  label,sl,read=[row.itemAt(j).widget() for j in range(3)]
  label.setFixedWidth(148);label.setWordWrap(False)
  shortened={'Temperatura / creatividad':'Creatividad (temp.)','Memoria entre compases':'Memoria de compases'}
  if label.text() in shortened:label.setToolTip(label.text());label.setText(shortened[label.text()])
  row.setStretch(0,0);row.setStretch(1,0);row.setStretch(2,0);row.setSpacing(4)
  spin=slider_pair(sl,group,100,read);read.hide();row.addWidget(spin);row.addStretch(1)
 group.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Minimum)

def combine(d):
 selected=d.pages.currentWidget()
 chords=role_panel(d.chord_page);melody=role_panel(d.melody_page)
 d._compact_drum=DrumCompact(d)
 for group in (d.classic,d.neural):compact_engine(group)
 # Extract the existing battery page widgets and action layouts, not duplicate them.
 old=d.battery_page.findChild(QScrollArea).widget().layout();actions=[]
 while old.count():
  item=old.takeAt(0)
  if item.layout():
   line=item.layout();line.setParent(None);actions.append(line)
 panel=d.tab.drum_ai_panel
 page=QWidget(d);root=QVBoxLayout(page);root.setContentsMargins(3,3,3,3)
 page.setStyleSheet("""
 QComboBox,QSpinBox{min-height:0px;padding:2px 4px;}
 QPushButton{min-height:0px;padding:2px 6px;}
 QGroupBox{margin-top:10px;padding:4px;}
 """)
 scroll=QScrollArea(page);scroll.setObjectName('combinedGeneratorsScroll');scroll.setWidgetResizable(True)
 contents=QWidget();contents.setObjectName('combinedGeneratorsContents')
 outer=QVBoxLayout(contents);outer.setContentsMargins(5,5,5,5);outer.setSpacing(7);outer.setSizeConstraint(QLayout.SetMinimumSize)
 top=QHBoxLayout();top.setSpacing(7)
 for role in (chords,melody):
  role.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Minimum);top.addWidget(role,1);role.show()
 outer.addLayout(top)
 battery=QGroupBox('Batería IA · ritmo y expresión',contents);battery.setObjectName('combinedBatteryPanel')
 bottom=QVBoxLayout(battery);bottom.setContentsMargins(7,7,7,7);bottom.setSpacing(5)
 body=QHBoxLayout();d._generator_battery_body=body;body.setSpacing(8);body.addWidget(panel,3);panel.show()
 engines=QWidget(battery);engine_lay=QVBoxLayout(engines);engine_lay.setContentsMargins(0,0,0,0);engine_lay.setSpacing(4)
 engine_lay.addWidget(d.classic);engine_lay.addWidget(d.neural);engine_lay.addStretch(1)
 body.addWidget(engines,1);bottom.addLayout(body)
 footer=QHBoxLayout();footer.setSpacing(8)
 for line in actions:
  for i in range(line.count()):
   w=line.itemAt(i).widget()
   if isinstance(w,QPushButton):
    w.setProperty('allowStretch',True);w.setMinimumWidth(w.fontMetrics().horizontalAdvance(w.text())+22);w.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
   if w is not None:line.setStretch(i,0)
  footer.addLayout(line)
 footer.addStretch(1);bottom.addLayout(footer)
 outer.addWidget(battery);outer.addStretch(1);scroll.setWidget(contents);root.addWidget(scroll)
 d.generators_page=page;d.generator_chords=chords;d.generator_melody=melody;d.generator_battery=battery
 for original in (d.battery_page,d.melody_page,d.chord_page):
  idx=d.pages.indexOf(original)
  if idx>=0:d.pages.removeTab(idx)
  original.hide()
 d.pages.insertTab(0,page,'Acordes · Melodía · Batería')
 d.pages.setCurrentWidget(selected if selected in (d.song_page,getattr(d,'consolidated',None)) else page)
 d._update_engine();d._toggle_song_actions(d.pages.currentIndex())
 return page
