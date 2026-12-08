"""Low-latency, non-destructive, streaming multitrack audio preview.

Only StemMIDI Compositor. Export remains the authoritative FFmpeg/FluidSynth
file renderer. Never render the entire arrangement before pressing Play.
Read/synthesize clips in a producer thread, feed a short PortAudio ring;
the PortAudio callback never reads files; it applies the current mix to buffered tracks.
Clock and all track/stereo VU derive from the same emitted audio block.
"""
from __future__ import annotations
from collections import deque
from copy import deepcopy
from pathlib import Path
from threading import Event, Lock, Thread
import hashlib
import math
import os
import subprocess
import time

import numpy as np
import soundfile as sf
import sounddevice as sd
from PySide6.QtCore import QObject,Signal

SR=48000
BLOCK=1024
PREFILL=3
RING_MAX=8

def _levels(arr):
    if arr is None or len(arr)==0:return (0.,0.,0.,0.)
    absolute=np.abs(arr)
    rms=np.sqrt(np.mean(arr.astype(np.float64)**2,axis=0))
    peaks=np.max(absolute,axis=0)
    return tuple(float(v) for v in np.r_[rms,peaks])

def _mix_buffered_tracks(out,groups,raw_levels,settings):
    """Sum buffered pre-fader tracks; meter the exact post-fader PCM."""
    out.fill(0)
    levels={}
    for track_id,pcm in groups.items():
        state=settings.get(track_id)
        if state is None or state["mute"] or state["volume"]<=0.:continue
        volume=state["volume"];pan=state["pan"]
        left=volume*min(1.,1.-pan);right=volume*min(1.,1.+pan)
        out[:,0]+=pcm[:len(out),0]*left
        out[:,1]+=pcm[:len(out),1]*right
        l,r,pl,pr=raw_levels[track_id]
        levels[track_id]=(l*left,r*right,pl*left,pr*right)
    return levels

def _biquad(kind,freq,q,gain_db,sample_rate):
    """RBJ audio EQ cookbook biquads, normalized to second-order sections."""
    a=10.**(gain_db/40.)
    w=2.*math.pi*max(20.,min(sample_rate*.47,freq))/sample_rate
    cs=math.cos(w);sn=math.sin(w)
    alpha=sn/(2.*max(.05,q))
    if kind=="peak":
        b=(1+alpha*a,-2*cs,1-alpha*a)
        den=(1+alpha/a,-2*cs,1-alpha/a)
    else:
        z=2*math.sqrt(a)*sn/math.sqrt(2)
        if kind=="low":
            b=(a*((a+1)-(a-1)*cs+z),
               2*a*((a-1)-(a+1)*cs),
               a*((a+1)-(a-1)*cs-z))
            den=((a+1)+(a-1)*cs+z,
                 -2*((a-1)+(a+1)*cs),
                 (a+1)+(a-1)*cs-z)
        else:
            b=(a*((a+1)+(a-1)*cs+z),
               -2*a*((a-1)+(a+1)*cs),
               a*((a+1)+(a-1)*cs-z))
            den=((a+1)-(a-1)*cs+z,
                 2*((a-1)-(a+1)*cs),
                 (a+1)-(a-1)*cs-z)
    return np.array([b[0]/den[0],b[1]/den[0],b[2]/den[0],
                     1.,den[1]/den[0],den[2]/den[0]],dtype=np.float64)

def _prepare_filter(eq):
    if not eq or not eq.get("enabled"):return (None,1.)
    cfg=eq
    filters=[]
    if abs(cfg.get("low",0.))>.001:
        filters.append(_biquad("low",140,1.,float(cfg["low"]),SR))
    if abs(cfg.get("mid",0.))>.001:
        filters.append(_biquad("peak",float(cfg.get("frequency",1000.)),
                                float(cfg.get("q",1.)),float(cfg["mid"]),SR))
    if abs(cfg.get("high",0.))>.001:
        filters.append(_biquad("high",6500,1.,float(cfg["high"]),SR))
    eq_gain=10.**(float(cfg.get("gain",0.))/20.)
    return (np.stack(filters) if filters else None,eq_gain)

def _filter_stereo(pcm,sos,zi):
    """Native-free biquad filter, stereo state preserved between blocks.

    This avoids SciPy's multi-second first import when Play is pressed.
    Applied to the stereo output after the current track faders.
    """
    length=len(pcm)
    for sec,row in enumerate(sos):
        b0,b1,b2,_,a1,a2=map(float,row)
        z1l,z2l,z1r,z2r=(
            float(zi[sec,0,0]),float(zi[sec,1,0]),
            float(zi[sec,0,1]),float(zi[sec,1,1]))
        for n in range(length):
            xl=float(pcm[n,0]);xr=float(pcm[n,1])
            yl=b0*xl+z1l;yr=b0*xr+z1r
            z1l=b1*xl-a1*yl+z2l
            z2l=b2*xl-a2*yl
            z1r=b1*xr-a1*yr+z2r
            z2r=b2*xr-a2*yr
            pcm[n,0]=yl
            pcm[n,1]=yr
        zi[sec,0,0]=z1l;zi[sec,1,0]=z2l
        zi[sec,0,1]=z1r;zi[sec,1,1]=z2r
    return pcm,zi

class _Clip:
    def __init__(self,info):
        self.info=info
        self.file=None
        self.path=Path(info["path"])
        self.src_rate=None
        self.open()
    def open(self):
        if self.file is not None:return True
        if not self.path.is_file():return False
        try:
            self.file=sf.SoundFile(str(self.path),"r")
            self.src_rate=int(self.file.samplerate)
            return True
        except (OSError,RuntimeError,ValueError):
            self.file=None
            return False
    def close(self):
        if self.file:
            try:self.file.close()
            except (OSError,RuntimeError):pass
        self.file=None
    def read_block(self,frame,count):
        """Timeline frame -> exact source offset; seek/IO only in producer."""
        if self.file is None and not self.open():return None
        info=self.info
        start=int(info["start"])
        last=start+int(info["length"])
        left=max(frame,start)
        right=min(frame+count,last)
        if right<=left:return None
        out_begin=left-frame
        n=right-left
        source_time=(left-start)/SR+info["offset"]
        first=max(0,int(math.floor(source_time*self.src_rate)))
        step=self.src_rate/SR
        positions=source_time*self.src_rate+np.arange(n,dtype=np.float64)*step-first
        need=int(math.ceil(float(positions[-1])))+2 if n>0 else 2
        self.file.seek(min(first,len(self.file)))
        raw=self.file.read(need,dtype="float32",always_2d=True)
        if not len(raw):return None
        if raw.shape[1]==1:
            raw=np.repeat(raw,2,axis=1)
        elif raw.shape[1]>2:
            raw=raw[:,:2]
        src_x=np.arange(len(raw),dtype=np.float64)
        if len(raw)==1:
            section=np.repeat(raw[:1],n,axis=0)
        else:
            section=np.column_stack((
                np.interp(positions,src_x,raw[:,0],left=0,right=0),
                np.interp(positions,src_x,raw[:,1],left=0,right=0)
            )).astype(np.float32,copy=False)
        gain=float(info.get("gain",1.))
        fade_in=float(info.get("fade_in",0.))
        fade_out=float(info.get("fade_out",0.))
        duration=float(info["length"])/SR
        rel=(left-start+np.arange(n))/SR
        if fade_in>.001:
            gain_curve=np.minimum(1.,rel/fade_in)
            section*=gain_curve.astype(np.float32)[:,None]
        if fade_out>.001:
            gain_curve=np.clip((duration-rel)/fade_out,0,1)
            section*=gain_curve.astype(np.float32)[:,None]
        if gain!=1.:section*=gain
        return out_begin,section

class RealtimeCompositor(QObject):
    """Generator ring decouples disk decoding from the CoreAudio callback."""
    started=Signal()
    finished=Signal()
    error=Signal(str)

    def __init__(self,parent=None):
        super().__init__(parent)
        self._lock=Lock()
        self._ring=deque()
        self._thread=None
        self._event=Event()
        self._stream=None
        self._generation=0
        self._playing=False
        self._paused=False
        self._waiting=False
        self._stopped=True
        self._start_sec=0.
        self._play_frames=0
        self._last_meters={}
        self._settings={}
        from compositor_eq import DEFAULT_EQ
        self._master_eq=dict(DEFAULT_EQ)
        self._master_volume=1.
        self._sample_rate=SR
        self._block=BLOCK
        self._end_frame=0
        self._underruns=0
        self._disk_read_seconds=0.
        from concurrent.futures import ThreadPoolExecutor
        self._midi_prewarm=ThreadPoolExecutor(
            max_workers=1,thread_name_prefix="StemMIDI-Prewarm")
        self._midi_prewarm_jobs={}

    def prewarm_midi(self,session):
        """Cache MIDI synthesis once on project load, not first Play."""
        from compositor_midi_continuity import playback_sources
        for track,clip,path in playback_sources(session,only_kind="midi"):
            if track["type"]!="midi":continue
            source=str(path)
            bank=track.get("soundfont")
            key=(source,bank)
            if key in self._midi_prewarm_jobs:continue
            self._midi_prewarm_jobs[key]=self._midi_prewarm.submit(
                self._prewarm_one,source,bank)

    def _prewarm_one(self,source,bank=None):
        cache=self._synth_cache(source,bank)
        if cache is None:return False
        if isinstance(cache,tuple):
            return self._synth(source,*cache)
        return True

    def close(self):
        # Do not leave CoreAudio callback streams running during process
        # teardown (the macOS AUHAL can abort if the interpreter exits).
        self.stop(wait=True)
        self._midi_prewarm.shutdown(wait=False,cancel_futures=True)

    @property
    def active(self):return self._playing or self._waiting
    @property
    def paused(self):return self._paused
    @property
    def underruns(self):return self._underruns
    def position(self):
        with self._lock:
            return self._start_sec+self._play_frames/self._sample_rate
    def levels(self):
        with self._lock:return {} if self._paused or not self._playing else dict(self._last_meters)
    def set_track_mix(self,track_id,key,value):
        """Apply gesture values without writing the project on each mouse move."""
        if key not in ("volume","pan"):raise ValueError(key)
        lo,hi=(0.,2.) if key=="volume" else (-1.,1.)
        with self._lock:
            state=self._settings.get(track_id)
            if state is not None:
                self._settings[track_id]={**state,key:max(lo,min(hi,float(value)))}

    def _snapshot(self,session):
        info=[]
        from compositor_eq import normalise_eq,DEFAULT_EQ
        self._master_volume=float(session.state.get("master_volume",1.))
        self._master_eq=normalise_eq(
            session.state.get("master_eq",DEFAULT_EQ))
        bpm=float(session.state["bpm"])
        solo=any(t.get("solo") for t in session.state["tracks"])
        self._settings={}
        for t in session.state["tracks"]:
            self._settings[t["id"]]={
                "mute":bool(t.get("mute",False)) or (solo and not t.get("solo",False)),
                "volume":float(t.get("volume",1.)),
                "pan":float(t.get("pan",0.)),
                "eq":deepcopy(t.get("eq",{}))}
        # Renderizar en UNA sola instancia las secuencias MIDI
        # contiguas del mismo canal: no reiniciar FluidSynth entre clips.
        from compositor_midi_continuity import playback_sources
        for t,clip,file in playback_sources(session):
            if not Path(file).is_file():continue
            info.append({
                "path":str(file),"track_id":t["id"],
                "kind":t["type"],"soundfont":t.get("soundfont"),
                "start":round(float(clip["beat"])*60./bpm*SR),
                "length":round(float(clip["duration"])*SR),
                "offset":float(clip.get("offset",0.)),
                "gain":float(clip.get("gain",1.)),
                "fade_in":float(clip.get("fade_in",0.)),
                "fade_out":float(clip.get("fade_out",0.))
            })
        return info

    def set_master_eq(self,values):
        """Update stereo master DSP on the NEXT emitted audio block."""
        from compositor_eq import normalise_eq
        value=normalise_eq(values)
        with self._lock:self._master_eq=value

    def set_master_volume(self,value):
        with self._lock:
            self._master_volume=max(0.,min(1.,float(value)))
            if self._master_volume==0.:
                self._last_meters["__master__"]=(0.,0.,0.,0.)

    def update_settings(self,session):
        with self._lock:
            solos={t["id"] for t in session.state["tracks"] if t.get("solo")}
            self._settings={
                t["id"]:{
                    "mute":bool(t.get("mute",False)) or bool(solos and t["id"] not in solos),
                    "volume":float(t.get("volume",1.)),
                    "pan":float(t.get("pan",0.)),
                    "eq":deepcopy(t.get("eq",{}))}
                for t in session.state["tracks"]}
    def start(self,session,position=0.):
        self.stop()
        infos=self._snapshot(session)
        if not infos:return False
        with self._lock:
            self._generation+=1
            generation=self._generation
            self._ring.clear()
            self._start_sec=max(0.,float(position))
            self._play_frames=0
            self._end_frame=max((i["start"]+i["length"] for i in infos),default=0)
            self._paused=False
            self._waiting=True
            self._stopped=False
            self._playing=False
            self._last_meters={}
            self._underruns=0
            self._event=Event()
            stop_signal=self._event
        from compositor_preview_shapes import set_audio_priority
        set_audio_priority(True)
        self._thread=Thread(target=self._produce,
                            args=(generation,stop_signal,infos),
                            name="StemMIDI-RT-Mixer",daemon=True)
        self._thread.start()
        return True
    def _synth_cache(self,path,bank=None):
        from compositor_soundfonts import _validate_bank,builtin_bank
        sfpath=_validate_bank(bank) if bank else builtin_bank()
        if sfpath is None:return None
        import tempfile
        source=Path(path)
        fingerprint=(str(source.resolve()),str(source.stat().st_size),
                     str(source.stat().st_mtime_ns),str(sfpath.resolve()),
                     str(sfpath.stat().st_mtime_ns))
        key=hashlib.sha256(repr(fingerprint).encode()).hexdigest()[:20]
        cache=Path(tempfile.gettempdir())/"StemMIDI_Compositor_RT_MIDI"
        cache.mkdir(parents=True,exist_ok=True)
        output=cache/(key+".wav")
        if output.is_file() and output.stat().st_size>256:return output
        return (output,sfpath)
    def _synth(self,path,output,bank):
        from compositor_session import native_audio_tool
        import threading
        part=output.with_name(output.stem+"."+str(os.getpid())+"."+
                              str(threading.get_ident())+".work.wav")
        try:
            result=subprocess.run([
                native_audio_tool("fluidsynth"),"-ni","-g","0.75",
                "-F",str(part),"-r",str(SR),str(bank),str(path)],
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,timeout=90)
            if result.returncode==0 and part.is_file() and part.stat().st_size>256:
                os.replace(part,output)
                return True
        except (OSError,subprocess.SubprocessError):pass
        try:part.unlink(missing_ok=True)
        except OSError:pass
        return False

    def _produce(self,generation,stop_signal,infos):
        clips=[]
        stream=None
        from concurrent.futures import ThreadPoolExecutor
        executor=ThreadPoolExecutor(max_workers=2)
        synth_tasks={}
        try:
            for info in infos:
                if stop_signal.is_set():return
                record=dict(info)
                if record["kind"]=="midi":
                    cache=self._synth_cache(
                        record["path"],record.get("soundfont"))
                    if cache is None:continue
                    if isinstance(cache,tuple):
                        out,bank=cache
                        key=(record["path"],record.get("soundfont"))
                        if key not in synth_tasks and (
                                key not in self._midi_prewarm_jobs):
                            synth_tasks[key]=(out,executor.submit(
                                self._synth,record["path"],out,bank))
                        record["path"]=str(out)
                    else:record["path"]=str(cache)
                clips.append(_Clip(record))
            if not clips:raise RuntimeError("No hay fuentes audio/MIDI legibles")
            start_frame=round(self._start_sec*SR)
            index=math.ceil(start_frame/BLOCK)
            # Block-aligned start avoids an audible seek offset of 0..23ms.
            aligned_start=index*BLOCK
            with self._lock:
                if self._generation==generation:
                    self._start_sec=aligned_start/SR
                    self._end_frame=max(self._end_frame,aligned_start+BLOCK)
            active_stream=False
            master_filter_state=None
            first_missing_at=time.monotonic()
            def audio_callback(outdata,frames,time_info,status):
                nonlocal master_filter_state
                with self._lock:
                    if self._generation!=generation or stop_signal.is_set():
                        outdata.fill(0)
                        raise sd.CallbackStop
                    if self._paused:
                        outdata.fill(0)
                        self._last_meters={}
                        return
                    # No solicitar un bloque adicional después del final:
                    # antes contabilizaba un falso underrun e insertaba
                    # silencio al detener el MIDI en el último compás.
                    if aligned_start+self._play_frames>=self._end_frame:
                        outdata.fill(0)
                        self._last_meters={}
                        raise sd.CallbackStop
                    expected=index_start+self._play_frames//BLOCK
                    while self._ring and self._ring[0][0]<expected:
                        self._ring.popleft()
                    if self._ring and self._ring[0][0]==expected:
                        _,groups,raw_levels=self._ring.popleft()
                        # The buffered PCM is deliberately pre-fader. Mix using
                        # the current settings at the actual output callback.
                        levels=_mix_buffered_tracks(outdata,groups,raw_levels,self._settings)
                        master_eq=self._master_eq
                        if master_filter_state is None or master_filter_state[0]!=master_eq:
                            sos,eq_gain=_prepare_filter(master_eq)
                            zi=(np.zeros((len(sos),2,2),dtype=np.float64) if sos is not None else None)
                            master_filter_state=(dict(master_eq),sos,eq_gain,zi)
                        _,sos,eq_gain,zi=master_filter_state
                        if sos is not None:
                            _filter_stereo(outdata,sos,zi)
                        if eq_gain!=1.:outdata*=eq_gain
                        click=getattr(self,"_mix_monitor_click",None)
                        if click is not None:click(outdata,aligned_start+self._play_frames)
                        outdata*=self._master_volume
                        np.clip(outdata,-.95,.95,out=outdata)
                        levels["__master__"]=_levels(outdata)
                        capture=getattr(self,"_capture_master_peak",None)
                        if capture is not None:capture(levels["__master__"])
                        self._last_meters=levels
                    else:
                        outdata.fill(0)
                        self._underruns+=1
                        self._last_meters={}
                    self._play_frames+=frames
            index_start=index
            while not stop_signal.is_set():
                # Poll generated MIDI files without blocking initial audio.
                for clip in clips:
                    if clip.file is None:clip.open()
                if not active_stream and (
                    len(self._ring)>=PREFILL or
                    (index*BLOCK>=self._end_frame and len(self._ring)>0)):
                    stream=sd.OutputStream(
                        samplerate=SR,channels=2,dtype="float32",
                        blocksize=BLOCK,latency=.07,callback=audio_callback)
                    stream.start()
                    active_stream=True
                    with self._lock:
                        if self._generation!=generation or stop_signal.is_set():
                            break
                        self._stream=stream
                        self._waiting=False
                        self._playing=True
                    self.started.emit()
                if active_stream and not stream.active:
                    if self._paused:
                        stop_signal.wait(.01)
                        continue
                    break
                with self._lock:
                    backlog=len(self._ring)

                if backlog>=RING_MAX:
                    stop_signal.wait(.006)
                    continue
                frame=index*BLOCK
                if not active_stream and all(c.file is None for c in clips):
                    if time.monotonic()-first_missing_at>15:
                        raise RuntimeError("Fuentes MIDI sin sintetizar o audio no legible")
                    # Avoid buffering silence while the first MIDI is still
                    # being synthesized, but never spin indefinitely.
                    stop_signal.wait(.03)
                    continue
                if frame>=self._end_frame:
                    if active_stream:
                        stop_signal.wait(.02)
                        continue
                    if backlog>0 and not active_stream:
                        continue
                    break
                chunk=np.zeros((BLOCK,2),dtype=np.float32)
                groups={}
                for clip in clips:
                    track_id=clip.info["track_id"]
                    read_begin=time.perf_counter()
                    data=clip.read_block(frame,BLOCK)
                    self._disk_read_seconds+=time.perf_counter()-read_begin
                    if data is None:continue
                    offset,segment=data
                    if track_id not in groups:
                        groups[track_id]=np.zeros_like(chunk)
                    groups[track_id][offset:offset+len(segment)]+=segment
                # Cache raw stereo levels here, not in the audio callback.
                raw_levels={track_id:_levels(pcm) for track_id,pcm in groups.items()}
                with self._lock:
                    if self._generation!=generation:break
                    expected=index_start+self._play_frames//BLOCK
                    if index>=expected:
                        self._ring.append((index,groups,raw_levels))
                index+=1
            if active_stream and not stop_signal.is_set():
                with self._lock:
                    if self._generation==generation:
                        self._playing=False
                        self._waiting=False
                self.finished.emit()
        except Exception as exc:
            if not stop_signal.is_set():
                self.error.emit(str(exc))
        finally:
            stop_signal.set()
            if stream is not None:
                if stream.active:
                    try:stream.abort()
                    except (sd.PortAudioError,OSError):pass
                try:stream.close()
                except (sd.PortAudioError,OSError):pass
            for clip in clips:clip.close()
            executor.shutdown(wait=False,cancel_futures=True)
            with self._lock:
                if self._generation==generation:
                    self._playing=False
                    self._waiting=False
                    self._stream=None
                    self._last_meters={}
                    from compositor_preview_shapes import set_audio_priority
                    set_audio_priority(False)
    def pause_resume(self):
        with self._lock:
            if not self._playing:return False
            stream=self._stream
            self._paused=not self._paused
            paused=self._paused
            if paused:self._last_meters={}
        if stream is not None:
            try:
                if paused:stream.stop()
                else:stream.start()
            except (sd.PortAudioError,OSError) as exc:
                self.error.emit(str(exc))
        return True
    def stop(self,wait=False):
        from compositor_preview_shapes import set_audio_priority
        set_audio_priority(False)
        with self._lock:
            self._generation+=1
            self._event.set()
            stream=self._stream
            self._stream=None
            self._ring.clear()
            self._waiting=False
            self._playing=False
            self._paused=False
            self._stopped=True
            self._last_meters={}
        if stream is not None and stream.active:
            try:stream.abort()
            except (sd.PortAudioError,OSError):pass
        if wait:
            thread=self._thread
            if thread is not None and thread.is_alive():
                from threading import current_thread
                if thread is not current_thread():
                    thread.join(timeout=1.0)
    def seek(self,session,seconds):
        return self.start(session,max(0.,float(seconds)))
