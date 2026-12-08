import ctypes as C,time
def run():
 import numpy as np,mido
 from PySide6.QtWidgets import QApplication
 app=QApplication([])
 from director_midi_monitor import InputMonitor
 from director_soundfont import SoundSettings,DirectorDSP,DEFAULT
 from native_midi_audio import native
 s=SoundSettings();s.values=DEFAULT.copy()
 m=InputMonitor();m.settings=s;m.start(0)
 print('START',m.key,m.blocksize,m.output_latency,m.stream.base,flush=True)
 time.sleep(.08);assert max(m.levels)==0.,m.levels
 print('IDLE_SILENCE_OK',flush=True)
 for n in (48,52,55,60,64,67,72,76):m.send(mido.Message('note_on',note=n,velocity=90))
 time.sleep(.15)
 print('CHORD',m.levels,m.stream.stats(),flush=True)
 frames=m.rendered;under=m.underruns
 lib=C.PyDLL(native()._name);lib.stem_sleep_ms.argtypes=[C.c_int];lib.stem_sleep_ms(350)
 print('GIL',m.rendered-frames,m.underruns-under,m.stream.stats(),flush=True)
 assert m.rendered-frames>12000 and m.underruns-under==0
 assert max(m.levels)>.025
 for n in (48,52,55,60,64,67,72,76):m.send(mido.Message('note_off',note=n))
 for i in range(120):
  for n in (48,55,60,64,67,72):m.send(mido.Message('note_on',note=n,velocity=80))
  time.sleep(.01)
  for n in (48,55,60,64,67,72):m.send(mido.Message('note_off',note=n))
  m.send(mido.Message('control_change',control=1,value=i%128))
 time.sleep(.1);print('POLY',m.stream.stats(),flush=True)
 assert m.stream.stats()[6]==0 and m.max_event_delay<.05 and m.underruns-under<=1
 # MIDI copies from multiple FANTOM zones must not terminate a shared pitch early.
 m.send(mido.Message('control_change',control=120,value=0));time.sleep(.04)
 m.send(mido.Message('note_on',channel=0,note=60,velocity=90))
 m.send(mido.Message('note_on',channel=1,note=60,velocity=90));time.sleep(.08)
 m.send(mido.Message('note_off',channel=1,note=60));time.sleep(.08)
 assert max(m.levels)>.025
 m.send(mido.Message('note_off',channel=0,note=60))
 m.stop();print('POLYPHONY_NATIVE_OK',flush=True)
 # Offline, actual DSP output.
 def process(v,pcm):
  s.values.update(v);d=DirectorDSP(s,48000);out=pcm.copy();d.process(out);return out,d.reduction
 s.values.update(gain=0,compressor=0,reverb=0,chorus=0,ceiling=-1)
 imp=np.zeros((96000,2),np.float32);imp[0]=.7
 out,_=process({'reverb':100},imp);print('REVERB_TAIL',np.max(abs(out[24000:72000])),flush=True);assert np.max(abs(out[24000:72000]))>1e-5
 out,_=process({'reverb':0,'chorus':100},imp);assert np.max(abs(out[500:2000]))>.005 and np.max(abs(out[:,0]-out[:,1]))>.001
 x=np.sin(np.arange(48000)*.1).astype(np.float32);x=np.column_stack((x,x))
 low,_=process({'chorus':0,'compressor':100},x*.025);dry,_=process({'compressor':0},x*.025);assert np.std(low[10000:])>np.std(dry[10000:])*1.3
 a,gr=process({'compressor':100},x*.6);print('COMP',gr,np.std(a[10000:]),flush=True);assert gr[0]>3
 out,gr=process({'compressor':0,'ceiling':-6},x*.9);assert np.max(abs(out))<=10**(-6/20)+1e-6 and gr[1]>3
 print('DSP_NATIVE_OK',flush=True)
