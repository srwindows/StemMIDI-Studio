from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QWidget,QHBoxLayout,QComboBox,QSpinBox,QSizePolicy,QPushButton
# Widget-local skin: the enclosing QDialog's minimum-height and padding
# otherwise paint the bottom of input borders outside fixed-height widgets.
def skin_control(w,height=27):
 from pathlib import Path
 arrow=str(Path(__file__).resolve().parent/'assets'/'advanced_dropdown_arrow.svg');up=arrow.replace('advanced_dropdown_arrow.svg','advanced_up_arrow.svg')
 field="font-size:12px;min-height:20px;border:1px solid #5180a5;border-radius:4px;background:#10243d;color:#e6f4ff;padding:2px 7px;"
 if isinstance(w,QComboBox):
  w.setStyleSheet("QComboBox{"+field+"padding-right:6px;} QComboBox::drop-down{border:0;border-left:1px solid #385a78;subcontrol-origin:border;subcontrol-position:top right;width:21px;border-top-right-radius:4px;border-bottom-right-radius:4px;} QComboBox::down-arrow{image:url("+arrow+");width:10px;height:7px;} QComboBox:hover{border-color:#79c6ef;} QComboBox[coError=true]{border:2px solid #ff6666;} QComboBox:disabled{color:#71879b;background:#14263a;} QComboBox QAbstractItemView{background:#142d48;color:#e7f6ff;selection-background-color:#256b96;}")
 elif isinstance(w,QSpinBox):
  w.setStyleSheet("QSpinBox{"+field+"padding-right:17px;} QSpinBox::up-button,QSpinBox::down-button{subcontrol-origin:border;width:15px;border-left:1px solid #385a78;background:#183b58;} QSpinBox::up-button{subcontrol-position:top right;border-top-right-radius:4px;border-bottom:1px solid #385a78;} QSpinBox::down-button{subcontrol-position:bottom right;border-bottom-right-radius:4px;} QSpinBox::up-arrow{image:url("+up+");width:8px;height:5px;} QSpinBox::down-arrow{image:url("+arrow+");width:8px;height:5px;} QSpinBox:hover{border-color:#79c6ef;} QSpinBox[coError=true]{border:2px solid #ff6666;} QSpinBox:disabled{color:#71879b;background:#14263a;}")
 elif isinstance(w,QPushButton):
  color="#087e72" if w.objectName()=="coGenerate" else "#214a70"
  w.setStyleSheet("QPushButton{font-size:12px;min-height:20px;padding:2px 7px;border:1px solid #508caf;border-radius:4px;background:"+color+";color:#effaff;} QPushButton:hover{background:#2c638a;border-color:#9ad9f7;} QPushButton:pressed{background:#15354e;} QPushButton:disabled{background:#15293e;color:#728a9c;border-color:#304e67;}")
 w.setFixedHeight(height)
def combo_width(combo,cap=205):
 skin_control(combo)
 combo.setProperty("preserveComboWidth",True)
 combo.setProperty("allowStretch",True)
 combo.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
 combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
 combo.setMinimumContentsLength(1)
 def resize():
  f=QFont(combo.font());f.setPixelSize(12);fm=QFontMetrics(f)
  full=max([fm.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())]+[25])+47
  combo.setFixedWidth(min(cap,full))
  combo.view().setMinimumWidth(full+10)
  combo.setToolTip(combo.currentText())
 combo.currentTextChanged.connect(lambda *_:resize())
 timer=QTimer(combo);timer.setSingleShot(True);timer.timeout.connect(resize)
 combo.model().rowsInserted.connect(lambda *_:timer.start(0))
 combo.model().rowsRemoved.connect(lambda *_:timer.start(0))
 resize()
def cluster(*widgets,spacing=6):
 box=QWidget();line=QHBoxLayout(box);line.setContentsMargins(0,0,0,0);line.setSpacing(spacing)
 for x in widgets:line.addWidget(x)
 box.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
 return box
def compact_button(b):
 skin_control(b);f=QFont(b.font());f.setPixelSize(12)
 b.setProperty("allowStretch",True);b.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
 b.setFixedWidth(QFontMetrics(f).horizontalAdvance(b.text())+25)
 return b
