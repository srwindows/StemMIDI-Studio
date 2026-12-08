"""App-local floating windows: parent ownership, resizing and no global topmost."""
from PySide6.QtCore import QObject,QEvent,Qt
from PySide6.QtWidgets import QWidget,QDialog,QMainWindow,QMessageBox,QFileDialog,QInputDialog,QColorDialog,QFontDialog,QLayout,QSizeGrip
NATIVE=(QMessageBox,QFileDialog,QInputDialog,QColorDialog,QFontDialog)
class FloatingWindowPolicy(QObject):
 def __init__(self,app):
  super().__init__(app);self.app=app;self.main=None;self.inflight=set();app.installEventFilter(self)
 def bind(self,main):self.main=main
 def eligible(self,w):
  if not isinstance(w,QWidget) or not w.isWindow() or w is self.main or isinstance(w,NATIVE):return False
  kind=w.windowType()
  if kind not in (Qt.Window,Qt.Dialog,Qt.Tool):return False
  if isinstance(w,QMainWindow) and w.parentWidget() is None:return False
  return w.parentWidget() is not None or (self.main is not None and isinstance(w,QDialog))
 def resizeable(self,w):
  a,b=w.minimumSize(),w.maximumSize()
  if a.width()==b.width() and a.width()<16777215:w.setMinimumWidth(0);w.setMaximumWidth(16777215)
  if a.height()==b.height() and a.height()<16777215:w.setMinimumHeight(0);w.setMaximumHeight(16777215)
  layout=w.layout()
  if layout and layout.sizeConstraint()==QLayout.SetFixedSize:layout.setSizeConstraint(QLayout.SetDefaultConstraint)
  if isinstance(w,QDialog):w.setSizeGripEnabled(True)
  elif w.windowFlags()&Qt.FramelessWindowHint and not hasattr(w,'_floating_grip'):
   w._floating_grip=QSizeGrip(w);w._floating_grip.resize(17,17);w._floating_grip.move(max(0,w.width()-17),max(0,w.height()-17));w._floating_grip.show()
 def configure(self,w,pre_show):
  flags=w.windowFlags()
  new=flags&~Qt.WindowStaysOnTopHint&~Qt.MSWindowsFixedSizeDialogHint
  parent=getattr(w,"_composer_owner",None) or w.parentWidget()
  if not parent and self.main is not None and pre_show:
   w.setParent(self.main,new);parent=self.main
  if not w.isModal() and parent is not None and w.windowType() in (Qt.Window,Qt.Dialog):
   new=(new&~Qt.WindowType_Mask)|Qt.Tool
  if pre_show and new!=w.windowFlags():w.setWindowFlags(new)
  # Native macOS tool windows are only visible while this application is active.
  w.setAttribute(Qt.WA_MacAlwaysShowToolWindow,False)
  self.resizeable(w)
  if not pre_show:
   h=w.windowHandle();owner=parent.window() if parent else self.main
   if h and owner and owner is not w:
    ph=owner.windowHandle()
    if ph and h.transientParent()!=ph:h.setTransientParent(ph)
   if h and h.flags()&Qt.WindowStaysOnTopHint:h.setFlags(h.flags()&~Qt.WindowStaysOnTopHint)
 def eventFilter(self,w,event):
  if event.type() not in (QEvent.Polish,QEvent.Show,QEvent.Resize):return False
  try:
   if not self.eligible(w):return False
   if event.type()==QEvent.Resize:
    grip=getattr(w,'_floating_grip',None)
    if grip:grip.move(max(0,w.width()-grip.width()),max(0,w.height()-grip.height()))
    return False
   i=id(w)
   if i in self.inflight:return False
   self.inflight.add(i)
   try:self.configure(w,event.type()==QEvent.Polish and not w.isVisible())
   finally:self.inflight.discard(i)
  except RuntimeError:pass # Qt may deliver a final event during object destruction.
  return False
