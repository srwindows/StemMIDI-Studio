"""Native PortAudio callback and stereo DSP: the render thread never enters Python."""
import ctypes as C
from pathlib import Path
import numpy as np
import sounddevice as sd
P=C.c_void_p
F=C.c_float
D=C.c_double
I=C.c_int
U=C.c_ulong
F11=F*11
_lib=None
def native():
 global _lib
 if _lib is None:
  from studio_paths import resource_root
  paths=(Path(__file__).resolve().parent/'assets/libstemmidi_midi_monitor.dylib',resource_root(__file__)/'assets/libstemmidi_midi_monitor.dylib')
  lib=C.CDLL(str(next(p for p in paths if p.is_file())))
  for name,res,args in (
   ('stem_dsp_create',P,[F]),('stem_dsp_destroy',None,[P]),('stem_dsp_config',None,[P,C.POINTER(F)]),('stem_dsp_process',None,[P,P,U]),('stem_dsp_gr',None,[P,C.POINTER(F)]),
   ('stem_engine_create',P,[F,P,C.POINTER(P),I]),('stem_engine_destroy',None,[P]),('stem_engine_config',None,[P,C.POINTER(F)]),('stem_engine_send',None,[P,I,I,I,I]),('stem_engine_stats',None,[P,C.POINTER(D)]),('stem_engine_mix',None,[P,F,F,F]),('stem_engine_track_levels',None,[P,C.POINTER(D)])):
   f=getattr(lib,name);f.restype=res;f.argtypes=args
  _lib=lib
 return _lib
KEYS=('gain','bass','mid','treble','compressor','reverb','chorus','ceiling')
def config(settings=None,base=1.,level=1.,pan=0.):
 from director_soundfont import DEFAULT
 v=settings.values if settings is not None else DEFAULT
 return F11(*(v[k] for k in KEYS),base,level,pan)
def calibration(bank,rate,channel,fid,bankno,program,*,recording=False):
 """Measure representative velocities without changing any recorded MIDI data."""
 lib,_,s,_=bank
 peaks=[]
 lib.fluid_synth_set_reverb_on(s,-1,0);lib.fluid_synth_set_chorus_on(s,-1,0)
 for note in (48,60,72) if channel!=9 else (36,38,42):
  lib.fluid_synth_all_sounds_off(s,channel)
  lib.fluid_synth_program_select(s,channel,fid,bankno,program)
  lib.fluid_synth_noteon(s,channel,note,90)
  pcm=np.zeros((int(rate*.12),2),np.float32);p=P(pcm.ctypes.data)
  lib.fluid_synth_write_float(s,len(pcm),p,0,2,p,1,2)
  peaks.append(float(np.max(np.abs(pcm))))
  lib.fluid_synth_noteoff(s,channel,note)
 lib.fluid_synth_system_reset(s)
 lib.fluid_synth_all_sounds_off(s,channel)
 pcm=np.zeros((int(rate*.1),2),np.float32);ptr=P(pcm.ctypes.data)
 lib.fluid_synth_write_float(s,len(pcm),ptr,0,2,ptr,1,2)
 lib.fluid_synth_set_reverb_on(s,-1,1);lib.fluid_synth_set_chorus_on(s,-1,1)
 lib.fluid_synth_program_select(s,channel,fid,bankno,program)
 peak=max(.001,float(np.median(peaks)))
 if recording:
  # Target the representative velocity at -3.75 dBFS with nominal
  # SoundFont gain; avoid forcing every soft note against the limiter.
  return max(.05,min(100.,.65/(peak*10**(.9))))
 return max(2.,min(24.,.35/(peak*10**(.9))))
class NativeDSP:
 def __init__(self,settings,rate,base=1.):
  self.settings=settings;self.rate=rate;self.base=base;self.lib=native();self.handle=None;self.reset()
 def reset(self):
  if self.handle:self.lib.stem_dsp_destroy(self.handle)
  self.handle=self.lib.stem_dsp_create(self.rate);self.last=None
 def process(self,out):
  if not len(out):return
  params=tuple(config(self.settings,self.base))
  if params!=self.last:self.lib.stem_dsp_config(self.handle,F11(*params));self.last=params
  self.lib.stem_dsp_process(self.handle,P(out.ctypes.data),len(out))
 @property
 def reduction(self):
  a=(F*2)();self.lib.stem_dsp_gr(self.handle,a);return tuple(a)
 def __del__(self):
  if getattr(self,'handle',None):self.lib.stem_dsp_destroy(self.handle);self.handle=None
class Params(C.Structure):
 _fields_=[('device',I),('channelCount',I),('sampleFormat',U),('suggestedLatency',D),('hostApiSpecificStreamInfo',P)]
class Info(C.Structure):
 _fields_=[('structVersion',I),('inputLatency',D),('outputLatency',D),('sampleRate',D)]
class NativeStream:
 def __init__(self,bank,device,rate,block,channel,settings,base,level,pan):
  self.lib=native();self.pa=C.CDLL(sd._libname);self.handle=None;self.stream=P();self.settings=settings;self.base=base;self.level=level;self.pan=pan;self.seq_mix=None
  for name,res,args in (
   ('Pa_OpenStream',I,[C.POINTER(P),P,C.POINTER(Params),D,U,U,P,P]),('Pa_StartStream',I,[P]),('Pa_AbortStream',I,[P]),('Pa_CloseStream',I,[P]),('Pa_IsStreamActive',I,[P]),('Pa_GetStreamInfo',C.POINTER(Info),[P]),('Pa_GetErrorText',C.c_char_p,[I])):
   f=getattr(self.pa,name);f.restype=res;f.argtypes=args
  lib,_,s,_=bank
  names=('fluid_synth_write_float','fluid_synth_noteon','fluid_synth_noteoff','fluid_synth_cc','fluid_synth_pitch_bend','fluid_synth_channel_pressure','fluid_synth_key_pressure')
  funcs=(P*7)(*(C.cast(getattr(lib,n),P).value if hasattr(lib,n) else None for n in names))
  self.handle=self.lib.stem_engine_create(rate,s,funcs,channel)
  try:
   self.update();info=sd.query_devices(device,'output');p=Params(device,2,1,float(info['default_low_output_latency']),None)
   self.check(self.pa.Pa_OpenStream(C.byref(self.stream),None,C.byref(p),rate,block,0,C.cast(self.lib.stem_callback,P),self.handle))
   self.latency=float(self.pa.Pa_GetStreamInfo(self.stream).contents.outputLatency)
  except Exception:self.close();raise
 def check(self,result):
  if result<0:raise RuntimeError(self.pa.Pa_GetErrorText(result).decode())
 def update(self):
  if self.handle:
   if self.seq_mix is not None:
    self.lib.stem_engine_config(self.handle,config(self.settings,self.base,1.,0.))
    self.lib.stem_engine_mix(self.handle,*self.seq_mix)
   else:self.lib.stem_engine_config(self.handle,config(self.settings,self.base,self.level,self.pan))
 def track_levels(self):
  a=(D*4)()
  if self.handle:self.lib.stem_engine_track_levels(self.handle,a)
  return tuple(a)
 def start(self):self.check(self.pa.Pa_StartStream(self.stream))
 @property
 def active(self):return bool(self.stream and self.pa.Pa_IsStreamActive(self.stream)==1)
 def send(self,msg):
  if not self.handle:return
  t=msg.type
  if t in ('note_on','note_off'):a,b=msg.note,msg.velocity;code=1 if t=='note_on' else 2
  elif t=='control_change':
   if msg.control in (0,32):return
   code,a,b=3,msg.control,msg.value
  elif t=='pitchwheel':code,a,b=4,msg.pitch+8192,0
  elif t=='aftertouch':code,a,b=5,msg.value,0
  elif t=='polytouch':code,a,b=6,msg.note,msg.value
  else:return
  self.lib.stem_engine_send(self.handle,code,msg.channel,a,b)
 def stats(self):
  a=(D*12)()
  if self.handle:self.lib.stem_engine_stats(self.handle,a)
  return tuple(a)
 def abort(self):
  if self.stream and self.active:self.pa.Pa_AbortStream(self.stream)
 def close(self):
  if self.stream:self.abort();self.pa.Pa_CloseStream(self.stream);self.stream=P()
  if self.handle:self.lib.stem_engine_destroy(self.handle);self.handle=None
