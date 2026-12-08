"""Integrated Director QA. All MIDI input is synthetic, no user's project touched."""
def check_piano_header(w,app):
 from pathlib import Path
 import os
 from PySide6.QtCore import Qt,QPoint
 from PySide6.QtWidgets import QPushButton,QLabel
 from PySide6.QtTest import QTest
 tab=w.piano_roll_pro_tab
 w.tabs.setCurrentWidget(tab.piano);w.resize(1920,1050);QTest.qWait(500)
 tab.tabs.setCurrentWidget(tab.pages["composition"][0]);QTest.qWait(100)
 h=tab._ai_persistent_header;dc=tab.ai_header_director;cc=tab.ai_header_detach;e=tab.ai_header_engine
 buttons=h.findChildren(QPushButton)
 assert set(b.text() for b in buttons)=={"Director avanzado","Compositor IA"}
 label=next(x for x in h.findChildren(QLabel) if x.text()=="BATERÍA · MOTOR")
 def pos(widget):return widget.rect().translated(widget.mapTo(h,QPoint()))
 for width in (475,380,475):
  tab.splitter.setSizes([tab.splitter.width()-width,width]);QTest.qWait(200)
  for widget in (label,e,dc,cc,tab.ai_meter,tab.ai_meter_info):
   assert widget.isVisible() and h.rect().contains(pos(widget)),(width,widget.objectName(),pos(widget),h.rect())
  assert 0<=pos(e).left()-pos(label).right()<=9,(pos(e),pos(label))
  assert e.width()<=e.sizeHint().width()+3
  for i,x in enumerate((label,e,dc,cc)):
   for y in (label,e,dc,cc)[i+1:]:assert not pos(x).intersects(pos(y)),(width,pos(x),pos(y))
  print('PIANO_HEADER_GEOMETRY',width,h.size(),pos(e),pos(dc),pos(cc),flush=True)
  if width==475:
   assert pos(e).top()<=pos(dc).center().y()<=pos(e).bottom(),(h.width(),pos(e),pos(dc))
   w.grab().save(str(Path(os.environ['STEMMIDI_WORKSPACE']).parent/'piano_header_full.png'))
   h.grab().save(str(Path(os.environ['STEMMIDI_WORKSPACE']).parent/'piano_header_detail.png'))
  else:h.grab().save(str(Path(os.environ['STEMMIDI_WORKSPACE']).parent/'piano_header_narrow.png'))
 # Changing the selector must continue targeting the real engine.
 old=e.currentIndex()
 if e.count()>1:
  e.setCurrentIndex((old+1)%e.count());assert tab.drum_ai_engine.currentIndex()==e.currentIndex() and tab.ai_engine_visible.currentIndex()==e.currentIndex()
  tab.drum_ai_engine.setCurrentIndex(old);assert e.currentIndex()==old
 # The buttons are clicked, not merely their underlying functions invoked.
 QTest.mouseClick(dc,Qt.LeftButton);QTest.qWait(150)
 d=tab._ai_dialog;assert d.isVisible() and d.pages.currentWidget() is d.consolidated
 d.close();QTest.qWait(100)
 QTest.mouseClick(cc,Qt.LeftButton);QTest.qWait(150)
 comp=tab._composer_window;assert comp is not None and comp.isVisible() and comp.area is tab.pages["composition"][0]
 QTest.mouseClick(cc,Qt.LeftButton);QTest.qWait(100);assert tab._composer_window is comp and comp.isVisible()
 comp.grab().save(str(Path(os.environ['STEMMIDI_WORKSPACE']).parent/'piano_composer_ia.png'))
 # Closing the window correctly redocks the same widgets; label is stable.
 comp.close();QTest.qWait(100);assert tab._composer_window is None and tab.tabs.indexOf(tab.pages["composition"][0])>=0 and cc.text()=="Compositor IA"
 QTest.mouseClick(cc,Qt.LeftButton);QTest.qWait(100);comp=tab._composer_window;assert comp is not None and comp.isVisible()
 QTest.mouseClick(dc,Qt.LeftButton);QTest.qWait(150);d=tab._ai_dialog;assert d.isVisible() and d.pages.currentWidget() is d.consolidated
 print('PIANO_HEADER_ROUTES_OK',flush=True)
 return tab,comp,d

def run():
 import os,time,copy
 from pathlib import Path
 import mido
 from PySide6.QtCore import Qt,QPoint
 from PySide6.QtWidgets import QPushButton
 from PySide6.QtTest import QTest
 from integration import install
 from main import StemMIDIApplication,MonitorWindow
 from director_transport import MidiTimeline
 install();app=StemMIDIApplication([]);app.setStyle('Fusion')
 MonitorWindow.auto_start_system_monitor=lambda self:None
 w=MonitorWindow();w.ensurePolished();app.bind_main_window(w);w.show();app.processEvents()
 tab,comp,d=check_piano_header(w,app);c=d.consolidated;co=c.cocomposer;t=c.transport;d.pages.setCurrentWidget(c);app.processEvents()
 t.sound_bar.original.setChecked(False)
 assert d.height()>=d.screen().availableGeometry().height()-5,(d.height(),d.screen().availableGeometry());print('DIRECTOR_OPEN_HEIGHT_OK',d.height(),flush=True)
 # The popup is a real expandable tree, not a flat genre-filtered list.
 from catalog_router import CAT
 from director_history import preset_genre
 tree=c.generic_preset.tree
 roots={tree.topLevelItem(i).text(0):tree.topLevelItem(i) for i in range(tree.topLevelItemCount())}
 assert set(roots)==set(CAT),set(CAT)-set(roots)
 for g,styles in CAT.items():
  root=roots[g];labels={root.child(i).text(0) for i in range(root.childCount())}
  assert set(styles)<=labels,(g,set(styles)-labels)
 for genre,other in [('Rock','Flamenco'),('Flamenco','Rock')]:
  branch=next(roots[genre].child(i) for i in range(roots[genre].childCount()) if roots[genre].child(i).text(0).startswith('Fusiones'))
  leaf=next(branch.child(i) for i in range(branch.childCount()) if branch.child(i).text(0)==other+' · 80/20')
  c.generic_preset._clicked(leaf);assert c.catalog_genre.currentData()==genre and c.fusion_genre.currentData()==other and c.fusion_share.value()==80
 for genre in ('Rock','Pop'):
  assert c.generic_preset.findText(genre+' · Balada de '+genre.lower())>0
 print('PRESET_TREE_OK',len(roots),c.generic_preset.count()-1,flush=True)
 # Manual editing must remain literal, even while fusion selectors remain active.
 c.catalog_genre.setCurrentIndex(c.catalog_genre.findData('Hip hop y rap'));c.fusion_genre.setCurrentIndex(c.fusion_genre.findData('baladas'));c.prompt_sync.route_changed()
 assert c.prompt.toPlainText()
 c.prompt.selectAll();QTest.keyClick(c.prompt,Qt.Key_Backspace);QTest.qWait(700)
 assert c.prompt.toPlainText()=='' and c.draft()['editor_prompt']==''
 assert 'Fusión A:' in c.selected_prompt()
 draft=c.draft();c.restore_draft(draft);QTest.qWait(500);assert c.prompt.toPlainText()==''
 c.prompt.setPlainText('Pop, 32 compases, 70 BPM;');QTest.qWait(600);assert c.prompt.toPlainText()=='Pop, 32 compases, 70 BPM;'
 print('PROMPT_DELETE_RESTORE_OK',flush=True)
 d.show();d.pages.setCurrentWidget(c);app.processEvents();co.bpm.setValue(70);co.bars.setValue(32);t.refresh();assert t.tempo_label.text().startswith('70 BPM') and t.total_label.text()=='032',(t.isVisible(),d.isVisible(),t.tempo_label.text(),t.total_label.text(),co.bpm.value(),co.bars.value())
 print('REC_TEMPO_IDLE_OK',flush=True)
  # Exact top row geometry and visual proof at multiple widths.
 for width in (1200,1500,1920):
  d.resize(width,850);QTest.qWait(160);header=d.transport_header;bar=header.bar;buttons=bar.buttons
  anchor=None
  for index,button in enumerate(buttons):
   QTest.mouseClick(button,Qt.LeftButton);QTest.qWait(160)
   assert d.pages.currentIndex()==index and button.isChecked()
   tr=t.mapTo(header,QPoint());nr=bar.mapTo(header,QPoint());rects=[b.geometry() for b in buttons]
   geometry=(tr.x(),tr.y(),nr.x(),nr.y(),t.width(),t.height(),bar.width(),bar.height(),header.height())
   print('HEADER_GEOMETRY',width,index,geometry,flush=True)
   assert len(buttons)==3 and nr.x()==0 and all(b.isVisible() for b in buttons)
   assert all(rect.x()==0 and rect.width()==219 and rect.height()==31 for rect in rects) and all(rects[i].bottom()<rects[i+1].top() for i in range(2)),rects
   assert t.isVisible() and 12<=tr.x()-nr.x()-bar.width()<=24 and tr.x()+t.width()<=header.width() and t.height()==151
   assert all(widget.isVisible() for widget in (t.first,t.back,t.forward,t.loop,t.play,t.pause,t.stop,t.rec,t.display,t.metronome,t.grid,t.progress,t.meters))
   assert t.meters.width()>=250 and t.meters.height()>=68 and t.first.width()>=45 and t.first.height()>=38
   assert d.pages.tabBar().isHidden() and t.display.width()>=170
   assert t.sound_bar.isVisible() and t.sound_bar.mapTo(t,QPoint()).y()+t.sound_bar.height()<=t.height(),(t.sound_bar.geometry(),t.height())
   if anchor is None:anchor=geometry
   else:assert geometry==anchor,(geometry,anchor)
   if width==1920:d.grab().save(str(Path(os.environ['STEMMIDI_WORKSPACE']).parent/('director_tab_%d.png'%(index+1))))
  d.pages.setCurrentWidget(c);QTest.qWait(100)
  corner=c.transport_status_corner;tabs=c.layout_sections
  assert d._integrated_header.isAncestorOf(d.director_subtitle) and d.director_subtitle.y()<header.y()+header.height()
  assert tabs.cornerWidget(Qt.TopRightCorner) is corner and corner.isAncestorOf(t.info) and corner.expand.isVisible()
  assert t.total_label.mapTo(t,QPoint()).x()<t.bar_label.mapTo(t,QPoint()).x()<t.beat_label.mapTo(t,QPoint()).x()
  assert t.metronome.mapTo(t,QPoint()).y()>t.record_lamp.mapTo(t,QPoint()).y()
 # Verify full-height layout rather than only the fixed header.
 d.resize(1920,1050);QTest.qWait(250);footer=d.status.mapTo(d,QPoint()).y()+d.status.height()
 print('DIRECTOR_FULL_HEIGHT',d.height(),d.pages.height(),c.height(),footer,c.prompt_splitter.height(),co.height(),flush=True)
 assert d.height()-footer<55,(d.height(),footer)
 assert d.pages.height()>d.height()-270 and c.height()>d.pages.height()-16
 assert c.prompt_splitter.height()>c.height()-160
 d.grab().save(str(Path(os.environ['STEMMIDI_WORKSPACE']).parent/'director_full_height.png'))
 from PySide6.QtWidgets import QScrollArea
 common=tabs.widget(0)
 assert not common.findChildren(QScrollArea,'directorAdvancedScroll')
 assert all(x.isVisible() for x in c.composition_modules)
 for group in c.composition_modules:
  pos=group.mapTo(common,QPoint())
  assert group.isVisible() and pos.y()+group.height()<=common.height() and pos.x()+group.width()<=common.width(),(group.objectName(),pos,group.size(),common.size())
 for sp in c.composition_splitters:
  for sizes in ([0,10000],[10000,0]):
   sp.setSizes(sizes);QTest.qWait(60)
   assert all(x.isVisible() and x.width()>0 and x.height()>0 for x in c.composition_modules)
  c.restore_composition_layout.click();QTest.qWait(100)
 assert t.display.mapTo(t,QPoint()).x()<co.recording_panel.mapTo(t,QPoint()).x()<t.meters.mapTo(t,QPoint()).x()
 for x in (co.input,co.refresh,co.instrument,co.bpm,co.bpm_slider,co.meter,co.bars,co.bars_slider,co.training):
  assert x.isVisible() and co.recording_panel.rect().contains(x.rect().translated(x.mapTo(co.recording_panel,QPoint())))
 assert d.height()-d.status.mapTo(d,QPoint()).y()-d.status.height()<55
 d.grab().save(str(Path(os.environ['STEMMIDI_WORKSPACE']).parent/'director_no_scroll.png'))
 print('CO_PANEL_GEOMETRY',common.size(),co.mapTo(common,QPoint()),co.size(),co.open_result_btn.mapTo(common,QPoint()),co.open_result_btn.size(),flush=True)
 assert co.open_result_btn.mapTo(common,QPoint()).y()+co.open_result_btn.height()<=common.height(),(co.open_result_btn.mapTo(common,QPoint()),common.size())
 d.grab().save(str(Path(os.environ['STEMMIDI_WORKSPACE']).parent/'director_full_height.png'))

 print('DIRECTOR_NO_SCROLL_OK',d.size(),common.size(),co.size(),flush=True)
 from director_preview_levels import audition_gain
 from preview_midi_live import limit_director_pcm
 import numpy as np,math
 old_gain=max(0.,min(36.,-1.5-20*math.log10(.01),-16.-20*math.log10(.005)))
 assert abs(audition_gain(.01,.005)-old_gain-20*math.log10(2))<1e-6
 pcm=np.array([[.1,-.2],[.9,-.45]],dtype=np.float32)*2;limit_director_pcm(pcm)
 assert np.allclose(pcm[0],[.2,-.4]) and abs(pcm[1,0])<=.98 and np.isclose(pcm[1,1]/pcm[1,0],-.5)
 assert t.ensure_player()._midi_audition_gain==8
 print('DIRECTOR_DOUBLE_GAIN_OK',pcm.tolist(),flush=True)

 assert co.loop.isHidden() and co.click.isHidden() and co.count.isHidden() and not co.click.isChecked() and not co.count.isChecked()
 assert t.loop.isVisible() and t.loop.isCheckable()
 assert t.metronome.isVisible() and not t.metronome.isChecked();t.metronome.click();assert co.click.isChecked();t.metronome.click();assert not co.click.isChecked() and t._click_thread is None
 d.transport_header.bar.setCurrentIndex(0);app.processEvents();assert d.pages.currentIndex()==0 and t.isVisible()
 d.transport_header.bar.setCurrentIndex(d.pages.indexOf(c));app.processEvents();assert t.isVisible()
 assert t.progress.mapTo(t,QPoint()).y()>=t.grid.mapTo(t,QPoint()).y()+t.grid.height()-1
 assert abs(t.progress.mapTo(t,QPoint()).x()-t.grid.mapTo(t,QPoint()).x())<=2 and t.progress.width()>=t.grid.width()-5
 print('HEADER_VISUAL_OK',flush=True)
 for win in (comp,d):
  assert win.windowFlags()&Qt.FramelessWindowHint
  assert len(win._integrated_header.findChildren(QPushButton,'integratedTrafficLight'))==3
 assert c.history_splitter.widget(0) is c.history_panel and c.history_splitter.widget(1) is co.history_panel
 c.history_splitter.setSizes([160,300]);app.processEvents();first=c.history_splitter.sizes()
 c.history_splitter.setSizes([300,160]);app.processEvents();second=c.history_splitter.sizes();assert second[0]>first[0],(first,second)
 assert co.rec.isHidden() and co.stop.isHidden() and co.play.isHidden()
 assert c.open_audio.text()=='Añadir al Piano Roll'
 # Mock only the physical CoreMIDI input, never the actual recording pipeline.
 class Port:
  def __init__(self):self.messages=[];self.closed=False
  def iter_pending(self):messages=self.messages;self.messages=[];return iter(messages)
  def close(self):self.closed=True
 class Backend:
  def open_input(self,name):self.port=Port();return self.port
 co.backend=Backend();co.input.clear();co.input.addItem('QA teclado externo','qa');co.update_controls()
 # Idle playing must use the selected GM preset and actual PCM, not MIDI velocity.
 co.listen();assert co.listen_port is not None and co.port is None
 co.instrument.setCurrentIndex(1);co.listen_port.messages=[mido.Message('note_on',channel=4,note=60,velocity=100)];co.listen();QTest.qWait(180);t.refresh_audio_meter()
 for _ in range(20):
  if max(t.meters.values)>.001:break
  QTest.qWait(50);t.refresh_audio_meter()
 assert co.monitor.running and co.monitor.key[-1]==1 and max(t.meters.values)>.001 and not t.meters.midi,(co.monitor_error,co.monitor.key,co.monitor.running,co.monitor.rendered,t.meters.values)
 co.listen_port.messages=[mido.Message('note_off',channel=4,note=60,velocity=0)];co.listen();co.close_listen();assert not co.monitor.running
 co.instrument.setCurrentIndex(128);co.listen();co.listen_port.messages=[mido.Message('note_on',channel=0,note=38,velocity=100)];co.listen();QTest.qWait(80);t.refresh_audio_meter()
 assert co.monitor.running and co.monitor.key[-2:]==(128,0) and max(t.meters.values)>.001
 co.close_listen();co.instrument.setCurrentIndex(0);co.listen()
 co.listen_port.messages=[mido.Message('note_on',note=55,velocity=95)];co.listen();QTest.qWait(100)
 port=co.listen_port;stream=co.monitor.stream;assert stream is not None and stream.active
 co.count.setChecked(False);t.record();assert co.port is port and co.monitor.stream is stream and stream.active
 co.port.messages=[mido.Message('note_on',note=67,velocity=100)];co.poll();QTest.qWait(150);t.refresh_audio_meter()
 assert co.rec_phase=='recording' and max(t.meters.values)>.001 and co.monitor.stream is stream
 co.port.messages=[mido.Message('note_off',note=67,velocity=0)];co.poll();t.stop_all()
 print('MIDI_IDLE_TO_REC_SAME_STREAM_OK',flush=True)
 print('MIDI_IDLE_MONITOR_AND_DRUMS_OK',flush=True)
 # A callback-capable port exercises the production CoreMIDI delivery path.
 class DirectPort:
  def __init__(self,callback):self.callback=callback;self.closed=False
  def close(self):self.closed=True
  def emit(self,msg):self.callback(msg)
 class DirectBackend:
  def open_input(self,name,callback=None):self.port=DirectPort(callback);return self.port
 co.close_listen();co.backend=DirectBackend();co.listen()
 assert co.monitor.running and co._direct_midi and co.monitor.blocksize<=256
 stream=co.monitor.stream;port=co.listen_port;prior=co.monitor.rendered
 port.emit(mido.Message('note_on',note=70,velocity=90))
 # Blocking the GUI event loop must not delay the note until Qt poll().
 time.sleep(.10)
 assert co.monitor.rendered>prior and max(co.monitor.levels)>.001
 assert co.monitor.last_event_delay<.030,co.monitor.last_event_delay
 print('DIRECT_MIDI_LATENCY_OK',co.monitor.blocksize,co.monitor.output_latency,co.monitor.last_event_delay,co.monitor.underruns,flush=True)
 port.emit(mido.Message('note_off',note=70,velocity=0))
 co.count.setChecked(False);t.record();assert co.port is port and co.monitor.stream is stream
 port.emit(mido.Message('note_on',note=65,velocity=70));time.sleep(.06)
 port.emit(mido.Message('note_off',note=65,velocity=0));co.poll()
 assert co.rec_phase=='recording' and len(co.messages)==2 and co.messages[1][0]>co.messages[0][0],co.messages
 print('DIRECT_MIDI_RECORD_TIMESTAMPS_OK',co.messages[0][0],co.messages[1][0],flush=True)
 # Use a real GUI event pump with GIL released between events. QTest.qWait
 # on this binding may hold Python's GIL and starve a PortAudio callback.
 def pump(ms):
  until=time.monotonic()+ms/1000.
  while time.monotonic()<until:
   app.processEvents();time.sleep(.002)
 # Sustained chords and pedal movements during direct recording.
 before=co.monitor.underruns;frames=co.monitor.rendered
 for i in range(20):
  pitches=[48+i%7+x for x in (0,4,7,12,16,19)]
  for pitch in pitches:port.emit(mido.Message('note_on',note=pitch,velocity=75+i%40))
  if i%2==0:port.emit(mido.Message('control_change',control=64,value=127 if i%4==0 else 0))
  pump(210)
  for pitch in pitches:port.emit(mido.Message('note_off',note=pitch,velocity=0))
  pump(210)
 port.emit(mido.Message('control_change',control=64,value=0))
 assert co.monitor.stream is stream and co.monitor.rendered-frames>240000,(co.monitor.stream is stream,co.monitor.rendered-frames,co.monitor.underruns-before,co.rec_phase,co.rec_bars,co.detail.text())
 assert co.monitor.underruns-before<=1 and co.monitor.max_event_delay<.040,(co.monitor.underruns-before,co.monitor.max_event_delay)
 print('DIRECT_MIDI_SUSTAINED_OK',co.monitor.underruns-before,co.monitor.max_event_delay,co.monitor.rendered-frames,flush=True)
 t.stop_all();co.close_listen();co.backend=Backend()

 co.count.setChecked(False);co.click.setChecked(False);co.bars.setValue(5)
 start_rows=co.base_history.rowCount();clicks=[];t.click_signal.connect(clicks.append);t.metronome.click();t.record();assert co.rec_phase=='waiting'
 co.poll();assert clicks and clicks[-1] is True and t.progress.value()==0 and not t.grid.cells
 QTest.qWait(350);assert t._click_audio and t._click_audio.stream is not None and t._click_audio.rendered>0;print('METRONOME_PCM_OK',t._click_audio.rendered,flush=True)
 co.start=time.monotonic()-co.beat_seconds*1.1;co.poll();assert clicks[-1] is False and t.progress.value()==0;assert co.rec_phase=='waiting';t.metronome.click();assert t._click_thread is None
 print('METRONOME_WAITING_BEATS_OK',flush=True)
 co.poll();assert 'No se reciben notas MIDI' in co.detail.text();states=set()
 for _ in range(13):
  t.refresh();states.add(t.record_lamp.property('lit'));QTest.qWait(90)
 assert states=={True,False};t.stop_all();assert co.base_history.rowCount()==start_rows and co.port is None
 for bars,meter in ((5,'4/4'),(8,'3/4'),(20,'6/8'),(64,'7/8')):
  co.meter.setCurrentIndex(co.meter.findText(meter));co.bars.setValue(bars)
  t.record();assert co.port and co.rec_bars==bars
  co.poll();assert co.rec_phase=='waiting';t.refresh();assert not t.grid.cells and not any(t.meters.values);assert str(bars).zfill(3)==t.total_label.text()
  co.port.messages=[mido.Message('note_on',note=60+bars%12,velocity=85)];co.poll();assert co.rec_phase=='recording';QTest.qWait(180);t.refresh();assert len(t.grid.cells)==1 and co.monitor.running and co.monitor.rendered>0 and max(t.meters.values)>.001 and not t.meters.midi,(co.monitor_error,t.meters.values);print('MIDI_MONITOR_PCM_OK',co.monitor.key,t.meters.values,flush=True)
  co.start=time.monotonic()-co.beat_seconds*2.3;co.port.messages=[mido.Message('note_off',note=60+bars%12,velocity=0)];co.poll();t.refresh();assert t.progress.value()>0 and len(t.grid.cells)==1
  if bars==5:d.grab().save(str(Path(os.environ['STEMMIDI_WORKSPACE']).parent/'director_recording.png'))
  co.start=time.monotonic()-co.beat_seconds*(co.rec_meter[0]*bars+.05);co.poll();assert co.port is None
  assert co.base_history.rowCount()==start_rows+1;start_rows+=1
  mf=mido.MidiFile(str(co.base));end=max(sum(x.time for x in track) for track in mf.tracks)
  assert end==round(bars*480*4*co.rec_meter[0]/co.rec_meter[1]),(end,bars,co.rec_meter)
  t.refresh();assert len(t.grid.cells)==1;assert t.source=='recording';assert t.selected_midi()==co.base
  assert MidiTimeline(co.base).bars==bars
  print('MIDI_RECORD_OK',bars,meter,end,flush=True)
 # Count-in display, no note after count and cancel without empty file.
 co.count.setChecked(True);co.count_bars.setValue(2);t.record();assert co.rec_phase=='count';t.refresh();assert 'CLAQUETA' in t.phase_label.text()
 co.start=time.monotonic()-.1;co.poll();assert co.rec_phase=='waiting';t.stop_all();assert co.base_history.rowCount()==start_rows
 co.count.setChecked(False);co.click.setChecked(False)
 # Real MIDI load, seek, stop and audio player (play is tested with actual audio service).
 assert t.load_selection(),t.info.text();t.seek(t.player._duration_ms//2);assert t.player._current_ms>0;t.first.click();assert t.player._current_ms==0
 assert t.play_selection()
 QTest.qWait(1300);assert t.is_playing(),t.player.status.text()
 t.pause_playback();QTest.qWait(100);assert not t.is_playing()
 t.play_selection();QTest.qWait(100);t.stop_all();assert t.player._current_ms==0 and not t.is_playing()
 print('MIDI_TRANSPORT_OK',flush=True)
 # Append to active document at exact cursor with different PPQ and undo/redo.
 root=Path(os.environ['STEMMIDI_WORKSPACE']);dest=root/'qa_roll.mid'
 m=mido.MidiFile(ticks_per_beat=960);tr=m.add_track('QA existente');tr.append(mido.Message('note_on',note=55,velocity=74));tr.append(mido.Message('note_off',note=55,time=960));m.save(dest)
 e=tab.piano;assert e.insert_generated_midi(dest);before=copy.deepcopy(e.tracks);e.seek_tick(3840)
 assert c.append_result(),c.status.text();assert e.current_path==dest and e.tracks[:len(before)]==before
 assert min(n['start'] for tr in e.tracks[len(before):] for n in tr['notes'])==3840
 after=copy.deepcopy(e.tracks);e.undo();assert e.tracks==before;e.redo();assert e.tracks==after
 assert c.import_result();assert e.current_path==co.base
 print('INSERT_AT_CURSOR_UNDO_REDO_OK',flush=True)
 import wave,json,hashlib,uuid,shutil
 ident=uuid.uuid4().hex;folder=root/'director_generated'/ident;folder.mkdir(parents=True);mp=folder/'composition.mid';shutil.copy2(dest,mp)
 wav=folder/'composition.wav'
 with wave.open(str(wav),'wb') as out:
  out.setnchannels(2);out.setsampwidth(2);out.setframerate(44100);
  from array import array
  import math
  out.writeframes(array('h',(v for i in range(44100*3) for v in (int((900 if i<44100 else 1800)*math.sin(i*.09)),int((450 if i<44100 else 900)*math.sin(i*.09))))).tobytes())
 result=folder/'result.json';result.write_text(json.dumps({'request':{'genre':'QA','style':'QA','bpm':120,'meter':[4,4],'bars':1},'notes':1,'audio':{'seconds':3}}))
 answer={'artifact_id':ident}
 for kind,path in (('midi',mp),('wav',wav),('result',result)):
  answer[kind]=str(path);answer[kind+'_sha']=hashlib.sha256(path.read_bytes()).hexdigest()
 c.history_store.add(answer);c.refresh_history(ident);c.library_selected();assert t.source=='generated' and c.answer
 assert t.load_selection(),t.info.text();assert t.player._origin==mp;assert t.player.director_sound is t.sound;assert t.play_selection()
 start=time.monotonic();heard=False
 while time.monotonic()-start<8:
  QTest.qWait(20)
  if t.player._live_midi is not None and max(t.player._live_midi.levels)>.001:heard=True;break
 assert heard,t.player.status.text()
 t.stop_all();print('SOUNDFONT_GENERATED_ROUTE_OK',flush=True);t.sound_bar.original.setChecked(True);assert t.load_selection() and t.player._origin==wav;assert t.play_selection();
 start=time.monotonic()
 while t.player._pending_play and time.monotonic()-start<12:QTest.qWait(50)
 QTest.qWait(650);assert t.is_playing();t.refresh();print('AUDIO_VU',t.meters.values,len(t.player._measured_vu.levels),t.player._pending_play,t.player._position(),flush=True);assert t.meters.values[0]>t.meters.values[1]>0,t.meters.values;assert t.player._prepared!=wav and t.player._measured_vu.FRAME_MS==20;assert t.meters.shown[0]>=t.meters.fraction(t.meters.values[2]);assert t.meters.held[0]>=t.meters.shown[0];co.bpm.setValue(70);t.refresh();assert t.rec_tempo_label.text().startswith('GRAB. 70 BPM') and t.tempo_label.text().startswith('120 BPM');low=t.player._measured_vu.sample_at(300);high=t.player._measured_vu.sample_at(1500);assert high[0]>low[0]*1.9 and high[1]>low[1]*1.9;print('VU_REAL_DYNAMICS_OK',low,high,flush=True);t.stop_all();assert not any(t.meters.values);assert t.player._current_ms==0
 assert co.base_history.rowCount()==start_rows;co.base_history.selectRow(0);assert t.source=='recording' and c.open_audio.isEnabled()
 # Exercise the actual isolated worker with a copied musical reference.
 base=mido.MidiFile(ticks_per_beat=480);tr=base.add_track('QA monofónica')
 tr.append(mido.MetaMessage('set_tempo',tempo=mido.bpm2tempo(70)))
 tr.append(mido.MetaMessage('time_signature',numerator=4,denominator=4))
 for pitch in (60,64,67,64,60,65,69,65,62,65,69,65,67,71,74,71):
  tr.append(mido.Message('note_on',note=pitch,velocity=80));tr.append(mido.Message('note_off',note=pitch,velocity=0,time=480))
 sample=root/'qa_cocomposer.mid';base.save(sample);co.load_path(sample)
 assert co.analysis and co.analysis['tonal'],co.detail.text()
 c.catalog_genre.setCurrentIndex(c.catalog_genre.findData('Pop'));c.fusion_genre.setCurrentIndex(0);c.prompt.setPlainText('Pop, 4 compases, 70 BPM;');c.prompt_sync.from_text();co.modes['reharmonize'].setChecked(True);g,st=co.direction.routes['reharmonize'];g.setCurrentIndex(g.findData('Jazz'));st.setCurrentIndex(st.findData('General') if st.findData('General')>=0 else 0);co.selected=[0,33,48];co.protect.setChecked(True)
 co.submit();assert c.job,c.status.text()
 start=time.monotonic()
 while c.job and time.monotonic()-start<180:QTest.qWait(100)
 assert not c.job and co.result_id, (c.status.text(),co.display_info.text())
 assert c.answer and Path(c.answer['midi']).is_file()
 _,peak,_=__import__('director_preview_levels').measure_pcm(wav);assert peak<.1
 rr=__import__('json').loads(Path(c.answer['result']).read_text())['request'];assert rr['styles'][0][0]=='Jazz',rr['styles'];print('COCOMPOSER_WORKER_OK',co.result_id,rr['styles'],flush=True)
 # Real fusion on a recorded source: continuation with the user-selected instruments.
 c.catalog_genre.setCurrentIndex(c.catalog_genre.findData('Pop'));c.catalog_style.setCurrentIndex(c.catalog_style.findData('Baladas pop'));c.fusion_genre.setCurrentIndex(c.fusion_genre.findData('baladas'));c.fusion_style.setCurrentIndex(c.fusion_style.findData('piano'));c.fusion_share.setValue(80)
 c.prompt.setPlainText('Fusión A: Pop; Subgénero A: Baladas pop; Fusión B: baladas; Subgénero B: piano; Fusión avanzada: 80/20; 70 BPM;');c.prompt_sync.from_text()
 co.modes['continue'].setChecked(True);g,st=co.direction.routes['continue'];g.setCurrentIndex(g.findData('Pop'));st.setCurrentIndex(st.findData('Baladas pop'));co.direction.route_fusions['continue'].setChecked(True);co.selected=[0,21,27,29,39,51,64,68,75,128];co.protect.setChecked(True)
 original=co.base.read_bytes();source=mido.MidiFile(file=__import__('io').BytesIO(original));co.submit();assert c.job,c.status.text()
 start=time.monotonic()
 while c.job and time.monotonic()-start<240:QTest.qWait(100)
 assert not c.job and co.result_id and c.answer,(c.status.text(),co.display_info.text())
 rr=__import__('json').loads(Path(c.answer['result']).read_text())['request'];assert rr['fusion'] and rr['fusion_weights']==[.8,.2] and rr['cocomposer']['added_notes']>0 and rr['bars']>rr['cocomposer']['source_bars']
 assert co.base.read_bytes()==original
 print('COCOMPOSER_FUSION_CONTINUE_OK',rr['styles'],rr['fusion_weights'],rr['cocomposer']['added_notes'],flush=True)
 original_request=c.request;submitted=[]
 c.request=lambda action,extra=None:submitted.append(extra['cocomposer'])
 for idx,mode in enumerate(co.modes):
  co.modes[mode].setChecked(True);g,st=co.direction.routes[mode];genre=('Rock','Jazz','Pop')[idx%3];g.setCurrentIndex(g.findData(genre));st.setCurrentIndex(min(1,st.count()-1));co.direction.route_fusions[mode].setChecked(False)
  assert g.isVisible() and st.isVisible()
  co.submit();assert submitted[-1]['mode']==mode and submitted[-1]['genre']==genre and submitted[-1]['style']==st.currentData()
 c.request=original_request
 preset=co.direction.preset();co.direction.reset();co.direction.restore_preset(preset);assert co.direction.preset()==preset
 print('COCOMPOSER_SIX_ROUTES_OK',[(x['mode'],x['genre'],x['style']) for x in submitted],flush=True)
 # Concrete explicit selection signal persists in shared/project preferences.
 class DiscoverBackend(Backend):
  def get_input_names(self):return list(self.names)
 backend=DiscoverBackend();backend.names=['Primera QA','FANTOM QA'];co.backend=backend;co._known_ports=None;co.refresh_ports()
 co.input.setCurrentIndex(co.input.findData('FANTOM QA'));co.input.activated.emit(co.input.currentIndex());assert co.preferred_port()=='FANTOM QA'
 co._known_ports=None;co.refresh_ports();assert co.input.currentData()=='FANTOM QA'
 backend.names=['Primera QA'];co.refresh_ports();assert co.input.currentData()=='Primera QA' and co.preferred_port()=='FANTOM QA'
 backend.names=['Primera QA','FANTOM QA'];co.refresh_ports();box=co._port_return_prompt;assert box
 next(b for b in box.buttons() if b.text()=='Usar entrada guardada').click();app.processEvents();assert co.input.currentData()=='FANTOM QA'
 print('DIRECTOR_INPUT_RESTORE_OK',flush=True)

 
 print('GENERATED_AND_RECORDING_SELECTION_OK',flush=True)
 d.close();t.shutdown();c.shutdown()
 from compositor_midi_editor import MidiSequencer
 from PySide6.QtWidgets import QWidget,QMenuBar,QMessageBox
 from types import SimpleNamespace
 owner=QWidget();owner.menu=QMenuBar(owner);owner.main=SimpleNamespace(project_dir=None)
 real_open=mido.open_input;real_names=mido.get_input_names
 fake=DirectBackend();mido.open_input=fake.open_input;mido.get_input_names=lambda:['QA MIDI input']
 seq=MidiSequencer(owner);seq.show();seq._new_empty_document();QTest.qWait(200)
 assert seq._input_synth.running,seq.record_status.text()
 seq.toggle_record();assert not seq._recording and 'Activa R' in seq.record_status.text()
 assert seq.tracks[1]['_seq_volume']==.75 and seq.arrangement.mix_controls[1].volume.value()==75
 seq.add_track();assert seq.tracks[2]['channels']
 assert seq.tracks[2]['_seq_volume']==.75 and seq.arrangement.mix_controls[2].volume.value()==75
 assert seq.live.audio._mix['2'][0]==.75
 print('SEQUENCER_DEFAULT_TRACK_75_OK',flush=True)
 from PySide6.QtWidgets import QMenu
 from PySide6.QtCore import QTimer
 menus=[]
 def collect():
  for menu in app.topLevelWidgets():
   if isinstance(menu,QMenu) and menu.isVisible():
    menus.append([a.text() for a in menu.actions()]);menu.close()
 a=seq.arrangement;QTimer.singleShot(150,collect)
 QTest.mouseClick(a.viewport(),Qt.RightButton,pos=QPoint(10,a.RULER+a.ROW+10))
 assert menus and {'Nueva pista MIDI','Copiar pista','Duplicar pista','Cuantizar pista completa','Eliminar pista…'}<=set(menus[-1]),menus
 QTimer.singleShot(150,collect)
 a.track_context(a.mapToGlobal(QPoint(5,5)),None);assert set(menus[-1])=={'Nueva pista MIDI','Pegar pista MIDI'},menus
 for i in (1,2):
  _,solo,rec,_=seq.arrangement._header_rects(i)
  assert 0<rec.left()-solo.right()<8
  QTest.mouseClick(seq.arrangement.viewport(),Qt.LeftButton,pos=rec.center().toPoint())
 assert seq.armed_track()==2 and not seq.tracks[1].get('_seq_arm')
 print('SEQUENCER_CONTEXT_R_OK',flush=True)
 seq.arrangement.select_track(1);assert seq.armed_track()==2
 port=fake.port;stream=seq._input_synth.stream
 port.emit(mido.Message('note_on',note=61,velocity=100));QTest.qWait(150)
 assert max(seq._input_synth.levels)>.001
 port.emit(mido.Message('note_off',note=61,velocity=0))
 seq.count_in.setValue(0);seq.toggle_record();assert seq._recording and seq._record_track==2 and seq._input_synth.stream is stream and seq._monitor_port is port
 QTest.qWait(100);QTest.mouseClick(seq.pause_roll,Qt.LeftButton);assert seq._record_paused_at is not None and seq.transport_state.text()=="PAUSA REC"
 frozen=seq._live_seek_tick
 port.emit(mido.Message('note_on',note=99,velocity=95));QTest.qWait(200);port.emit(mido.Message('note_off',note=99,velocity=0));QTest.qWait(80)
 assert seq._live_seek_tick==frozen and not seq.tracks[2]['notes']
 QTest.mouseClick(seq.pause_roll,Qt.LeftButton);assert seq._record_paused_at is None
 QTest.qWait(100);assert seq._live_seek_tick>frozen
 print('SEQUENCER_RECORD_PAUSE_OK',flush=True)
 from sequencer_record_level import master_gain
 from mixer_neon_widgets import SequencerMasterFader
 assert isinstance(seq.master,SequencerMasterFader)
 assert seq.master_value.mapToGlobal(seq.master_value.rect().center()).y()<seq.master.mapToGlobal(seq.master.rect().center()).y()
 for percent in (0,3,10,25,50,75,100):
  seq.master._set_from_y(seq.master._y_from_value(percent))
  assert seq.master.value()==percent and seq.master_value.text()==f"{percent} %"
  assert abs(seq._input_synth._seq_mix[2]-master_gain(percent))<1e-7
 mix=seq.arrangement.mix_controls[2]
 assert mix.volume.isEnabled() and mix.pan.isEnabled() and not seq.arrangement.mix_controls[1].isEnabled()
 mix.volume.setValue(40);mix.pan.setValue(-75)
 assert seq.tracks[2]['_seq_volume']==.4 and seq.tracks[2]['_seq_pan']==-.75
 assert seq._input_synth._seq_mix==(.4,-.75,1.) and seq._input_synth.stream is stream
 port.emit(mido.Message('note_on',note=61,velocity=100));pump(200)
 track=seq._input_synth.track_levels
 assert track[2]>.01 and track[3]<track[2]*.6,track
 seq.master.setValue(0);pump(150)
 assert max(seq._input_synth.levels)<.02 and max(seq._input_synth.track_levels)>.01
 port.emit(mido.Message('note_off',note=61,velocity=0));pump(100)
 seq.master.setValue(100);mix.volume.setValue(100);mix.pan.setValue(0)
 # The extra probe note is part of this isolated QA take.
 seq.tracks[2]['notes'].clear();seq._record_note_count=0
 print('SEQUENCER_LIVE_FADER_PAN_OK',track,flush=True)
 before=seq._input_synth.underruns;frames=seq._input_synth.rendered
 for i in range(20):
  pitches=[48+i%7+x for x in (0,4,7,12,16)]
  for pitch in pitches:port.emit(mido.Message('note_on',note=pitch,velocity=90))
  pump(150)
  for pitch in pitches:port.emit(mido.Message('note_off',note=pitch,velocity=0))
  pump(150)
 QTest.mouseClick(seq.stop_roll,Qt.LeftButton);assert not seq._recording and seq._live_seek_tick>0 and seq._monitor_port is port and seq._input_synth.stream is stream
 assert len(seq.tracks[2]['notes'])==100 and not seq.tracks[1]['notes']
 assert seq.tracks[2]['_seq_record_gain']>15 and all(n['velocity']==90 for n in seq.tracks[2]['notes'])
 assert seq.tracks[1].get('_seq_record_gain',1.)==1.
 print('SEQUENCER_RECORD_GAIN_OK',seq.tracks[2]['_seq_record_gain'],flush=True)
 stop_tick=seq._live_seek_tick;seq.preview_stop();assert seq._live_seek_tick==stop_tick and seq.arrangement.play_tick==stop_tick
 QTest.mouseClick(seq.to_start,Qt.LeftButton);assert seq._live_seek_tick==0
 print('SEQUENCER_STOP_HOLD_OK',stop_tick,flush=True)
 assert seq._input_synth.rendered-frames>200000,(seq._input_synth.rendered-frames,seq._input_synth.underruns-before)
 seq.arrangement.select_track(2);seq.copy_track();seq.duplicate_track();assert len(seq.tracks[3]['notes'])==100 and seq.armed_track()==2
 seq.paste_track();assert len(seq.tracks[4]['notes'])==100 and seq.armed_track()==2
 seq.quantize_whole_track(4)
 assert seq._input_synth.underruns-before<=1 and seq._input_synth.max_event_delay<.040,(seq._input_synth.underruns-before,seq._input_synth.max_event_delay)
 print('SEQUENCER_ARM_MONITOR_RECORD_OK',seq._input_synth.underruns-before,seq._input_synth.max_event_delay,flush=True)
 import json
 saved=Path(os.environ['STEMMIDI_WORKSPACE'])/'qa_record_level_persistence.mid'
 seq.write_document(saved);metadata=json.loads(Path(str(saved)+'.stemmidi.json').read_text())
 assert metadata['tracks'][2]['record_gain']==seq.tracks[2]['_seq_record_gain'] and metadata['tracks'][1]['record_gain']==1.
 seq.dirty=False # the QA snapshot was written immediately above
 assert seq.open_midi(saved);assert seq.tracks[2]['_seq_record_gain']>15 and all(n['velocity']==90 for n in seq.tracks[2]['notes'])
 assert seq.tracks[2]['_seq_volume']==1. and seq.arrangement.mix_controls[2].volume.value()==100
 raw=saved.with_name('qa_plain_default_75.mid')
 import shutil
 shutil.copyfile(saved,raw)
 assert seq.open_midi(raw)
 assert all(t['_seq_volume']==.75 for t in seq.tracks if t.get('channels'))
 assert all(w.volume.value()==75 for w in seq.arrangement.mix_controls.values())
 assert seq.open_midi(saved)
 print('SEQUENCER_RECORD_GAIN_PERSISTENCE_OK',flush=True)
 # Test actual guide drawing and drag coordinates, in an isolated QA document.
 a=seq.arrangement;a._fit_x=False;a.scale=30.;a._last_tick=64*a._bar_ticks;a.ranges();a.horizontalScrollBar().setValue(0)
 bar=a._bar_ticks;seq.loop_start_tick=2*bar;seq.loop_end_tick=5*bar
 a._begin_cycle(a.px(3*bar));a._move_cycle(a.px(6*bar))
 assert a._cycle_guides()==(5*bar,8*bar),a._cycle_guides()
 a.viewport().repaint();img=a.viewport().grab().toImage();dpr=a.viewport().devicePixelRatioF()
 for tick in a._cycle_guides():
  xx=round(a.px(tick)*dpr)
  assert any(img.pixelColor(xx,y).green()>235 and img.pixelColor(xx,y).red()>120 for y in range(round(55*dpr),min(img.height(),round(150*dpr)))),tick
 a._cycle_drag=None;a._cycle_preview=None
 a._begin_cycle(a.px(10*bar));a._move_cycle(a.px(8*bar));assert a._cycle_preview==(8*bar,10*bar) and a._cycle_guides()==(8*bar,),a._cycle_preview
 a._cycle_drag=None;a._cycle_preview=None
 a._begin_cycle(a.px(5*bar));a._move_cycle(a.px(7*bar));assert a._cycle_guides()==(7*bar,)
 a._cycle_drag=None;a._cycle_preview=None;assert a._cycle_guides()==()
 print('LOOP_GUIDES_OK',flush=True)
 # Save choice in a project, simulate hotplug, choose current then restore preferred.
 seq._project_root=Path(os.environ['STEMMIDI_WORKSPACE'])/'qa_midi_input_project';seq._project_root.mkdir(exist_ok=True)
 names=['Primera QA','FANTOM QA'];mido.get_input_names=lambda:list(names)
 seq._preferred_input='';seq._known_inputs=None;seq._refresh_inputs()
 seq.in_device.setCurrentText('FANTOM QA');seq.in_device.activated.emit(seq.in_device.currentIndex())
 assert seq._read_input_preference()=='FANTOM QA'
 seq._known_inputs=None;seq._refresh_inputs();assert seq.in_device.currentText()=='FANTOM QA'
 names[:]=['Primera QA'];seq._refresh_inputs();assert seq.in_device.currentText()=='Primera QA' and seq._read_input_preference()=='FANTOM QA'
 names[:]=['Primera QA','FANTOM QA'];seq._refresh_inputs();box=seq._input_return_prompt;assert box is not None
 next(b for b in box.buttons() if b.text()=='Mantener entrada actual').click();app.processEvents()
 assert seq.in_device.currentText()=='Primera QA' and seq._read_input_preference()=='FANTOM QA'
 names[:]=['Primera QA'];seq._refresh_inputs()
 names[:]=['Primera QA','FANTOM QA'];seq._refresh_inputs();box=seq._input_return_prompt;assert box is not None
 next(b for b in box.buttons() if b.text()=='Usar entrada guardada').click();app.processEvents()
 assert seq.in_device.currentText()=='FANTOM QA' and seq._read_input_preference()=='FANTOM QA'
 assert seq._input_name_from_file(seq._global_input_preference_path())=='FANTOM QA'
 # A new project must restore the last selected keyboard, not the first network input.
 seq._project_root=Path(os.environ['STEMMIDI_WORKSPACE'])/'qa_midi_input_project_two';seq._project_root.mkdir(exist_ok=True)
 seq._input_preference_path().unlink(missing_ok=True)
 seq._preferred_input=seq._read_input_preference();seq._known_inputs=None;seq._refresh_inputs()
 assert seq.in_device.currentText()=='FANTOM QA' and seq._input_name_from_file(seq._input_preference_path())=='FANTOM QA'
 names[:]=['Primera QA'];seq._refresh_inputs()
 assert seq.in_device.currentText()=='Primera QA' and seq._read_input_preference()=='FANTOM QA'
 assert seq._input_name_from_file(seq._input_preference_path())=='FANTOM QA'
 print('MIDI_INPUT_GLOBAL_RESTORE_OK',flush=True)
 print('MIDI_INPUT_PROJECT_HOTPLUG_OK',flush=True)
 seq._shutdown();seq.hide();mido.open_input=real_open;mido.get_input_names=real_names
 comp.close();w.hide();print('DIRECTOR_TRANSPORT_QA_OK',flush=True);os._exit(0)
