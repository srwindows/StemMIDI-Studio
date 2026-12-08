"""Preescucha de un intervalo de patrón, cíclica y sin reiniciar el motor."""
from __future__ import annotations
import math
import threading
from pathlib import Path

import numpy as np
import soundfile as sf
import sounddevice as sd

class PatternAudioPlayer:
    def __init__(self):
        self._stream=None
        self._wave=None
        self._samples=0
        self._position=0
        self._playing=False
        self._repeat=True
        self._lock=threading.Lock()
        self._begin=0
        self._end=16
        self._error=""
        self._paused=False
        self._level_left=0.0
        self._level_right=0.0
        self._peak_left=0.0
        self._peak_right=0.0

    @property
    def playing(self):
        with self._lock:return self._playing

    @property
    def error(self):
        return self._error

    @property
    def paused(self):
        with self._lock:return self._paused

    def pause(self):
        with self._lock:
            if self._playing:self._paused=True

    def resume(self):
        with self._lock:
            if self._playing:self._paused=False

    def levels(self):
        """Peak and RMS based on samples ACTUALLY delivered to PortAudio."""
        with self._lock:
            return (self._level_left,self._level_right,
                    self._peak_left,self._peak_right)

    def seek_step(self,step):
        with self._lock:
            steps=max(1,self._end-self._begin)
            if self._samples:
                proportion=max(0.,min(1.,(float(step)-self._begin)/steps))
                self._position=min(self._samples-1,
                                   int(proportion*self._samples))

    def progress_step(self):
        with self._lock:
            pos=self._position
            length=self._samples
            start=self._begin
            end=self._end
        if length<1:return float(start)
        return start + (pos%length)/length*(end-start)

    def stop(self):
        stream=self._stream
        self._stream=None
        with self._lock:
            self._playing=False
            self._paused=False
            self._level_left=self._level_right=0.
            self._peak_left=self._peak_right=0.
        if stream is not None:
            try:
                stream.abort()
                stream.close()
            except (sd.PortAudioError,OSError):
                pass

    def set_repeat(self,enabled):
        with self._lock:self._repeat=bool(enabled)

    def play(self,source,*,bpm,begin,end,repeat):
        """El archivo sintetizado contiene también una cola de reverb;
        aquí se recorta EXACTAMENTE al paso B. Los ciclos no esperan
        a que termine esa cola ni vuelven a abrir CoreAudio.
        """
        self.stop()
        pcm,rate=sf.read(str(source),dtype="float32",always_2d=True)
        if pcm.shape[1]==1:pcm=np.repeat(pcm,2,axis=1)
        elif pcm.shape[1]>2:pcm=pcm[:,:2]
        seconds_per_step=15./float(bpm)
        offset=round(float(begin)*seconds_per_step*rate)
        stop=round(float(end)*seconds_per_step*rate)
        if stop<=offset or stop>len(pcm)+10:
            raise ValueError("Rango de pasos fuera del audio sintetizado")
        wave=np.ascontiguousarray(pcm[offset:min(stop,len(pcm)),:],dtype=np.float32)
        if len(wave)<64:raise ValueError("El fragmento MIDI es demasiado corto")
        # Blend the last 4ms into the beginning; length is unchanged.
        fade=min(192,len(wave)//12)
        if fade>8:
            alpha=np.arange(fade,dtype=np.float32)[:,None]/fade
            wave[-fade:]=wave[-fade:]*(1-alpha)+wave[:fade]*alpha
        with self._lock:
            self._wave=wave
            self._samples=len(wave)
            self._position=0
            self._begin=int(begin)
            self._end=int(end)
            self._repeat=bool(repeat)
            self._playing=True
            self._paused=False
            self._level_left=self._level_right=0.
            self._peak_left=self._peak_right=0.
            self._error=""
        def callback(outdata,frames,time_info,status):
            with self._lock:
                if not self._playing:
                    outdata.fill(0)
                    raise sd.CallbackStop
                played=self._position
                repeat=self._repeat
                paused=self._paused
                n=self._samples
            if paused:
                outdata.fill(0)
                with self._lock:
                    self._level_left=self._level_right=0.
                return
            if played>=n and not repeat:
                outdata.fill(0)
                with self._lock:self._playing=False
                raise sd.CallbackStop
            count=frames if repeat else min(frames,n-played)
            # Fill a whole callback, even if it crosses step B -> A.
            outdata.fill(0)
            if count>0:
                pos=(np.arange(count,dtype=np.int64)+played)%n
                outdata[:count,:]=wave[pos]
            if count:
                rms=np.sqrt(np.mean(outdata[:count,:]**2,axis=0))
                pk=np.max(np.abs(outdata[:count,:]),axis=0)
            else:
                rms=(0.,0.);pk=(0.,0.)
            with self._lock:
                self._position=played+count
                self._level_left=float(rms[0])
                self._level_right=float(rms[1])
                self._peak_left=max(float(pk[0]),self._peak_left*.986)
                self._peak_right=max(float(pk[1]),self._peak_right*.986)
                if not self._repeat and self._position>=n:
                    self._playing=False
            # No stream restart at the boundary: hardware retains the clock.
        try:
            stream=sd.OutputStream(samplerate=rate,channels=2,dtype="float32",
                 blocksize=512,latency=.07,callback=callback)
            self._stream=stream
            stream.start()
        except (sd.PortAudioError,OSError) as e:
            self.stop()
            self._error=str(e)
            raise RuntimeError("No se pudo abrir la salida de audio: "+str(e)) from e
