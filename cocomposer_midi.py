"""Shared MIDI input, harmonic analysis and immutable source-track merge."""
from pathlib import Path
import collections,hashlib,math,io
import mido
NAMES=['Do','Do♯','Re','Mi♭','Mi','Fa','Fa♯','Sol','La♭','La','Si♭','Si']
QUAL={'maj':(0,4,7),'min':(0,3,7),'7':(0,4,7,10),'maj7':(0,4,7,11),'m7':(0,3,7,10),'dim':(0,3,6),'sus4':(0,5,7)}
SUFFIX={'maj':'','min':'m','7':'7','maj7':'maj7','m7':'m7','dim':'dim','sus4':'sus4'}
SCALES={'mayor':(0,2,4,5,7,9,11),'menor natural':(0,2,3,5,7,8,10)}
MAJ=[6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88]
MIN=[6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,2.88]
def digest(data):return hashlib.sha256(data).hexdigest()
def parse(data):
 if len(data)>32*1024*1024:raise ValueError('MIDI demasiado grande (máximo 32 MB).')
 m=mido.MidiFile(file=io.BytesIO(data))
 if m.type==2 or m.ticks_per_beat<=0:raise ValueError('MIDI asíncrono o SMPTE no compatible con una base musical compartida.')
 return m
def chord_name(z):return NAMES[z[0]]+SUFFIX[z[1]] if z else '—'
def analyze(data):
 m=parse(data);tpq=m.ticks_per_beat;notes=[];programs={};active=collections.defaultdict(collections.deque);tempo={0:500000};meters={0:(4,4)};keys={};channels=set();end=0;events=0
 # Merge in actual time order so program changes and notes on separate tracks remain coherent.
 at=0
 for msg in mido.merge_tracks(m.tracks):
  at+=msg.time;end=max(end,at);events+=1
  if events>400000:raise ValueError('Demasiados eventos MIDI para análisis interactivo.')
  if msg.type=='set_tempo':tempo[at]=msg.tempo
  elif msg.type=='time_signature':meters[at]=(msg.numerator,msg.denominator)
  elif msg.type=='key_signature':keys[at]=msg.key
  if msg.is_meta or not hasattr(msg,'channel'):continue
  ch=msg.channel;channels.add(ch)
  if msg.type=='program_change':programs[ch]=msg.program
  elif msg.type=='note_on' and msg.velocity:
   active[ch,msg.note].append((at,msg.velocity,128 if ch==9 else programs.get(ch,0)))
  elif msg.type=='note_off' or msg.type=='note_on':
   q=active[ch,msg.note]
   if q:
    t,v,p=q.popleft()
    if at>t:notes.append((t,at,msg.note,v,p,ch))
 if not notes:raise ValueError('La base no contiene notas MIDI completas.')
 if any(active.values()):raise ValueError('La base tiene notas sin cierre; corrige o vuelve a grabar el MIDI.')
 end=max(end,max(n[1] for n in notes));tonal=[n for n in notes if n[4]!=128];hist=[0.]*12
 for a,b,p,v,pr,c in tonal:hist[p%12]+=(b-a)*(.5+v/254)
 def cor(a,b):
  am=sum(a)/12;bm=sum(b)/12
  den=math.sqrt(sum((x-am)**2 for x in a)*sum((x-bm)**2 for x in b))
  return sum((x-am)*(y-bm) for x,y in zip(a,b))/den if den else 0.
 ranks=sorted([(cor(hist,[prof[(i-r)%12] for i in range(12)]),r,mode) for mode,prof in [('mayor',MAJ),('menor natural',MIN)] for r in range(12)],reverse=True)
 _,tonic,mode=ranks[0];confidence=max(0,ranks[0][0]-ranks[1][0]);scale={(tonic+x)%12 for x in SCALES[mode]}
 # Build exact metric regions, including changes at partial measures.
 bars=[];changes=sorted(meters);t=0
 while t<end:
  i=max(i for i,x in enumerate(changes) if x<=t);num,den=meters[changes[i]]
  length=round(tpq*4*num/den)
  if length<=0:raise ValueError('Métrica MIDI inválida.')
  z=min(t+length,changes[i+1] if i+1<len(changes) else t+length);bars.append((t,z,num,den));t=z
  if len(bars)>256:raise ValueError('La base supera 256 compases.')
 # Infer harmony at metric pulses, with bass and previous-chord continuity.
 pulses=[];prior=None;ordered=sorted(tonal);cursor=0;sounding=[]
 for j,(a,b,num,den) in enumerate(bars):
  step=max(1,round(tpq*4/den))
  for lo in range(a,b,step):
   hi=min(b,lo+step)
   while cursor<len(ordered) and ordered[cursor][0]<hi:sounding.append(ordered[cursor]);cursor+=1
   sounding=[n for n in sounding if n[1]>lo];w=[0.]*12
   for st,en,p,v,pr,ch in sounding:w[p%12]+=max(0,min(en,hi)-max(st,lo))*(.5+v/254)
   bass=min((n[2] for n in sounding),default=None);total=sum(w)
   if not total:chord=prior
   else:
    def score(z):
     r,k=z;pcs={(r+i)%12 for i in QUAL[k]};fit=sum(w[i] for i in pcs)/total
     missing=sum(w[i]==0 for i in pcs);return fit-.085*missing-.045*len(pcs-scale)+(.16 if bass is not None and r==bass%12 else 0)+(.075 if z==prior else 0)+(.04 if r==tonic else 0)
    chord=max(((r,k) for r in range(12) for k in QUAL),key=score)
   if chord:prior=chord
   pulses.append((lo,hi,chord))
 dominant=[]
 for lo,hi,_,_ in bars:
  counts=collections.Counter(z for a,b,z in pulses if lo<=a<hi and z)
  dominant.append(counts.most_common(1)[0][0] if counts else None)
 density=[sum(lo<=n[0]<hi for n in notes) for lo,hi,_,_ in bars]
 return dict(tpq=tpq,bpm=round(mido.tempo2bpm(tempo[0])),tempo_changes=len(tempo),meter=list(meters[0]),meter_changes=len(meters),bars=len(bars),boundaries=bars,pulses=pulses,chords=dominant,tonic=tonic,mode=mode,confidence=round(confidence,3),tonal=bool(tonal),key_signature=keys.get(0),programs=sorted(set(n[4] for n in notes)),notes=len(notes),channels=sorted(channels),density=density,velocity=[min(n[3] for n in notes),max(n[3] for n in notes)],duration_ticks=end,sha=digest(data),events=notes)
def save_recording(messages,tpq,bpm,meter,end_tick,program,take_id=None):
 m=mido.MidiFile(type=1,ticks_per_beat=tpq);t=m.add_track('Interpretación');t.append(mido.MetaMessage('set_tempo',tempo=mido.bpm2tempo(bpm),time=0));t.append(mido.MetaMessage('time_signature',numerator=meter[0],denominator=meter[1],time=0))
 if take_id is not None:t.append(mido.MetaMessage('text',text='StemMIDI take '+str(take_id),time=0))
 ch=9 if program==128 else 0
 if ch!=9:t.append(mido.Message('program_change',channel=ch,program=program,time=0))
 last=0;active=collections.Counter()
 for tick,msg in messages:
  if msg.type not in ('note_on','note_off','control_change','pitchwheel','aftertouch','polytouch'):continue
  if msg.type=='control_change' and msg.control in (0,32):continue
  tick=max(last,min(end_tick,int(tick)));t.append(msg.copy(channel=ch,time=tick-last));last=tick
  if msg.type=='note_on' and msg.velocity:active[msg.note]+=1
  elif msg.type in ('note_off','note_on') and active[msg.note]:active[msg.note]-=1
 for pitch,n in active.items():
  for _ in range(n):t.append(mido.Message('note_off',channel=ch,note=pitch,velocity=0,time=end_tick-last));last=end_tick
 t.append(mido.Message('control_change',channel=ch,control=64,value=0,time=end_tick-last));t.append(mido.MetaMessage('end_of_track',time=0))
 out=io.BytesIO();m.save(file=out);return out.getvalue()
