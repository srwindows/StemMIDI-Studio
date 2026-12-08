"""Real-time multitrack FluidSynth, sample-clock scheduling and isolated lane PCM."""
from __future__ import annotations
import bisect, ctypes as C, math, threading, time, queue
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import mido
import numpy as np
import sounddevice as sd
from PySide6.QtCore import QObject,Signal,Qt
from midi_live_synth import LiveMidiSynth
from compositor_realtime import SR,_levels
from sequencer_record_level import PLAYBACK_SYNTH_GAIN,valid_gain,limiter,apply_lane,master_gain,DEFAULT_TRACK_VOLUME

P=C.POINTER(C.c_float)
TYPES={"note_on","note_off","control_change","program_change","pitchwheel","aftertouch","polytouch"}

class MidiOutput:
    """Opt-in hardware output. Never send from the real-time audio callback."""
    def __init__(self):
        self.name="";self.port=None;self.count=0;self.error="";self._lock=threading.RLock()
        self._q=queue.Queue();self._worker=None;self._generation=0
    def select(self,name):
        self.close();self.name=name or ""
        if not self.name:return
        try:self.port=mido.open_output(self.name)
        except Exception:
            self.name="";raise
        self._q=queue.Queue()
        self._worker=threading.Thread(target=self._run,args=(self._q,),daemon=True,name="StemMIDI-MIDI-OUT")
        self._worker.start()
    def _run(self,q):
        while True:
            item=q.get()
            if item is None:return
            gen,msg=item
            with self._lock:
                if gen!=self._generation or self.port is None:continue
                try:self.port.send(msg);self.count+=1
                except Exception as exc:self.error=str(exc)
    def send(self,msg):
        if self.port is not None:self._q.put_nowait((self._generation,msg.copy(time=0)))
    def panic(self):
        if self.port is None:return
        with self._lock:
            self._generation+=1
            for ch in range(16):
                for ctl in (64,120,123):
                    try:self.port.send(mido.Message("control_change",channel=ch,control=ctl,value=0))
                    except Exception as exc:self.error=str(exc)
    def close(self):
        self.panic()
        with self._lock:
            if self.port:
                try:self.port.close()
                except Exception:pass
            self.port=None
        if self._worker:
            self._q.put_nowait(None);self._worker.join(timeout=.4);self._worker=None
        self.name=""

class NativeLanes:
    """One SF2 copy per bank. One native dry/effect stereo group per track."""
    def __init__(self,fonts,groups):
        self.lib=lib=LiveMidiSynth._api();self.settings=None;self.synth=None
        self.groups=groups;self.fonts={}
        lib.fluid_synth_process.argtypes=[C.c_void_p,C.c_int,C.c_int,C.POINTER(P),C.c_int,C.POINTER(P)]
        lib.fluid_synth_process.restype=C.c_int
        lib.fluid_synth_system_reset.argtypes=[C.c_void_p];lib.fluid_synth_system_reset.restype=C.c_int
        try:
            self.settings=st=lib.new_fluid_settings()
            for name,value in (("synth.midi-channels",groups),("synth.audio-channels",groups),
                ("synth.audio-groups",groups),("synth.effects-groups",groups),("synth.polyphony",512)):
                lib.fluid_settings_setint(st,name.encode(),value)
            lib.fluid_settings_setnum(st,b"synth.sample-rate",float(SR))
            lib.fluid_settings_setnum(st,b"synth.gain",PLAYBACK_SYNTH_GAIN)
            self.synth=lib.new_fluid_synth(st)
            if not self.synth:raise RuntimeError("No se pudo iniciar FluidSynth")
            for count,name in ((groups,"fluid_synth_count_audio_groups"),(groups,"fluid_synth_count_audio_channels"),(groups,"fluid_synth_count_effects_groups")):
                fn=getattr(lib,name);fn.argtypes=[C.c_void_p];fn.restype=C.c_int
                if fn(self.synth)!=count:raise RuntimeError("Número de grupos de audio no soportado")
            for font in fonts:
                sfid=lib.fluid_synth_sfload(self.synth,str(font).encode(),0)
                if sfid<0:raise RuntimeError("No se pudo cargar "+str(font))
                self.fonts[font]=sfid
            self.dry=np.empty((groups*2,1024),np.float32)
            self.fx=np.empty((groups*4,1024),np.float32)
            self.dryp=(P*(groups*2))(*[row.ctypes.data_as(P) for row in self.dry])
            self.fxp=(P*(groups*4))(*[row.ctypes.data_as(P) for row in self.fx])
        except Exception:
            self.close();raise
    def close(self):
        if self.synth:self.lib.delete_fluid_synth(self.synth);self.synth=None
        if self.settings:self.lib.delete_fluid_settings(self.settings);self.settings=None
    def reset(self):
        self.lib.fluid_synth_system_reset(self.synth)
    def render(self,n):
        self.dry[:,:n].fill(0);self.fx[:,:n].fill(0)
        self.lib.fluid_synth_process(self.synth,n,len(self.fxp),self.fxp,len(self.dryp),self.dryp)
        # The four effect channels per group are reverb L/R, chorus L/R.
        dry=self.dry[:,:n].reshape(self.groups,2,n)
        fx=self.fx[:,:n].reshape(self.groups,2,2,n)
        return dry+fx.sum(axis=1)

class LiveSequencerAudio(QObject):
    error=Signal(str);started=Signal();finished=Signal();_prepared=Signal(object,object)
    def __init__(self,parent=None):
        super().__init__(parent)
        self._lock=threading.RLock();self._meter_lock=threading.RLock();self._stream=None;self._pcm_queue=queue.Queue(maxsize=3);self._producer=None;self._buffered=False;self._generation=0;self._audible_frame=0;self._waiting=False;self._playing=False;self._paused=False
        self._sample_rate=SR;self._disk_read_seconds=0.;self._underruns=0;self._clip_count=0
        self._frame=0;self._end_frame=0;self._master_volume=1.;self._last_meters={};self._peak_window=[0.,0.];self._track_peaks={}
        self._pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="StemMIDI-SF2")
        self._native=None;self._native_key=None;self._pending=None;self._requested=None;self._closed=False
        self._timeline_valid=False;self._loop_frames=None;self._events=[];self._frames=[];self._index=0;self._lanes=[];self._mix={};self._record_gains={};self._record_limiters={};self._record_master_limiter=None;self._click_frames=[];self._click_data=[];self._click_enabled=False;self._click_volume=.5
        self.output=MidiOutput();self._internal_count=0;self.external_only=False;self._midi_clock=None;self._prepared.connect(self._prepared_ready,Qt.QueuedConnection)
    @property
    def active(self):return self._waiting or self._playing
    @property
    def paused(self):return self._paused
    @property
    def underruns(self):return self._underruns
    @property
    def clip_count(self):return self._clip_count
    def position(self):return self._audible_frame/SR
    def levels(self):
        with self._meter_lock:return dict(self._last_meters)
    def consume_tracks(self):
        with self._meter_lock:
            out={k:(*v[:2],*v[2:],*self._track_peaks.get(k,v[2:])) for k,v in self._last_meters.items() if k!="__master__"}
            self._track_peaks={}
            return out
    def consume_master(self):
        with self._meter_lock:
            values=self._last_meters.get("__master__",(0.,0.,0.,0.));peaks=tuple(self._peak_window);self._peak_window=[0.,0.]
            return values,peaks
    def set_master_volume(self,value):
        with self._meter_lock:
            self._master_volume=max(0.,min(1.,float(value)))
            if not value:self._peak_window=[0.,0.];self._last_meters["__master__"]=(0.,0.,0.,0.)
        if self.external_only and self._playing and not self._paused:
            with self._lock:
                for lane in self._external_unique:self._external_mix(lane)
    def _key(self,e):
        tracks=[t for t in e.tracks if t.get("channels")]
        fonts=tuple(sorted({str(Path(t.get("_seq_bank") or e.general_bank).resolve()) for t in tracks} or {str(Path(e.general_bank).resolve())}))
        groups=max(16,math.ceil(len(tracks)/16)*16)
        return fonts,groups
    def prepare(self,e):
        if self._closed or self.active:return
        self._timeline_valid=False
        if e.midi:
            self._timeline(e)
            self._timeline_valid=True
        if self.external_only:return
        key=self._key(e)
        if self._native_key==key or self._pending==key:return
        self._pending=key
        def work():
            begin=time.perf_counter()
            try:result=NativeLanes(*key)
            except Exception as exc:result=exc
            self._disk_read_seconds+=time.perf_counter()-begin
            if self._closed:
                if isinstance(result,NativeLanes):result.close()
            else:self._prepared.emit(key,result)
        self._pool.submit(work)
    def _prepared_ready(self,key,result):
        if self._closed or self._pending!=key:
            if isinstance(result,NativeLanes):result.close()
            return
        self._pending=None
        if isinstance(result,Exception):
            if self._waiting:self._waiting=False;self.error.emit(str(result))
            return
        if self._native:self._native.close()
        self._native=result;self._native_key=key
        if self._waiting and self._requested:
            editor,tick=self._requested
            if self._key(editor)!=key:
                self._waiting=False;self.prepare(editor);self._waiting=True;return
            self._begin(editor,tick)
    def _timeline(self,e):
        from compositor_midi_editor import track_program
        self._lanes=[];events=[]
        for i,tr in enumerate(e.tracks):
            if not tr.get("channels"):continue
            ch=tr["channels"][0];lane=len(self._lanes)
            bank,program=track_program(tr);font=str(Path(tr.get("_seq_bank") or e.general_bank).resolve())
            self._lanes.append((str(i),ch,font,bank,program))
            for tick,msg in tr["other"]:
                if msg.type in TYPES:events.append((max(0,int(tick)),1 if msg.type!="note_on" else 2,lane,msg.copy(time=0)))
            for n in tr["notes"]:
                events.append((int(n["start"]),2,lane,mido.Message("note_on",channel=ch,note=n["pitch"],velocity=n["velocity"])))
                events.append((int(n["end"]),0,lane,mido.Message("note_off",channel=ch,note=n["pitch"])))
        events.sort(key=lambda x:(x[0],x[1]))
        # Convert all ticks in one pass through tempo events instead of repeatedly scanning the map.
        tempo=e._tempo_events();j=0;last=0;seconds=0.;micro=500000;self._events=[]
        for tick,_,lane,msg in events:
            while j<len(tempo) and tempo[j][0]<=tick:
                at,v=tempo[j];seconds+=(at-last)*micro/(1e6*e.ticks_per_beat);last=at;micro=v;j+=1
            frame=round((seconds+(tick-last)*micro/(1e6*e.ticks_per_beat))*SR/64)*64
            self._events.append((frame,lane,msg))
        self._frames=[v[0] for v in self._events]
        self._end_frame=round(e.tick_to_seconds(e.last_tick())*SR)+round(.15*SR)
        self._master_volume=master_gain(e.master.value())
        self.update_mix(e);self.prepare_clicks(e)
    def prepare_clicks(self,e):
        self._click_enabled=e.metronome.isChecked();self._click_volume=e._click_volume
        self._click_frames=[];self._click_accents=[];tick=0
        # Build the maps once, rather than re-scanning every MIDI event at every pulse.
        end=e.last_tick();tpb=e.ticks_per_beat
        signatures={0:(4,4)}
        for tr in e.tracks:
            for at,msg in tr["other"]:
                if msg.type=="time_signature":signatures[int(at)]=(msg.numerator,msg.denominator)
        tempos=e._tempo_events();tempo_i=0;last=0;seconds=0.;micro=500000
        meters=sorted(signatures.items())
        for i,(origin,(n,d)) in enumerate(meters):
            limit=meters[i+1][0] if i+1<len(meters) else end+1
            unit=max(1,round(tpb*4/d))
            for pulse,tick in enumerate(range(origin,min(limit,end+1),unit)):
                while tempo_i<len(tempos) and tempos[tempo_i][0]<=tick:
                    at,v=tempos[tempo_i];seconds+=(at-last)*micro/(1e6*tpb);last=at;micro=v;tempo_i+=1
                self._click_frames.append(round((seconds+(tick-last)*micro/(1e6*tpb))*SR))
                self._click_accents.append(pulse%n==0)
        sec=np.arange(round(.06*SR))/SR
        self._click_data=[(gain*np.exp(-sec*65)*np.minimum(1,sec*600)*np.sin(math.tau*hz*sec)).astype(np.float32) for hz,gain in ((900,.24),(1450,.38))]
    def _mix_monitor_click(self,out,frame):
        if not self._click_enabled or self._click_volume<=0 or not self._click_data:return
        length=len(self._click_data[0]);end=frame+len(out)
        for idx in range(bisect.bisect_right(self._click_frames,frame-length),bisect.bisect_left(self._click_frames,end)):
            at=self._click_frames[idx];a=max(frame,at);b=min(end,at+length)
            if b>a:out[a-frame:b-frame]+=self._click_data[int(self._click_accents[idx])][a-at:b-at,None]*self._click_volume
    def update_mix(self,e):
        with self._lock:
            old=self._mix
            self._record_gains={str(i):valid_gain(t.get("_seq_record_gain",1.)) for i,t in enumerate(e.tracks) if t.get("channels") and valid_gain(t.get("_seq_record_gain",1.))>1.}
            if self._playing and not self.external_only:
                existing=self._record_limiters
                self._record_limiters={ident:existing.get(ident) or limiter(SR) for ident in self._record_gains}
                self._record_master_limiter=(self._record_master_limiter or limiter(SR)) if self._record_limiters else None
            solo=any(t.get("_seq_solo") for t in e.tracks)
            self._mix={str(i):(0. if t.get("_seq_mute") or (solo and not t.get("_seq_solo")) else float(t.get("_seq_volume",DEFAULT_TRACK_VOLUME)),
                float(t.get("_seq_pan",0.))) for i,t in enumerate(e.tracks)}
            if self._playing and not self._paused and self.output.port:
                for lane in self._external_unique:
                    ident=self._lanes[lane][0]
                    if old.get(ident)!=self._mix.get(ident):self._external_mix(lane)
    def _loop_bounds(self,e):
        if not e.midi or not e.loop_toggle.isChecked():return None
        left=round(e.tick_to_seconds(e.loop_start_tick)*SR/64)*64
        right=round(e.tick_to_seconds(e.loop_end_tick)*SR/64)*64
        return (left,max(left+64,right))
    def configure_loop(self,e):
        bounds=self._loop_bounds(e)
        with self._lock:
            if bounds==self._loop_frames:return
            self._loop_frames=bounds
            if self._playing:
                pos=self._audible_frame
                if bounds and not bounds[0]<=pos<bounds[1]:pos=bounds[0]
                self._restore(pos,external=not self._paused)
                if self.external_only:self._clock_origin=time.monotonic()-pos/SR
    def start_editor(self,e,tick):
        self._requested=(e,tick)
        if self.external_only:
            if not self.output.port:self.error.emit("Selecciona una salida MIDI externa disponible");return False
            return self._begin(e,tick)
        if self._native_key!=self._key(e):
            self.prepare(e);self._waiting=True;return True
        return self._begin(e,tick)
    def _begin(self,e,tick):
        try:
            if not self._timeline_valid:self._timeline(e);self._timeline_valid=True
            self.update_mix(e);self._master_volume=master_gain(e.master.value())
            self._record_limiters={ident:limiter(SR) for ident in self._record_gains} if not self.external_only else {}
            self._record_master_limiter=limiter(SR) if self._record_limiters else None
            self._click_enabled=e.metronome.isChecked();self._click_volume=e._click_volume
            self._underruns=0;self._clip_count=0;self._peak_window=[0.,0.];self._track_peaks={};self._last_meters={}
            self._internal_count=0;self._loop_frames=self._loop_bounds(e)
            frame=round(e.tick_to_seconds(tick)*SR)
            if self._loop_frames and (tick==e.loop_start_tick or not self._loop_frames[0]<=frame<self._loop_frames[1]):frame=self._loop_frames[0]
            self._restore(frame)
            self._paused=False;self._waiting=False;self._playing=True
            self._buffered=self.output.port is None
            if self.external_only:
                self._clock_origin=time.monotonic()-self._frame/SR
                self._midi_clock=threading.Thread(target=self._run_external,name="StemMIDI-MIDI-clock",daemon=True);self._midi_clock.start()
                self.started.emit();return True
            if self._buffered:
                # Native synthesis is ahead of the real-time device callback;
                # the callback only performs the current mixer/master and meters.
                for _ in range(2):
                    if (self._loop_frames or self._frame<self._end_frame):self._pcm_queue.put_nowait((self._generation,*self._render_pcm(2048)))
                self._producer=threading.Thread(target=self._produce,name="StemMIDI-PCM",daemon=True)
                self._producer.start()
            self._stream=sd.OutputStream(samplerate=SR,channels=2,dtype="float32",blocksize=2048,latency="low",callback=self._callback)
            self._stream.start();self.started.emit();return True
        except Exception as exc:
            self.stop();self.error.emit(str(exc));return False
    def _select_program(self,lane):
        _,_,font,_,_=self._lanes[lane];bank=(self._msb[lane]*128+self._lsb[lane])
        lib=self._native.lib;s=self._native.synth
        result=lib.fluid_synth_program_select(s,lane,self._native.fonts[font],bank,self._program[lane])
        if result!=0:lib.fluid_synth_program_select(s,lane,self._native.fonts[font],0,self._program[lane])
    def _dispatch(self,lane,msg,hardware=True):
        if self.external_only:
            if hardware and self.output.port:self._send_external(lane,msg)
            return
        native=self._native;s=native.synth;lib=native.lib
        if msg.type=="note_on" and msg.velocity:lib.fluid_synth_noteon(s,lane,msg.note,msg.velocity)
        elif msg.type in ("note_on","note_off"):lib.fluid_synth_noteoff(s,lane,msg.note)
        elif msg.type=="program_change":self._program[lane]=msg.program;self._select_program(lane)
        elif msg.type=="control_change":
            if msg.control==0:self._msb[lane]=msg.value
            elif msg.control==32:self._lsb[lane]=msg.value
            lib.fluid_synth_cc(s,lane,msg.control,msg.value)
        elif msg.type=="pitchwheel":lib.fluid_synth_pitch_bend(s,lane,msg.pitch+8192)
        elif msg.type=="aftertouch" and hasattr(lib,"fluid_synth_channel_pressure"):lib.fluid_synth_channel_pressure(s,lane,msg.value)
        elif msg.type=="polytouch" and hasattr(lib,"fluid_synth_key_pressure"):lib.fluid_synth_key_pressure(s,lane,msg.note,msg.value)
        if hardware:
            self._internal_count+=1
            if self.output.port:self._send_external(lane,msg)
    def _send_external(self,lane,msg):
        # Shared physical MIDI channels cannot have independent CC7/CC10.
        if msg.type=="control_change" and lane in self._external_unique:
            if msg.control==7:self._ext_vol[lane]=msg.value
            elif msg.control==10:self._ext_pan[lane]=msg.value
            if msg.control in (7,10):
                gain,pan=self._mix.get(self._lanes[lane][0],(1.,0.))
                value=round(self._ext_vol[lane]*gain*(self._master_volume if self.external_only else 1.)) if msg.control==7 else self._ext_pan[lane]+round(pan*63)
                msg=msg.copy(value=max(0,min(127,value)))
        self.output.send(msg)
    def _external_mix(self,lane):
        ch=self._lanes[lane][1]
        for cc,value in ((7,self._ext_vol[lane]),(10,self._ext_pan[lane])):
            self._send_external(lane,mido.Message("control_change",channel=ch,control=cc,value=value))
    def _restore(self,frame,external=True,invalidate=True):
        self.output.panic()
        if not self.external_only:self._native.reset()
        self._frame=max(0,frame)
        if invalidate:
            self._audible_frame=self._frame;self._generation+=1
            while True:
                try:self._pcm_queue.get_nowait()
                except queue.Empty:break
        self._msb=[bank//128 for _,_,_,bank,_ in self._lanes];self._lsb=[bank%128 for _,_,_,bank,_ in self._lanes];self._program=[p for *_,p in self._lanes]
        channels=[ch for _,ch,*_ in self._lanes]
        self._external_unique={i for i,ch in enumerate(channels) if channels.count(ch)==1}
        self._ext_vol=[100]*len(channels);self._ext_pan=[64]*len(channels)
        for lane,(_,ch,font,bank,prg) in enumerate(self._lanes):
            if not self.external_only:self._select_program(lane)
            if external and self.output.port:
                for msg in (mido.Message("control_change",channel=ch,control=0,value=bank//128),mido.Message("control_change",channel=ch,control=32,value=bank%128),mido.Message("program_change",channel=ch,program=prg)):self.output.send(msg)
                if lane in self._external_unique:self._external_mix(lane)
        self._index=bisect.bisect_left(self._frames,frame);active={};sustained={};pedal={}
        for _,lane,msg in self._events[:self._index]:
            key=(lane,getattr(msg,"note",-1))
            if msg.type=="note_on" and msg.velocity:active[key]=msg;sustained.pop(key,None)
            elif msg.type in ("note_off","note_on"):
                old=active.pop(key,None)
                if old and pedal.get(lane):sustained[key]=old
            else:
                if msg.type=="control_change" and msg.control==64:
                    pedal[lane]=msg.value>=64
                    if not pedal[lane]:sustained={k:v for k,v in sustained.items() if k[0]!=lane}
                if msg.type=="control_change" and msg.control in (120,123):active={k:v for k,v in active.items() if k[0]!=lane};sustained={k:v for k,v in sustained.items() if k[0]!=lane}
                self._dispatch(lane,msg,hardware=external)
        for (lane,n),msg in active.items():self._dispatch(lane,msg,hardware=external)
        for (lane,n),msg in sustained.items():
            self._dispatch(lane,msg,hardware=external);self._dispatch(lane,mido.Message("note_off",channel=msg.channel,note=n),hardware=external)
    def _run_external(self):
        # Independent monotonic MIDI clock: no SoundFont, no audio device, no PCM.
        try:
            while self._playing:
                with self._lock:
                    if not self._playing:break
                    if not self._paused:
                        bounds=self._loop_frames;limit=bounds[1] if bounds else self._end_frame
                        frame=min(limit,max(self._frame,round((time.monotonic()-self._clock_origin)*SR)))
                        while self._index<len(self._events) and self._events[self._index][0]<=frame and (not bounds or self._events[self._index][0]<limit):
                            _,lane,msg=self._events[self._index];self._dispatch(lane,msg);self._index+=1
                        self._frame=self._audible_frame=frame
                        if frame>=limit:
                            if bounds:
                                self._restore(bounds[0]);self._clock_origin+=(limit-bounds[0])/SR
                            else:self._playing=False;self.finished.emit();break
                time.sleep(.0015)
        except Exception as exc:self._playing=False;self.error.emit(str(exc))
    def _render_pcm(self,frames):
        nlanes=len(self._lanes);pcm=np.zeros((nlanes,2,frames),np.float32)
        start=self._frame;pos=start;written=0;spans=[];bounds=self._loop_frames
        while written<frames:
            if bounds and pos>=bounds[1]:
                self._restore(bounds[0],invalidate=False);pos=bounds[0]
            while self._index<len(self._events) and self._events[self._index][0]<=pos:
                if bounds and self._events[self._index][0]>=bounds[1]:break
                _,lane,msg=self._events[self._index];self._dispatch(lane,msg);self._index+=1
            nxt=min(pos+frames-written,self._events[self._index][0] if self._index<len(self._events) else pos+frames-written,pos+1024)
            if bounds:nxt=min(nxt,bounds[1])
            length=nxt-pos
            if length:
                pcm[:,:,written:written+length]=self._native.render(length)[:nlanes]
                if spans and spans[-1][0]+spans[-1][1]==written and spans[-1][2]+spans[-1][1]==pos:
                    off,n,at=spans[-1];spans[-1]=(off,n+length,at)
                else:spans.append((written,length,pos))
                written+=length
            pos=nxt
        self._frame=pos
        return pcm,start,pos,spans
    def _produce(self):
        try:
            while self._playing:
                if self._paused or self._pcm_queue.full() or (not self._loop_frames and self._frame>=self._end_frame):
                    time.sleep(.002);continue
                with self._lock:
                    if not self._playing or self._paused or self._pcm_queue.full() or (not self._loop_frames and self._frame>=self._end_frame):continue
                    packet=(self._generation,*self._render_pcm(2048))
                    self._pcm_queue.put_nowait(packet)
        except Exception as exc:
            self._playing=False;self.error.emit(str(exc))
    def _callback(self,outdata,frames,time_info,status):
        outdata.fill(0)
        if not self._playing:raise sd.CallbackStop
        if status and getattr(status,"output_underflow",False):self._underruns+=1
        if self._paused:return
        if self._buffered:
            try:generation,pcm,start,end,spans=self._pcm_queue.get_nowait()
            except queue.Empty:
                self._underruns+=1;return
            if generation!=self._generation or pcm.shape[-1]!=frames:return
        else:
            with self._lock:pcm,start,end,spans=self._render_pcm(frames)
            generation=self._generation
        nlanes=len(self._lanes);mix=self._mix
        meters={}
        if nlanes:
            gains=np.asarray([(v*min(1.,1.-pan),v*min(1.,1.+pan)) for ident,*_ in self._lanes for v,pan in [mix.get(ident,(1.,0.))]],np.float32)
            for i,(ident,*_) in enumerate(self._lanes):
                processor=self._record_limiters.get(ident)
                if processor is not None:apply_lane(pcm[i],self._record_gains.get(ident,1.),processor)
            pcm*=gains[:,:,None]
            rms=np.sqrt(np.mean(pcm**2,axis=2));peak=np.max(np.abs(pcm),axis=2)
            meters={ident:(float(rms[i,0]),float(rms[i,1]),float(peak[i,0]),float(peak[i,1])) for i,(ident,*_) in enumerate(self._lanes)}
            outdata[:]=pcm.sum(axis=0).T
        for offset,length,at in spans:self._mix_monitor_click(outdata[offset:offset+length],at)
        if generation!=self._generation or self._paused or not self._playing:outdata.fill(0);return
        if self._record_master_limiter:self._record_master_limiter.process(outdata)
        else:
            if np.max(np.abs(outdata))>.95:self._clip_count+=1
            np.clip(outdata,-.95,.95,out=outdata)
        outdata*=self._master_volume
        with self._meter_lock:
            for ident,vals in meters.items():
                self._track_peaks[ident]=tuple(max(a,b) for a,b in zip(self._track_peaks.get(ident,(0.,0.)),vals[2:]))
            meters["__master__"]=_levels(outdata);self._last_meters=meters
            self._peak_window=[max(x,y) for x,y in zip(self._peak_window,meters["__master__"][2:])]
        self._audible_frame=end
        if not self._loop_frames and end>=self._end_frame:
            self._playing=False;self.finished.emit()
    def pause_resume(self):
        with self._lock:
            if not self._playing:return False
            self._paused=not self._paused
            if self._paused:self.output.panic();self._last_meters={};self._peak_window=[0.,0.];self._track_peaks={}
            elif self.output.port:
                self._restore(self._audible_frame)
                if self.external_only:self._clock_origin=time.monotonic()-self._audible_frame/SR
            return True
    def seek_editor(self,e,tick):
        with self._lock:
            self._requested=(e,tick)
            if self._playing:
                frame=round(e.tick_to_seconds(tick)*SR)
                if self._loop_frames and (tick==e.loop_start_tick or not self._loop_frames[0]<=frame<self._loop_frames[1]):frame=self._loop_frames[0]
                self._restore(frame,external=not self._paused)
                if self.external_only:self._clock_origin=time.monotonic()-self._audible_frame/SR
    def panic(self):
        self.output.panic()
        if self._native:
            with self._lock:
                for lane in range(len(self._lanes)):self._native.lib.fluid_synth_all_sounds_off(self._native.synth,lane)
    def stop(self,wait=False):
        self._waiting=False;self._requested=None
        with self._lock:
            self._playing=False;self._paused=False;stream=self._stream;self._stream=None;self._last_meters={};self._peak_window=[0.,0.];self._track_peaks={}
        if stream:
            try:stream.abort();stream.close()
            except Exception:pass
        if self._producer and self._producer is not threading.current_thread():self._producer.join(timeout=1.)
        self._producer=None
        if self._midi_clock and self._midi_clock is not threading.current_thread():self._midi_clock.join(timeout=1.)
        self._midi_clock=None
        while True:
            try:self._pcm_queue.get_nowait()
            except queue.Empty:break
        self.panic()
    def close(self):
        self.stop();self._closed=True;self.output.close();self._pool.shutdown(wait=True,cancel_futures=True)
        if self._native:self._native.close();self._native=None

