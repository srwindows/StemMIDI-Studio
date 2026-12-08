"""Director-only persistent audition bank and post-synthesis stereo DSP."""
from pathlib import Path
import os,json,math,sys
import numpy as np
from soundfont_catalog import system_soundfont,presets
from stemmidi_fallback_fx import IntegratedReverb
DEFAULT=dict(gain=18,bass=0,mid=0,treble=0,compressor=0,reverb=0,chorus=0,ceiling=-1)
LIMITS=dict(gain=(-60,30),bass=(-12,12),mid=(-12,12),treble=(-12,12),compressor=(0,100),reverb=(0,100),chorus=(0,100),ceiling=(-12,-1))
class SoundSettings:
 def __init__(self):
  self.file=Path(os.environ['STEMMIDI_WORKSPACE'])/'director_soundfont.json';self.path=None;self.original=False;self.values=DEFAULT.copy();self.notice='';self.listeners=[]
  try:
   q=json.loads(self.file.read_text());self.original=bool(q.get('original',False))
   for k,(lo,hi) in LIMITS.items():self.values[k]=max(lo,min(hi,int(q.get(k,DEFAULT[k]))))
   if q.get('bank'):self.set_bank(q['bank'],False)
  except (OSError,ValueError,TypeError) as ex:
   if self.file.exists():self.notice='Banco guardado no disponible: '+str(ex)+'. Se usa el banco integrado.'
 def bank(self):return self.path or system_soundfont()
 def set_bank(self,path,save=True):
  if path:
   p=Path(path).expanduser().resolve();entries=presets(p)
   if not entries:raise ValueError('El SF2 no contiene instrumentos')
   self.path=p
  else:self.path=None
  if save:self.save()
 def save(self):
  self.file.parent.mkdir(parents=True,exist_ok=True);tmp=self.file.with_suffix('.tmp')
  tmp.write_text(json.dumps(dict(bank=str(self.path) if self.path else '',original=self.original,**self.values),ensure_ascii=False));tmp.replace(self.file)
 def set_value(self,k,v):
  lo,hi=LIMITS[k];self.values=dict(self.values,**{k:max(lo,min(hi,int(v)))});self.save()
  for fn in tuple(self.listeners):fn()
 def watch(self,fn):
  if fn not in self.listeners:self.listeners.append(fn)
 def unwatch(self,fn):
  if fn in self.listeners:self.listeners.remove(fn)
class DirectorDSP:
 def __init__(self,settings,rate):
  self.settings=settings;self.rate=rate;self.reset()
 def reset(self):
  self.rev=IntegratedReverb();self.hist=np.zeros((128,2),np.float32);self.ring=np.zeros((max(64,int(self.rate*.05)),2),np.float32);self.pos=0;self.phase=0;self.envelope=1.
  n=np.arange(129)-64;window=np.hamming(129)
  def low(hz):
   k=2*hz/self.rate*np.sinc(2*hz/self.rate*n)*window;return k/k.sum()
  self.lo=low(260);self.hi=low(3200)
 def process(self,out):
  if not len(out):return
  v=self.settings.values;out*=10**(v['gain']/20)
  # Linear-phase three-band EQ, delay aligned equally across all bands.
  if any(v[k] for k in ('bass','mid','treble')):
   a=np.concatenate((self.hist,out),axis=0);lo=np.column_stack([np.convolve(a[:,i],self.lo,'valid') for i in range(2)]);hi=np.column_stack([np.convolve(a[:,i],self.hi,'valid') for i in range(2)]);dry=a[64:64+len(out)]
   self.hist=a[-128:].copy();out[:]=lo*10**(v['bass']/20)+(hi-lo)*10**(v['mid']/20)+(dry-hi)*10**(v['treble']/20)
  else:self.hist=np.concatenate((self.hist,out),axis=0)[-128:].copy()
  if v['chorus']:
   n=len(out);ring=self.ring;mix=v['chorus']/100*.5
   # Vectorized chunks shorter than the minimum delay preserve the ring
   # dependency without a Python loop for each individual sample.
   step=2*math.pi*.35/self.rate;chunk=max(1,int(.018*self.rate)-2)
   for start in range(0,n,chunk):
    buf=out[start:start+chunk];idx=np.arange(len(buf));pos=(self.pos+idx)%len(ring)
    delays=(.022+.004*np.sin(self.phase+step*idx))*self.rate
    at=(pos-delays)%len(ring);j=at.astype(int);f=(at-j)[:,None]
    wet=ring[j]*(1-f)+ring[(j+1)%len(ring)]*f;ring[pos]=buf
    buf[:]=buf*(1-mix)+wet[:,::-1]*mix
    self.pos=(self.pos+len(buf))%len(ring);self.phase=(self.phase+step*len(buf))%(2*math.pi)
  if v['reverb']:
   self.rev.wet_level=v['reverb']/100*.65;self.rev.dry_level=1.;out[:]=self.rev.process(out,self.rate)
  if v['compressor']:
   peak=np.maximum(np.max(np.abs(out),axis=1),1e-8);threshold=10**(-24/20);ratio=1+v['compressor']/100*7
   desired=np.minimum(1.,(np.maximum(peak,threshold)/threshold)**(1/ratio-1));gain=np.empty(len(out),np.float32);env=self.envelope;attack=math.exp(-1/(.008*self.rate));release=math.exp(-1/(.15*self.rate))
   for i,d in enumerate(desired):
    c=attack if d<env else release;env=c*env+(1-c)*d;gain[i]=env
   self.envelope=env;out*=gain[:,None]
  ceiling=10**(v['ceiling']/20);peak=np.max(np.abs(out),axis=1);out*=np.minimum(1.,ceiling/np.maximum(peak,1e-8))[:,None]

if sys.platform=='darwin':
 from native_midi_audio import NativeDSP as DirectorDSP
