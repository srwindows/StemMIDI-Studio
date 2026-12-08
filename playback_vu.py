"""PCM peak/RMS preview metering, synchronized with playback at native sample rate."""
from __future__ import annotations
import subprocess, threading, math
from pathlib import Path
import numpy as np
from PySide6.QtCore import QTimer
from widgets import StereoMeter

ZERO=(0.,0.,0.,0.)
class MeasuredPlaybackVU:
    FRAME_MS=100
    def __init__(self,player,layout):
        self.player=player
        self.meter=StereoMeter(player)
        self.meter.setMinimumHeight(53);self.meter.setMaximumHeight(69)
        self.meter.setToolTip("Pico actual L/R y pico retenido del PCM real, en dBFS después del volumen digital.")
        layout.addWidget(self.meter)
        self.levels=[];self.generation=0;self.running_process=None
        self._last_index=None
        self.timer=QTimer(player);self.timer.setInterval(50);self.timer.timeout.connect(self.update);player.playStateChanged.connect(self.play_state)
    def play_state(self,playing):
        if playing:self.timer.start()
        else:
            self.timer.stop();self._last_index=None;self.meter.set_levels(*ZERO)
    def load(self,path):
        self.stop();gen=self.generation
        candidate=Path(path)
        if not candidate.is_file():return
        # Qt widgets are read only on their owner thread.
        native=bool(getattr(self.player,"_native_qt",False))
        eq=getattr(self.player,"_preview_eq",(0,0,0))
        comp_cfg=getattr(self.player,"_preview_compressor",None)
        widget=getattr(self.player,"channel_mode",None)
        mode_name=widget.currentText() if widget is not None else None
        levels=self.levels
        def analyze():
            proc=None
            try:
                from compositor_session import native_audio_tool
                from audio_import import probe_audio
                info=probe_audio(candidate);rate=info["rate"] or 44100
                filters=[]
                # On macOS QMediaPlayer doesn't apply the FFplay EQ chain.
                # Meter only the signal actually routed, never a virtual EQ.
                if not native:
                    bass,mid,treble=eq
                    if bass:filters.append(f"bass=g={bass}:f=180")
                    if mid:filters.append(f"equalizer=f=1200:t=q:w=1:g={mid}")
                    if treble:filters.append(f"treble=g={treble}:f=3600")
                    if filters:filters.append("alimiter=limit=0.95")
                    comp=comp_cfg
                    if comp is not None:
                        threshold,ratio,attack,release=comp
                        linear=10**(threshold/20)
                        filters.append(f"acompressor=threshold={linear:.6f}:ratio={ratio}:attack={attack}:release={release}:makeup=1")
                    if mode_name is not None and info["channels"]>=2:
                        mode=mode_name
                        pan={"Mono (L+R)":"pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1",
                             "Solo izquierdo":"pan=stereo|c0=c0|c1=c0","Solo derecho":"pan=stereo|c0=c1|c1=c1"}.get(mode)
                        if pan:filters.insert(0,pan)
                # Duplicate mono at unity across channels, not a -3 dB
                # arbitrary downmix; stereo and multichannel use FFmpeg map.
                if info["channels"]==1:filters.insert(0,"pan=stereo|c0=c0|c1=c0")
                cmd=[native_audio_tool("ffmpeg"),"-nostdin","-hide_banner","-loglevel","error",
                    "-i",str(candidate),"-map","0:a:0","-ac","2"]
                if filters:cmd+=["-af",",".join(filters)]
                cmd+=["-f","f32le","pipe:1"]
                if gen!=self.generation:return
                proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                if gen!=self.generation:proc.terminate();return
                self.running_process=proc
                # No resampling: retain short sample peaks and final block.
                block=max(1,round(rate*self.FRAME_MS/1000))*8
                while gen==self.generation:
                    raw=proc.stdout.read(block)
                    if not raw:break
                    raw=raw[:len(raw)//8*8]
                    if not raw:continue
                    x=np.frombuffer(raw,dtype="<f4").reshape(-1,2)
                    x=np.nan_to_num(x,nan=0.,posinf=0.,neginf=0.)
                    peak=np.max(np.abs(x),axis=0);rms=np.sqrt(np.mean(x.astype(np.float64)**2,axis=0))
                    if gen!=self.generation:break
                    levels.append(tuple(float(v) for v in (*rms,*peak)))
            except (OSError,ValueError,IndexError,subprocess.SubprocessError):
                return
            finally:
                if proc is not None:
                    if proc.poll() is None:proc.terminate()
                    try:proc.wait(timeout=.5)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
                    if self.running_process is proc:self.running_process=None
        threading.Thread(target=analyze,daemon=True,name="StemMIDI-PreviewVU").start()
    def gain(self):
        player=self.player
        if getattr(player,"_native_qt",False) and hasattr(player,"output"):
            return float(player.output.volume())
        return player.volume.value()/100.
    def sample_at(self,position_ms):
        live=getattr(self.player,"_live_midi",None)
        if live is not None:return live.levels
        index=int(max(0,position_ms)/self.FRAME_MS)
        if not 0<=index<len(self.levels):return ZERO
        gain=self.gain()
        return tuple(max(0.,v*gain) for v in self.levels[index])
    def update(self):
        player=self.player
        live=getattr(player,"_live_midi",None)
        if live is not None and not player._paused:
            self.meter.set_levels(*live.levels);return
        if not (player._qt_active or player._play_process is not None) or player._paused or not self.levels:
            self._last_index=None;self.meter.set_levels(*ZERO);return
        index=int(max(0,player._position())/self.FRAME_MS)
        if not 0<=index<len(self.levels):
            self._last_index=None;self.meter.set_levels(*ZERO);return
        sample=list(self.sample_at(index*self.FRAME_MS));previous=getattr(self,"_last_index",None)
        # Include crossed blocks on ordinary GUI lag; never search through a
        # seek or carry a peak from the old position to a new one.
        if previous is not None and 1<index-previous<=3:
            for i in range(previous+1,index):
                values=self.sample_at(i*self.FRAME_MS)
                sample[2]=max(sample[2],values[2]);sample[3]=max(sample[3],values[3])
        self._last_index=index;self.meter.set_levels(*sample)
    def stop(self):
        self.generation+=1
        old=self.running_process
        if old is not None and old.poll() is None:
            try:old.terminate()
            except (OSError,ProcessLookupError):pass
        self.running_process=None;self.levels=[];self._last_index=None
        self.meter.set_levels(*ZERO)

