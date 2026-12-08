"""Repetición temporal no destructiva para clips MIDI y audio.

Los clips conservan su única fila y se estiran por SEGUNDOS, sin snap.
El motor crea fuentes PCM/SMF auxiliares que se utilizan tanto en directo
como en exportación. Nunca modifica el archivo de origen.
"""
from __future__ import annotations
import hashlib
import json
import math
import os
import subprocess
import tempfile
import threading
from pathlib import Path

SR=48000
CACHE=Path(tempfile.gettempdir())/"StemMIDI_ClipLoops_v466_v3"

def effective_source(session,track,clip):
    original=session.file_for(clip)
    if not clip.get("loop_enabled",False):
        return clip,original
    period=float(clip.get("loop_period",0.))
    total=float(clip["duration"])
    if not (math.isfinite(period) and 0.01<=period<=total+1e-6):
        raise ValueError("Periodo de loop incorrecto")
    if total>20*60:
        raise ValueError("Loop mayor de 20 minutos: reduce duración")
    fp=original.stat()
    properties=(str(original.resolve()),fp.st_size,fp.st_mtime_ns,
        track["type"],round(float(clip.get("offset",0.)),6),
        round(period,6),round(total,6),round(float(session.state["bpm"]),6))
    key=hashlib.sha256(repr(properties).encode()).hexdigest()[:28]
    CACHE.mkdir(parents=True,exist_ok=True)
    out=CACHE/(key+(".mid" if track["type"]=="midi" else ".wav"))
    if not out.exists() or out.stat().st_size<(40 if track["type"]=="midi" else 128):
        if track["type"]=="midi":
            _repeat_midi(original,out,clip,session.state["bpm"])
        else:
            _repeat_audio(original,out,clip)
    virtual=dict(clip)
    virtual["offset"]=0.
    virtual["loop_enabled"]=False
    virtual["loop_period"]=total
    virtual["source_duration"]=total
    return virtual,out

def _repeat_midi(source,target,clip,bpm):
    """Un solo SMF, con todos los eventos duplicados a tiempo exacto.

    FluidSynth mantiene el estado y los decays entre todos los ciclos.
    """
    import mido
    from compositor_export import _midi_events
    period=float(clip["loop_period"])
    duration=float(clip["duration"])
    bpm=float(bpm)
    ticks=480
    base=dict(clip)
    base["beat"]=0.
    base["duration"]=period
    start_tick=round(duration*bpm/60.*ticks)
    events=[]
    for index in range(math.ceil(duration/period)):
        remaining=duration-index*period
        if remaining<=1e-7:break
        part=dict(base,beat=index*period*bpm/60.,duration=min(period,remaining))
        events.extend(_midi_events(source,part,bpm))
    events.sort(key=lambda e:(e[0],
       0 if e[1].type=="note_off" or (e[1].type=="note_on"
       and e[1].velocity==0) else 1))
    mid=mido.MidiFile(type=0,ticks_per_beat=ticks)
    tr=mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo",tempo=mido.bpm2tempo(bpm)))
    last=0
    for at,event in events:
        at=max(last,at)
        tr.append(event.copy(time=at-last))
        last=at
    tr.append(mido.MetaMessage("end_of_track",time=max(0,start_tick-last)))
    tmp=target.with_name(target.name+"."+str(os.getpid())+"."+str(threading.get_ident())+".part")
    try:
        mid.save(str(tmp))
        os.replace(tmp,target)
    finally:
        tmp.unlink(missing_ok=True)

def _repeat_audio(source,target,clip):
    """PCM 48 kHz, múltiples ciclos con microfundido en los puntos A/B."""
    import numpy as np
    import soundfile as sf
    from compositor_session import native_audio_tool
    period=float(clip["loop_period"])
    duration=float(clip["duration"])
    offset=float(clip.get("offset",0.))
    with tempfile.TemporaryDirectory(prefix="stemmidi_audioloop_") as work:
        section=Path(work)/"slice.wav"
        cmd=[native_audio_tool("ffmpeg"),"-hide_banner","-nostdin",
             "-v","error","-y","-ss",f"{offset:.6f}","-i",str(source),
             "-t",f"{period:.6f}","-ac","2","-ar",str(SR),
             "-c:a","pcm_f32le",str(section)]
        result=subprocess.run(cmd,stdin=subprocess.DEVNULL,
            capture_output=True,timeout=150,check=False)
        if result.returncode:
            raise RuntimeError("No se pudo leer el audio para loop: "+
                result.stderr.decode("utf8","replace")[-400:])
        pcm,sample_rate=sf.read(str(section),always_2d=True,dtype="float32")
        if len(pcm)<32 or sample_rate!=SR:
            raise RuntimeError("El fragmento no contiene audio suficiente")
        samples=len(pcm)
        wanted=round(duration*SR)
        # Crossfade only in the final ~5 ms, without changing the period.
        fade=min(240,samples//8)
        if fade>=8:
            alpha=np.arange(fade,dtype=np.float32)[:,None]/float(fade)
            pcm[-fade:]=pcm[-fade:]*(1-alpha)+pcm[:fade]*alpha
        temp=target.with_name(target.name+"."+str(os.getpid())+"."+str(threading.get_ident())+".part")
        try:
            with sf.SoundFile(str(temp),"w",samplerate=SR,
                    channels=2,subtype="FLOAT",format="WAV") as output:
                start=0
                while start<wanted:
                    count=min(65536,wanted-start)
                    indices=(np.arange(count,dtype=np.int64)+start)%samples
                    output.write(pcm[indices])
                    start+=count
            if temp.stat().st_size<100:
                raise IOError("Loop PCM vacío")
            os.replace(temp,target)
        finally:
            temp.unlink(missing_ok=True)
