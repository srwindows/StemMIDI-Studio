"""Measured on the actual GUI; never open the user's project or discard real work."""
def run():
 import os,time
 from PySide6.QtCore import QTimer,Qt
 from PySide6.QtWidgets import QApplication,QMessageBox
 from PySide6.QtTest import QTest
 from integration import install
 from main import StemMIDIApplication,MonitorWindow
 install();app=StemMIDIApplication([]);app.setStyle('Fusion')
 MonitorWindow.auto_start_system_monitor=lambda self:None
 w=MonitorWindow();w.ensurePolished();app.bind_main_window(w)
 # Normal startup prewarms the Director behind the introduction.
 w.piano_roll_pro_tab._show_ai_floating('Director',_warm_only=True)
 w.show();QTest.qWait(100)
 assert len(app._window_filters)>=5
 def measure(name,fn):
  t=time.perf_counter();result=fn();app.processEvents()
  print('WINDOW_MS',name,round((time.perf_counter()-t)*1000),flush=True)
  return result
 m=w.studio_home._floating_manager
 for card in m.cards:
  name=card.header.text()
  measure(name+' open',lambda:m.detach(card))
  assert card in m.windows and m.windows[card].isVisible(),name
  QTest.qWait(30);measure(name+' close',lambda:m.windows[card].close())
  assert card not in m.windows and card not in m.originals,name
  QTest.qWait(30)
 t=w.piano_roll_pro_tab
 for i in range(2):
  assert measure('Director open '+str(i),lambda:t._show_ai_floating('Director'))
  assert t._ai_dialog.isVisible();QTest.qWait(30)
  assert measure('Director close '+str(i),t._ai_dialog.close)
  assert not t._ai_dialog.isVisible()
  assert measure('Composer open '+str(i),t._open_composer_ia)
  assert t._composer_window.isVisible()
  assert measure('Composer close '+str(i),t._composer_window.close)
  assert t._composer_window is None
 for i in range(2):
  dlg=measure('Sequencer open '+str(i),w.composer_tab.open_midi_editor)
  assert dlg.isVisible();QTest.qWait(80)
  assert measure('Sequencer close '+str(i),dlg.close);QTest.qWait(50)
 # Real, unmocked exit dialog: choose Cancel, then discard only the isolated
 # test workspace. Verify the main window remains visible on cancel.
 def close_with_choice(choice):
  started=time.perf_counter();seen=[]
  def click():
   for dlg in app.topLevelWidgets():
    if dlg.isVisible() and dlg.objectName()=='stemExitConfirmation':
     seen.append(round((time.perf_counter()-started)*1000))
     for button in dlg.buttons():
      if button.objectName()==choice:button.click();return
   QTimer.singleShot(10,click)
  QTimer.singleShot(0,click)
  result=w.close()
  assert seen,choice
  print('EXIT_PROMPT_MS',choice,seen[0],flush=True)
  return result
 assert not close_with_choice('stemExitCancel') and w.isVisible()
 result=[]
 def finish():
  result.append(close_with_choice('stemExitDiscard'))
 QTimer.singleShot(0,finish)
 watchdog=QTimer();watchdog.setSingleShot(True);watchdog.timeout.connect(lambda:app.exit(77));watchdog.start(10000)
 rc=app.exec();watchdog.stop()
 assert rc==0 and result==[True] and not w.isVisible(),(rc,result)
 print('WINDOW_LATENCY_QA_OK',flush=True)
