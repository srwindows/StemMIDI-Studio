from safe_midi_input import install as install_safe_midi_input
install_safe_midi_input()
def run():
    import os
    if os.environ.get("STEMMIDI_QA_COREMIDI")=="1":
        from qa_coremidi_close import run as coremidi_close
        return coremidi_close()
    if os.environ.get("STEMMIDI_QA_WINDOW_LATENCY")=="1":
        from qa_window_latency import run
        return run()
    if os.environ.get("STEMMIDI_QA_RECORD_LEVEL")=="1":
        from qa_record_level import run
        return run()
    if os.environ.get("STEMMIDI_QA_POLYPHONY")=="1":
        from qa_midi_polyphony import run
        return run()
    if os.environ.get("STEMMIDI_QA_DOCUMENTS")=="1":
        from qa_sequencer_documents import run
        return run()
    if os.environ.get("STEMMIDI_QA_TRANSPORT")=="1":
        from qa_director_transport import run
        return run()
    if os.environ.get("STEMMIDI_QA_AUDIO")=="1":return run_audio()
    if os.environ.get("STEMMIDI_QA_COMBINATIONS")=="1":return run_combinations()
    if os.environ.get("STEMMIDI_QA_WINDOW_ORDER")=="1":return run_window_order()
    if os.environ.get("STEMMIDI_QA_DIRECTOR")=="1":return run_director()
    import os,sys,pathlib,tempfile,mido
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication,QWidget,QMenuBar,QLabel
    from PySide6.QtCore import Qt,QPoint,QEventLoop,QTimer
    from PySide6.QtTest import QTest
    from integration import install
    install()
    from studio_ai_director_dialog import AIDirectorDialog
    assert AIDirectorDialog._consolidated_installed
    from compositor_midi_editor import MidiSequencer
    from sequencer_arrangement import WindowDrag
    root=pathlib.Path(sys._MEIPASS).resolve()
    import compositor_midi_editor,sequencer_arrangement,sequencer_live_audio
    for module in (compositor_midi_editor,sequencer_arrangement,sequencer_live_audio):
     # macOS puede presentar NFC o NFD para la misma ruta; comparar el directorio real.
     assert os.path.samefile(pathlib.Path(module.__file__).parent,root),module.__file__
    app=QApplication([]); owner=QWidget();owner.menu=QMenuBar(owner)
    with tempfile.TemporaryDirectory(prefix="qa_v467_") as tmp:
     path=pathlib.Path(tmp);owner.main=SimpleNamespace(project_dir=path)
     midi=mido.MidiFile(); t=midi.add_track();t.append(mido.Message("note_on",note=60,velocity=80));t.append(mido.Message("note_off",note=60,velocity=0,time=480));midi.save(path/"test.mid")
     e=MidiSequencer(owner);e.show();assert e.open_midi(path/"test.mid")
     assert e.send_button.text()=="Enviar"
     assert [a.text() for a in e.send_menu.actions()]==["Archivos y resultados","Editor del compositor"]
     assert isinstance(e.window_drag,WindowDrag)
     assert hasattr(e.live.audio,"configure_loop")
     e.set_loop_range(0,e.measure_ticks(),activate=True);assert e.transport_bar.buttons["loop"].isChecked()
     e.close()
    from neural_drum_engine import available
    from neural_music_registry import get_approved
    assert available(), "Modelo neuronal batería ausente"
    assert get_approved() is not None, "Modelo neuronal director ausente"
    from route_memory import remember,start
    with tempfile.TemporaryDirectory(prefix="qa_route_") as tmp:
     path=pathlib.Path(tmp)/"test.stemmidi";path.touch();remember("Abrir proyecto StemMIDI","Proyecto (*.stemmidi)","open",[str(path)]);assert start("Abrir proyecto StemMIDI","Proyecto (*.stemmidi)","open")==str(path)
    print("QA modelos neuronales y memoria de rutas OK",flush=True)
    print("QA V467: director, secuenciador, bucle y Enviar OK",flush=True)

def run_director():
    import os,time,sys
    from pathlib import Path
    from PySide6.QtWidgets import QApplication,QMessageBox
    from PySide6.QtTest import QTest
    from integration import install
    from main import StemMIDIApplication,MonitorWindow
    import studio_shell
    from neon_identity import NEON_GLOBAL_CSS
    install()
    app=StemMIDIApplication([]);app.setStyle('Fusion')
    check=Path(studio_shell.__file__).resolve().parent/'assets/check_white.svg'
    app.setStyleSheet(studio_shell.STYLE_STUDIO+NEON_GLOBAL_CSS+"\nQCheckBox::indicator:checked {image:url('"+str(check)+"');}\n")
    MonitorWindow.auto_start_system_monitor=lambda self:None
    QMessageBox.warning=staticmethod(lambda *a,**k: print('WARNING',a[1:],flush=True) or QMessageBox.Ok)
    t=time.monotonic();w=MonitorWindow();w.ensurePolished();app.bind_main_window(w);print('MAIN_READY',round(time.monotonic()-t,3),flush=True)
    tab=w.piano_roll_pro_tab;w.show();app.processEvents()
    t=time.monotonic();assert tab._show_ai_floating('Director');d=tab._ai_dialog;app.processEvents();print('OPEN_FIRST',round(time.monotonic()-t,3),flush=True)
    c=d.consolidated
    assert not c.engine_choice.model().item(1).isEnabled()
    c.catalog_genre.setCurrentIndex(0);c.generic_preset.setCurrentIndex(c.generic_preset.findText('Pop · canción completa'));c.prompt.setPlainText('32 compases, a 100 BPM');c.vary_seed.setChecked(False);c.seed.setValue(467)
    print('EFFECTIVE',c.selected_prompt(True),flush=True)
    t=time.monotonic();c.begin()
    while c.job and time.monotonic()-t<180:QTest.qWait(50)
    print('GENERATION',round(time.monotonic()-t,3),c.status.text(),c.history_table.rowCount(),flush=True)
    assert c.answer and c.history_table.rowCount()==1 and Path(c.answer['midi']).is_file(),c.status.text()
    assert c.history_table.item(0,0).text().casefold()=='pop'
    assert Path(c.answer['midi']).is_relative_to(Path(os.environ['STEMMIDI_WORKSPACE'])/'director_generated')
    t=time.monotonic();d.close();app.processEvents();print('CLOSE',round(time.monotonic()-t,3),flush=True)
    assert d._director_hidden and tab.drum_ai_panel.parentWidget()==tab.drum_ai_footer
    t=time.monotonic();assert tab._show_ai_floating('Director');app.processEvents();print('REOPEN',round(time.monotonic()-t,3),flush=True)
    assert tab._ai_dialog is d and c.history_table.rowCount()==1 and c.answer
    # Repeat an exact selected seed, ensuring a second row is published without replacing the first.
    c.evolution_mode.setCurrentIndex(c.evolution_mode.findData('repeat'))
    c.prompt.setPlainText('Pop, 32 compases, a 100 BPM')
    t=time.monotonic();c.begin()
    while c.job and time.monotonic()-t<180:QTest.qWait(50)
    print('REPEAT',round(time.monotonic()-t,3),c.history_table.rowCount(),c.status.text(),flush=True)
    assert c.history_table.rowCount()==2
    # Test the other real module through its own isolated worker and history.
    d.pages.setCurrentWidget(d.song_page)
    tab.recorder.new_roll()
    for key,v in d._song_controls.items():
        if key=='tempo':v.setValue(100)
        else:v.setValue(v.minimum())
    d.song_engine.setCurrentIndex(0)
    d.refresh_plan()
    t=time.monotonic();d._generate()
    while getattr(d,'_generation_job',None) is not None and time.monotonic()-t<240:QTest.qWait(50)
    print('SONG',round(time.monotonic()-t,3),d.song_status.text(),d.song_history.table.rowCount(),flush=True)
    assert d.song_history.table.rowCount()==1,d.song_status.text()
    d.close();c.shutdown();print('QA_DIRECTOR_OK',flush=True)
    os._exit(0)



def run_window_order():
    import os,ctypes,time
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from integration import install
    from main import StemMIDIApplication,MonitorWindow
    install()
    app=StemMIDIApplication([])
    MonitorWindow.auto_start_system_monitor=lambda self:None
    w=MonitorWindow();w.ensurePolished();app.bind_main_window(w)
    w.show();app.processEvents()
    tab=w.piano_roll_pro_tab
    cocoa=app.platformName()=="cocoa"
    if cocoa:
        lib=ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        lib.sel_registerName.argtypes=[ctypes.c_char_p]
        lib.sel_registerName.restype=ctypes.c_void_p
        send=ctypes.CFUNCTYPE(ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p)(("objc_msgSend",lib))
        def msg(obj,sel):return send(obj,lib.sel_registerName(sel.encode()))
        def ns(win):return msg(int(win.winId()),"window")
        lib.objc_getClass.argtypes=[ctypes.c_char_p];lib.objc_getClass.restype=ctypes.c_void_p
        nsapp=msg(lib.objc_getClass(b"NSApplication"),"sharedApplication")
        set_policy=ctypes.CFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_long)(("objc_msgSend",lib))
        activate=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_bool)(("objc_msgSend",lib))
        set_policy(nsapp,lib.sel_registerName(b"setActivationPolicy:"),0)
        activate(nsapp,lib.sel_registerName(b"activateIgnoringOtherApps:"),True)
        w.raise_();w.activateWindow();QTest.qWait(250)
        print("COCOA_APP_ACTIVE",msg(nsapp,"isActive"),flush=True)
        cg=ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf=ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cg.CGWindowListCopyWindowInfo.argtypes=[ctypes.c_uint32,ctypes.c_uint32]
        cg.CGWindowListCopyWindowInfo.restype=ctypes.c_void_p
        cf.CFArrayGetCount.argtypes=[ctypes.c_void_p];cf.CFArrayGetCount.restype=ctypes.c_long
        cf.CFArrayGetValueAtIndex.argtypes=[ctypes.c_void_p,ctypes.c_long];cf.CFArrayGetValueAtIndex.restype=ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes=[ctypes.c_void_p,ctypes.c_void_p];cf.CFDictionaryGetValue.restype=ctypes.c_void_p
        cf.CFNumberGetValue.argtypes=[ctypes.c_void_p,ctypes.c_long,ctypes.c_void_p];cf.CFNumberGetValue.restype=ctypes.c_bool
        cf.CFRelease.argtypes=[ctypes.c_void_p];cf.CFRelease.restype=None
        key=ctypes.c_void_p.in_dll(cg,"kCGWindowNumber")
        def ordered_ids():
            a=cg.CGWindowListCopyWindowInfo(1,0)
            assert a
            try:
                ids=[]
                for i in range(cf.CFArrayGetCount(a)):
                    n=ctypes.c_int32()
                    dic=cf.CFArrayGetValueAtIndex(a,i)
                    value=cf.CFDictionaryGetValue(dic,key)
                    if value and cf.CFNumberGetValue(value,3,ctypes.byref(n)):ids.append(n.value)
                return ids
            finally:cf.CFRelease(a)
    def ownership(d,owner):
        app.processEvents();QTest.qWait(120)
        assert d._composer_owner is owner,(d._composer_owner,owner)
        assert d.parentWidget() is (tab.piano if d._native_owner_mode else owner)
        if not d._native_owner_mode:
            assert d.windowHandle().transientParent() is owner.window().windowHandle()
        assert d.windowType()==Qt.Tool and not d.windowFlags()&Qt.WindowStaysOnTopHint
        if cocoa:
            dw=ns(d);ow=ns(owner.window())
            assert dw and ow
            # Cocoa child windows must remain above their parent even
            # when the user brings the parent back to the foreground.
            assert msg(dw,"parentWindow")==ow,(msg(dw,"parentWindow"),ow)
            assert not d.testAttribute(Qt.WA_MacAlwaysShowToolWindow)
            print("COCOA_LEVEL",msg(dw,"level"),msg(ow,"level"),"hide",msg(dw,"hidesOnDeactivate"),msg(ow,"hidesOnDeactivate"),flush=True)
            assert int(msg(dw,"level") or 0)>int(msg(ow,"level") or 0)
            owner.window().raise_();owner.window().activateWindow()
            QTest.qWait(150)
            dn=msg(dw,"windowNumber");on=msg(ow,"windowNumber")
            ids=ordered_ids()
            print("COCOA_ORDER",dn,on,ids,"visible",msg(dw,"isVisible"),msg(ow,"isVisible"),"active",msg(nsapp,"isActive"),flush=True)
            assert dn in ids and on in ids and ids.index(dn)<ids.index(on),(dn,on,ids)
            assert msg(dw,"parentWindow")==ow
    assert tab._toggle_full_composer()
    comp=tab._composer_window
    assert tab._show_ai_floating("Director")
    d=tab._ai_dialog;con=d.consolidated
    ownership(d,comp)
    con.prompt.setPlainText("QA jerarquia 467")
    d.close();assert d._director_hidden
    assert tab._show_ai_floating("Canción") and tab._ai_dialog is d
    ownership(d,comp)
    assert comp.close()
    app.processEvents()
    assert tab._composer_window is None and tab._ai_dialog is None
    assert tab.drum_ai_panel.parentWidget()==tab.drum_ai_footer
    assert tab._show_ai_floating("Director")
    d=tab._ai_dialog;con=d.consolidated
    ownership(d,tab.piano)
    assert con.prompt.toPlainText()=="QA jerarquia 467"
    d.close()
    for _ in range(3):
        assert tab._toggle_full_composer();comp=tab._composer_window
        assert tab._show_ai_floating("Director")
        d=tab._ai_dialog;con=d.consolidated
        ownership(d,comp)
        assert con.prompt.toPlainText()=="QA jerarquia 467"
        d.close();comp.close();app.processEvents()
        assert tab._ai_dialog is None
    print("QA_WINDOW_ORDER_OK",app.platformName(),flush=True)
    os._exit(0)

def run_combinations():
    import os,time
    from pathlib import Path
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox
    from integration import install
    from main import StemMIDIApplication,MonitorWindow
    install()
    app=StemMIDIApplication([])
    MonitorWindow.auto_start_system_monitor=lambda self:None
    QMessageBox.warning=staticmethod(lambda *a,**k: print('WARNING',a[1:],flush=True) or QMessageBox.Ok)
    w=MonitorWindow();w.ensurePolished();app.bind_main_window(w);w.show();app.processEvents()
    tab=w.piano_roll_pro_tab;assert tab._show_ai_floating('Director');d=tab._ai_dialog;c=d.consolidated
    ctrl=c.specialist_controller
    c.specialist_led.setChecked(True)
    c.prompt.setPlainText('Pop, 32 compases, a 100 BPM')
    def load(key,label):
        box=getattr(c,key+'_presets')
        idx=box.findText(label)
        assert idx>0,(key,label,[box.itemText(i) for i in range(box.count())])
        box.setCurrentIndex(idx);getattr(c,'load_'+key).click();app.processEvents()
        print('LOAD',key,c.status.text(),c.selected_prompt(),flush=True)
    load('rock','Hard rock · auto')
    assert c.catalog_genre.currentData()=='Rock' and c.rock_choice.currentData()!='legacy'
    c.prompt.setPlainText('32 compases, a 120 BPM, 4/4; emoción XMIDI: divertido; batería neuronal: activada;')
    c.seed.setValue(83245821);c.vary_seed.setChecked(False)
    load('ballad','Rock · guitarra')
    assert c.catalog_genre.currentData()=='Rock' and c.fusion_genre.currentData()=='baladas',(c.selected_prompt(),c.status.text())
    assert {'rock','ballad'}<=ctrl.overrides
    assert c.seed.value()==83245821 and '120 BPM' in c.prompt.toPlainText()
    text=ctrl.effective(c.selected_prompt(True));assert 'rock especialista:' in text and 'balada especialista:' in text,text
    draft=c.draft();c.restore_draft(draft)
    assert c.draft()==draft,(c.draft(),draft)
    before=c.draft();load('jazz','Swing · combo completo');assert c.draft()==before,c.status.text()
    assert 'dos estilos' in c.status.text()
    old_answer=c.answer;old_count=c.history_table.rowCount()
    t=time.monotonic();c.begin()
    while c.job and time.monotonic()-t<180:QTest.qWait(50)
    print('GENERATED',c.status.text(),c.history_table.rowCount(),flush=True)
    assert c.answer==old_answer and c.history_table.rowCount()==old_count and 'Especialistas solicitados no compatibles' in c.status.text(),c.status.text()
    c.specialist_led.setChecked(False)
    t=time.monotonic();c.begin()
    while c.job and time.monotonic()-t<180:QTest.qWait(50)
    assert c.answer and c.history_table.rowCount()==old_count+1 and Path(c.answer['midi']).is_file(),c.status.text()
    print('SPECIALIST_EXPLICIT_REJECTION_OK',flush=True)
    c.specialist_led.setChecked(False);c.catalog_genre.setCurrentIndex(0);c.fusion_genre.setCurrentIndex(0);c.prompt.setPlainText('32 compases, a 119 BPM');ctrl.loaded_examples=False;c.specialist_led.setChecked(True)
    load('jazz','Swing · combo completo');load('jazz','Improvisación · diálogo')
    assert set(c.jazz_choice.currentData().split('+'))=={'swing','walking bass','acordes extendidos','improvisacion'}
    draft=c.draft();c.restore_draft(draft);assert c.draft()==draft
    assert '119 BPM' in c.prompt.toPlainText()
    from specialist_controls import SPECS,example_route,merge_resources
    # Every enabled genre example must resolve to a real catalog route.
    failures=[];n=0
    for key in SPECS:
        box=getattr(c,key+'_presets')
        for i in range(1,box.count()):
            n+=1
            try:example_route(box.itemData(i)['prompt'],key)
            except ValueError as ex:failures.append((key,box.itemText(i),str(ex)))
    print('PRESET_ROUTES',n,'FAILURES',failures,flush=True)
    assert not failures,failures
    for key,a,b in [('afrocuban','clave 3-2','clave 2-3'),('roots','fingerpicking','chicken picking'),('reggae','one drop','rockers'),('brazil','tresillo','cinquillo'),('tropical','majao','mambo'),('urban','boom bap','dembow')]:
        try:merge_resources(key,a,b)
        except ValueError as ex:assert 'incompatibles' in str(ex)
        else:raise AssertionError((key,a,b))
    c.specialist_led.setChecked(False);c.catalog_genre.setCurrentIndex(0);c.fusion_genre.setCurrentIndex(0);c.prompt.setPlainText('Pop, 32 compases, a 100 BPM');ctrl.loaded_examples=False;c.specialist_led.setChecked(True)
    load('afrocuban','Salsa · clave 3-2');before=c.draft();load('afrocuban','Salsa · clave 2-3');assert c.draft()==before and 'incompatibles' in c.status.text()
    d.close();c.shutdown();print('QA_COMBINATIONS_OK',flush=True);os._exit(0)


def run_audio():
    import sys,os,time,pathlib,numpy as np
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from mixer_midi_live_preview import MixerMidiLivePreview
    from isolated_audio_runtime import IsolatedMidiSynth
    from midi_live_synth import _WARM_BANK
    app=QApplication([]);m=pathlib.Path(os.environ['STEMMIDI_WORKSPACE'])/'audition.mid'
    class FakeStream:
     def __init__(self,**kw):self.callback=kw['callback'];self.data=np.zeros((512,2),np.float32)
     def start(self):pass
     def stop(self):pass
     def close(self):pass
    x=MixerMidiLivePreview();x.engine._factory=FakeStream
    y=IsolatedMidiSynth();assert y.warm()
    t=time.perf_counter()
    while _WARM_BANK.future is not None and not _WARM_BANK.future.done() and time.perf_counter()-t<20:QTest.qWait(50)
    assert _WARM_BANK.future.done();print('WARM_DIRECT_READY_MS',round((time.perf_counter()-t)*1000,2),flush=True)
    for i in range(3):
     ts=time.perf_counter();assert x.play(m)
     QTest.qWait(30);x.engine._tick();print("EVENTS",x.engine._index,len(x.engine._active),flush=True)
     for _ in range(4):x.engine._stream.callback(x.engine._stream.data,512,None,None)
     print('MIXER_WARM_PLAY_MS',i,round((time.perf_counter()-ts)*1000,2),'PCM_PEAK',max(x.engine.levels),flush=True);assert max(x.engine.levels)>0
     if i==0:
      import ctypes
      for name in (b'synth.reverb.level',b'synth.chorus.level'):
       value=ctypes.c_double();print('SETTINGS_GET',name,x.engine._lib.fluid_settings_getnum(x.engine._settings,name,ctypes.byref(value)),value.value)
     x.stop()
    while time.perf_counter()-t<4:QTest.qWait(100)
    pid=y._process.processId()
    for i in range(3):
     ts=time.perf_counter();assert y.start(m,x.config,original=True)
     while (y._starting or not any(y.levels)) and time.perf_counter()-ts<10:QTest.qWait(2)
     print('PIANO_WARM_PLAY_MS',i,round((time.perf_counter()-ts)*1000,2),'PCM_PEAK',max(y.levels),flush=True);assert any(y.levels) and y._process.processId()==pid
     y.stop();QTest.qWait(100);assert not y.running
    y.shutdown();assert y._process is None
    print("OTHER_AUDIO_WARM_QA_OK",flush=True)
