"""Efectos DSP locales para macOS sin Pedalboard.
Audio estéreo intercalado: API compatible con process(audio, sample_rate).
Las colas son independientes por instancia y se conservan entre bloques.
"""
from __future__ import annotations
import numpy as np

def _frames(data):
    raw=np.asarray(data,dtype=np.float32)
    if raw.ndim!=2:
        raise ValueError("Efecto: se espera audio estéreo de dos dimensiones")
    channels_first=(raw.shape[0]<=2 and raw.shape[1]>2)
    shaped=raw.T if channels_first else raw
    if shaped.shape[1] not in (1,2):
        raise ValueError("Efecto: número de canales no válido")
    return np.ascontiguousarray(shaped),channels_first

def _out(frames,channels_first):
    result=np.asarray(frames,dtype=np.float32)
    return np.ascontiguousarray(result.T) if channels_first else result

class IntegratedDelay:
    """Delay con realimentación y ring buffer, sin dependencias externas."""
    def __init__(self,delay_seconds=.29,feedback=.3,mix=.35):
        self.delay_seconds=float(delay_seconds)
        self.feedback=float(feedback)
        self.mix=float(mix)
        self._ring=None
        self._position=0
        self._rate=0
    def reset(self):
        self._ring=None
        self._position=0
    def process(self,audio,sample_rate,buffer_size=None,reset=False):
        signal,transposed=_frames(audio)
        if reset:self.reset()
        frames,channels=signal.shape
        seconds=max(.05,min(1.5,self.delay_seconds))
        delay=max(1,round(float(sample_rate)*seconds))
        if self._ring is None or self._ring.shape!=(delay,channels) or self._rate!=sample_rate:
            self._ring=np.zeros((delay,channels),dtype=np.float32)
            self._position=0
            self._rate=sample_rate
        feedback=max(0.,min(.94,self.feedback))
        mix=max(0.,min(1.,self.mix))
        result=np.empty_like(signal)
        # Trocear por el retardo preserva el feedback incluso en bloques grandes.
        for first in range(0,frames,delay):
            length=min(delay,frames-first)
            idx=(self._position+np.arange(length))%delay
            delayed=self._ring[idx].copy()
            incoming=signal[first:first+length]
            result[first:first+length]=incoming*(1-mix)+delayed*mix
            self._ring[idx]=incoming+delayed*feedback
            self._position=(self._position+length)%delay
        return _out(result,transposed)

class IntegratedReverb:
    """Reverberador de difusión con cuatro combs estéreo y colas persistentes."""
    def __init__(self,room_size=.55,wet_level=.45,dry_level=.55,
                 damping=.4,width=1.):
        self.room_size=float(room_size)
        self.wet_level=float(wet_level)
        self.dry_level=float(dry_level)
        self.damping=float(damping)
        self.width=float(width)
        self._rings=None
        self._positions=None
        self._rate=0
        self._shape=None
    def reset(self):
        self._rings=None
        self._positions=None
    def process(self,audio,sample_rate,buffer_size=None,reset=False):
        signal,transposed=_frames(audio)
        if reset:self.reset()
        frames,channels=signal.shape
        size=max(.05,min(.95,self.room_size))
        delays=[int(float(sample_rate)*(sec+.021*size))
                for sec in (.037,.044,.055,.063)]
        shape=(channels,tuple(delays))
        if self._rings is None or self._shape!=shape or self._rate!=sample_rate:
            self._rings=[np.zeros((length,channels),np.float32) for length in delays]
            self._positions=[0]*len(delays)
            self._shape=shape
            self._rate=sample_rate
        wet=np.zeros_like(signal)
        feedback=min(.88,.32+.50*size)
        for j,ring in enumerate(self._rings):
            length_ring=len(ring)
            position=self._positions[j]
            for first in range(0,frames,length_ring):
                length=min(frames-first,length_ring)
                idx=(position+np.arange(length))%length_ring
                delayed=ring[idx].copy()
                incoming=signal[first:first+length]
                # Crossfeed solo entre canales: difusión distinta L/R.
                softened=(delayed[:,::-1]*.12+delayed*.88 if channels==2 else delayed)
                ring[idx]=incoming+softened*feedback
                wet[first:first+length]+=delayed*.25
                position=(position+length)%length_ring
            self._positions[j]=position
        result=signal*max(0.,min(1.,self.dry_level))+wet*max(0.,min(1.,self.wet_level))
        if channels==2:
            wide=max(0.,min(1.,self.width))
            result=wide*result+(1-wide)*result.mean(axis=1,keepdims=True)
        return _out(result,transposed)

class IntegratedCompressor:
    """Compresión real (ratio/umbral), con salida siempre del mismo tamaño."""
    def __init__(self,threshold_db=-20,ratio=3,attack_ms=20,release_ms=250):
        self.threshold_db=float(threshold_db)
        self.ratio=float(ratio)
        self.attack_ms=float(attack_ms)
        self.release_ms=float(release_ms)
    def process(self,audio,sample_rate,buffer_size=None,reset=False):
        signal,transposed=_frames(audio)
        threshold=10.**(max(-70.,min(0.,self.threshold_db))/20.)
        ratio=max(1.,min(30.,self.ratio))
        magnitude=np.abs(signal)
        processed=np.sign(signal)*np.where(
            magnitude>threshold,
            threshold+(magnitude-threshold)/ratio,
            magnitude)
        return _out(processed,transposed)
