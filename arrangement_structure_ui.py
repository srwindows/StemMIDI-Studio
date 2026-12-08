"""Exact arrangement controls; the same validated values drive both generation paths."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QSpinBox,QSlider,QPushButton,QDialogButtonBox
from arrangement_structure import DEFAULT,sections,validate,directive
import re
def edit_structure(parent,initial,minimum=4):
 d=QDialog(parent);d.setWindowTitle('Estructura musical · compases exactos');d.resize(570,385)
 lay=QVBoxLayout(d);lay.addWidget(QLabel('Define el total y la duración de cada tipo de sección.'))
 grid=QGridLayout();lay.addLayout(grid)
 grid.addWidget(QLabel('Sección'),0,0);grid.addWidget(QLabel('Cantidad'),0,1,1,2);grid.addWidget(QLabel('Compases por sección'),0,3,1,2)
 controls={}
 def spin(key,lo,hi,row,col):
  s=QSpinBox();s.setRange(lo,hi);s.setValue(int(initial.get(key,DEFAULT[key])));s.setFixedWidth(66)
  sl=QSlider(Qt.Horizontal);sl.setRange(lo,hi);sl.setValue(s.value());s.valueChanged.connect(sl.setValue);sl.valueChanged.connect(s.setValue)
  grid.addWidget(s,row,col);grid.addWidget(sl,row,col+1);controls[key]=s
 for i,(label,count,length) in enumerate((('Introducción',None,'intro'),('Estrofas','verses','verse_bars'),('Estribillos','choruses','chorus_bars'),('Puentes','bridges','bridge_bars'),('Solos','solos','solo_bars'),('Final',None,'outro')),1):
  grid.addWidget(QLabel(label),i,0)
  if count:spin(count,0,8,i,1)
  else:grid.addWidget(QLabel('0 / 1'),i,1)
  spin(length,1 if count else 0,128 if count else 32,i,3)
 grid.addWidget(QLabel('TOTAL de compases'),7,0);spin('total',4,256,7,3)
 row=QHBoxLayout();calc=QPushButton('Usar suma de secciones');reset=QPushButton('Restablecer');row.addWidget(calc);row.addWidget(reset);lay.addLayout(row)
 info=QLabel();info.setWordWrap(True);lay.addWidget(info);preview=QLabel();preview.setWordWrap(True);lay.addWidget(preview)
 buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);lay.addWidget(buttons);buttons.accepted.connect(d.accept);buttons.rejected.connect(d.reject)
 def values():return {k:v.value() for k,v in controls.items()}
 def refresh(*_):
  try:
   form,total=sections(values());preview.setText('  ·  '.join(f'{k} {i}: {hi-lo}' for k,i,lo,hi in form))
   validate(values())
   if total<minimum:raise ValueError(f'La base protegida ocupa {minimum} compases.')
   info.setText(f'✓ {total} compases exactos');info.setStyleSheet('color:#71e6bd');buttons.button(QDialogButtonBox.Ok).setEnabled(True)
  except ValueError as ex:
   info.setText(str(ex));info.setStyleSheet('color:#ff9a87');buttons.button(QDialogButtonBox.Ok).setEnabled(False)
 def sum_total():
  try:controls['total'].setValue(sections(values())[1])
  except ValueError:refresh()
 calc.clicked.connect(sum_total)
 def defaults():
  for k,v in DEFAULT.items():controls[k].setValue(v)
 reset.clicked.connect(defaults)
 for v in controls.values():v.valueChanged.connect(refresh)
 refresh()
 return values() if d.exec()==QDialog.Accepted else None
def edit_free_structure(page):
 # The visible prompt is the source of truth; no hidden override of presets.
 prior=getattr(page,'_free_structure',DEFAULT);data=edit_structure(page,prior)
 if data is None:return
 page._free_structure=data
 text=page.prompt.toPlainText()
 text=re.sub(r'(?i)\bestructura\s*:[^;]*(?:;|$)','',text)
 text=re.sub(r'(?i)(?<!\w)\d+\s*compases?\b','',text)
 text=text.strip(' ;')+'; '+directive(data)
 page.prompt.setPlainText(text.strip(' ;')+';')
 page.free_structure.setText(f'Estructura · {data["total"]} compases')
