"""V467: evidence-gated coordination. No automatic promotion or fabricated neural support."""
from pathlib import Path
import json,os,functools,collections,time
import numpy as np
from symusic import Score,Track,Note,Tempo,TimeSignature,TextMeta
P=__import__("pathlib").Path(__import__("os").environ["STEMMIDI_ENGINE_ROOT"]).resolve()
QA=P/'qa/correccion_integral_20261203'
@functools.lru_cache(maxsize=2)
def configuration():
 fn=QA/'candidatos.json' if os.environ.get('STEMMIDI_V467_TEST')=='1' else P/'QA_ROLLOUT_V467.json'
 return json.loads(fn.read_text()) if fn.is_file() else {}
def route(g,s):return configuration().get(g+'|'+(s or '*'),{})
def ordinary(req):
 forbidden=('fusion','only','include','exclude','protagonist','solos','dialogs','modulations','voice_guide','reinforced_identity','global_planning','melodic_development','counterpoint','voice_leading','interpretation','orchestration_options','rhythm_options','expressive_tension','explicit_cadences','coordinated_expression','phrase_dynamics','phrase_breathing','soft_rubato')
 return not any(req.get(k) for k in forbidden) and not any(v for k,v in req.items() if k.endswith(('_specialist','_resources')) or k in ('groove_joint','afrocuban_style','tropical_style','brazil_style','tango_style'))
def ensemble_config(req):
 return route(*req['styles'][0]).get('ensemble',{}) if ordinary(req) else {}
def phrase_strength(g,s,legacy,program=None):
 x=route(g,s).get('phrase')
 if x is None:return legacy
 if program is not None and program not in x['programs']:return legacy
 return float(x['strength'])
def attach(req,profiles,ids,detail,initial,final,used):
 report=[]
 for p in ids:
  z=detail[p];src=z.get('style_component',req['styles'][0]);idx=req['styles'].index(tuple(src)) if tuple(src) in req['styles'] else 0
  a=profiles[idx];inv=float(a['inv'][p]);g,st=req['styles'][idx]
  report.append({'program':p,'genre':g,'style':st,'profile_observed':inv>0,'estimated_works':round(inv*a['works'],2),'profile_exploratory':bool(a['exploratory']),'global_fallback':bool(z.get('explicit_instrument_global_stats',False)),'phrase_events':z.get('learned_phrase_events',{}),'physical_technique_certified':False})
 req['v467_coordination']={'ensemble':ensemble_config(req),'tracks':report,'harmony_network_invoked':used,'planned_chord_count':len(initial),'chords_preserved':sum(a==b for a,b in zip(initial,final)),'chords_replaced':sum(a!=b for a,b in zip(initial,final)),'scope':'auditable model participation; not a certification of artistic quality'}
def percussion_only(e,text,seed,folder,audio,req,profiles,records,trial_drums,start):
 if req['fusion'] or len(profiles)!=1 or any(req.get(k) for k in ('solos','dialogs','voice_guide','modulations','explicit_cadences','expressive_tension','counterpoint','global_planning')):
  raise ValueError('La batería aislada no admite directivas de melodía, fusión o armonía.')
 import ast
 p=profiles[0];r=records[0];g,st=req['styles'][0];n=req['bars'];meter=req['meter'] or ast.literal_eval(max(p['meter'],key=p['meter'].get));bpm=req['bpm'] or int(np.clip(round(p['bpm']),20,300))
 bar=480*4*meter[0]//meter[1];jnt=np.asarray(p['drum']).copy();jnt[:35]=0;jnt[82:]=0
 if g in ('Rock','Metal','Punk'):jnt[69:71]=0
 if not jnt.any():raise ValueError('No hay percusión observada para este perfil; selecciona un estilo con batería.')
 rng=np.random.default_rng(seed);sc=Score(480);sc.tempos.append(Tempo(0,bpm));sc.time_signatures.append(TimeSignature(0,*meter));tr=Track(name='Percusión GM',program=0,is_drum=True)
 den=p['density'][128];count=int(np.clip(round(den[0]/max(den[1],1e-8)),4,40))
 vv=p['vel'][128];mean=vv[0]/vv[2] if vv[2]>0 else 76
 pool=np.flatnonzero(jnt.ravel()>0);weight=e.norm(jnt.ravel()[pool]);motifs=[]
 for _ in range(4):
  z=rng.choice(pool,min(count,len(pool)),replace=False,p=weight);motifs.append(list(map(int,z)))
 for j in range(n):
  z=motifs[j%4][:]
  # Preserve pulse, vary selected hits at four-bar boundaries using the observed joint distribution.
  if j%4==3 or j>=n-2:
   for k in rng.choice(len(z),max(1,len(z)//5),replace=False):
    q=int(rng.choice(pool,p=weight))
    if q not in z:z[k]=q
  by=collections.defaultdict(list)
  for ix in z:
   pi,ph=divmod(ix,48);by[ph].append(pi)
  for ph,ps in sorted(by.items()):
   # At most 4 simultaneous MIDI percussion hits, and no same-pitch overlap.
   at=j*bar+ph*bar//48
   for pi in sorted(set(ps),key=lambda x:-jnt[x,ph])[:4]:
    tr.notes.append(Note(at,max(1,min(bar//48,n*bar-at)),pi,int(np.clip(mean+8*np.cos(2*np.pi*ph/24)+rng.normal(0,4),35,116))))
 sc.tracks.append(tr);sc.markers.append(TextMeta(n*bar,'Fin'));tr.sort()
 req['main_program']=128;req['percussion_only']=True;req['critique_metrics']={'edits':[]};req['ensemble_metrics']={'edits':[]}
 if trial_drums:req['drum_trial_skipped']='Batería aislada: patrón estadístico del estilo; la red de Punk requiere bajo y guitarra.'
 req['v467_coordination']={'ensemble':{},'tracks':[{'program':128,'genre':g,'style':st,'profile_observed':True,'estimated_works':round(float(p['inv'][128])*p['works'],2),'physical_technique_certified':False}], 'harmony_network_invoked':[],'chords_preserved':0,'chords_replaced':0}
 notes=e.audit(sc,req,[128],meter);folder=Path(folder);folder.mkdir(parents=True,exist_ok=False);mid=folder/'composition.mid';wav=folder/'composition.wav';res=folder/'result.json';sc.dump_midi(str(mid));assert e.audit(Score(str(mid)),req,[128],meter)==notes
 sound=e.render_wav(mid,wav) if audio else None
 q={'version':'V465','trial_version':'V467','status':'technical_candidate','prompt':text,'seed':seed,'request':req,'tonic':0,'mode':'mayor','meter':meter,'bpm':bpm,'programs':[128],'mandatory':[128],'tracks':{128:{'notes':notes,'range':[min(x.pitch for x in tr.notes),max(x.pitch for x in tr.notes)],'active_bars':n,'style_component':(g,st),'learned_phrase_events':{}}},'chords':[],'notes':notes,'neural_harmony_used':[],'profile_evidence':[{'genre':g,'style':st,'works':p['works'],'status':r['status'],'exploratory':p['exploratory']}],'audio':sound,'limits':'Percussion only. Observed joint drum/phase profile; no neural onset claim.'}
 res.write_text(json.dumps(q,ensure_ascii=False,indent=2));a={'artifact_id':folder.name,'midi':str(mid),'midi_sha':e.sha(mid),'result':str(res),'result_sha':e.sha(res),'notes':notes,'decision':'candidato técnico V467','active':'V467 experimental','total_ms':(time.monotonic()-start)*1000}
 if audio:a.update(wav=str(wav),wav_sha=e.sha(wav))
 return a,q
