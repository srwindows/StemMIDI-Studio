"""Shared low-latency General MIDI audition. Single warm SoundFont, no WAV render."""
from __future__ import annotations
import ctypes as C
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import bisect, threading
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtMultimedia import QMediaDevices
from midi_live_synth import LiveMidiSynth
from soundfont_catalog import system_soundfont
import sounddevice as sd

def limit_director_pcm(out):
    """Linked stereo soft peak ceiling; linear below -1.94 dBFS."""
    if not out.size:return
    peak=np.max(np.abs(out),axis=1)
    mask=peak>.8
    if np.any(mask):
        values=peak[mask]
        out[mask]*=((.8+.18*np.tanh((values-.8)/.18))/values)[:,None]

class MidiAudition:
    def __init__(self):
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='StemMIDI-audition')
        self.future=None;self.bank_key=None;self.bank=None;self.stream=None;self.owner=None
        self.lock=threading.RLock();self.events=[];self.times=[];self.index=0;self.position=0.;self.duration=0.
        self.speed=1.;self.gain=1.;self.paused=False;self.levels=(0.,)*4;self.done=False
        self.timer=QTimer();self.timer.setInterval(30);self.timer.timeout.connect(self.poll)
    @staticmethod
    def route(identity):
        # Match explicit Qt route to the same CoreAudio name; never silently
        # send to a different interface. Default follows the system.
        if not identity or identity=='__system_default__' or identity==bytes(QMediaDevices.defaultAudioOutput().id()).decode('utf-8','replace'):
            dev=sd.default.device[1]
        else:
            q=next((x for x in QMediaDevices.audioOutputs() if bytes(x.id()).decode('utf-8','replace')==identity),None)
            if q is None:raise ValueError('Salida MIDI no encontrada')
            matches=[i for i,x in enumerate(sd.query_devices()) if x['max_output_channels']>=2 and x['name'].casefold()==q.description().casefold()]
            if len(matches)!=1:raise ValueError('Salida MIDI no identificada de forma inequívoca')
            dev=matches[0]
        info=sd.query_devices(dev,'output')
        if info['max_output_channels']<2:raise ValueError('Salida sin estéreo')
        return dev,int(round(info['default_samplerate']))
    @staticmethod
    def make_bank(path,rate):
        lib=LiveMidiSynth._api();settings=lib.new_fluid_settings()
        if not settings:raise RuntimeError('FluidSynth no disponible')
        synth=None
        try:
            lib.fluid_settings_setnum(settings,b'synth.sample-rate',float(rate))
            lib.fluid_settings_setnum(settings,b'synth.gain',.35)
            lib.fluid_settings_setint(settings,b'synth.polyphony',256)
            synth=lib.new_fluid_synth(settings)
            if not synth:raise RuntimeError('FluidSynth no disponible')
            fid=lib.fluid_synth_sfload(synth,str(path).encode(),1)
            if fid<0:raise RuntimeError('SoundFont no disponible')
            lib.fluid_synth_system_reset.argtypes=[C.c_void_p];lib.fluid_synth_system_reset.restype=C.c_int
            return lib,settings,synth,fid
        except Exception:
            if synth:lib.delete_fluid_synth(synth)
            lib.delete_fluid_settings(settings);raise
    def warm(self,identity=None,bank_path=None):
        try:
            dev,rate=self.route(identity);path=bank_path or system_soundfont()
            if not path:raise ValueError('SoundFont no disponible')
            key=(str(path),rate)
            if key==self.bank_key and (self.bank is not None or self.future is not None):return dev,rate
            if self.owner is not None:raise RuntimeError('Motor ocupado')
            if self.future is not None:
                previous=self.future
                if not previous.done():
                    def replace_bank():
                        try:self.dispose(previous.result())
                        except Exception:pass
                        return self.make_bank(path,rate)
                    self.bank_key=key;self.future=self.pool.submit(replace_bank);return dev,rate
                try:self.dispose(previous.result())
                except Exception:pass
                self.future=None
            if self.bank is not None:self.dispose(self.bank);self.bank=None
            self.bank_key=key;self.future=self.pool.submit(self.make_bank,path,rate)
            return dev,rate
        except Exception:return None
    @staticmethod
    def dispose(bank):
        lib,settings,synth,_=bank;lib.delete_fluid_synth(synth);lib.delete_fluid_settings(settings)
    def prepare(self,path):
        return self.pool.submit(LiveMidiSynth._timeline,path)
    def request(self,player,start_ms):
        from preview_player import AudioRoute
        settings=getattr(player,"director_sound",None)
        route=self.warm(AudioRoute.selector_id(),settings.bank() if settings else None)
        if route is None:return False
        self.owner=player;self.start_ms=start_ms;self.device,self.rate=route;self.done=False
        self.timer.start();self.poll();return True
    def poll(self):
        p=self.owner
        if p is None:self.timer.stop();return
        if self.stream is not None:
            if self.done:p._live_finished()
            return
        f=p._midi_events
        if not f.done() or self.future is not None and not self.future.done():return
        try:
            if self.bank is None:
                future=self.future;self.future=None
                self.bank=future.result()
            self.events,self.duration=f.result()
            if not self.events:raise ValueError('MIDI sin eventos')
            settings=getattr(p,'director_sound',None)
            if settings and settings.path:
                from soundfont_catalog import presets
                available={(b,g) for b,g,_ in presets(settings.path)}
                programs=[0]*16;msb=[0]*16;lsb=[0]*16;missing=set()
                for _,m in self.events:
                    ch=getattr(m,'channel',None)
                    if ch is None:continue
                    if m.type=='program_change':programs[ch]=m.program
                    elif m.type=='control_change':
                        if m.control==0:msb[ch]=m.value
                        elif m.control==32:lsb[ch]=m.value
                    elif m.type=='note_on' and m.velocity:
                        b=128 if ch==9 else msb[ch]*128+lsb[ch]
                        if (b,programs[ch]) not in available:missing.add((b,programs[ch]))
                if missing:
                    labels=', '.join(f'banco {b}, instrumento {g+1}' for b,g in sorted(missing))
                    raise ValueError('El SoundFont no contiene '+labels+'. Carga un banco compatible o cambia los instrumentos.')
            self.duration*=1000;self.times=[t*1000 for t,_ in self.events]
            self.speed=float(p.speed.currentData() or 1.);self.director_gain=float(getattr(p,"_midi_audition_gain",1.));self.gain=p.volume.value()/100.*self.director_gain
            self.dsp=None;self.recording_boost=1.
            settings=getattr(p,"director_sound",None)
            if settings:
                from director_soundfont import DirectorDSP
                self.dsp=DirectorDSP(settings,self.rate)
                # The same calibrated gain is used for a recorded single-instrument base.
                import sys
                if sys.platform=='darwin':
                    from native_midi_audio import calibration
                    channels={m.channel for _,m in self.events if m.type=='note_on' and m.velocity}
                    if len(channels)==1:
                        ch=next(iter(channels));programs={m.program for _,m in self.events if m.type=='program_change' and m.channel==ch}
                        banks={m.value for _,m in self.events if m.type=='control_change' and m.channel==ch and m.control in (0,32)}
                        if len(programs)<=1 and not any(banks):
                            self.dsp.base=calibration(self.bank,self.rate,ch,self.bank[3],128 if ch==9 else 0,next(iter(programs),0),recording=bool(getattr(p,'director_recording',False)))
            if getattr(p,'director_recording',False) and self.dsp and not hasattr(self.dsp,'base'):
                from sequencer_record_level import RECORD_BOOST_DB
                self.recording_boost=10**(RECORD_BOOST_DB/20)
            self.seek(self.start_ms);self.paused=False
            self.stream=sd.OutputStream(device=self.device,samplerate=self.rate,channels=2,dtype='float32',blocksize=512,latency='low',callback=self.audio)
            self.stream.start();p._live_started(int(self.duration))
        except Exception as exc:
            self.stop(p);p._live_failed(str(exc))
    def dispatch(self,m):
        lib,_,s,_=self.bank;c=m.channel
        if m.type=='note_on' and m.velocity:lib.fluid_synth_noteon(s,c,m.note,m.velocity)
        elif m.type in ('note_on','note_off'):lib.fluid_synth_noteoff(s,c,m.note)
        elif m.type=='program_change':
            # Native MIDI bank select and drum-channel rules are retained.
            lib.fluid_synth_program_change.argtypes=[C.c_void_p,C.c_int,C.c_int]
            lib.fluid_synth_program_change.restype=C.c_int
            lib.fluid_synth_program_change(s,c,m.program)
        elif m.type=='control_change':lib.fluid_synth_cc(s,c,m.control,m.value)
        elif m.type=='pitchwheel':lib.fluid_synth_pitch_bend(s,c,m.pitch+8192)
        elif m.type=='aftertouch' and hasattr(lib,'fluid_synth_channel_pressure'):lib.fluid_synth_channel_pressure(s,c,m.value)
        elif m.type=='polytouch' and hasattr(lib,'fluid_synth_key_pressure'):lib.fluid_synth_key_pressure(s,c,m.note,m.value)
    def reset(self):
        lib,_,s,_=self.bank;lib.fluid_synth_system_reset(s)
    def seek(self,ms):
        with self.lock:
            self.position=max(0,min(float(ms),self.duration));self.index=bisect.bisect_left(self.times,self.position)
            self.reset()
            if getattr(self,"dsp",None):self.dsp.reset()
            held={};sustained={};pedal=set()
            for _,m in self.events[:self.index]:
                key=(m.channel,getattr(m,'note',None))
                if m.type=='note_on' and m.velocity:
                    held[key]=m.velocity;sustained.pop(key,None)
                elif m.type in ('note_off','note_on'):
                    velocity=held.pop(key,None)
                    if velocity is not None and m.channel in pedal:sustained[key]=velocity
                else:
                    self.dispatch(m)
                    if m.type=='control_change':
                        if m.control==64:
                            if m.value>=64:pedal.add(m.channel)
                            else:
                                pedal.discard(m.channel);sustained={k:v for k,v in sustained.items() if k[0]!=m.channel}
                        elif m.control in (120,123):
                            held={k:v for k,v in held.items() if k[0]!=m.channel};sustained={k:v for k,v in sustained.items() if k[0]!=m.channel}
            lib,_,s,_=self.bank
            for (ch,n),vel in sustained.items():
                lib.fluid_synth_noteon(s,ch,n,vel);lib.fluid_synth_noteoff(s,ch,n)
            for (ch,n),vel in held.items():lib.fluid_synth_noteon(s,ch,n,vel)
    def audio(self,out,frames,time_info,status):
        with self.lock:
            out.fill(0)
            if self.paused or self.done or self.bank is None:return
            lib,_,s,_=self.bank;offset=0;step=1000*self.speed/self.rate;end=self.position+frames*step
            while self.index<len(self.events) and self.times[self.index]<end:
                at=max(offset,min(frames,int((self.times[self.index]-self.position)/step)))
                if at>offset:self.render(out,offset,at-offset,lib,s)
                self.dispatch(self.events[self.index][1]);self.index+=1;offset=at
            if offset<frames:self.render(out,offset,frames-offset,lib,s)
            self.position=end
            if getattr(self,"dsp",None):
                out*=getattr(self,"recording_boost",1.);self.dsp.process(out)
            else:
                out*=self.gain
                if getattr(self,"director_gain",1.)>1.:limit_director_pcm(out)
                else:np.clip(out,-.8414,.8414,out=out)
            self.levels=tuple(float(x) for x in (*np.sqrt(np.mean(out*out,axis=0)),*np.max(np.abs(out),axis=0)))
            if self.position>=self.duration+300:self.done=True
    @staticmethod
    def render(out,offset,count,lib,s):
        addr=out.ctypes.data+offset*8;ptr=C.c_void_p(addr)
        lib.fluid_synth_write_float(s,count,ptr,0,2,ptr,1,2)
    def pause(self):
        with self.lock:self.paused=not self.paused;self.levels=(0.,)*4
    def stop(self,owner):
        if self.owner is not owner:return
        self.timer.stop();stream=self.stream;self.stream=None;self.owner=None
        if stream is not None:
            try:stream.abort();stream.close()
            except Exception:pass
        with self.lock:
            if self.bank is not None:self.reset()
            self.levels=(0.,)*4;self.done=False;self.paused=False
_INSTANCE=None
def service():
    global _INSTANCE
    if _INSTANCE is None:_INSTANCE=MidiAudition()
    return _INSTANCE
