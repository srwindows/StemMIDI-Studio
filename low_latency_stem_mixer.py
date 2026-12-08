"""Mezclador multipista de latencia baja: mute aplicado en la salida PCM.

FFmpeg decodifica todas las pistas a canales independientes, N*estéreo.
PortAudio mezcla cada bloque de 512 muestras justo antes de reproducir.
NO se envían comandos de mute a un decodificador adelantado.
"""
from __future__ import annotations
import os
import sys
import queue
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
from PySide6.QtCore import QObject, Signal

from audio_import import probe_audio
from preview_player import AudioRoute

RATE=48000
BLOCK=512
MAX_PENDING=24

class _DummyStream:
    """Simulación sin salida física, solamente para pruebas del motor."""
    def __init__(self,callback):
        self.callback=callback
        self._stop=threading.Event()
        self._thread=None
    def start(self):
        self._stop.clear()
        def loop():
            next_tick=time.monotonic()
            while not self._stop.is_set():
                self.callback(np.zeros((BLOCK,2),dtype=np.float32),BLOCK,None,None)
                next_tick+=BLOCK/RATE
                self._stop.wait(max(0,next_tick-time.monotonic()))
        self._thread=threading.Thread(target=loop,daemon=True)
        self._thread.start()
    def stop(self):
        self._stop.set()
        if self._thread and threading.current_thread()!=self._thread:
            self._thread.join(timeout=.25)
    def close(self):self.stop()

class LowLatencyStemMixer(QObject):
    changed=Signal()
    error=Signal(str)
    def __init__(self,parent=None):
        super().__init__(parent)
        self._decoder=None
        self._stream=None
        self.native_output_error=""
        self._decode_thread=None
        self._done=threading.Event()
        self._eof=False
        self._queue=queue.Queue(maxsize=MAX_PENDING)
        self._names=[]
        self._files=[]
        self._selected=frozenset()
        self._start_ms=0
        self._position_ms=0
        self._duration_ms=0
        self._frames_played=0
        self._paused=False
        self._running=False
        self.underruns=0
        self.output_xruns=0
        self.callback_overruns=0
        self.callback_errors=0
        self.last_callback_error=""
        self.last_callback_ms=0.
        self.max_callback_ms=0.
        self.blocks=0
        self.last_mix_level=0.0
        # Instantáneas atómicas calculadas sobre PCM REAL en el callback,
        # sin cálculos de audio dentro del hilo gráfico Qt.
        self.track_peaks={}
        self.master_peaks=(0.,0.)
        self._last_mask_update_ns=0
        self._last_mask_applied_ns=0
        self._last_output=[]
        self._gain_state=np.zeros(0,dtype=np.float32)
        self._volumes={}
        self._master_volume=1.0
        self._playback_speed=1.0
        # Bucle A-B nativo de FFmpeg (memoria limitada a 60 segundos).
        # En intervalos largos, el transporte emplea reinicio al alcanzar B.
        self._loop_interval=None
        self._loop_seamless=False
        self._fade=np.linspace(1/BLOCK,1,BLOCK,dtype=np.float32)
    @property
    def duration_ms(self):return self._duration_ms
    @property
    def selected(self):return set(self._selected)
    @property
    def running(self):return self._running
    @property
    def paused(self):return self._paused
    def position(self):
        # En modo nativo _frames_played incluye bloques ya calculados
        # pero aún pendientes en la cola de salida CoreAudio.
        buffered=getattr(self._stream,"buffered_frames",0)
        played=max(0,self._frames_played-buffered)
        elapsed=round(played*1000*self._playback_speed/RATE)
        if self._loop_seamless and self._loop_interval is not None:
            a,b=self._loop_interval
            length=max(1,b-a)
            return a+(max(0,self._start_ms-a)+elapsed)%length
        return min(self._duration_ms,self._start_ms+elapsed)

    @property
    def seamless_loop(self):
        return self._loop_seamless

    def set_loop(self,enabled,start_ms=0,end_ms=0):
        """A-B sin parar en cada vuelta; se reinicia SOLO al cambiar el bucle."""
        a,b=max(0,int(start_ms)),max(0,int(end_ms))
        interval=(a,b) if enabled and b-a>=250 else None
        seamless=bool(interval is not None and b-a<=60000)
        if interval==self._loop_interval and seamless==self._loop_seamless:
            return False
        old_pos=self.position() if self._running else a
        entries=list(zip(self._names,self._files))
        selection=set(self._selected)
        paused=self._paused
        self._loop_interval=interval
        self._loop_seamless=seamless
        if self._running and entries:
            resume=max(a,min(old_pos,b-1)) if interval else old_pos
            if self.start(entries,selection,start_ms=resume,
                          duration_ms=self._duration_ms) and paused:
                self.pause()
        return True

    def _decode(self,proc,channels):
        size=BLOCK*channels*4
        tail=bytearray()
        try:
            while not self._done.is_set():
                chunk=proc.stdout.read(size*3)
                if not chunk:break
                tail.extend(chunk)
                while len(tail)>=size and not self._done.is_set():
                    data=bytes(tail[:size])
                    del tail[:size]
                    frame=np.frombuffer(data,dtype="<f4").reshape(
                        BLOCK,len(self._names),2).copy()
                    while not self._done.is_set():
                        try:self._queue.put(frame,timeout=.05);break
                        except queue.Full:continue
        except (OSError,ValueError):
            pass
        finally:self._eof=True

    def _callback(self,outdata,frames,timing,status):
        outdata.fill(0)
        # CoreAudio/FANTOM requiere 4 canales a 48 kHz; mezclar solo L/R.
        # El resto queda a cero, sin alterar los VU ni las ganancias.
        stereo=outdata[:,:2]
        if not self._running or self._paused:return
        try:chunk=self._queue.get_nowait()
        except queue.Empty:
            self.underruns+=1
            self.master_peaks=(0.,0.);self.track_peaks={};self.last_mix_level=0.
            return
        if len(chunk)!=frames:
            self.master_peaks=(0.,0.);self.track_peaks={};self.last_mix_level=0.
            return
        names=self._names
        selected=self._selected
        # Ganancias procedentes de los faders ÚNICOS del Mezclador.
        # Lectura atómica de dict inmutable sustituido en la GUI.
        volumes=self._volumes
        target=np.fromiter((float(volumes.get(name,1.))
                            if name in selected else 0. for name in names),
                           dtype=np.float32,count=len(names))
        previous=self._gain_state
        if previous.size!=len(target):previous=np.zeros(len(target),dtype=np.float32)
        if np.array_equal(previous,target):
            mask=np.flatnonzero(target)
            if mask.size:
                # Importante: también en régimen ESTABLE aplicar las
                # ganancias a cada pista. La suma sin target provocaba
                # que cualquier fader mayor de cero sonase al 100 %.
                stereo[:]=np.einsum(
                    "fsc,s->fc",chunk[:,mask,:],target[mask],optimize=False)
        else:
            # Fundido de 10,7 ms para evitar clics al marcar/desmarcar.
            fades=(previous[None,:]+self._fade[:,None]*(target-previous)[None,:])
            stereo[:]=np.einsum('fsc,fs->fc',chunk,fades,optimize=False)
            self._gain_state=target
        # Medición PRE-canal real, con la misma ganancia y mute que se
        # aplican al mezclador (ninguna barra inventada a partir del máster).
        if np.array_equal(previous,target):
            measured=np.max(np.abs(chunk),axis=0)*target[:,None]
        else:
            measured=np.max(np.abs(chunk*fades[:,:,None]),axis=0)
        self.track_peaks={name:(float(measured[i,0]),float(measured[i,1]))
                          for i,name in enumerate(names)}
        # Suma a ganancia unitaria: añadir pistas no atenúa las ya activas.
        # El limitador protege la salida ante sobrecarga real.
        stereo[:]*=self._master_volume
        peak=float(np.max(np.abs(stereo)))
        if peak>.95:stereo[:]*=.95/peak
        self._frames_played+=frames
        self.blocks+=1
        self.last_mix_level=float(np.max(np.abs(stereo)))
        peaks=np.max(np.abs(stereo),axis=0)
        self.master_peaks=(float(peaks[0]),float(peaks[1]))
        if self._last_mask_applied_ns<self._last_mask_update_ns:
            self._last_mask_applied_ns=time.monotonic_ns()

    def _make_command(self,start_ms):
        n=len(self._files)
        from compositor_session import native_audio_tool
        cmd=[native_audio_tool("ffmpeg"),"-nostdin","-hide_banner","-loglevel","error"]
        for file in self._files:
            source_ms=(self._loop_interval[0] if self._loop_seamless
                       and self._loop_interval is not None else start_ms)
            if source_ms:cmd+=["-ss",f"{source_ms/1000:.3f}"]
            cmd+=["-i",str(file)]
        remain=max(.1,(self._duration_ms-start_ms)/1000/self._playback_speed)
        filters=[]
        tempo=("" if abs(self._playback_speed-1.0)<.0001 else
               f"atempo={self._playback_speed:.4f},")
        if self._loop_seamless and self._loop_interval is not None:
            a,b=self._loop_interval
            span=(b-a)/1000/self._playback_speed
            size=max(1,round(span*RATE))
            skip=(start_ms-a)/1000/self._playback_speed
            for i in range(n):
                filters.append(
                    f"[{i}:a:0]aresample={RATE}:filter_size=64:"
                    "phase_shift=10:exact_rational=1,"
                    "aformat=sample_fmts=flt:channel_layouts=stereo,"+tempo+
                    f"apad,atrim=duration={span:.7f},"
                    f"aloop=loop=-1:size={size}:start=0,"
                    f"atrim=start={skip:.7f},asetpts=PTS-STARTPTS[s{i}]")
        else:
            for i in range(n):
                filters.append(
                    f"[{i}:a:0]aresample={RATE}:filter_size=64:"
                    "phase_shift=10:exact_rational=1,"
                    "aformat=sample_fmts=flt:channel_layouts=stereo,"+tempo+
                    f"apad,atrim=duration={remain:.4f}[s{i}]")
        filters.append("".join(f"[s{i}]" for i in range(n))+
                       f"amerge=inputs={n}[out]")
        return cmd+["-filter_complex",";".join(filters),
                    "-map","[out]","-f","f32le","-ar",str(RATE),
                    "-ac",str(n*2),"pipe:1"]

    def start(self,entries,selected,start_ms=0,duration_ms=None):
        self.stop()
        tracks=[(name,Path(path).resolve()) for name,path in entries
                if Path(path).is_file()]
        if not tracks:return False
        self._names=[name for name,_ in tracks]
        self._files=[path for _,path in tracks]
        self._selected=frozenset(selected)&frozenset(self._names)
        try:
            self._duration_ms=(int(duration_ms) if duration_ms and duration_ms>0
                else round(max(probe_audio(path)["duration"]
                               for path in self._files)*1000))
        except (ValueError,OSError,KeyError) as exc:
            self.error.emit("No se pudo abrir el audio: "+str(exc));return False
        start_ms=max(0,min(int(start_ms),max(0,self._duration_ms-500)))
        if self._loop_seamless and self._loop_interval is not None:
            a,b=self._loop_interval
            # Si el archivo ha cambiado de duración, volver al modo normal.
            if b>self._duration_ms:
                self._loop_seamless=False
            else:
                start_ms=max(a,min(start_ms,b-1))
        self._start_ms=start_ms
        self._position_ms=start_ms
        self._frames_played=0
        self._gain_state=np.zeros(len(self._names),dtype=np.float32)
        self.track_peaks={name:(0.,0.) for name in self._names}
        self.master_peaks=(0.,0.)
        self._paused=False
        self._eof=False
        self.underruns=0
        self.output_xruns=0
        self.callback_overruns=0
        self.callback_errors=0
        self.last_callback_error=""
        self.last_callback_ms=0.
        self.max_callback_ms=0.
        self.blocks=0
        self._queue=queue.Queue(maxsize=MAX_PENDING)
        self._done.clear()
        cmd=self._make_command(start_ms)
        try:
            self._decoder=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            self._decode_thread=threading.Thread(
                target=self._decode,args=(self._decoder,len(self._names)*2),
                name="StemMIDI-PCM-Salida",daemon=True)
            self._decode_thread.start()
            selected_sink=AudioRoute.current_id()
            if os.environ.get("STEMMIDI_TEST_DUMMY_AUDIO")=="1":
                self._stream=_DummyStream(self._callback)
            elif sys.platform in ("darwin","win32"):
                from native_listen import resolve_qt_output
                index,channels=resolve_qt_output(selected_sink,RATE)
                # Nueva ruta CoreAudio: el callback de salida es 100% C++.
                # DSP/VST se ejecuta en un hilo productor fuera del render thread.
                # Mantener PortAudio disponible para recuperación y comparación.
                use_native=(sys.platform=="darwin" and
                            os.environ.get("STEMMIDI_COREAUDIO_NATIVE","1")!="0")
                self.native_output_error=""
                if use_native:
                    try:
                        from native_coreaudio_stream import NativeCoreAudioStream
                        device_name=str(sd.query_devices(index)["name"])
                        self._stream=NativeCoreAudioStream(
                            self._callback,device_name,channels,RATE,BLOCK)
                    except Exception as native_error:
                        self.native_output_error=str(native_error)
                        self._stream=None
                if self._stream is None:
                    self._stream=sd.OutputStream(
                        samplerate=RATE,channels=channels,dtype="float32",
                        blocksize=BLOCK,latency="low",device=index,
                        callback=self._callback)
            else:
                # PulseAudio es una API Linux, nunca forzar device="pulse"
                # en CoreAudio ni en WASAPI.
                old_sink=os.environ.get("PULSE_SINK")
                if selected_sink:os.environ["PULSE_SINK"]=selected_sink
                try:
                    self._stream=sd.OutputStream(
                        samplerate=RATE,channels=2,dtype="float32",
                        blocksize=BLOCK,latency="low",device="pulse",
                        callback=self._callback)
                finally:
                    if old_sink is None:os.environ.pop("PULSE_SINK",None)
                    else:os.environ["PULSE_SINK"]=old_sink
            # Solo se acumulan ~128 ms de PCM SIN MEZCLAR.
            # El mute responde al siguiente bloque de 10.7 ms.
            # Prebuffer de 64 ms: evita el primer underflow mientras
            # FFmpeg abre el FLAC y crea sus primeros bloques PCM.
            # Acotado: nunca atascar el transporte si falla el decodificador.
            start_deadline=time.monotonic()+.65
            while self._queue.qsize()<6 and not self._eof and time.monotonic()<start_deadline:
                time.sleep(.004)
            self._running=True
            try:
                self._stream.start()
            except Exception as stream_error:
                from native_coreaudio_stream import NativeCoreAudioStream
                if not isinstance(self._stream,NativeCoreAudioStream):
                    raise
                self.native_output_error=str(stream_error)
                self._stream.close()
                self._stream=sd.OutputStream(
                    samplerate=RATE,channels=channels,dtype="float32",
                    blocksize=BLOCK,latency="low",device=index,
                    callback=self._callback)
                self._stream.start()
            self.changed.emit()
            return True
        except Exception as exc:
            self.error.emit("No se pudo abrir la salida multipista: "+str(exc))
            self.stop()
            return False

    def set_master_volume(self,value):
        """Ganancia maestra real en el callback de salida PCM."""
        self._master_volume=max(0.,min(1.5,float(value)))

    def set_speed(self,value):
        """Tempo de escucha real FFmpeg, sin modificar archivos."""
        value=max(.5,min(2.,float(value)))
        if abs(value-self._playback_speed)<.0001:return
        old_position=self.position() if self._running else 0
        tracks=list(zip(self._names,self._files))
        selected=set(self._selected)
        was_paused=self._paused
        self._playback_speed=value
        if self._running and tracks:
            if self.start(tracks,selected,start_ms=old_position,
                          duration_ms=self._duration_ms) and was_paused:
                self.pause()

    def set_track_levels(self,levels):
        """Reutilizar los faders globales sin reiniciar la reproducción."""
        self._volumes={name:max(0.,min(1.5,float(level)))
                       for name,level in levels.items()}

    def set_enabled(self,name,enabled):
        if name not in self._names:return False
        before=self._selected
        selected=set(before)
        if enabled:selected.add(name)
        else:selected.discard(name)
        if before==frozenset(selected):return True
        self._selected=frozenset(selected)
        self._last_mask_update_ns=time.monotonic_ns()
        self.changed.emit()
        return True

    def pause(self):
        if not self.running:return
        if self._paused:
            self._paused=False
            if self._stream:self._stream.start()
        else:
            if self._stream:self._stream.stop()
            self._paused=True
        self.changed.emit()

    def seek(self,position_ms):
        if not self._files:return False
        entries=list(zip(self._names,self._files))
        selection=self._selected
        was_paused=self._paused
        if not self.start(entries,selection,start_ms=position_ms,
                          duration_ms=self._duration_ms):return False
        if was_paused:self.pause()
        return True

    def stop(self):
        self._running=False
        self._done.set()
        if self._stream is not None:
            try:self._stream.stop();self._stream.close()
            except Exception:pass
        self._stream=None
        if self._decoder is not None:
            try:
                if self._decoder.poll() is None:self._decoder.terminate()
                self._decoder.wait(timeout=.4)
            except (OSError,subprocess.TimeoutExpired):
                try:self._decoder.kill();self._decoder.wait(timeout=.4)
                except Exception:pass
            try:
                if self._decoder.stdout:self._decoder.stdout.close()
            except OSError:pass
        self._decoder=None
        self._paused=False
        self.master_peaks=(0.,0.)
        self.track_peaks={}
        self.changed.emit()
