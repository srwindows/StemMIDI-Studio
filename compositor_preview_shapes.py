"""Datos visuales de audio/MIDI para los clips del Compositor.

Solo lecturas; no toca los medios ni necesita acceso a audio en tiempo real.
Memoria y cálculos acotados, caché invalidada al cambiar el archivo.
"""
from __future__ import annotations
from array import array
from functools import lru_cache
from pathlib import Path
import math
import subprocess
import sys
import threading
import time

# Pause heavy FFmpeg full-waveform analysis while PortAudio is active.
# New drawings resume automatically when the user presses Stop.
_AUDIO_PRIORITY=threading.Event()
def set_audio_priority(active):
    if active:_AUDIO_PRIORITY.set()
    else:_AUDIO_PRIORITY.clear()

def _wait_for_idle_analysis():
    while _AUDIO_PRIORITY.is_set():
        time.sleep(.025)

@lru_cache(maxsize=256)
def audio_waveform(file_path,file_size,file_mtime,channels=2400):
    """Full-band stereo signed PCM peaks (Lmin,Lmax,Rmin,Rmax).

    Former low-rate (100–1400 Hz) decoding silently removed high-frequency
    instruments and the right stereo channel. Decode at 44.1 kHz and
    calculate per-pixel extrema *without retaining the full PCM in RAM*.
    The analysis is read-only and runs in the existing background thread.
    """
    import time
    import numpy as np
    path=Path(file_path)
    if not path.is_file() or path.stat().st_size!=file_size:
        return ()
    proc=None
    try:
        from compositor_session import native_audio_tool
        from audio_import import probe_audio
        duration=max(.01,float(probe_audio(path)["duration"]))
        rate=44100
        buckets=max(200,min(20000,int(channels)))
        frames_per_bin=max(1,math.ceil(duration*rate/buckets))
        minima=np.full((buckets,2),32767,dtype=np.int16)
        maxima=np.full((buckets,2),-32768,dtype=np.int16)
        command=[native_audio_tool("ffmpeg"),"-hide_banner","-nostdin",
                 "-v","error","-i",str(path),"-map","0:a:0",
                 "-ac","2","-ar",str(rate),"-f","s16le",
                 "-acodec","pcm_s16le","pipe:1"]
        proc=subprocess.Popen(command,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL)
        end_time=time.monotonic()+75
        frame_base=0
        pending=b""
        while True:
            if _AUDIO_PRIORITY.is_set():
                _wait_for_idle_analysis()
                # Don't include audio playback time in FFmpeg read timeout.
                end_time=time.monotonic()+75
            if time.monotonic()>end_time:
                raise subprocess.TimeoutExpired(command,75)
            block=proc.stdout.read(262144)
            if not block:break
            block=pending+block
            usable=(len(block)//4)*4
            pending=block[usable:]
            if usable==0:continue
            values=np.frombuffer(block[:usable],dtype="<i2").reshape((-1,2))
            if not len(values):continue
            # Aligned segments, vectorized extrema; about 256KB RAM per chunk
            # rather than gigabytes for long multitrack audio.
            indices=np.minimum(buckets-1,
                (np.arange(len(values),dtype=np.int64)+frame_base)//
                frames_per_bin)
            boundaries=np.r_[0,np.flatnonzero(np.diff(indices))+1]
            local_min=np.minimum.reduceat(values,boundaries,axis=0)
            local_max=np.maximum.reduceat(values,boundaries,axis=0)
            for n,index in enumerate(indices[boundaries]):
                minima[index]=np.minimum(minima[index],local_min[n])
                maxima[index]=np.maximum(maxima[index],local_max[n])
            frame_base+=len(values)
        if proc.wait(timeout=5)!=0 or frame_base<1:
            return ()
        valid=np.flatnonzero(maxima[:,0]>=minima[:,0])
        if not len(valid):return ()
        output=[]
        for row in valid:
            output.append((
                float(minima[row,0])/32768.,
                float(maxima[row,0])/32768.,
                float(minima[row,1])/32768.,
                float(maxima[row,1])/32768.))
        return tuple(output)
    except (OSError,subprocess.SubprocessError,ValueError,
            OverflowError,TypeError,ImportError):
        return ()
    finally:
        if proc is not None:
            if proc.poll() is None:proc.kill()
            try:proc.wait(timeout=3)
            except (OSError,subprocess.SubprocessError):pass
            if proc.stdout is not None:proc.stdout.close()


@lru_cache(maxsize=256)
def midi_waveform(file_path,file_size,file_mtime):
    """Real audio waveform of MIDI rendered via the same FluidSynth and SF2
    as the Compositor mixer. No faux piano-roll bars on the timeline.
    The MIDI and original soundbank are READ ONLY; render is temporary.
    """
    _wait_for_idle_analysis()
    import os
    import tempfile
    from compositor_session import native_audio_tool
    from soundfont_catalog import system_soundfont
    source=Path(file_path)
    if not source.is_file() or source.stat().st_size!=file_size:
        return ()
    configured=os.environ.get("STEMMIDI_COMPOSITOR_SF2","").strip()
    sf2=Path(configured) if configured else system_soundfont()
    if sf2 is None or not sf2.is_file():
        return ()
    with tempfile.TemporaryDirectory(prefix="composer_midi_wave_") as folder:
        wav=Path(folder)/"synthesized_for_display.wav"
        command=[native_audio_tool("fluidsynth"),"-ni","-g","0.75",
                 "-F",str(wav),"-r","22050",str(sf2),str(source)]
        try:
            subprocess.run(command,stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE,timeout=75,check=True)
            if wav.is_file() and wav.stat().st_size>256:
                stat=wav.stat()
                return audio_waveform(str(wav),stat.st_size,stat.st_mtime_ns)
        except (OSError,subprocess.SubprocessError,ValueError,TypeError):
            pass
    return ()


@lru_cache(maxsize=256)
def midi_note_bars(file_path,file_size,file_mtime):
    """(inicio en segundos, duración segundos, nota) de las primeras 5 min."""
    import mido
    path=Path(file_path)
    if not path.is_file() or path.stat().st_size!=file_size:
        return ()
    try:
        midi=mido.MidiFile(str(path))
        tempo=500000
        seconds=0.
        active={}
        bars=[]
        for msg in mido.merge_tracks(midi.tracks):
            seconds+=mido.tick2second(msg.time,midi.ticks_per_beat,tempo)
            if seconds>300:break
            if msg.type=="set_tempo":
                tempo=msg.tempo
            elif msg.type=="note_on" and msg.velocity:
                key=(msg.channel,msg.note)
                active.setdefault(key,[]).append(seconds)
            elif msg.type=="note_off" or (
                    msg.type=="note_on" and not msg.velocity):
                key=(msg.channel,msg.note)
                if active.get(key):
                    start=active[key].pop(0)
                    if len(bars)<6000:
                        bars.append((start,max(.01,seconds-start),msg.note))
        for (ch,pitch),starts in active.items():
            for start in starts:
                if len(bars)<6000:
                    bars.append((start,max(.01,seconds-start),pitch))
        return tuple(bars)
    except (OSError,EOFError,ValueError,TypeError):
        return ()


def data_for(file_path,kind):
    path=Path(file_path)
    try:
        stat=path.stat()
        signature=(str(path),stat.st_size,stat.st_mtime_ns)
        if kind=="midi":return midi_waveform(*signature)
        return audio_waveform(*signature)
    except OSError:return ()
