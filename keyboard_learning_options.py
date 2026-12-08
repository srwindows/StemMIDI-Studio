"""Optional compositional preferences learned locally from explicitly selected takes."""
import collections,math,bisect
import numpy as np
DIMENSIONS=('dynamics','articulation','legato','harmony')
def dimensions(model):
 return set(model.get('dimensions',('dynamics','articulation')))
def learn(samples,program,selected):
 harmony=collections.Counter();trans=collections.Counter();linked=total=0;chord_bars=0
 for a in samples:
  ev=sorted((st,en,pi,v) for st,en,pi,v,pr,ch in a['events'] if pr==program)
  if not ev:continue
  by=collections.defaultdict(list)
  for st,en,pi,v in ev:by[st].append((en,pi))
  ats=sorted(by)
  for t,nxt in zip(ats,ats[1:]):
   if len(by[t])!=1 or len(by[nxt])!=1:continue
   end,pi=by[t][0];gap=nxt-t
   if gap<=0 or gap>2*a['tpq']:continue
   total+=1;linked+=int(end>=nxt-max(1,round(a['tpq']*.035)))
  # Only learn harmony from actual simultaneous chord evidence, not guessed single-note melodies.
  if program==128:continue
  chord_attacks=[];sounding=[]
  # Overlapping tones count even if the player's fingers do not strike on the same MIDI tick.
  for t in ats:
   sounding=[(en,pi) for en,pi in sounding if en>t+max(1,a['tpq']*.04)]
   sounding.extend((en,pi) for en,pi in by[t] if en>t+max(1,a['tpq']*.04))
   if len({pi%12 for _,pi in sounding})>=3:chord_attacks.append(t)
  if not chord_attacks:continue
  tonic=a['tonic'];last=None
  for j,(lo,hi,_,_) in enumerate(a['boundaries']):
   if bisect.bisect_left(chord_attacks,lo)==bisect.bisect_left(chord_attacks,hi) or not a['chords'][j]:
    last=None;continue
   r,q=a['chords'][j];v=f'{(r-tonic)%12}:{q}';harmony[v]+=1;chord_bars+=1
   if last is not None:trans[last+'>'+v]+=1
   last=v
 return {'legato':{'linked':linked,'pairs':total,'ratio':linked/max(1,total)},'harmony':{'chords':dict(harmony),'transitions':dict(trans),'bars':chord_bars}}
def supported(model,selected):
 result=set(selected);l=model['legato'];h=model['harmony']
 if 'legato' in result and l['pairs']<8:result.remove('legato')
 if 'harmony' in result and (h['bars']<4 or len(h['chords'])<2 or sum(h['transitions'].values())<2):result.remove('harmony')
 return sorted(result)
def harmony_plan(engine,req,ids,seq,mode):
 from keyboard_learning import profile
 if len(req['styles'])!=1 or len(seq)<6:return []
 # Explicit advanced plans, modal/metric specialist transformations and protected user structure take precedence.
 if any(req.get(k) for k in ('fusion','modulations','explicit_cadences','expressive_tension','global_planning','joint_override','sections','flamenco_resources','jazz_resources','blues_resources','afrocuban_style','tropical_style','brazil_resources','tango_resources','electronic_resources','urban_resources','rock_meter_specialist')):return []
 models=[m for p in ids if (m:=profile(req['styles'],p)) and 'harmony' in dimensions(m)]
 if not models:return []
 sc=set(engine.SCALES[mode]);voc=engine.VOC
 def label(i):
  r,k=voc[i];return f'{r}:{k}'
 allowed={i for i,(r,k) in enumerate(voc) if r in sc and sum(x in sc for x in np.flatnonzero(engine.PC[i]))/max(1,engine.PC[i].sum())>=.74}
 edits=[]
 for j in range(1,len(seq)-2):
  if j%4 in (0,3):continue
  before=seq[j];prev=label(seq[j-1]);after=label(seq[j+1])
  def score(i):
   x=label(i);return sum(m['preferences']['harmony']['chords'].get(x,0)*.35+m['preferences']['harmony']['transitions'].get(prev+'>'+x,0)+m['preferences']['harmony']['transitions'].get(x+'>'+after,0) for m in models)
  options=[k for k in allowed if k!=before and k!=seq[j-1] and k!=seq[j+1]]
  if not options:continue
  best=max(options,key=lambda k:(score(k),-k))
  if score(best)>max(0,score(before))*1.35 and score(best)>0:
   seq[j]=best;edits.append({'bar':j+1,'before':label(before),'after':label(best)})
 return edits
def legato_length(model,t,end,p,tpq,next_attacks,groups,last_bar):
 if p>=120 or t>=last_bar or t not in next_attacks or groups[t]!=1:return end-t
 nxt=next_attacks[t];gap=nxt-t;current=end-t
 if gap>2*tpq or gap<=current or model['preferences']['legato']['ratio']<.35:return current
 # Approach the next attack without overlapping it. MIDI ties are represented by connected gates.
 ratio=model['preferences']['legato']['ratio']
 return max(current,min(gap-1,round(current+(gap-current)*min(.85,ratio))))
