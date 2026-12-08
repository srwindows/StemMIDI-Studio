"""Reversible compact layout for the actual detached Componer page."""
import re
from PySide6.QtCore import Qt,QObject,QEvent
from PySide6.QtWidgets import (QWidget,QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,
 QComboBox,QSlider,QSpinBox,QPushButton,QCheckBox,QSizePolicy,QSpacerItem)
from director_generators_layout import compact_combo,slider_pair,DrumCompact

class CompactDetached(QObject):
 def __init__(self,dialog):
  super().__init__(dialog)
  self.dialog=dialog;self.tab=dialog.tab
  tab=self.tab;self.column=tab.tools.composition_column;self.footer=tab.drum_ai_footer
  self.chord=tab.chord_settings_panel;self.footer_layout=self.footer.layout()
  self.chord_index=self.footer_layout.indexOf(self.chord)
  self.chord_stretch=self.footer_layout.stretch(self.chord_index)
  self.chord_alignment=self.footer_layout.itemAt(self.chord_index).alignment()
  self.widgets={};self.rows=[];self.spins=[];self.extra_labels=[];self.drum=None;self.items=[];self.melody=None
  self.original_spacing=self.column.spacing();self.original_margins=self.column.contentsMargins()
  # Preserve the exact item order and stretch values needed by the dock.
  while self.column.count():
   stretch=self.column.stretch(0);item=self.column.takeAt(0)
   alignment=item.alignment()
   if item.widget():kind,payload='widget',item.widget()
   elif item.layout():
    kind,payload='layout',item.layout();payload.setParent(None)
   else:
    spacer=item.spacerItem();size=spacer.sizeHint();policy=spacer.sizePolicy()
    kind,payload='spacer',(size.width(),size.height(),policy.horizontalPolicy(),policy.verticalPolicy())
   self.items.append((kind,payload,stretch,alignment))
  self.top=QWidget();top=QHBoxLayout(self.top);top.setContentsMargins(0,0,0,0);top.setSpacing(8)
  self.melody=QFrame(self.top);self.melody.setObjectName('detachedMelodyCompact')
  self.melody.setStyleSheet('QFrame#detachedMelodyCompact{background:#092644;border:1px solid #36b4e8;border-radius:4px;}')
  ml=QVBoxLayout(self.melody);ml.setContentsMargins(7,5,7,5);ml.setSpacing(4)
  for kind,payload,stretch,alignment in self.items:
   if payload is self.footer:continue
   if kind=='widget':
    hidden=payload.isHidden();ml.addWidget(payload,stretch,alignment);payload.setVisible(not hidden)
   elif kind=='layout':ml.addLayout(payload,stretch);payload.setAlignment(alignment)
   else:ml.addItem(QSpacerItem(*payload))
  self.footer_layout.removeWidget(self.chord);top.addWidget(self.chord,1,Qt.AlignTop);self.chord.show()
  top.addWidget(self.melody,1,Qt.AlignTop);self.melody.show()
  self.column.addWidget(self.top,0);self.column.addWidget(self.footer,0)
  self.column.setSpacing(7);self.column.setContentsMargins(3,3,3,3)
  def contains(layout,widget):
   return any(layout.itemAt(i).widget() is widget or (layout.itemAt(i).layout() is not None and contains(layout.itemAt(i).layout(),widget)) for i in range(layout.count()))
  action=next((i for i in range(ml.count()) if ml.itemAt(i).layout() and contains(ml.itemAt(i).layout(),tab.tools.gen_melody)),-1)
  style=next((i for i in range(ml.count()) if ml.itemAt(i).layout() and contains(ml.itemAt(i).layout(),tab.tools.style_group)),-1)
  if style>action>=0:
   item=ml.takeAt(style);row=item.layout();row.setParent(None);ml.insertLayout(action,row)
  self.tune(ml);self.tune(self.chord.layout())
  ml.addStretch(1)
  self.apply_drum()
  # The launcher and detached header use the same compact controls.
  self.tune(tab._ai_launcher.layout())
  self.remember(dialog.meter);compact_combo(dialog.meter,140)
  self.remember(dialog.open_full_song);self.button(dialog.open_full_song)
  dialog.open_full_song.setFixedWidth(305)
 def remember(self,w):
  if w in self.widgets:return
  self.widgets[w]=(w.minimumSize(),w.maximumSize(),w.sizePolicy(),w.property('preserveComboWidth'),w.property('allowWideSlider'),w.property('allowStretch'),w.isHidden(),w.sizeAdjustPolicy() if isinstance(w,QComboBox) else None,w.minimumContentsLength() if isinstance(w,QComboBox) else None,w.view().minimumWidth() if isinstance(w,QComboBox) else None)
 def button(self,w):
  w.setProperty('allowStretch',True);w.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
  w.setFixedSize(w.fontMetrics().horizontalAdvance(w.text())+24,25)
 def tune(self,layout):
  if isinstance(layout,QHBoxLayout):
   items=[layout.itemAt(i) for i in range(layout.count())]
   self.rows.append((layout,layout.spacing(),layout.alignment(),[layout.stretch(i) for i in range(layout.count())],len(items),True))
   layout.setSpacing(4);layout.setAlignment(Qt.AlignLeft)
   for i,item in enumerate(items):
    layout.setStretch(i,0)
    w=item.widget()
    if item.layout():self.tune(item.layout())
    if w is None or w.isHidden():continue
    self.remember(w)
    if isinstance(w,QComboBox):
     widths={'compositionSoundfontGroup':132,'compositionSoundfontPreset':210,'compositionStyleFamily':140,'compositionGMRhythmStyle':150,
      'pianoChordInstrumentGroup':130,'pianoChordInstrument':190,'pianoChordMode':146,'pianoChordProgression':165,
      'pianoChordStyleFamily':140,'pianoChordRhythmStyle':155,'pianoMelodyRhythmSource':125,'pianoChordRhythmSource':125,
      'compositionNeuralEngineVisibleAtTop':190}
     if w is self.tab.tools.tonic:width=68
     elif w is self.tab.tools.scale:width=126
     elif w is self.tab.tools.rhythm:width=65
     elif w is self.tab.tools.harmony_mode:width=145
     else:width=widths.get(w.objectName(),145)
     compact_combo(w,width)
    elif isinstance(w,QPushButton):self.button(w)
    elif isinstance(w,QCheckBox):w.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
    elif isinstance(w,QSlider):
     if i+1<len(items) and isinstance(items[i+1].widget(),QLabel):
      read=items[i+1].widget()
      if re.match(r'^-?\d+',read.text().strip()):
       self.remember(read);read.hide()
       spin=slider_pair(w,self.melody,95,read)
       suffix=re.sub(r'^-?\d+','',read.text().strip())
       if suffix:spin.setSuffix(suffix if suffix.startswith(' ') else ' '+suffix)
       spin.setFixedWidth(max(57,spin.fontMetrics().horizontalAdvance(str(w.maximum())+spin.suffix())+35))
       w.installEventFilter(self);self.spins.append((layout,w,read,spin))
       layout.insertWidget(layout.indexOf(read)+1,spin)
      else:w.setFixedWidth(95);w.setProperty('allowWideSlider',True)
     else:w.setFixedWidth(95);w.setProperty('allowWideSlider',True)
    elif isinstance(w,QLabel):
     w.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed);w.setFixedWidth(w.fontMetrics().horizontalAdvance(w.text())+5)
   # Give unlabeled selectors their explicit musical meaning.
   extra={self.tab.tools.tonic:'Tonalidad',self.tab.tools.scale:'Escala',
          self.tab.tools.harmony_mode:'Modo',self.tab.tools.rhythm_style:'Patrón',
          self.tab.chord_rhythm_style:'Patrón'}
   for item in items:
    w=item.widget()
    if w in extra and not w.isHidden():
     label=QLabel(extra[w]);label.setFixedWidth(label.fontMetrics().horizontalAdvance(extra[w])+5)
     label.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
     layout.insertWidget(layout.indexOf(w),label);self.extra_labels.append((layout,label))
   # A trailing stretch is the only recipient of surplus space.
   layout.addStretch(1)
  else:
   for i in range(layout.count()):
    item=layout.itemAt(i)
    if item.layout():self.tune(item.layout())
 def eventFilter(self,obj,event):
  if event.type()==QEvent.EnabledChange:
   for _,slider,_,spin in self.spins:
    if obj is slider:spin.setEnabled(slider.isEnabled());break
  return False
 def apply_drum(self):
  if self.drum is None and self.tab._ai_dialog is None:
   self.drum=DrumCompact(self.dialog)
 def restore_drum(self):
  if self.drum is not None:self.drum.restore();self.drum=None
 def restore(self):
  self.restore_drum()
  for row,slider,readout,spin in self.spins:
   slider.removeEventFilter(self)
   try:slider.valueChanged.disconnect(spin.setValue);spin.valueChanged.disconnect(slider.setValue)
   except (RuntimeError,TypeError):pass
   row.removeWidget(spin);spin.hide();spin.setParent(self.dialog);spin.deleteLater()
  for row,label in self.extra_labels:
   row.removeWidget(label);label.hide();label.setParent(self.dialog);label.deleteLater()
  self.extra_labels.clear()
  for row,spacing,alignment,stretches,count,_ in reversed(self.rows):
   row.takeAt(row.count()-1);row.setSpacing(spacing);row.setAlignment(alignment)
   for i,v in enumerate(stretches):row.setStretch(i,v)
  for w,(mn,mx,policy,combo,wide,stretch,hidden,adjust,contents,view_width) in self.widgets.items():
   w.setMinimumSize(0,0);w.setMaximumSize(16777215,16777215);w.setMaximumSize(mx);w.setMinimumSize(mn);w.setSizePolicy(policy)
   w.setProperty('preserveComboWidth',combo);w.setProperty('allowWideSlider',wide);w.setProperty('allowStretch',stretch)
   if adjust is not None:w.setSizeAdjustPolicy(adjust);w.setMinimumContentsLength(contents);w.view().setMinimumWidth(view_width)
   w.setVisible(not hidden)
  self.column.removeWidget(self.top);self.column.removeWidget(self.footer)
  self.top.layout().removeWidget(self.chord);self.chord.setParent(self.footer)
  self.footer_layout.insertWidget(self.chord_index,self.chord,self.chord_stretch,self.chord_alignment);self.chord.show()
  ml=self.melody.layout()
  while ml.count():
   item=ml.takeAt(0)
   if item.layout():item.layout().setParent(None)
  for kind,payload,stretch,alignment in self.items:
   if kind=='widget':
    hidden=payload.isHidden();self.column.addWidget(payload,stretch,alignment);payload.setVisible(not hidden)
   elif kind=='layout':self.column.addLayout(payload,stretch);payload.setAlignment(alignment)
   else:self.column.addItem(QSpacerItem(*payload))
  self.column.setSpacing(self.original_spacing);self.column.setContentsMargins(self.original_margins)
  self.top.hide();self.top.setParent(self.dialog);self.top.deleteLater()
  self.items.clear();self.rows.clear();self.spins.clear();self.widgets.clear()

