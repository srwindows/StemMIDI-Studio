"""Real-time MIDI input monitoring through the configured audio output."""
import queue,time,sys,threading
import numpy as np
import sounddevice as sd
from preview_midi_live import MidiAudition,limit_director_pcm
from soundfont_catalog import system_soundfont

class InputMonitor:
 def __init__(self):
  self.settings=None;self.dsp=None;self._lock=threading.RLock();self._level_gain=1.;self._pan=0.;self._native=False;self.sequencer=False;self.director_recording=False;self.calibrated_base=2.;self.record_gain=1.;self._track_levels=(0.,)*4;self._seq_mix=(1.,0.,1.);self._meter_frames=0;self._max_event_delay=0.
  self.bank=None;self.stream=None;self.key=None;self.channel=0;self.events=queue.SimpleQueue();self._levels=(0.,)*4;self._rendered=0;self.blocksize=0;self.output_latency=0.;self._underruns=0;self._last_event_delay=0.
 def _stat(self,i,fallback):
  with self._lock:
   if self._native and self.stream is not None:return self.stream.stats()[i]
   return fallback
 @property
 def levels(self):
  with self._lock:
   if self._native and self.stream is not None:
    self.stream.update();return self.stream.stats()[:4]
   return self._levels
 @property
 def rendered(self):return self._stat(4,self._rendered)
 @property
 def underruns(self):return self._stat(5,self._underruns)
 @property
 def last_event_delay(self):return self._stat(7,self._last_event_delay)
 @property
 def max_event_delay(self):return self._stat(8,self._max_event_delay)
 @property
 def reduction(self):
  with self._lock:
   return self.stream.stats()[10:12] if self._native and self.stream else (0.,0.)
 @property
 def level_gain(self):return self._level_gain
 @level_gain.setter
 def level_gain(self,x):
  with self._lock:
   self._level_gain=x
   if self._native and self.stream:self.stream.level=x;self.stream.update()
 @property
 def pan(self):return self._pan
 @pan.setter
 def pan(self,x):
  with self._lock:
   self._pan=x
   if self._native and self.stream:self.stream.pan=x;self.stream.update()
 def set_sequencer_mix(self,gain,volume,pan,master):
  from sequencer_record_level import from_monitor,valid_gain,monitor_base
  from director_soundfont import DEFAULT
  from types import SimpleNamespace
  with self._lock:
   self.record_gain=valid_gain(gain) if gain and gain>1 else from_monitor(self)
   self._seq_mix=(volume,pan,master)
   if self._native and self.stream:
    self.stream.base=monitor_base(self.record_gain);self.stream.settings=SimpleNamespace(values=dict(DEFAULT,gain=0));self.stream.seq_mix=self._seq_mix;self.stream.update()
 @property
 def track_levels(self):
  with self._lock:
   return self.stream.track_levels() if self._native and self.stream and self.sequencer else self._track_levels
 def _config(self):
  with self._lock:
   if self._native and self.stream:self.stream.update()
 @property
 def running(self):
  stream=self.stream
  return stream is not None and stream.active
 def start(self,program,bank_path=None,bank_number=None):
  from preview_player import AudioRoute
  device,rate=MidiAudition.route(AudioRoute.selector_id())
  path=bank_path or (self.settings.bank() if self.settings else system_soundfont())
  if not path:raise RuntimeError('No se encuentra el banco SoundFont')
  bank_number=(128 if program==128 else 0) if bank_number is None else bank_number
  program=0 if program==128 else program;key=(str(path),device,rate,bank_number,program)
  if self.running and self.key==key:return
  self.stop()
  try:
   self.bank=MidiAudition.make_bank(path,rate);lib,_,s,fid=self.bank
   self.channel=9 if bank_number==128 else 0
   if lib.fluid_synth_program_select(s,self.channel,fid,bank_number,program)!=0:
    raise RuntimeError('Instrumento no disponible en SoundFont')
   self.key=key
   if sys.platform=='darwin':
    from native_midi_audio import NativeStream,calibration
    base=calibration(self.bank,rate,self.channel,fid,bank_number,program,recording=self.director_recording and not self.sequencer);self.calibrated_base=base
    self._native=True
    last=None
    for block in (256,512,1024):
     try:
      from sequencer_record_level import RECORD_BOOST_DB
      monitor_base=base
      self.stream=NativeStream(self.bank,device,rate,block,self.channel,self.settings,monitor_base,self.level_gain,self.pan)
      if self.sequencer:self.set_sequencer_mix(None,*self._seq_mix)
      self.stream.start();self.blocksize=block;self.output_latency=self.stream.latency;break
     except Exception as exc:
      last=exc
      if self.stream:self.stream.close()
      self.stream=None
    if self.stream is None:raise last
    if self.settings:self.settings.watch(self._config)
    return
   if self.sequencer:
    from native_midi_audio import calibration
    from sequencer_record_level import limiter,from_monitor,monitor_base
    self.calibrated_base=calibration(self.bank,rate,self.channel,fid,bank_number,program);self.record_gain=from_monitor(self);self.dsp=limiter(rate)
   elif self.settings:
    from director_soundfont import DirectorDSP
    self.dsp=DirectorDSP(self.settings,rate)
   # A 256-frame block doubles the scheduling margin of 128 frames while
   # retaining interactive latency. Never reopen the stream during a take.
   last=None
   for block in (256,512,1024):
    try:
     self.stream=sd.OutputStream(device=device,samplerate=rate,channels=2,dtype='float32',blocksize=block,latency='low',callback=self.audio)
     self.stream.start();self.blocksize=block;self.output_latency=float(self.stream.latency);break
    except Exception as exc:
     last=exc
     if self.stream is not None:
      try:self.stream.close()
      except Exception:pass
     self.stream=None
   if self.stream is None:raise last
  except Exception:
   self.stop();raise
 def send(self,msg):
  with self._lock:
   if self._native:
    if self.stream:self.stream.send(msg)
    return
  if self.stream is not None and msg.type in ('note_on','note_off','control_change','pitchwheel','aftertouch','polytouch'):
   if msg.type=='control_change' and msg.control in (0,32):return
   self.events.put((time.monotonic(),msg.copy(channel=self.channel,time=0)))
 def audio(self,out,frames,time_info,status):
  out.fill(0)
  if status and getattr(status,'output_underflow',False):self._underruns+=1
  if self.bank is None:return
  while True:
   try:stamp,m=self.events.get_nowait()
   except queue.Empty:break
   self._last_event_delay=time.monotonic()-stamp;self._max_event_delay=max(self._max_event_delay,self._last_event_delay);MidiAudition.dispatch(self,m)
  lib,_,s,_=self.bank;MidiAudition.render(out,0,frames,lib,s);
  if self.sequencer:
   from sequencer_record_level import monitor_base
   out*=monitor_base(self.record_gain)
  if self.director_recording and not self.sequencer:
   from sequencer_record_level import RECORD_BOOST_DB
   out*=10**(RECORD_BOOST_DB/20)
  if self.dsp:self.dsp.process(out)
  else:out*=8.;limit_director_pcm(out)
  if self.sequencer:
   v,p,m=self._seq_mix;out[:,0]*=v*min(1.,1.-p);out[:,1]*=v*min(1.,1.+p);self._track_levels=tuple(float(x) for x in (*np.sqrt(np.mean(out*out,axis=0)),*np.max(np.abs(out),axis=0)));out*=m
  else:
   if self.level_gain!=1.:out*=self.level_gain
   if self.pan:out[:,0]*=min(1.,1.-self.pan);out[:,1]*=min(1.,1.+self.pan)
  self._meter_frames+=frames
  if self._meter_frames>=1024:
   self._meter_frames=0;self._levels=tuple(float(x) for x in (*np.sqrt(np.mean(out*out,axis=0)),*np.max(np.abs(out),axis=0)))
  self._rendered+=frames
 def stop(self):
  if self.settings:self.settings.unwatch(self._config)
  with self._lock:
   stream=self.stream;self.stream=None;self._native=False
  if stream is not None:
   try:stream.abort()
   except Exception:pass
   try:stream.close()
   except Exception:pass
  if self.bank is not None:MidiAudition.dispose(self.bank);self.bank=None
  self.events=queue.SimpleQueue();self.key=None;self._levels=(0.,)*4;self.dsp=None
