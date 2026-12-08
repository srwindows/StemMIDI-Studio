"""Independent, non-destructive multitrack MIDI sequencer for Compositor."""
from __future__ import annotations
import copy, hashlib, json, math, tempfile, time, queue
from pathlib import Path
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import mido
from PySide6.QtCore import Qt, QTimer, Signal, QSignalBlocker, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QFont
from PySide6.QtWidgets import (QWidget, QDialog, QHBoxLayout, QVBoxLayout, QLabel,
    QPushButton, QComboBox, QSpinBox, QCheckBox, QMenuBar, QMessageBox,
    QInputDialog, QTreeWidget, QTreeWidgetItem, QHeaderView, QScrollArea,
    QSlider, QTableWidget, QTableWidgetItem, QAbstractItemView, QDialogButtonBox)
from piano_roll import PianoRollDialog, export_file
from compositor_realtime import RealtimeCompositor
from soundfont_catalog import system_soundfont, presets
from preview_player import AudioRoute
from sequencer_record_level import valid_gain,from_monitor,measure,master_gain,DEFAULT_TRACK_VOLUME
import file_dialogs

def split_tracks(tracks):
    """Preserve actual SMF track names; type-0 without names gets stable instrument labels."""
    out=[]
    try: gm={(b,p):name for b,p,name in presets(system_soundfont())}
    except (ValueError,OSError,TypeError):gm={}
    def label(track,ch,program):
        actual=next((m.name for _,m in track["other"] if m.type=="track_name" and m.name.strip()),"")
        if actual:return actual
        explicit=next((m.name for _,m in track["other"] if m.type=="instrument_name" and m.name.strip()),"")
        if explicit and len(track.get("channels",[]))==1:return explicit
        if ch==9:return "Batería"
        return gm.get((0,program),f"Instrumento GM {program+1}")
    for track in tracks:
        channels=sorted(set(track.get("channels",[])))
        if len(channels)<=1:
            tr=copy.deepcopy(track)
            if channels:tr["name"]=label(track,channels[0],track_program(track)[1])
            out.append(tr);continue
        meta=[(t,m) for t,m in track["other"] if not hasattr(m,"channel")]
        if meta:
            actual=next((m.name for _,m in meta if m.type=="track_name" and m.name.strip()),"")
            out.append(dict(name=actual or "Tempo y eventos globales",notes=[],
                            other=copy.deepcopy(meta),channels=[],program=0))
        for ch in channels:
            events=[(t,m) for t,m in track["other"] if getattr(m,"channel",None)==ch]
            program=next((m.program for _,m in events if m.type=="program_change"),0)
            out.append(dict(name=label(track,ch,program),channels=[ch],
                notes=copy.deepcopy([n for n in track["notes"] if n["channel"]==ch]),
                other=copy.deepcopy(events),program=program))
    return out

def track_program(track):
    ch=next(iter(track.get("channels",[])),0)
    bank=128 if ch==9 else 0
    msb,lsb=bank//128,bank%128
    program=int(track.get("program",0))
    for _,msg in sorted(track["other"],key=lambda x:x[0]):
        if getattr(msg,"channel",None)!=ch:continue
        if msg.type=="control_change":
            if msg.control==0:msb=msg.value
            if msg.control==32:lsb=msg.value
        elif msg.type=="program_change":
            program=msg.program;break
    return msb*128+lsb,program

def set_program(track,bank,program):
    ch=next(iter(track.get("channels",[])),0)
    track["channels"]=[ch]
    track["program"]=int(program)
    track["other"]=[(t,m) for t,m in track["other"] if not (
        getattr(m,"channel",None)==ch and (m.type=="program_change" or
        (m.type=="control_change" and m.control in (0,32))))]
    track["other"][:0]=[(0,mido.Message("control_change",channel=ch,control=0,value=bank//128)),
        (0,mido.Message("control_change",channel=ch,control=32,value=bank%128)),
        (0,mido.Message("program_change",channel=ch,program=program))]

def estimate_midi_chord(notes,tick,unit):
    """Infer chord from actual pitched overlaps; drop drums, reject sparse evidence."""
    from chord_detector import TEMPLATES
    names=("Do","Do♯","Re","Mi♭","Mi","Fa","Fa♯","Sol","La♭","La","Si♭","Si")
    suffix={"maj":"","min":"m","dim":"dim","aug":"aug","sus2":"sus2","sus4":"sus4","7":"7","m7":"m7","maj7":"maj7"}
    lo=max(0,tick);hi=lo+max(1,unit//2)
    weights=[0.]*12; bass=None
    for n in notes:
        overlap=min(hi,n["end"])-max(lo,n["start"])
        if overlap<=0 or n["channel"]==9:continue
        pitch=n["pitch"];weights[pitch%12]+=overlap*(.65+.35*n["velocity"]/127)
        if n["start"]<=lo<n["end"] and (bass is None or pitch<bass):bass=pitch
    total=sum(weights)
    if not total:return "—"
    w=[v/total for v in weights]
    if sorted(w,reverse=True)[2]<.07:return "—"
    best=(-1,None,None)
    for root in range(12):
        for kind,intervals in TEMPLATES.items():
            pcs={(root+x)%12 for x in intervals}
            if any(w[k]<.055 for k in pcs):continue
            inside=sum(w[k] for k in pcs)
            if inside<.67:continue
            score=inside-.8*(1-inside)+.4*min(w[k] for k in pcs)-.045*(len(pcs)-3)
            if bass is not None and bass%12==root:score+=.09
            if score>best[0]:best=(score,root,kind)
    if best[1] is None:return "—"
    _,root,kind=best
    return names[root]+suffix[kind]+("/"+names[bass%12] if bass is not None and bass%12!=root and bass%12 in {(root+x)%12 for x in TEMPLATES[kind]} else "")

_KEY_NAMES=("Do","Do♯","Re","Mi♭","Mi","Fa","Fa♯","Sol","La♭","La","Si♭","Si")
def spanish_midi_key(key):
    """MIDI key_signature uses English note letters and optional m."""
    if not key:return "—"
    roots={"C":"Do","D":"Re","E":"Mi","F":"Fa","G":"Sol","A":"La","B":"Si"}
    root=roots.get(key[0],key[0]);rest=key[1:]
    minor=rest.endswith("m");acc=rest[:-1] if minor else rest
    return root+acc.replace("#","♯").replace("b","♭")+(" menor" if minor else " mayor")
def estimate_midi_key(notes):
    """Duration-weighted Krumhansl profiles; do not assert uncertain keys."""
    major=(6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88)
    minor=(6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17)
    h=[0.]*12
    for n in notes:
        if n["channel"]!=9:h[n["pitch"]%12]+=max(0,n["end"]-n["start"])*(.7+.3*n["velocity"]/127)
    if sum(x>0 for x in h)<4:return "—"
    def correlation(a,b):
        ma=sum(a)/12;mb=sum(b)/12
        aa=[x-ma for x in a];bb=[x-mb for x in b]
        den=math.sqrt(sum(x*x for x in aa)*sum(x*x for x in bb))
        return sum(x*y for x,y in zip(aa,bb))/den if den else 0.
    scores=sorted((correlation(h,[profile[(i-root)%12] for i in range(12)]),root,mode)
                  for mode,profile in (("mayor",major),("menor",minor)) for root in range(12))
    best,root,mode=scores[-1]
    if best<.45 or best-scores[-2][0]<.025:return "—"
    return _KEY_NAMES[root]+" "+mode+" (est.)"

class PlaybackSession:
    def __init__(self,editor,folder):
        self.state={"bpm":editor.current_bpm(),"tracks":[],"master_volume":master_gain(editor.master.value())}
        self.files={}
        # All tracks use the exact original tempo map, independent of SF2 and MIDI channel.
        global_events=[(t,m.copy(time=0)) for tr in editor.tracks for t,m in tr["other"]
                       if m.type in ("set_tempo","time_signature","key_signature")]
        conductor=dict(name="Mapa de tempo",notes=[],channels=[],program=0,other=global_events)
        duration=max(.05,editor.tick_to_seconds(editor.last_tick())+.15)
        for i,tr in enumerate(editor.tracks):
            if not tr["notes"]:continue
            data=copy.deepcopy(tr)
            data["other"]=[(t,m) for t,m in data["other"] if m.type not in
                           ("set_tempo","time_signature","key_signature")]
            # SF2 bank changes are embedded into the actual track; initialize
            # the current preset when the source has no explicit change.
            if not any(m.type=="program_change" for _,m in data["other"]):
                set_program(data,*track_program(data))
            payload=repr((editor.midi.ticks_per_beat,conductor,data)).encode()
            key=hashlib.sha256(payload).hexdigest()[:24]
            path=folder/(key+".mid")
            if not path.exists():export_file(editor.midi,[conductor,data],path)
            ident=str(i);self.files[ident]=path
            clip=dict(id=ident,beat=0.,duration=duration,source_duration=duration,
                      offset=0.,gain=1.,fade_in=0.,fade_out=0.)
            self.state["tracks"].append(dict(id=ident,type="midi",clips=[clip],
                soundfont=tr.get("_seq_bank") or editor.general_bank,
                mute=bool(tr.get("_seq_mute")),solo=bool(tr.get("_seq_solo")),
                volume=1.,pan=0.))
    def file_for(self,clip):return self.files[clip["id"]]

class SequencerAudio(RealtimeCompositor):
    """Render every independent SF2 lane BEFORE playback; never skip a slow lane."""
    def __init__(self,folder,parent):
        super().__init__(parent);self.folder=folder
        self._click_enabled=False;self._click_volume=.5;self._click_frames=[];self._click_data=[];self._peak_window=[0.,0.]
    def _capture_master_peak(self,levels):
        # Invoked under the audio callback lock, before the next PCM block.
        self._peak_window=[max(x,y) for x,y in zip(self._peak_window,levels[2:])]
    def consume_master(self):
        with self._lock:
            levels=self._last_meters.get("__master__",(0.,0.,0.,0.))
            peak=tuple(self._peak_window);self._peak_window=[0.,0.]
            return levels,peak
    def set_master_volume(self,value):
        super().set_master_volume(value)
        if not value:
            with self._lock:self._peak_window=[0.,0.]
    def start(self,*args,**kwargs):
        with self._lock:self._peak_window=[0.,0.]
        return super().start(*args,**kwargs)
    def stop(self,*args,**kwargs):
        super().stop(*args,**kwargs)
        with self._lock:self._peak_window=[0.,0.]
    def prepare_clicks(self,editor):
        import numpy as np
        from compositor_realtime import SR
        # Precompute pulse times from actual MIDI tempo and meter maps.
        self._click_enabled=editor.metronome.isChecked();self._click_volume=editor._click_volume
        events=[];tick=0;last=editor.last_tick()
        while tick<=last:
            bar,beat,n,d=editor.meter_position(tick)
            events.append((round(editor.tick_to_seconds(tick)*SR),beat==1))
            tick+=max(1,round(editor.ticks_per_beat*4/d))
        self._click_frames=[at for at,_ in events];self._click_accents=[accent for _,accent in events]
        sec=np.arange(round(.06*SR),dtype=np.float64)/SR
        self._click_data=[(gain*np.exp(-sec*65)*np.minimum(1,sec*600)*np.sin(math.tau*hz*sec)).astype(np.float32) for hz,gain in ((900,.24),(1450,.38))]
    def _mix_monitor_click(self,out,frame):
        if not self._click_enabled or self._click_volume<=0 or not self._click_data:return
        import bisect
        length=len(self._click_data[0]);end=frame+len(out)
        left=bisect.bisect_right(self._click_frames,frame-length);right=bisect.bisect_left(self._click_frames,end)
        for idx in range(left,right):
            at=self._click_frames[idx];start=max(frame,at);stop=min(end,at+length)
            if stop>start:out[start-frame:stop-frame]+=self._click_data[int(self._click_accents[idx])][start-at:stop-at,None]*self._click_volume
    def _synth_cache(self,path,bank=None):
        from compositor_soundfonts import _validate_bank,builtin_bank
        sf=_validate_bank(bank) if bank else builtin_bank()
        if sf is None:raise ValueError("No hay SoundFont disponible")
        st=sf.stat()
        key=hashlib.sha256(repr((str(path),str(sf),st.st_size,st.st_mtime_ns)).encode()).hexdigest()[:24]
        out=self.folder/(key+".wav")
        return out if out.is_file() and out.stat().st_size>256 else (out,sf)
    def _synth(self,path,output,bank):
        import subprocess,os,threading
        from compositor_session import native_audio_tool
        from compositor_realtime import SR
        part=output.with_name(output.stem+"."+str(os.getpid())+"."+str(threading.get_ident())+".work.wav")
        try:
            # MIDI bank select CC0*128+CC32 matches the SF2 catalog.
            result=subprocess.run([native_audio_tool("fluidsynth"),"-ni","-g","0.75",
                "-o","synth.midi-bank-select=mma","-F",str(part),"-r",str(SR),str(bank),str(path)],
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=90)
            if result.returncode==0 and part.is_file() and part.stat().st_size>256:
                os.replace(part,output);return True
            return False
        except (OSError,subprocess.SubprocessError):return False
        finally:part.unlink(missing_ok=True)
    def _produce(self,generation,stop_signal,infos):
        # Wait for all audible tracks; the base engine normally starts once
        # any source is ready, which can omit the first notes of other tracks.
        try:
            jobs={}
            with ThreadPoolExecutor(max_workers=2) as pool:
                for info in infos:
                    if stop_signal.is_set():return
                    cache=self._synth_cache(info["path"],info.get("soundfont"))
                    if isinstance(cache,tuple) and cache[0] not in jobs:
                        jobs[cache[0]]=pool.submit(self._synth,info["path"],*cache)
                for future in jobs.values():
                    if not future.result():raise RuntimeError("No se pudo sintetizar una pista MIDI")
            if stop_signal.is_set():return
        except Exception as exc:
            if not stop_signal.is_set():self.error.emit(str(exc))
            with self._lock:
                if self._generation==generation:self._waiting=False;self._playing=False
            return
        super()._produce(generation,stop_signal,infos)

class Transport:
    def __init__(self,editor,folder):
        from sequencer_live_audio import LiveSequencerAudio
        self.editor=editor;self.audio=LiveSequencerAudio(editor)
        self.engine=self;self.config=SimpleNamespace(program_override=None,override_channel=None)
        self.session=None;self.revision=-1;self.folder=folder;self.seek=0
        self.audio.error.connect(editor.audio_error)
        self.audio.started.connect(lambda:editor.transport_state.setText("REPRODUCIENDO"))
        self.audio.finished.connect(self.finished)
    @property
    def running(self):return self.audio.active
    @property
    def paused(self):return self.audio.paused or self.audio._waiting
    @property
    def position_ms(self):return round(self.audio.position()*1000) if not self.audio._waiting else round(self.editor.tick_to_seconds(self.seek)*1000)
    @property
    def duration_ms(self):return round(self.editor.tick_to_seconds(self.editor.last_tick())*1000)
    def position_tick(self):return self.editor.seconds_to_tick(self.position_ms/1000)
    def play(self):
        if self.running:
            if self.audio.paused:self.audio.pause_resume();self.editor.transport_state.setText("REPRODUCIENDO")
            return True
        try:
            e=self.editor
            if not e.midi or not any(t["notes"] for t in e.tracks):return False
            pos=min(e.last_tick(),getattr(e,"_live_seek_tick",0))
            if pos>=e.last_tick():pos=0
            if e.loop_toggle.isChecked() and not e.loop_start_tick<=pos<e.loop_end_tick:pos=e.loop_start_tick
            self.seek=pos
            AudioRoute.claim_live(self)
            e.transport_state.setText("PREPARANDO MIDI…" if self.audio.external_only else "PREPARANDO BANCO…")
            return self.audio.start_editor(e,pos)
        except Exception as exc:self.editor.audio_error(str(exc));return False
    def pause(self):
        if self.audio._waiting:return
        if self.audio.pause_resume():self.editor.transport_state.setText("PAUSA" if self.audio.paused else "REPRODUCIENDO")
    def stop(self):
        self.audio.stop(wait=True);AudioRoute.release_live(self)
        self.editor.transport_state.setText("DETENIDO")
    def seek_tick(self,tick):
        self.seek=tick
        if self.running:self.audio.seek_editor(self.editor,tick)
    def finished(self):
        # A previous generation may deliver its final signal after seek.
        if not self.running:
            self.audio.stop();AudioRoute.release_live(self)
            self.editor.transport_state.setText("DETENIDO" if self.editor._manual_stop else "FIN")
    def mix(self):
        self.audio.update_mix(self.editor)

class TrackOverview(QWidget):
    def __init__(self,editor):
        super().__init__();self.editor=editor;self.setMinimumWidth(280)
        self.setToolTip("Selecciona una pista; doble clic para colocar el cabezal")
    def refresh(self):
        self.setMinimumHeight(max(32,25+len(self.editor.tracks)*23));self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor("#081e38"))
        e=self.editor;left=155;width=max(1,self.width()-left-8)
        count=max(1,e.last_tick(),e.measure_ticks() if e.midi else 1920)
        p.setPen(QColor("#78c8ec"));p.drawText(5,16,"PISTAS / ARREGLO")
        for j in range(9):
            x=left+round(width*j/8);p.setPen(QColor("#28547b"));p.drawLine(x,22,x,self.height())
            if j<8:
                p.setPen(QColor("#7dc5ea"));p.drawText(x+2,16,str(1+int(count*j/8/max(1,e.measure_ticks()))))
        for i,tr in enumerate(e.tracks):
            y=24+i*23
            if y>event.rect().bottom() or y+23<event.rect().top():continue
            p.fillRect(0,y,self.width(),22,QColor("#174267" if i==e.track_index else "#102b49" if i%2 else "#0d243e"))
            p.setPen(QColor("#d5edf8"))
            p.drawText(5,y+15,f"{i+1:02}  "+tr["name"][:21])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#45d1ca" if i==e.track_index else "#4385b0"))
            for n in tr["notes"]:
                x=left+width*n["start"]/count;w=max(1.,width*(n["end"]-n["start"])/count)
                p.drawRect(QRectF(x,y+3+(127-n["pitch"])%14,w,3))
        p.end()
    def mousePressEvent(self,event):
        i=int((event.pos().y()-24)//23)
        if 0<=i<len(self.editor.tracks):self.editor.tracks_list.setCurrentItem(self.editor.tracks_list.topLevelItem(i))
    def mouseDoubleClickEvent(self,event):
        self.mousePressEvent(event)
        if event.pos().x()>=155:
            self.editor.seek_tick(round(self.editor.last_tick()*(event.pos().x()-155)/max(1,self.width()-163)))

class MidiSequencer(PianoRollDialog):
    incoming=Signal(object,float)
    click_beat=Signal(bool)
    click_level_changed=Signal(float)
    monitor_input=Signal(object)
    def __init__(self,owner):
        self.owner=owner;self.live=None;self._project_root=Path(owner.main.project_dir).resolve() if getattr(owner.main,"project_dir",None) else None;self._session_display_name=None;self._switching_project=False;self.general_bank=str(system_soundfont() or "")
        from director_midi_monitor import InputMonitor
        self._input_synth=InputMonitor();self._input_synth.sequencer=True;self._input_error_key=None;self._track_clipboard=None
        self._record_port=None;self._monitor_port=None;self._monitor_name="";self._click_volume=.5;self._record_pending={};self._recording=False;self._input_capture=queue.SimpleQueue();self._input_activity=None
        self._record_track=None;self._record_origin=0;self._record_started=0.;self._record_paused_at=None
        self._click_thread=None;self._click_audio=None;self._click_next=0.;self._click_number=0
        super().__init__(parent=owner.window())
        self.setWindowFlags(Qt.Tool|Qt.FramelessWindowHint)
        self.setWindowModality(Qt.NonModal);self.setAttribute(Qt.WA_MacAlwaysShowToolWindow,False)
        self.setWindowTitle("StemMIDI Studio · Secuenciador MIDI multipista")
        self.setSizeGripEnabled(True);self.setMinimumSize(900,650);self.resize(1510,950)
        self.setStyleSheet(owner.styleSheet()+"""
            QDialog,QWidget#seqPanel {background:#071a35;color:#e1f4ff;}
            QLabel {color:#d5edf8;} QMenuBar,QMenu,QTreeWidget,QTableWidget {
            background:#102c48;color:#def4ff;border:1px solid #33709f;}
            QMenu::item:selected,QTreeWidget::item:selected {background:#1c739e;}
            QComboBox,QSpinBox {background:#123752;color:#e2f7ff;border:1px solid #4c91bd;}
            QPushButton {color:#e0f8ff;background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #17549a,stop:1 #08294e);border:1px solid #388ee0;border-radius:4px;min-height:21px;padding:1px 5px;}
            QPushButton:hover {background:#1261ac;border-color:#65e8ff;} QPushButton:pressed,QPushButton:checked {background:#087e92;border-color:#70f9ef;}
            QPushButton:disabled {background:#132e49;color:#7294b0;border-color:#34536c;}
            QSlider::groove:horizontal {height:5px;background:#193b65;border:1px solid #357ebd;border-radius:3px;} QSlider::sub-page:horizontal {background:#02c4ef;} QSlider::handle:horizontal {background:#93ffeb;width:11px;margin:-4px 0;border-radius:5px;}
            QSlider::groove:vertical {width:5px;background:#193b65;border:1px solid #357ebd;border-radius:3px;} QSlider::add-page:vertical {background:#02c4ef;} QSlider::handle:vertical {background:#93ffeb;height:11px;margin:0 -4px;border-radius:5px;} QLabel#seqLCD {
            font: bold 25px Menlo; color:#68f5e6;background:#061727;
            border:1px solid #33769b;border-radius:5px;padding:5px;}
            QLabel#seqInfo {color:#b2e6f5;background:#12334e;padding:5px;}
        """)
        self._scratch=tempfile.TemporaryDirectory(prefix="stemmidi_sequencer_")
        self.live=Transport(self,Path(self._scratch.name))
        self._build_seq()
        self._documents={1:None};self._document_number=1;self._next_document_number=2
        from sequencer_arrangement import install_arrangement
        install_arrangement(self)
        self.incoming.connect(self.receive,Qt.QueuedConnection)
        self.notesChanged.connect(self._refresh_seq)
        self.tracks_list.currentItemChanged.connect(lambda *_:self._refresh_seq())
        self.monitor_input.connect(self.transport_bar.midi_input,Qt.QueuedConnection)
        self._preferred_input=self._read_input_preference();self._input_return_prompt=None;self._known_inputs=None
        self.in_device.currentTextChanged.connect(self._connect_monitor_input)
        self.in_device.currentIndexChanged.connect(self._remember_input_selection)
        self.in_device.activated.connect(self._remember_input_selection)
        self._input_poll=QTimer(self);self._input_poll.setInterval(1500);self._input_poll.timeout.connect(self._poll_inputs);self._input_poll.start()
        self.metronome.toggled.connect(self._set_click_enabled)
        self._refresh_seq();self.live.audio.prepare(self);self._cursor_timer.setInterval(25)
        from PySide6.QtWidgets import QApplication
        QApplication.instance().aboutToQuit.connect(self._shutdown)

    def _activate_native_menu(self):
        import sys
        if sys.platform!="darwin" or getattr(self,"_native_menu_saved",None) is not None:return
        bar=getattr(self.owner,"menu",None)
        if bar is None:return
        self._native_menu_saved=list(bar.actions())
        for act in self._native_menu_saved:bar.removeAction(act)
        for act in self.seq_menu.actions():bar.addAction(act)
    def _restore_native_menu(self):
        saved=getattr(self,"_native_menu_saved",None)
        if saved is None:return
        bar=getattr(self.owner,"menu",None)
        if bar:
            for act in self.seq_menu.actions():bar.removeAction(act)
            for act in saved:bar.addAction(act)
        self._native_menu_saved=None
    def showEvent(self,event):
        super().showEvent(event)
        if hasattr(self,"arrangement"):
            self._activate_native_menu()
            pref=self._read_input_preference()
            if pref!=self._preferred_input:self._preferred_input=pref;self._known_inputs=None
            self._refresh_inputs()
    def hideEvent(self,event):
        if hasattr(self,"seq_menu"):self._restore_native_menu()
        if not self._recording:self._close_monitor_input();self._input_synth.stop()
        super().hideEvent(event)
    def changeEvent(self,event):
        from PySide6.QtCore import QEvent
        super().changeEvent(event)
        if not hasattr(self,"arrangement"):return
        if event.type()==QEvent.WindowActivate:self._activate_native_menu()
        elif event.type()==QEvent.ActivationChange and not self.isActiveWindow():
            from PySide6.QtWidgets import QApplication
            def check():
                active=QApplication.activeWindow()
                if active is self.owner.window():self._restore_native_menu()
            QTimer.singleShot(0,check)
    def toggle_window_zoom(self):
        if self.isMaximized():self.showNormal()
        else:self.showMaximized()

    def _studio_live(self,prepare=False):return self.live
    def _build_seq(self):
        root=self.content_layout
        menu=QMenuBar(self);self.seq_menu=menu;menu.setNativeMenuBar(False);root.insertWidget(0,menu)
        def add(title,items):
            m=menu.addMenu(title)
            for name,fn in items:
                m.addAction(name,fn)
        add("Archivo",[("Nuevo MIDI",self.new_file),("Abrir MIDI…",self.choose_file),
            ("Guardar MIDI como…",self.save_as),("Cerrar",self.close)])
        add("Edición",[("Deshacer",self.undo),("Rehacer",self.redo),("Seleccionar todas las notas",self.select_all_notes),
            ("Copiar selección",self.copy_note),("Pegar",self.paste_note),("Borrar selección",self.delete_selected)])
        add("Pistas",[("Añadir pista",self.add_track),("Duplicar pista",self.duplicate_track),
            ("Renombrar pista",self.rename_track),("Eliminar pista…",self.remove_track),
            ("SoundFont general…",lambda:self.choose_bank(False)),("SoundFont individual…",lambda:self.choose_bank(True)),
            ("Usar banco general en pista",self.clear_bank),("Canal MIDI…",self.change_channel),
            ("Volumen CC7…",lambda:self.set_controller(7,"Volumen")),("Panorama CC10…",lambda:self.set_controller(10,"Panorama")),
            ("Lista de eventos MIDI…",self.events_dialog)])
        add("Arreglos",[("Cuantizar selección o pista",lambda:self.quantize_scope(False)),
            ("Cuantizar todas las pistas",lambda:self.quantize_scope(True)),("Transportar notas…",self.transpose_notes),
            ("Desplazar notas…",self.shift_notes),("Duplicar región…",self.repeat_region)])
        add("Transporte",[("Inicio",lambda:self.seek_tick(0)),("Reproducir",self.preview_play),
            ("Pausa",self.pause_toggle),("Detener",self.preview_stop),("Final",lambda:self.seek_tick(self.last_tick())),
            ("Grabar MIDI",self.toggle_record)])
        panel=QWidget();panel.setObjectName("seqPanel");box=QVBoxLayout(panel);box.setContentsMargins(5,3,5,3);box.setSpacing(3)
        line=QHBoxLayout()
        self.lcd=QLabel("001.01.000");self.lcd.setObjectName("seqLCD");self.lcd.setMinimumWidth(205)
        line.addWidget(self.lcd)
        self.sequencer_info=QLabel("Sin MIDI");self.sequencer_info.setObjectName("seqInfo");line.addWidget(self.sequencer_info,1)
        self.transport_state=QLabel("DETENIDO");line.addWidget(self.transport_state)
        from mixer_neon_widgets import SequencerMasterFader
        self.master=SequencerMasterFader();self.master.setValue(100)
        self.master_value=QLabel("100 %")
        line.addWidget(QLabel("Máster"));line.addWidget(self.master);line.addWidget(self.master_value)
        self.master.valueChanged.connect(self.change_master)
        box.addLayout(line)
        row=QHBoxLayout()
        def button(label,fn):
            b=QPushButton(label);b.clicked.connect(fn);row.addWidget(b);return b
        button("Nuevo",self.new_file);button("Añadir pista",self.add_track)
        button("SF2 general…",lambda:self.choose_bank(False))
        self.general_label=QLabel(Path(self.general_bank).name or "Sin banco");self.general_label.setMaximumWidth(440);row.addWidget(self.general_label)
        button("SF2 pista…",lambda:self.choose_bank(True));button("General",self.clear_bank)
        self.instrument=QComboBox();self.instrument.setMinimumWidth(180);self.instrument.setMaximumWidth(270)
        self.instrument.activated.connect(self.instrument_changed);row.addWidget(self.instrument)
        self.track_bank=QLabel("General");self.track_bank.setMaximumWidth(150);row.addWidget(self.track_bank)
        button("Eventos…",self.events_dialog)
        row.addStretch();box.addLayout(row)
        row=QHBoxLayout()
        self.rec=button("● REC",self.toggle_record);self.rec.setStyleSheet("color:#ff646b;font-weight:bold")
        self.in_device=QComboBox();self.in_device.setMaximumWidth(255);row.addWidget(QLabel("Entrada MIDI"));row.addWidget(self.in_device)
        button("↻",self._refresh_inputs)
        self.quant_strength=QSpinBox();self.quant_strength.setRange(1,100);self.quant_strength.setValue(100);self.quant_strength.setSuffix(" %")
        row.addWidget(QLabel("Fuerza cuantización"));row.addWidget(self.quant_strength)
        button("Cuantizar",lambda:self.quantize_scope(False))
        self.metronome=QCheckBox("Metrónomo");self.metronome.setChecked(False);row.addWidget(self.metronome)
        self.count_in=QSpinBox();self.count_in.setRange(0,4);self.count_in.setSuffix(" comp.")
        row.addWidget(QLabel("Preconteo"));row.addWidget(self.count_in)
        self.record_status=QLabel("Grabación sobre la pista seleccionada");row.addWidget(self.record_status,1)
        box.addLayout(row)
        root.insertWidget(2,panel)
        self.overview=TrackOverview(self)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(self.overview)
        scroll.setMinimumHeight(100);scroll.setMaximumHeight(160)
        root.insertWidget(3,scroll)
        self.tracks_list.setColumnCount(4);self.tracks_list.setHeaderLabels(["Pista / canal","Notas","M","S"])
        for i in (1,2,3):self.tracks_list.header().setSectionResizeMode(i,QHeaderView.ResizeToContents)
        self.tracks_list.itemChanged.connect(self._mix_changed)
        self.listen_toggle.hide()  # never play the unedited original
        self.save_button.setText("Guardar MIDI…");self.save_button.setToolTip("Exportar una copia editada sin modificar el original")
        self.save_as_button.hide()

    def _loop_enabled_changed(self,enabled):
        super()._loop_enabled_changed(enabled)
        if not hasattr(self,"arrangement"):return
        self.arrangement.viewport().update()
        if hasattr(self,"transport_bar"):
            self.transport_bar.refresh_locators()
            self.transport_bar._button_state(bool(self.live and self.live.running and not self.live.paused))
        if self.live:self.live.audio.configure_loop(self)
    def on_grid_changed(self):
        if not hasattr(self,"arrangement"):return super().on_grid_changed()
        div=self.grid.currentData();self.quant_ticks=max(1,self.ticks_per_beat//div) if div else 0
        self.arrangement.viewport().update()
        self.record_status.setText("Rejilla: "+self.grid.currentText()+" · ajuste de segmentos y cuantización")
    def redraw(self,incremental=False):
        if not hasattr(self,"arrangement"):
            return super().redraw(incremental)
        self.notesChanged.emit()
        self.update_playhead()
        if self.live:self.live.audio.prepare(self)
    def present_midi_edit_view(self):
        if hasattr(self,"arrangement"):
            self.arrangement.fit()
        else:super().present_midi_edit_view()
    def focus_notes(self):
        if not hasattr(self,"arrangement"):super().focus_notes()

    def refresh_midi_list(self):
        if not hasattr(self,"midi_choice"):return
        self.midi_choice.blockSignals(True);self.midi_choice.clear()
        project=getattr(self.owner.main,"project_dir",None)
        paths=[]
        if self.current_path:paths.append(self.current_path)
        if project:
            from project_layout import module_dir
            for key in ("midi","piano_roll"):
                base=module_dir(project,key)
                if base.is_dir():paths.extend(p for p in base.rglob("*") if p.is_file() and p.suffix.lower() in (".mid",".midi",".kar"))
        for path in dict.fromkeys(paths):self.midi_choice.addItem(path.name,str(path))
        self.midi_choice.blockSignals(False)
    def open_midi(self,path):
        if self._recording:return False
        if hasattr(self,"transport_bar"):self.transport_bar.reset_document()
        self._seq_duration_rev=None;self._seq_last_ui_state=None
        # Stop own playback only, never alter the main project's arrangement.
        if self.live:self.preview_stop()
        if not super().open_midi(path):return False
        self.tracks=split_tracks(self.tracks)
        for tr in self.tracks:
            if tr.get("channels"):tr.setdefault("_seq_volume",DEFAULT_TRACK_VOLUME)
        self.on_grid_changed()
        if hasattr(self,"arrangement"):self.arrangement.selected.clear()
        # Keep the chosen general bank when opening another MIDI. A saved
        # sequencer document can explicitly override it via its sidecar.
        if not Path(self.general_bank).is_file():self.general_bank=str(system_soundfont() or "")
        side=Path(str(path)+".stemmidi.json")
        if side.is_file():
            try:
                cfg=json.loads(side.read_text(encoding="utf8"))
                if cfg.get("general") and Path(cfg["general"]).is_file():self.general_bank=cfg["general"]
                for tr,opts in zip(self.tracks,cfg.get("tracks",[])):
                    if opts.get("bank") and Path(opts["bank"]).is_file():tr["_seq_bank"]=opts["bank"]
                    tr["_seq_mute"]=bool(opts.get("mute"));tr["_seq_solo"]=bool(opts.get("solo"))
                    tr["_seq_volume"]=max(0.,min(1.,float(opts.get("volume",DEFAULT_TRACK_VOLUME))));tr["_seq_pan"]=max(-1.,min(1.,float(opts.get("pan",0.))))
                    gain=valid_gain(opts.get("record_gain",1.))
                    if gain>1. and not cfg.get("record_gain_v2"):gain=valid_gain(gain*10**(.6))
                    tr["_seq_record_gain"]=gain
                    by={}
                    for v in opts.get("segments",[]):
                        if len(v)==6:by.setdefault(tuple(v[:5]),[]).append(v[5])
                    for n in tr["notes"]:
                        group=by.get(tuple(n[k] for k in ("start","end","pitch","velocity","channel")))
                        if group:n["_seq_segment"]=group.pop(0)
            except (ValueError,OSError,TypeError):pass
        self.track_index=next((i for i,t in enumerate(self.tracks) if t["notes"]),0)
        self.update_track_list();self.redraw();self._refresh_seq()
        self._initial_tracks=copy.deepcopy(self.tracks)
        self.live.audio.prepare(self);self.dirty=False;self._session_display_name=Path(path).name;self.file_label.setToolTip(str(path));self.sequence_meter.reset();self.arrangement.reset_track_meters();self.arrangement.fit_tracks();self._refresh_document_tabs();return True
    _document_fields=("midi","tracks","current_path","track_index","selected_index","selected_indices",
                      "history","future","dirty","_initial_tracks","_session_display_name",
                      "general_bank","loop_start_tick","loop_end_tick","_live_seek_tick")
    def _document_state(self):
        a=self.arrangement
        return dict(fields={k:getattr(self,k,None) for k in self._document_fields},
                    label=self.file_label.text(),tip=self.file_label.toolTip(),stats=self.stats.text(),
                    status=self.record_status.text(),loop=self.loop_toggle.isChecked(),
                    grid=self.grid.currentIndex(),selection=set(a.selected),scale=a.scale,row=a.ROW,
                    fit_x=a._fit_x,fit_y=a._fit_y,scroll_x=a.horizontalScrollBar().value(),
                    scroll_y=a.verticalScrollBar().value())
    def _refresh_document_tabs(self):
        tabs=self.document_tabs
        with QSignalBlocker(tabs):
            while tabs.count():tabs.removeTab(0)
            for number,state in self._documents.items():
                i=tabs.addTab(str(number));tabs.setTabData(i,number)
                tabs.setTabToolTip(i,self.file_label.text() if number==self._document_number else (state or {}).get("label","MIDI nuevo"))
                if number==self._document_number:tabs.setCurrentIndex(i)
    def _park_document(self):
        if self.transport_bar._tempo_pending.isActive() or self.transport_bar.bpm.lineEdit().isModified():
            self.transport_bar._tempo_commit()
        if self.live.running:self._live_seek_tick=self.live.position_tick()
        self._manual_stop=True;self.live.stop();self._last_transport_playing=False
        self._documents[self._document_number]=self._document_state()
    def _restore_document(self,state):
        for k,val in state["fields"].items():setattr(self,k,val)
        self._edit_revision+=1
        self._seq_duration_rev=None;self._seq_last_ui_state=None;self._last_transport_playing=False
        self._manual_stop=True;self._pending_seek_ms=None
        self.transport_bar.reset_document()
        self.file_label.setText(state["label"]);self.file_label.setToolTip(state["tip"])
        self.stats.setText(state["stats"]);self.record_status.setText(state["status"])
        self.loop_toggle.setChecked(state["loop"]);self.grid.setCurrentIndex(state["grid"]);self.on_grid_changed()
        a=self.arrangement;a._fit_x=state["fit_x"];a._fit_y=state["fit_y"];a.scale=state["scale"];a.ROW=state["row"]
        a.selected=set(state["selection"]);a.drag=None;a.delta=0;a.drop_track=None
        self.update_track_list();self.redraw()
        with QSignalBlocker(self.horizontal_zoom):self.horizontal_zoom.setValue(round(10*math.log2(max(.001,a.scale))))
        with QSignalBlocker(self.vertical_zoom):self.vertical_zoom.setValue(a.ROW)
        self.vertical_zoom_value.setText(f"{a.ROW} px")
        a.set_position(self._live_seek_tick or 0);a.horizontalScrollBar().setValue(state["scroll_x"]);a.verticalScrollBar().setValue(state["scroll_y"])
        self.sequence_meter.reset();a.reset_track_meters()
        self.refresh_midi_list()
    def select_document(self,number):
        if number==self._document_number:return True
        if self._recording or number not in self._documents:
            self._refresh_document_tabs();return False
        self._park_document();self._document_number=number
        self._restore_document(self._documents[number]);self._documents[number]=None
        self._refresh_document_tabs();return True
    def new_file(self):
        if self._recording:return False
        if QMessageBox.question(self,"Nuevo archivo MIDI","¿Crear un nuevo archivo MIDI?",QMessageBox.Yes|QMessageBox.No,QMessageBox.Yes)!=QMessageBox.Yes:return False
        if self.midi is not None:
            self._park_document()
            self._document_number=self._next_document_number;self._next_document_number+=1
            self._documents[self._document_number]=None
        self._new_empty_document();self._refresh_document_tabs();return True
    def _new_empty_document(self):
        self.preview_stop();self.transport_bar.reset_document()
        self._seq_duration_rev=None;self._seq_last_ui_state=None
        self.midi=mido.MidiFile(type=1,ticks_per_beat=480)
        self.tracks=[dict(name="Tempo y métrica",notes=[],channels=[],program=0,other=[
            (0,mido.MetaMessage("set_tempo",tempo=500000)),(0,mido.MetaMessage("time_signature",numerator=4,denominator=4))]),
            dict(name="Pista 1",notes=[],channels=[0],program=0,_seq_volume=DEFAULT_TRACK_VOLUME,other=[(0,mido.Message("program_change",channel=0,program=0))])]
        self.current_path=None;self.track_index=1;self.history=[];self.future=[];self._initial_tracks=copy.deepcopy(self.tracks)
        self.loop_start_tick=0;self.loop_end_tick=4*self.measure_ticks();self.loop_toggle.setChecked(False)
        self._live_seek_tick=0;self._last_transport_playing=False
        self._edit_revision+=1;self.dirty=True;self._session_display_name="MIDI nuevo";self.file_label.setText("MIDI nuevo");self.file_label.setToolTip("")
        self.selected_indices=set();self.selected_index=None;self.arrangement.selected.clear()
        self.sequence_meter.reset();self.arrangement.reset_track_meters()
        self.update_track_list();self.redraw();self._refresh_seq();self.tempo_bpm.setValue(120);self.arrangement.fit_tracks()
    def close_document(self,number,save):
        if self._recording or number not in self._documents:return False
        previous=self._document_number
        if save:
            if not self.select_document(number):return False
            if self.midi and not self.save_as():
                if previous!=number:self.select_document(previous)
                return False
        if self._document_number==number:
            remaining=[k for k in self._documents if k!=number]
            if remaining:
                self.select_document(previous if previous in remaining else remaining[-1])
            else:
                self._document_number=self._next_document_number;self._next_document_number+=1
                self._documents[self._document_number]=None;self._new_empty_document();self.dirty=False
        del self._documents[number]
        self._refresh_document_tabs();return True
    def has_dirty_documents(self):
        return self.dirty or any(state and state["fields"]["dirty"] for state in self._documents.values())
    def _refresh_seq(self):
        if not hasattr(self,"instrument"):return
        for tr in self.tracks:
            tr["channels"]=sorted(set(tr.get("channels",[]))|{n["channel"] for n in tr["notes"]})
        armed=self.armed_track()
        for i,t in enumerate(self.tracks):
            if i!=armed:t.pop("_seq_arm",None)
        self.update_track_list()
        with QSignalBlocker(self.tracks_list):
            for i,tr in enumerate(self.tracks):
                item=self.tracks_list.topLevelItem(i)
                item.setFlags(item.flags()|Qt.ItemIsUserCheckable)
                item.setCheckState(2,Qt.Checked if tr.get("_seq_mute") else Qt.Unchecked)
                item.setCheckState(3,Qt.Checked if tr.get("_seq_solo") else Qt.Unchecked)
        self.general_label.setText(Path(self.general_bank).name or "Sin banco");self.general_label.setToolTip(self.general_bank)
        self.overview.refresh()
        tr=self.tracks[self.track_index] if self.tracks else None
        with QSignalBlocker(self.instrument):
            self.instrument.clear()
            if tr is not None and tr.get("channels"):
                bank=tr.get("_seq_bank") or self.general_bank
                self.track_bank.setText(Path(bank).name if tr.get("_seq_bank") else "General")
                self.track_bank.setToolTip(str(bank))
                try:
                    for b,p,n in sorted(presets(bank)):self.instrument.addItem(f"{b:03}:{p:03} · {n}",(b,p))
                    ix=next((i for i in range(self.instrument.count()) if self.instrument.itemData(i)==track_program(tr)),-1)
                    self.instrument.setCurrentIndex(ix)
                except (OSError,ValueError):pass
            else:self.track_bank.setText("Eventos globales")
            self.instrument.setEnabled(bool(tr and tr.get("channels")))
            if hasattr(self,"track_bank_button"):
                self.track_bank_button.setEnabled(bool(tr and tr.get("channels")))
                self.restore_bank_button.setEnabled(bool(tr and tr.get("_seq_bank")))
        self._sync_input_monitor()
    def _mix_changed(self,item,col):
        if col not in (2,3):return
        i=self.tracks_list.indexOfTopLevelItem(item)
        if not 0<=i<len(self.tracks):return
        key="_seq_mute" if col==2 else "_seq_solo"
        val=item.checkState(col)==Qt.Checked
        if val==bool(self.tracks[i].get(key)):return
        self._live_mix_edit=True
        try:self.snapshot();self.tracks[i][key]=val
        finally:self._live_mix_edit=False
        if self.live:self.live.mix()
        self._sync_input_monitor()
    def set_track_mix(self,i,key,value,checkpoint=True):
        if (not self._editable() and not (self._recording and i==self._record_track and key in ("_seq_volume","_seq_pan"))) or not 0<=i<len(self.tracks) or not self.tracks[i].get("channels"):return
        tr=self.tracks[i];default=DEFAULT_TRACK_VOLUME if key=="_seq_volume" else 0.
        value=float(value)
        if abs(tr.get(key,default)-value)<1e-6:return
        if self._recording:self._record_checkpoint()
        elif checkpoint:
            self._live_mix_edit=True
            try:self.snapshot()
            finally:self._live_mix_edit=False
        tr[key]=value;self.dirty=True;self.live.mix();self._sync_input_monitor()
    def select_output(self,name,external_only=False):
        if self._recording:return
        if self.live.running:self.preview_stop()
        audio=self.live.audio
        try:
            audio.output.select(name);audio.external_only=bool(name and external_only)
            self.sequence_meter.reset();self.arrangement.reset_track_meters()
            self.record_status.setText(("Solo MIDI externo: " if audio.external_only else "SoundFont + " if name else "SoundFont interno")+name)
            if not audio.external_only:audio.prepare(self)
        except Exception as exc:
            audio.external_only=False;self.record_status.setText("Salida MIDI: "+str(exc))
    def panic_midi(self):
        self.preview_stop();self.live.audio.panic()
        self.record_status.setText("Pánico MIDI · todas las notas silenciadas")
    def edit_tempo_map(self):
        if not self._editable():return
        from sequencer_tempo_editor import TempoMapDialog
        dlg=TempoMapDialog(self)
        if not dlg.exec():return
        events=dlg.events()
        if events==self._tempo_events():return
        resume=self.live.running and not self.live.paused;tick=self.live.position_tick() if self.live.running else getattr(self,"_live_seek_tick",0)
        self.snapshot()
        for track in self.tracks:track["other"]=[(t,m) for t,m in track["other"] if m.type!="set_tempo"]
        self.tracks[0]["other"].extend((t,mido.MetaMessage("set_tempo",tempo=tempo)) for t,tempo in events)
        self._live_seek_tick=tick;self.redraw()
        if resume:self.preview_play()
    def change_master(self,value):
        self.master_value.setText(f"{value} %")
        if self.live:
            if self.live.session:self.live.session.state["master_volume"]=master_gain(value)
            self.live.audio.set_master_volume(master_gain(value))
            if not value and hasattr(self,"sequence_meter"):self.sequence_meter.reset()
        self._sync_input_monitor()
    def audio_error(self,error):
        if self.live:self.live.stop()
        self.transport_state.setText("ERROR: "+str(error))
    def _update_transport_status(self,ms,duration,tick,playing):
        super()._update_transport_status(ms,duration,tick,playing)
        if hasattr(self,"lcd") and (not hasattr(self,"_seq_display_tick") or
                (not playing and tick!=self._seq_display_tick) or
                getattr(self,"_seq_display_revision",-1)!=self._edit_revision or
                time.monotonic()-getattr(self,"_seq_display_time",0)>.085):
            self._seq_display_revision=self._edit_revision
            self._seq_display_tick=tick
            self._seq_display_time=time.monotonic()
            bar,beat,n,d=self.meter_position(tick)
            origin=max((at for tr in self.tracks for at,msg in tr["other"] if msg.type=="time_signature" and at<=tick),default=0)
            unit=max(1,round(self.ticks_per_beat*4/d))
            self.lcd.setText(f"{bar:03}.{beat:02}.{(tick-origin)%unit:03}")
            micro=next((m for at,m in reversed(self._tempo_events()) if at<=tick),500000)
            revision=getattr(self,"_edit_revision",0)
            if getattr(self,"_harmony_revision",None)!=revision:
                self._harmony_revision=revision
                self._harmony_notes=[n for tr in self.tracks for n in tr["notes"] if n["channel"]!=9]
                self._harmony_cache={}
                self._harmony_buckets={}
                size=max(1,self.ticks_per_beat*4)
                for note in self._harmony_notes:
                    for ix in range(note["start"]//size,max(note["start"],note["end"]-1)//size+1):
                        self._harmony_buckets.setdefault(ix,[]).append(note)
                self._inferred_key=estimate_midi_key(self._harmony_notes)
                self._signature_events=sorted(((at,msg.key) for tr in self.tracks for at,msg in tr["other"] if msg.type=="key_signature"),key=lambda x:x[0])
            slot=(tick-origin)//max(1,unit//2)
            key=(origin,unit,slot)
            if key not in self._harmony_cache:
                lo=origin+slot*max(1,unit//2);hi=lo+max(1,unit//2);size=max(1,self.ticks_per_beat*4)
                candidates={id(note):note for ix in range(lo//size,(hi-1)//size+1) for note in self._harmony_buckets.get(ix,())}
                self._harmony_cache[key]=estimate_midi_chord(candidates.values(),lo,unit)
            chord=self._harmony_cache[key]
            final=max(1,self.meter_position(max(0,self.last_tick()-1))[0])
            explicit=next((name for at,name in reversed(self._signature_events) if at<=tick),None)
            tonal=spanish_midi_key(explicit) if explicit else self._inferred_key
            if hasattr(self,"display_position"):
                self.display_position.setText(f"Compás {bar}/{final} · Pulso {beat}/{n} · Tick {(tick-origin)%unit}")
                self.display_harmony.setText(f"Acorde est.  {chord}    |    Tonalidad MIDI  {tonal}")
            if hasattr(self,"transport_bar"):self.transport_bar.refresh(ms,duration,tick,playing,bar,beat,n,d,unit,origin,mido.tempo2bpm(micro),chord,tonal)
            self.sequencer_info.setText(f"{mido.tempo2bpm(micro):.2f} BPM   |   {n}/{d}   |   {ms//60000:02}:{ms//1000%60:02} / {duration//60000:02}:{duration//1000%60:02}   |   {sum(bool(t.get('channels')) for t in self.tracks)} pistas · {sum(len(t['notes']) for t in self.tracks)} notas")
    def _tempo_events(self):
        events=[(int(at),msg.tempo) for tr in self.tracks for at,msg in tr["other"] if msg.type=="set_tempo"]
        # Stable event order for coincident tempo events.
        return sorted(events,key=lambda x:x[0]) or [(0,500000)]
    def set_transport_bpm(self,target):
        if not self._editable():return False
        tick=self.live.position_tick() if self.live.running else getattr(self,"_live_seek_tick",0)
        current=mido.tempo2bpm(next((micro for at,micro in reversed(self._tempo_events()) if at<=tick),500000))
        target=float(target)
        if not math.isfinite(target) or target<=0 or abs(target-current)<.005:return False
        resume=self.live.running and not self.live.paused
        ratio=target/current
        self.snapshot()
        has_zero=False
        for track in self.tracks:
            events=[]
            for at,msg in track["other"]:
                if msg.type=="set_tempo":
                    has_zero|=at==0
                    msg=msg.copy(tempo=max(1,min(16777215,round(msg.tempo/ratio))))
                events.append((at,msg))
            track["other"]=events
        if not has_zero:self.tracks[0]["other"].append((0,mido.MetaMessage("set_tempo",tempo=max(1,min(16777215,round(500000/ratio))))))
        self._live_seek_tick=tick
        self.redraw()
        if resume:self.preview_play()
        return True
    def seek_tick(self,tick):
        if self._recording:return
        tick=max(0,min(self.last_tick(),int(tick)))
        super().seek_tick(tick)
        if tick==0:self.view.horizontalScrollBar().setValue(0)
        if hasattr(self,"arrangement"):self.arrangement.set_position(tick,True)
    def preview_play(self):
        if self._recording:
            if self._record_paused_at is not None:self.pause_toggle()
            return
        self._manual_stop=False
        self._resume_follow_on_play()
        self.live.play()
    def snapshot(self):
        if self.live and self.live.running and not getattr(self,"_live_mix_edit",False):
            tick=self.live.position_tick()
            self.live.stop()
            self._manual_stop=True
            self._live_seek_tick=tick
        super().snapshot()
    def undo(self):
        if self._recording:return
        if self.live and self.live.running:self.live.stop()
        super().undo()
    def redo(self):
        if self._recording:return
        if self.live and self.live.running:self.live.stop()
        super().redo()
    def preview_stop(self):
        if self._recording:self.stop_record()
        tick=self.live.position_tick() if self.live and self.live.running else getattr(self,"_live_seek_tick",0)
        self._manual_stop=True
        if self.live:self.live.stop()
        self._live_seek_tick=tick;self._pending_seek_ms=None
        self._last_transport_playing=False;self._seq_last_ui_state=None
        self.play_roll.setText("▶ Reproducir")
        self.update_playhead()
    def pause_toggle(self):
        if not self._recording:return super().pause_toggle()
        now=time.monotonic()
        if self._record_paused_at is None:
            self._drain_input_capture()
            self._record_paused_at=now
            tick=self._record_tick(now)
            self._finish_record_notes(tick)
            self._live_seek_tick=tick
            self.transport_state.setText("PAUSA REC");self.record_status.setText("Grabación pausada · pulsa Pausa o Play para continuar")
        else:
            delta=now-self._record_paused_at
            self._record_started+=delta;self._click_next+=delta
            self._record_paused_at=None
            self.transport_state.setText("GRABANDO" if now>=self._record_started else "PRECONTEO")
            self.record_status.setText("Grabación reanudada")
        self.update_playhead()
    def _finish_record_notes(self,tick):
        tr=self.tracks[self._record_track]
        for (_,pitch),pending in self._record_pending.items():
            for start,vel in pending:
                self._record_checkpoint();tr["notes"].append(dict(start=start,end=max(start+1,tick),pitch=pitch,velocity=vel,channel=tr["channels"][0]))
                self._record_note_count+=1
        self._record_pending.clear()
    def _editable(self):
        return bool(self.midi and self.tracks and not self._recording)
    def add_track(self):
        if not self.midi:self.new_file();return
        if not self._editable():return
        self.snapshot()
        used={ch for t in self.tracks for ch in t.get("channels",[])}
        ch=next((c for c in range(16) if c!=9 and c not in used),0)
        self.tracks.append(dict(name=f"Pista {len(self.tracks)+1}",notes=[],other=[(0,mido.Message("program_change",channel=ch,program=0))],channels=[ch],program=0,_seq_volume=DEFAULT_TRACK_VOLUME))
        self.track_index=len(self.tracks)-1;self.selected_indices.clear();self.update_track_list();self.redraw()
    def arm_track(self,i):
        if self._recording or not 0<=i<len(self.tracks) or not self.tracks[i].get("channels"):return
        on=not self.tracks[i].get("_seq_arm")
        for tr in self.tracks:tr.pop("_seq_arm",None)
        if on:self.tracks[i]["_seq_arm"]=True
        self.record_status.setText("Pista armada: "+self.tracks[i]["name"] if on else "Ninguna pista armada")
        self.overview.refresh();self._sync_input_monitor()
    def armed_track(self):
        return next((i for i,t in enumerate(self.tracks) if t.get("_seq_arm") and t.get("channels")),None)
    def match_recorded_level(self,i):
        if not self._editable() or not 0<=i<len(self.tracks):return
        tr=self.tracks[i]
        if not tr.get("channels"):return
        try:
            b,p=track_program(tr);path=Path(tr.get("_seq_bank") or self.general_bank).resolve()
            monitor=self._input_synth
            if monitor.running and Path(monitor.key[0]).resolve()==path and monitor.key[-2:]==(b,p):gain=from_monitor(monitor)
            else:gain=measure(path,b,p)
            self._apply_record_gain(i,gain)
        except Exception as exc:self.record_status.setText("No se pudo igualar el nivel de esta pista: "+str(exc))
    def _apply_record_gain(self,i,gain):
        self.snapshot();self.tracks[i]["_seq_record_gain"]=valid_gain(gain);self.dirty=True;self.redraw();self.live.mix()
        self.record_status.setText(f"Ganancia de pista: {20*math.log10(gain):.1f} dB · sin modificar notas")
    def set_recorded_gain(self,i,db=None):
        if not self._editable() or not 0<=i<len(self.tracks) or not self.tracks[i].get("channels"):return
        if db is None:
            db,ok=QInputDialog.getDouble(self,"Ganancia de pista grabada","Ganancia adicional (dB) · 0 restaura el nivel original:",20*math.log10(valid_gain(self.tracks[i].get("_seq_record_gain",1.))),0,60,1)
            if not ok:return
        self._apply_record_gain(i,10**(db/20))
    def copy_track(self):
        if not self._editable() or not self.tracks:return
        self._track_clipboard=copy.deepcopy(self.tracks[self.track_index])
        self.record_status.setText("Pista copiada: "+self._track_clipboard["name"])
    def _insert_track_copy(self,source):
        if not self._editable() or not self.midi:return
        self.snapshot();tr=copy.deepcopy(source);tr["name"]+=" · copia";tr.pop("_seq_arm",None)
        from sequencer_arrangement import ident
        ids={}
        for n in tr["notes"]:
            if n.get("_seq_segment"):n["_seq_segment"]=ids.setdefault(n["_seq_segment"],ident())
        self.tracks.insert(self.track_index+1,tr);self.track_index+=1;self.selected_indices.clear();self.selected_index=None;self.update_track_list();self.redraw()
    def duplicate_track(self):
        if self.tracks:self._insert_track_copy(self.tracks[self.track_index])
    def paste_track(self):
        if self._track_clipboard is not None:self._insert_track_copy(self._track_clipboard)
    def quantize_whole_track(self,i):
        if not self._editable() or not self.quant_ticks:return
        target=self.tracks[i]["notes"]
        if not target:return
        self.snapshot();strength=self.quant_strength.value()/100
        for n in target:
            start=n["start"];delta=round((self.snap_tick(start)-start)*strength)
            n["start"]=max(0,start+delta);n["end"]=max(n["start"]+1,n["end"]+delta)
        self.redraw()
    def rename_track(self):
        if not self._editable():return
        tr=self.tracks[self.track_index];name,ok=QInputDialog.getText(self,"Renombrar pista","Nombre:",text=tr["name"])
        if ok and name.strip():self.snapshot();tr["name"]=name.strip();self.update_track_list();self.redraw()
    def remove_track(self):
        if not self._editable() or len(self.tracks)<2:return
        if QMessageBox.question(self,"Eliminar pista","¿Eliminar la pista seleccionada de esta edición? El original no se modifica.")!=QMessageBox.Yes:return
        self.preview_stop();self.snapshot();self.tracks.pop(self.track_index)
        self.track_index=min(self.track_index,len(self.tracks)-1);self.selected_indices.clear();self.selected_index=None;self.update_track_list();self.redraw()
    def choose_bank(self,individual):
        if individual and not self._editable():return
        initial=(self.tracks[self.track_index].get("_seq_bank") or self.general_bank) if individual else self.general_bank
        path,_=file_dialogs.get_open_file_name(self,"Cargar SoundFont de pista" if individual else "Cargar SoundFont general",initial,"SoundFont (*.sf2)")
        if not path:return
        try:
            available=sorted(presets(path))
            if not available:raise ValueError("Banco sin presets válidos")
            self.preview_stop()
            if individual:
                self.snapshot();tr=self.tracks[self.track_index];tr["_seq_bank"]=str(Path(path).resolve())
                if tr.get("channels") and track_program(tr) not in {(b,p) for b,p,_ in available}:
                    # New individual bank lacks the former preset. Use a real
                    # preset, preferring the appropriate percussion family.
                    preferred=[(b,p) for b,p,_ in available if (b==128)==(tr["channels"][0]==9)]
                    b,p=preferred[0] if preferred else available[0][:2]
                    set_program(tr,b,p)

            else:
                self.general_bank=str(Path(path).resolve());self.dirty=True
                for tr in self.tracks:
                    if tr.get("channels") and not tr.get("_seq_bank"):self._ensure_bank_preset(tr,available)
            self._edit_revision+=1;self._refresh_seq()
        except (ValueError,OSError) as exc:QMessageBox.warning(self,"SoundFont",str(exc))
    def clear_bank(self):
        if not self._editable():return
        self.preview_stop();self.snapshot();tr=self.tracks[self.track_index]
        tr.pop("_seq_bank",None)
        try:self._ensure_bank_preset(tr,sorted(presets(self.general_bank)))
        except (ValueError,OSError):pass
        self._refresh_seq()
    @staticmethod
    def _ensure_bank_preset(tr,available):
        if not tr.get("channels") or not available:return
        if track_program(tr) in {(b,p) for b,p,_ in available}:return
        preferred=[(b,p) for b,p,_ in available if (b==128)==(tr["channels"][0]==9)]
        set_program(tr,*(preferred[0] if preferred else available[0][:2]))
    def choose_track_instrument(self,i):
        if not self._editable() or not 0<=i<len(self.tracks):return
        tr=self.tracks[i]
        if not tr.get("channels"):return
        bank=tr.get("_seq_bank") or self.general_bank
        try:available=sorted(presets(bank))
        except (OSError,ValueError) as exc:QMessageBox.warning(self,"SoundFont",str(exc));return
        from PySide6.QtWidgets import QLineEdit
        dlg=QDialog(self);dlg.setWindowTitle("Instrumentos · "+tr["name"]);dlg.setSizeGripEnabled(True);dlg.resize(530,520)
        layout=QVBoxLayout(dlg);layout.addWidget(QLabel("Banco: "+Path(bank).name))
        search=QLineEdit();search.setPlaceholderText("Buscar instrumento, banco o programa…");layout.addWidget(search)
        tree=QTreeWidget();tree.setHeaderLabels(["Instrumento","Programa"]);tree.header().setSectionResizeMode(0,QHeaderView.Stretch);layout.addWidget(tree,1)
        current=track_program(tr);groups={};selected=None
        for b,p,name in available:
            if b not in groups:
                group=QTreeWidgetItem(tree,["Banco "+str(b)+(" · Percusión" if b==128 else "")]);group.setData(0,Qt.UserRole,None);groups[b]=group
            item=QTreeWidgetItem(groups[b],[name,f"{p:03}"]);item.setData(0,Qt.UserRole,(b,p))
            if (b,p)==current:selected=item
        if selected:
            selected.parent().setExpanded(True);tree.setCurrentItem(selected);tree.scrollToItem(selected)
        elif groups:
            next(iter(groups.values())).setExpanded(True)
        def filter_items(text):
            needle=text.strip().casefold()
            for b,group in groups.items():
                visible=False
                for j in range(group.childCount()):
                    item=group.child(j);show=needle in f"{b} {item.text(0)} {item.text(1)}".casefold()
                    item.setHidden(not show);visible|=show
                group.setHidden(not visible)
                if needle and visible:group.setExpanded(True)
        search.textChanged.connect(filter_items)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.button(QDialogButtonBox.Ok).setText("Aplicar");buttons.button(QDialogButtonBox.Cancel).setText("Cancelar");layout.addWidget(buttons)
        def apply():
            item=tree.currentItem();value=item.data(0,Qt.UserRole) if item else None
            if value is not None:
                self.preview_stop();self.snapshot();self.track_index=i;set_program(tr,*value);self.redraw();dlg.accept()
        buttons.accepted.connect(apply);buttons.rejected.connect(dlg.reject);tree.itemDoubleClicked.connect(lambda *_:apply())
        dlg.exec()
    def instrument_changed(self,index):
        if not self._editable():return
        value=self.instrument.itemData(index)
        if value:
            self.preview_stop();self.snapshot();set_program(self.tracks[self.track_index],*value);self.redraw()
    def change_channel(self):
        if not self._editable():return
        tr=self.tracks[self.track_index]
        if not tr.get("channels"):return
        channel,ok=QInputDialog.getInt(self,"Canal MIDI","Canal (10 = percusión GM):",tr["channels"][0]+1,1,16)
        if not ok:return
        self.snapshot();ch=channel-1
        tr["channels"]=[ch]
        for n in tr["notes"]:n["channel"]=ch
        tr["other"]=[(t,m.copy(channel=ch) if hasattr(m,"channel") else m) for t,m in tr["other"]]
        self.redraw()
    def set_controller(self,cc,label):
        if not self._editable():return
        tr=self.tracks[self.track_index]
        if not tr.get("channels"):return
        ch=tr["channels"][0]
        old=next((m.value for t,m in tr["other"] if t==0 and m.type=="control_change" and m.control==cc and m.channel==ch),100 if cc==7 else 64)
        value,ok=QInputDialog.getInt(self,label,label+" (0–127):",old,0,127)
        if not ok:return
        self.snapshot()
        tr["other"]=[(t,m) for t,m in tr["other"] if not (t==0 and m.type=="control_change" and m.control==cc and m.channel==ch)]
        tr["other"].insert(0,(0,mido.Message("control_change",channel=ch,control=cc,value=value)))
        self.redraw()
    def quantize_scope(self,all_tracks):
        if not self._editable() or not self.quant_ticks:return
        strength=self.quant_strength.value()/100
        targets=([n for t in self.tracks for n in t["notes"]] if all_tracks else self._target_notes())
        if not targets:return
        self.snapshot()
        for n in targets:
            start=n["start"];delta=round((self.snap_tick(start)-start)*strength)
            n["start"]=max(0,start+delta);n["end"]=max(n["start"]+1,n["end"]+delta)
        self.redraw()
    def quantize_track(self):self.quantize_scope(False)
    def _target_notes(self):
        return [n for i,n in enumerate(self.current_notes) if not self.selected_indices or i in self.selected_indices]
    def transpose_notes(self):
        if not self._editable():return
        amount,ok=QInputDialog.getInt(self,"Transportar","Semitonos:",0,-48,48)
        if ok and amount and self._target_notes():
            self.snapshot()
            for n in self._target_notes():n["pitch"]=max(0,min(127,n["pitch"]+amount))
            self.redraw()
    def shift_notes(self):
        if not self._editable():return
        amount,ok=QInputDialog.getInt(self,"Desplazar notas","Ticks (negativo = antes):",0,-10000000,10000000)
        if ok and amount and self._target_notes():
            self.snapshot()
            for n in self._target_notes():
                d=max(-n["start"],amount);n["start"]+=d;n["end"]+=d
            self.redraw()
    def repeat_region(self):
        if not self._editable() or not self._target_notes():return
        amount,ok=QInputDialog.getInt(self,"Duplicar región","Número de compases de desplazamiento:",1,1,1024)
        if ok:
            self.snapshot();delta=amount*self.measure_ticks()
            notes=[dict(n,start=n["start"]+delta,end=n["end"]+delta) for n in self._target_notes()]
            self.current_notes.extend(notes);self.redraw()
    def events_dialog(self):
        if not self._editable():return
        from sequencer_events import edit_events
        edit_events(self)
    def set_click_volume(self,value):
        self._click_volume=float(value)/100
        if self.live:self.live.audio._click_volume=self._click_volume
        self.click_level_changed.emit(self._click_volume)
    def _set_click_enabled(self,on):
        if self.live:self.live.audio._click_enabled=bool(on)
    def _sync_input_monitor(self):
        if not hasattr(self,"_input_synth") or not hasattr(self,"master") or not self.isVisible() or not self._monitor_port or getattr(self,"_seq_closed",False):return
        i=self._record_track if self._recording else self.armed_track()
        if i is None:i=self.track_index
        if not 0<=i<len(self.tracks) or not self.tracks[i].get("channels"):
            self._input_synth.stop();return
        tr=self.tracks[i];b,p=track_program(tr);bank=tr.get("_seq_bank") or self.general_bank
        volume=tr.get("_seq_volume",DEFAULT_TRACK_VOLUME) if not tr.get("_seq_mute") and (not any(t.get("_seq_solo") for t in self.tracks) or tr.get("_seq_solo")) else 0.
        mix=(tr.get("_seq_record_gain",1.),volume,tr.get("_seq_pan",0.),master_gain(self.master.value()))
        wanted=(str(bank),b,p)
        if self._input_synth.running and (self._input_synth.key[0],*self._input_synth.key[-2:])==wanted:self._input_synth.set_sequencer_mix(*mix);return
        if self._input_error_key==wanted:return
        try:self._input_synth.start(p,bank,bank_number=b);self._input_synth.set_sequencer_mix(*mix);self._input_error_key=None
        except Exception as exc:self._input_error_key=wanted;self.record_status.setText("Monitor MIDI · "+str(exc)+"; revisa el banco SF2 y la salida de audio.")
    def _live_input_callback(self,msg):
        if msg.type in ("active_sensing","clock"):return
        stamp=time.monotonic();self._input_synth.send(msg)
        if self._recording and self._record_paused_at is None:self._input_capture.put((msg,stamp))
        else:self._input_activity=msg
    def _drain_input_capture(self):
        last=self._input_activity;self._input_activity=None
        for _ in range(4096):
            try:msg,stamp=self._input_capture.get_nowait()
            except queue.Empty:break
            self.receive(msg,stamp,False);last=msg
        if last is not None:self.transport_bar.midi_input(last)
    def _close_monitor_input(self):
        port=self._monitor_port;self._monitor_port=None;self._monitor_name=""
        if port:
            try:port.close()
            except (RuntimeError,OSError):pass
    def _connect_monitor_input(self,*_):
        if self._recording or getattr(self,"_seq_closed",False) or not self.isVisible():return
        name=self.in_device.currentText()
        if name==self._monitor_name and self._monitor_port:self._sync_input_monitor();return
        self._close_monitor_input();self._input_error_key=None
        if name:
            try:
                self._monitor_port=mido.open_input(name,callback=self._live_input_callback)
                self._monitor_name=name;self._sync_input_monitor()
            except (RuntimeError,OSError,ValueError) as exc:self.record_status.setText("Entrada MIDI: "+str(exc))
        else:self._input_synth.stop()
    def _global_input_preference_path(self):
        from studio_paths import workspace_root
        return workspace_root(__file__)/"secuenciador_entrada_midi.json"
    def _input_preference_path(self):
        if self._project_root is not None:return self._project_root/"compositor"/"secuenciador"/"entrada_midi.json"
        return self._global_input_preference_path()
    @staticmethod
    def _input_name_from_file(path,key="entrada"):
        try:
            value=json.loads(path.read_text(encoding="utf8")).get(key,"")
            return value if isinstance(value,str) and value else ""
        except (OSError,ValueError,TypeError,AttributeError):return ""
    def _read_input_preference(self):
        local=self._input_name_from_file(self._input_preference_path())
        if local:return local
        global_path=self._global_input_preference_path()
        return self._input_name_from_file(global_path) or self._input_name_from_file(global_path.parent/"director_midi_input.json","input")
    @staticmethod
    def _write_input_preference(dest,name):
        import os
        dest.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=dest.parent,delete=False) as f:
            json.dump({"entrada":name,"explicit":True},f,ensure_ascii=False);staged=Path(f.name)
        try:os.replace(staged,dest)
        finally:staged.unlink(missing_ok=True)
    def _remember_input_selection(self,*_):
        name=self.in_device.currentText()
        if not name:return
        self._preferred_input=name
        for dest in dict.fromkeys((self._global_input_preference_path(),self._input_preference_path())):
            try:
                if self._input_name_from_file(dest)!=name:self._write_input_preference(dest,name)
            except OSError as exc:self.record_status.setText("No se pudo guardar la entrada MIDI: "+str(exc))
    def _poll_inputs(self):
        if self.isVisible() and not self._recording and not getattr(self,"_seq_closed",False):
            pref=self._read_input_preference()
            if pref!=self._preferred_input:self._preferred_input=pref;self._known_inputs=None
            self._refresh_inputs()
    def _offer_preferred_input(self,name):
        if self._input_return_prompt is not None:return
        box=QMessageBox(QMessageBox.Question,"Entrada MIDI recuperada",f"Se ha vuelto a conectar «{name}». ¿Quieres volver a utilizarla o seguir con «{self.in_device.currentText()}»?",parent=self)
        use=box.addButton("Usar entrada guardada",QMessageBox.AcceptRole)
        box.addButton("Mantener entrada actual",QMessageBox.RejectRole);box.setDefaultButton(use)
        self._input_return_prompt=box
        def done(_):
            if box.clickedButton() is use and not self._recording and self.in_device.findText(name)>=0:
                self.in_device.setCurrentText(name);self._remember_input_selection()
            self._input_return_prompt=None;box.deleteLater()
        box.finished.connect(done);box.open()
    def _refresh_inputs(self,*_):
        if self._recording:return
        old=self.in_device.currentText()
        try:names=list(dict.fromkeys(mido.get_input_names()))
        except Exception as exc:self.record_status.setText("Entrada MIDI: "+str(exc));return
        before=self._known_inputs;preferred=self._preferred_input
        if names==before:
            if self.isVisible() and self.in_device.currentText() and not self._monitor_port:self._connect_monitor_input()
            return
        self._known_inputs=names
        returning=before is not None and preferred in names and preferred not in before
        if before is None:target=preferred if preferred in names else (names[0] if names else "")
        else:target=old if old in names else (preferred if preferred in names else (names[0] if names else ""))
        with QSignalBlocker(self.in_device):
            self.in_device.clear();self.in_device.addItems(names)
            if target:self.in_device.setCurrentText(target)
        if old and old not in names:self._close_monitor_input();self._input_synth.stop()
        self._connect_monitor_input()
        # A known preference inherited from another project is persisted only
        # when it is actually available, never when using a temporary substitute.
        if preferred and target==preferred and self._project_root is not None and not self._input_preference_path().is_file():
            try:self._write_input_preference(self._input_preference_path(),preferred)
            except OSError as exc:self.record_status.setText("No se pudo guardar la entrada MIDI: "+str(exc))
        if returning and target!=preferred and self.isVisible():self._offer_preferred_input(preferred)

    def toggle_record(self):
        if self._recording:self.stop_record();return
        if not self.midi:self.new_file()
        if not self._editable():return
        armed=self.armed_track()
        if armed is None:
            self.record_status.setText("Activa R en la pista instrumental donde deseas grabar.");return
        tr=self.tracks[armed]
        if not self.in_device.currentText():
            self.record_status.setText("No hay entrada MIDI disponible");return
        try:
            self.preview_stop()
            origin=getattr(self,"_live_seek_tick",0)
            self._record_track=armed;self._record_pending={};self._record_paused_at=None
            self._record_origin=origin
            now=time.monotonic()
            self._record_click_interval=(60/max(1,self.current_bpm()))*4/self.current_meter()[1]
            self._record_started=now+self.count_in.value()*self.current_meter()[0]*self._record_click_interval
            self._click_next=now;self._click_number=0
            if self.metronome.isChecked() or self.count_in.value():self._prepare_click()
            self._connect_monitor_input()
            if self._monitor_port is None:raise RuntimeError("No se ha abierto la entrada MIDI seleccionada")
            self._recording=True
            self._record_snapshot=False;self._record_note_count=0
            self._record_port=self._monitor_port;self._sync_input_monitor();self._record_playback_gain=self._input_synth.record_gain;self._last_record_refresh=0.
            self.rec.setText("■ REC");self.transport_state.setText("PRECONTEO" if self.count_in.value() else "GRABANDO");self.record_status.setText("GRABANDO · pista "+tr["name"])
            self._record_lock(True)
        except Exception as exc:
            self._recording=False;self.record_status.setText("Error MIDI: "+str(exc));self._connect_monitor_input()
    def _prepare_click(self):
        if self._click_thread is not None:return
        from PySide6.QtCore import QThread
        from piano_roll_recorder import _MetronomeAudio
        import wave
        paths=[]
        for i,hz in enumerate((900,1450)):
            path=Path(self._scratch.name)/f"metronome-{i}.wav"
            samples=bytearray()
            for n in range(3087):
                sec=n/44100
                val=int(11000*math.exp(-sec*65)*min(1,sec*600)*math.sin(math.tau*hz*sec))
                samples.extend(val.to_bytes(2,"little",signed=True))
            with wave.open(str(path),"wb") as f:
                f.setnchannels(1);f.setsampwidth(2);f.setframerate(44100);f.writeframes(samples)
            paths.append(path)
        self._click_thread=QThread(self)
        class VolumeMetronome(_MetronomeAudio):
            from PySide6.QtCore import Slot
            @Slot(float)
            def set_level(worker,value):
                worker.level=value
                for effect,gain in zip(worker.effects,(.44,.70)):effect.setVolume(gain*value)
            @Slot()
            def setup(worker):
                super(VolumeMetronome,worker).setup();worker.set_level(worker.level)
        self._click_audio=VolumeMetronome(paths);self._click_audio.level=self._click_volume
        self._click_audio.moveToThread(self._click_thread)
        self._click_thread.started.connect(self._click_audio.setup)
        self.click_beat.connect(self._click_audio.trigger,Qt.QueuedConnection)
        self.click_level_changed.connect(self._click_audio.set_level,Qt.QueuedConnection)
        self._click_thread.finished.connect(self._click_audio.deleteLater)
        self._click_thread.start()
    def _record_lock(self,on):
        from PySide6.QtGui import QShortcut
        if on:
            self._record_locks=[]
            from PySide6.QtWidgets import QDoubleSpinBox
            for cls in (QPushButton,QComboBox,QSpinBox,QDoubleSpinBox,QCheckBox,QShortcut):
                for widget in self.findChildren(cls):
                    if widget in (self.rec,self.stop_roll,self.pause_roll,self.play_roll):continue
                    if widget.isEnabled():
                        self._record_locks.append(widget);widget.setEnabled(False)
            self.seq_menu.setEnabled(False);self.tracks_list.setEnabled(False);self.view.setInteractive(False)
            if hasattr(self,"arrangement"):
                for i,w in self.arrangement.mix_controls.items():w.setEnabled(i==self._record_track)
            self.document_tabs.setEnabled(False)
        else:
            for widget in getattr(self,"_record_locks",[]):
                try:widget.setEnabled(True)
                except RuntimeError:pass
            self._record_locks=[];self.seq_menu.setEnabled(True);self.tracks_list.setEnabled(True);self.view.setInteractive(True)
            if hasattr(self,"arrangement"):
                for w in self.arrangement.mix_controls.values():w.setEnabled(True)
            self.document_tabs.setEnabled(True)
    def _record_tick(self,when):
        return self.seconds_to_tick(self.tick_to_seconds(self._record_origin)+max(0.,min(when,self._record_paused_at if self._record_paused_at is not None else when)-self._record_started))
    def _record_checkpoint(self):
        if not self._record_snapshot:self.snapshot();self._record_snapshot=True
    def receive(self,msg,when,activity=True):
        if activity and hasattr(self,"transport_bar"):self.transport_bar.midi_input(msg) if msg.type not in ("active_sensing","clock") else None
        if not self._recording or self._record_paused_at is not None or self._record_track is None or when<self._record_started:return
        tr=self.tracks[self._record_track];ch=tr["channels"][0];tick=self._record_tick(when)
        if msg.type=="note_on" and msg.velocity>0:self._record_pending.setdefault((msg.channel,msg.note),[]).append((tick,msg.velocity))
        elif msg.type in ("note_on","note_off"):
            q=self._record_pending.get((msg.channel,msg.note),[])
            if q:
                start,vel=q.pop(0);self._record_checkpoint();tr["notes"].append(dict(start=start,end=max(start+1,tick),pitch=msg.note,velocity=vel,channel=ch))
                if self._record_track==self.track_index and not hasattr(self,"arrangement"):
                    from piano_roll import NoteBox,NOTE_COLOR
                    n=tr["notes"][-1]
                    self.scene.addItem(NoteBox(self,len(tr["notes"])-1,QRectF(
                        self.tick_x(n["start"]),self.pitch_y(n["pitch"])+self.note_offset(),
                        max(2.5,self.delta_x(n["end"]-n["start"])),self.note_height()),NOTE_COLOR))
                self._record_note_count=getattr(self,"_record_note_count",0)+1
                self.record_status.setText(f"GRABANDO · {self._record_note_count} notas")
                if when-getattr(self,"_last_record_refresh",0.)>=.1:self.overview.refresh();self._last_record_refresh=when
        elif msg.type in ("control_change","pitchwheel","aftertouch","polytouch"):
            if msg.type=="control_change" and msg.control in (0,32):return
            self._record_checkpoint();tr["other"].append((tick,msg.copy(channel=ch,time=0)))
    def update_playhead(self):
        self._drain_input_capture()
        if hasattr(self,"arrangement") and hasattr(self,"sequence_meter") and not (self.live and self.live.running):
            now=time.monotonic()
            if now-getattr(self,"_input_meter_time",0.)>=.05:
                self._input_meter_time=now
                levels=self._input_synth.levels if self._input_synth.running else (0.,)*4
                i=self._record_track if self._recording else self.armed_track()
                if i is None:i=self.track_index
                self.sequence_meter.set_levels(*levels)
                self.arrangement.set_track_levels({str(i):self._input_synth.track_levels if self._input_synth.running else (0.,)*4})
        if self._recording and self.midi and (self._playhead is not None or hasattr(self,"arrangement")):
            now=time.monotonic()
            if self._record_paused_at is not None:
                tick=self._record_tick(now);self._live_seek_tick=tick
                if hasattr(self,"arrangement"):self.arrangement.set_position(tick,False)
                self._update_transport_status(round(self.tick_to_seconds(tick)*1000),round(self.tick_to_seconds(max(tick,self.last_tick()))*1000),tick,False)
                return
            interval=getattr(self,"_record_click_interval",.5)
            if self._click_thread is not None and (self.metronome.isChecked() or now<self._record_started):
                if now>=self._click_next:
                    self.click_beat.emit(self._click_number%self.current_meter()[0]==0)
                    self._click_number+=1;self._click_next+=interval
                    if now-self._click_next>interval:self._click_next=now+interval
            if now<self._record_started:
                self.record_status.setText(f"PRECONTEO · {math.ceil((self._record_started-now)/interval)}")
                return
            if self.transport_state.text()!="GRABANDO":self.transport_state.setText("GRABANDO")
            tick=self._record_tick(now);self._live_seek_tick=tick
            if hasattr(self,"arrangement"):
                self.arrangement.set_position(tick,self.follow_cursor.isChecked())
                self._update_transport_status(round(self.tick_to_seconds(tick)*1000),round(self.tick_to_seconds(max(tick,self.last_tick()))*1000),tick,True)
                return
            x=self.tick_x(tick)
            rect=self.scene.sceneRect()
            if x+self.view.viewport().width()*.7>rect.right():
                rect.setWidth(max(rect.width(),x+self.view.viewport().width()*1.6))
                self.scene.setSceneRect(rect);self.view.setSceneRect(rect)
            self._set_visible_playhead(tick)
            if self.follow_cursor.isChecked():self._follow_playhead_smoothly(x)
            self._update_transport_status(round(self.tick_to_seconds(tick)*1000),round(self.tick_to_seconds(max(tick,self.last_tick()))*1000),tick,True)
            return
        if hasattr(self,"arrangement"):
            if not self.midi:return
            live=self.live;active=bool(live and live.running)
            if not active and self._last_transport_playing and not self._manual_stop:
                if self.loop_toggle.isChecked():
                    self._last_transport_playing=False;QTimer.singleShot(0,self.restart_loop);return
                self._live_seek_tick=self.last_tick()
            tick=live.position_tick() if active else getattr(self,"_live_seek_tick",0)
            ms=live.position_ms if active else round(self.tick_to_seconds(tick)*1000)
            playing=active and not live.paused
            stamp=time.monotonic()
            rev=getattr(self,"_edit_revision",0)
            state=(tick,playing,rev)
            if not playing and state==getattr(self,"_seq_last_ui_state",None):return
            self._seq_last_ui_state=state
            if getattr(self,"_seq_duration_rev",None)!=rev:
                self._seq_duration_rev=rev;self._seq_duration_ms=round(self.tick_to_seconds(self.last_tick())*1000)
            duration=self._seq_duration_ms
            if hasattr(self,"sequence_meter") and (not playing or stamp-getattr(self,"_seq_meter_time",0)>=.05):
                self._seq_meter_time=stamp
                if playing:
                    sample,peaks=live.audio.consume_master()
                    self.sequence_meter.set_levels(*sample,peak_window=peaks)
                    self.arrangement.set_track_levels(live.audio.consume_tracks())
                elif not self._input_synth.running:self.sequence_meter.reset();self.arrangement.set_track_levels({})
            self.arrangement.set_position(tick,playing and self.follow_cursor.isChecked())
            self._update_transport_status(ms,duration,tick,playing)
            # The sample/MIDI clock owns the exclusive loop boundary.
            return
        super().update_playhead()
    def stop_record(self):
        if not self._recording:return
        self._drain_input_capture()
        tick=self._record_tick(time.monotonic())
        self._recording=False;self._manual_stop=True
        self._record_port=None
        tr=self.tracks[self._record_track];self._finish_record_notes(tick)
        if self._record_note_count:tr["_seq_record_gain"]=self._record_playback_gain
        self._live_seek_tick=tick;self._record_paused_at=None;self._last_transport_playing=False;self._seq_last_ui_state=None
        self._record_track=None;self.rec.setText("● REC");self.transport_state.setText("DETENIDO")
        self._record_lock(False);self._connect_monitor_input()
        self._edit_revision+=1;tr["notes"].sort(key=lambda n:(n["start"],n["pitch"]));self.record_status.setText("Toma incorporada a la pista · guarda el MIDI cuando apruebes")
        self.redraw();self.update_playhead()
    def save_current(self):return self.save_as()
    def save_as(self):
        if not self.midi:return
        if self._recording:self.stop_record()
        base=self.current_path.parent if self.current_path else Path(getattr(self.owner.main,"project_dir",None) or Path.home())
        name=Path(self._session_display_name or (self.current_path.name if self.current_path else "Secuencia.mid")).stem+"_editado.mid"
        path,_=file_dialogs.get_save_file_name(self,"Guardar MIDI multipista",str(base/name),"MIDI (*.mid)")
        if not path:return
        dest=Path(path)
        if dest.suffix.lower() not in (".mid",".midi"):dest=dest.with_suffix(".mid")
        if self.current_path and dest.resolve()==self.current_path.resolve():
            QMessageBox.warning(self,"Edición no destructiva","Elige otro nombre: el archivo original no se modifica.");return
        try:
            self.write_document(dest)
            self.dirty=False;self._session_display_name=dest.name;self.file_label.setText(dest.name);self.stats.setText("Guardado: "+str(dest));self._refresh_document_tabs();return True
        except (OSError,ValueError) as exc:QMessageBox.warning(self,"Guardar MIDI",str(exc));return False
    def send_midi(self,to_arrangement=False):
        """Publish a new snapshot of all edited MIDI tracks, never the original."""
        if self._recording:self.stop_record()
        if not self.midi or not any(t.get("notes") for t in self.tracks):
            self.record_status.setText("No hay notas MIDI para enviar.")
            return None
        active=getattr(self.owner.main,"project_dir",None)
        if not active:
            QMessageBox.warning(self,"Enviar MIDI","Crea o abre primero un proyecto.")
            return None
        project=Path(active).resolve()
        if (self._project_root is not None and self._project_root!=project) or getattr(self.owner,"project_key",None)!=str(project):
            QMessageBox.warning(self,"Enviar MIDI","La secuencia no pertenece al proyecto activo.")
            return None
        from project_layout import module_dir
        from compositor_session import probe
        import re
        name=Path(self._session_display_name or (self.current_path.name if self.current_path else "Secuencia.mid")).stem
        name=re.sub(r'[^\w .-]',"_",name).strip(" .")[:100] or "Secuencia"
        try:
            if to_arrangement:
                # The compositor owns an independent materialized MIDI copy.
                # Like its usual import, this is one clip containing every MIDI track.
                with tempfile.TemporaryDirectory(prefix="envio_",dir=self._scratch.name) as staging:
                    dest=Path(staging)/(name+"_editado.mid")
                    self.write_document(dest)
                    beat=max(0.,float(self.owner.playhead_beat))
                    _,clip_id=self.owner.session.add(dest,at_beat=beat)
                self.owner._set_after_edit([clip_id])
                self.owner.status.setText("MIDI enviado al arreglo · "+name)
                self.record_status.setText("Enviado al editor del compositor · "+name)
                return clip_id
            folder=module_dir(project,"resultados")
            if not folder.resolve().is_relative_to(project) or folder.is_symlink():
                raise ValueError("La carpeta de resultados está fuera del proyecto.")
            folder.mkdir(parents=True,exist_ok=True)
            dest=folder/(name+"_editado.mid");version=2
            while dest.exists() or dest.is_symlink() or Path(str(dest)+".stemmidi.json").exists():
                dest=folder/(f"{name}_editado_{version:02d}.mid");version+=1
            self.write_document(dest);probe(dest)
            if self.owner.filter.text().strip().casefold() not in dest.name.casefold():
                self.owner.filter.clear()
            self.owner.refresh_catalog(True)
            for i in range(self.owner.files.count()):
                item=self.owner.files.item(i)
                if Path(item.data(Qt.UserRole)).resolve()==dest.resolve():
                    self.owner.files.setCurrentItem(item);self.owner.files.scrollToItem(item);break
            self.owner.status.setText("MIDI enviado a Archivos y resultados · "+dest.name)
            self.record_status.setText("Enviado a Archivos y resultados · "+dest.name)
            return dest
        except (OSError,ValueError,RuntimeError) as exc:
            QMessageBox.warning(self,"Enviar MIDI",str(exc));return None

    def write_document(self,dest,state=None):
        import os
        dest=Path(dest);side=Path(str(dest)+".stemmidi.json")
        fields=self._document_state()["fields"] if state is None else state["fields"]
        midi,tracks=fields["midi"],fields["tracks"]
        current=fields["current_path"]
        config={"record_gain_v2":True,"name":fields["_session_display_name"] or (current.name if current else "MIDI nuevo"),"general":fields["general_bank"],"tracks":[{"bank":t.get("_seq_bank"),"mute":bool(t.get("_seq_mute")),"solo":bool(t.get("_seq_solo")),"volume":float(t.get("_seq_volume",DEFAULT_TRACK_VOLUME)),"pan":float(t.get("_seq_pan",0.)),"record_gain":valid_gain(t.get("_seq_record_gain",1.)),"segments":[[n[k] for k in ("start","end","pitch","velocity","channel")]+[n.get("_seq_segment")] for n in t["notes"]]} for t in tracks]}
        with tempfile.TemporaryDirectory(prefix=".secuencia_",dir=dest.parent) as stage:
            pair=Path(stage)
            midi_path=pair/"sequence.mid";sf_path=pair/"banks.json"
            export_file(midi,tracks,midi_path);mido.MidiFile(str(midi_path))
            sf_path.write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding="utf8")
            os.replace(midi_path,dest);os.replace(sf_path,side)
    def _session_file(self):
        if self._project_root is None:return None
        return self._project_root/"compositor"/"secuenciador"/"secuencia.mid"
    def recover_project_sequence(self):
        path=self._session_file()
        if path is None:return False
        manifest=path.parent/"pestanas.json"
        try:
            if manifest.is_file():
                data=json.loads(manifest.read_text(encoding="utf8"))
                ids=data["documents"];active=data["active"]
                if not ids or len(set(ids))!=len(ids) or active not in ids or any(type(k) is not int or k<1 for k in ids):raise ValueError("Índice de pestañas inválido")
                states={}
                for number in ids:
                    f=path.parent/"pestanas"/f"{number}.mid"
                    if not f.is_file():raise ValueError("Falta una pestaña guardada")
                    cfg=json.loads(Path(str(f)+".stemmidi.json").read_text(encoding="utf8"))
                    self.dirty=False
                    if not self.open_midi(f):raise ValueError("No se pudo abrir una pestaña MIDI")
                    name=str(cfg.get("name") or f.name)
                    self._session_display_name=name;self.file_label.setText(name);self.file_label.setToolTip(name)
                    states[number]=copy.deepcopy(self._document_state())
                self._documents=states;self._document_number=active
                self._next_document_number=max(max(ids)+1,int(data.get("next",1)))
                self._restore_document(states[active]);self._documents[active]=None;self._refresh_document_tabs()
                return True
            if not path.is_file():return False
            cfg=json.loads(Path(str(path)+".stemmidi.json").read_text(encoding="utf8"))
            name=str(cfg.get("name") or path.name)
            if not self.open_midi(path):return False
            self._session_display_name=name;self.file_label.setText(name);self.file_label.setToolTip(name)
            self.dirty=False;self._refresh_document_tabs();return True
        except (OSError,ValueError,TypeError,KeyError) as exc:
            self.record_status.setText("No se pudo recuperar la secuencia: "+str(exc));return False
    def write_project_documents(self,path):
        """Persist all open MIDI tabs, plus the compatible active sequence."""
        import os
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        states=dict(self._documents);states[self._document_number]=self._document_state()
        states={k:v for k,v in states.items() if v and v["fields"]["midi"] is not None}
        if not states:return False
        folder=path.parent/"pestanas";folder.mkdir(exist_ok=True)
        manifest=path.parent/"pestanas.json"
        for number,state in states.items():
            self.write_document(folder/f"{number}.mid",state)
        self.write_document(path,states[self._document_number])
        old=[]
        if manifest.is_file():
            try:old=json.loads(manifest.read_text(encoding="utf8")).get("documents",[])
            except (OSError,ValueError):pass
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=path.parent,delete=False) as f:
            json.dump(dict(documents=list(states),active=self._document_number,next=self._next_document_number),f)
            staged=Path(f.name)
        os.replace(staged,manifest)
        for number in old:
            if type(number) is int and number not in states:
                f=folder/f"{number}.mid"
                f.unlink(missing_ok=True);Path(str(f)+".stemmidi.json").unlink(missing_ok=True)
        return True
    def persist_project_sequence(self):
        active=getattr(self.owner.main,"project_dir",None)
        if self._project_root is None and active:
            self._project_root=Path(active).resolve()
            if self._preferred_input and not self._input_preference_path().is_file():self._write_input_preference(self._input_preference_path(),self._preferred_input)
        path=self._session_file()
        if path is None or not self.midi or self._switching_project or getattr(self,"_seq_closed",False):return False
        if not active or Path(active).resolve()!=self._project_root:return False
        if self._recording:self.stop_record()
        if not self._project_root.is_dir():raise OSError("La carpeta del proyecto no existe")
        if not self.write_project_documents(path):return False
        self.dirty=False
        for state in self._documents.values():
            if state:state["fields"]["dirty"]=False
        return True
    def close_for_project_switch(self):
        # Save/Discard already decided by the project-level transaction.
        self._switching_project=True;self.dirty=False;self.close()
    def closeEvent(self,event):
        if self._recording:self.stop_record()
        if not self._switching_project and self._project_root is not None:
            try:self.persist_project_sequence()
            except (OSError,ValueError) as exc:
                QMessageBox.warning(self,"Guardar secuencia",str(exc));event.ignore();return
        elif not self._switching_project and self.has_dirty_documents():
            if QMessageBox.question(self,"Pestañas MIDI sin guardar","¿Cerrar todas las pestañas MIDI sin guardar los cambios?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:event.ignore();return
        self.hide();self._restore_native_menu();self._shutdown();event.accept()
    def _shutdown(self):
        if getattr(self,"_seq_closed",False):return
        self._seq_closed=True
        if hasattr(self,"_input_poll"):self._input_poll.stop()
        if getattr(self,"_input_return_prompt",None):self._input_return_prompt.reject()
        self._close_monitor_input();self._input_synth.stop()
        if hasattr(self,"transport_bar"):self.transport_bar._timer.stop()
        self.preview_stop();self.live.audio.close();self.preview.cleanup()
        self._cursor_timer.stop()
        if self._click_thread is not None and self._click_thread.isRunning():
            from PySide6.QtCore import QMetaObject
            QMetaObject.invokeMethod(self._click_audio,"shutdown",Qt.BlockingQueuedConnection)
            self._click_thread.quit();self._click_thread.wait()
        self._scratch.cleanup()

