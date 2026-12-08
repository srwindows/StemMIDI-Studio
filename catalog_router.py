"""Catalog-backed request resolution and candidate integration. No production edits."""
import pathlib,json,re,unicodedata,gzip,sys,hashlib,functools
P=__import__("pathlib").Path(__import__("os").environ["STEMMIDI_ENGINE_ROOT"]).resolve();H=P.parent
DATA=H/'intensive_v429_catalog_interface'
CAT=json.loads((DATA/'catalog.json').read_text())['genres']
JAZZ_NEW=json.loads((H/'intensive_v452_jazz_specialist'/'QA_JAZZ_PROFILES_V452.json').read_text())['new_styles'] if (H/'intensive_v452_jazz_specialist'/'QA_JAZZ_PROFILES_V452.json').exists() else {}
CAT['Jazz'].update(JAZZ_NEW)
from flamenco_catalog import NEW as FLAMENCO_NEW
CAT['Flamenco'].update(FLAMENCO_NEW)
BLUES_NEW=json.loads((H/'intensive_v454_blues_specialist'/'QA_BLUES_PROFILES_V454.json').read_text())['new_styles'] if (H/'intensive_v454_blues_specialist'/'QA_BLUES_PROFILES_V454.json').exists() else {}
CAT['Blues'].update(BLUES_NEW)
BLUES_INSTRUMENTAL={'Blues acústico':0,'Blues eléctrico':0}
CAT['Blues'].update(BLUES_INSTRUMENTAL)
GROOVE_NEW=json.loads((H/'intensive_v455_funk_soul'/'QA_GROOVE_PROFILES_V455.json').read_text())['new_styles'] if (H/'intensive_v455_funk_soul'/'QA_GROOVE_PROFILES_V455.json').exists() else {}
for route,n in GROOVE_NEW.items():
 g,st=route.split('|');CAT[g][st]=n
ROOTS_NEW=json.loads((H/'intensive_v456_country_folk'/'QA_ROOTS_PROFILES_V456.json').read_text())['new_styles'] if (H/'intensive_v456_country_folk'/'QA_ROOTS_PROFILES_V456.json').exists() else {}
for route,n in ROOTS_NEW.items():
 g,st=route.split('|');CAT[g][st]=n
from afrocuban_catalog import NEW as AFROCUBAN_NEW
CAT['Salsa'].update(AFROCUBAN_NEW)
from tropical_catalog import NEW as TROPICAL_NEW
for g,ss in TROPICAL_NEW.items():CAT[g].update(ss)
from brazil_catalog import NEW as BRAZIL_NEW
for g,ss in BRAZIL_NEW.items():CAT[g].update(ss)
from tango_catalog import NEW as TANGO_NEW
CAT['Tango'].update(TANGO_NEW)
REGGAE_NEW=json.loads((P.parent/'intensive_v461_reggae'/'QA_REGGAE_PROFILES_V461.json').read_text())['new_styles'] if (P.parent/'intensive_v461_reggae'/'QA_REGGAE_PROFILES_V461.json').exists() else {}
for route,n in REGGAE_NEW.items():
 g,st=route.split('|');CAT[g][st]=n
ELECTRONIC_NEW=json.loads((P.parent/'intensive_v462_electronic'/'QA_ELECTRONIC_PROFILES_V462.json').read_text())['new_styles'] if (P.parent/'intensive_v462_electronic'/'QA_ELECTRONIC_PROFILES_V462.json').exists() else {}
for route,n in ELECTRONIC_NEW.items():
 g,st=route.split('|');CAT[g][st]=n
ELECTRONIC_EXPLICIT={'New age y ambient':{'Ambient':0}}
for g,ss in ELECTRONIC_EXPLICIT.items():
 for st,n in ss.items():CAT[g].setdefault(st,n)
URBAN_NEW=json.loads((P.parent/'intensive_v463_urban'/'QA_URBAN_PROFILES_V463.json').read_text())['new_styles'] if (P.parent/'intensive_v463_urban'/'QA_URBAN_PROFILES_V463.json').exists() else {}
for route,n in URBAN_NEW.items():
 g,st=route.split('|');CAT[g][st]=n
URBAN_EXPLICIT={'Hip hop y rap':{'Trap':0,'Rap':0,'Boom bap':0}}
for g,ss in URBAN_EXPLICIT.items():
 for st,n in ss.items():CAT[g].setdefault(st,n)
BASE={'Bachata':'bachata','Blues':'blues','Bolero':'bolero','Bossa nova':'bossa nova','Clásica':'clásica','Country':'country','Dance':None,'Disco':'disco','Electrónica':'electrónica','Flamenco':'flamenco','Folk':'folk','Funk':'funk','Gospel':'gospel','Hip hop y rap':'hip hop','Jazz':'jazz','Latina':None,'Merengue':'merengue','Metal':'metal','New age y ambient':'ambiental','Orquestal y bandas sonoras':'cinemática','Pop':'pop','Punk':'punk','Reggae':'reggae','Rock':'rock','Rumba':'rumba','Salsa':'salsa','Soul':'soul','baladas':'balada','cumbia':'cumbia'}
# No genre substitution for genuinely unsupported requests.
EXTRA={'balada':('baladas',None),'balada rock':('baladas','rock'),'balada de rock':('baladas','rock'),'baladas de rock':('baladas','rock'),'balada pop':('baladas','pop'),'balada de pop':('baladas','pop'),'baladas pop':('baladas','pop'),'balada de piano':('baladas','piano'),'balada piano':('baladas','piano'),'balada latina':('baladas','latinas'),'jazz latino':('Jazz','Jazz latino'),'jazz latin':('Jazz','Jazz latino'),'jazz combo':('Jazz','Jazz combo'),'piano jazz':('Jazz','Piano jazz'),'jazz de piano':('Jazz','Piano jazz'),'cinemática':('Orquestal y bandas sonoras',None),'hard rock':('Rock','Hard rock'),'rock progresivo':('Rock','Rock progresivo')}
# Accept common shorthand and punctuation without falling back to generic Pop.
for spelling in ('balad-pop','balada-pop','baladas-pop','balad pop','pop-balada','pop balada','balada pop','baladas pop'):
 EXTRA[spelling]=('baladas','pop')
EXTRA['rumba por flamenco']=('Flamenco','Rumba flamenca')
EXTRA['chachacha']=('Salsa','Cha-cha-chá')
EXTRA['cha cha cha']=('Salsa','Cha-cha-chá')
EXTRA['vals criollo']=('Tango','Vals criollo rioplatense')
EXTRA['milonga argentina']=('Tango','Milonga rioplatense')
EXTRA['ska']=('Reggae','Ska')
EXTRA['dub']=('Reggae','Dub')
EXTRA['ambient']=('New age y ambient','Ambient')
EXTRA['drum & bass']=('Electrónica','Drum and bass')
EXTRA['dnb']=('Electrónica','Drum and bass')
EXTRA['trap']=('Hip hop y rap','Trap')
EXTRA['rap']=('Hip hop y rap','Rap')
EXTRA['boom bap']=('Hip hop y rap','Boom bap')
EXTRA['siguiriya']=('Flamenco','Seguiriya')
def fold(s):return ''.join(c for c in unicodedata.normalize('NFKD',s.casefold()) if not unicodedata.combining(c))
def slug(s):return re.sub(r'[^a-z0-9]+','',fold(s))
def progress():return json.loads((DATA/'PROGRESO.json').read_text())['results'] if (DATA/'PROGRESO.json').exists() else {}
def exact(g,s=None):
 matches=[x for x in CAT if fold(x)==fold(g)]
 if len(matches)!=1:raise ValueError('Género desconocido: '+str(g))
 g=matches[0]
 if s and fold(s) not in ('general','automatico','automatico (genero)'):
  matches=[x for x in CAT[g] if fold(x)==fold(s)]
  if len(matches)!=1:raise ValueError('Subgénero desconocido para '+g+': '+str(s))
  s=matches[0]
 else:s=None
 return g,s
@functools.lru_cache(maxsize=1)
def alias_patterns():
 aa={}
 for g in CAT:
  aa.setdefault(fold(g),[]).append((g,None))
  for s in CAT[g]:
   # Do not interpret generic subgenre names as a genre without context.
   if len(s)<5 or fold(s) in ('general','piano','rock','pop','latinas','soul','folk','jazz','metal','blues','dance','funk','country'):continue
   aa.setdefault(fold(s),[]).append((g,s))
 for k,x in EXTRA.items():
  if x[0] in CAT and (not x[1] or x[1] in CAT[x[0]]):aa[fold(k)]=[x]
 return tuple((a,tuple(z),re.compile(r'(?<!\w)'+re.escape(a)+r'(?!\w)')) for a,z in aa.items())
def candidates(text):
 v=fold(text);matches=[]
 for a,z,pat in alias_patterns():
  for m in pat.finditer(v):
   matches.append((m.start(),m.end(),a,list(z)))
 used=set();found=[]
 for lo,hi,a,z in sorted(matches,key=lambda q:(-(q[1]-q[0]),q[0])):
  if used.intersection(range(lo,hi)):continue
  used.update(range(lo,hi));found.append((lo,hi,z))
 return found
def resolve(text,selection=None):
 # Header is an exact UI-to-worker contract, not inferred natural language.
 h=re.match(r'^\s*Género:\s*([^;]+);\s*Subgénero:\s*([^;]+);\s*',text,re.I)
 if h:
  explicit=exact(h[1].strip(),h[2].strip());text=text[h.end():]
  if selection and exact(*selection)!=explicit:raise ValueError('Selecciones de género incompatibles')
  selection=explicit
 if re.search(r'\b(fusion|fusionar|mezcla de estilos)\b',fold(text)):raise ValueError('Fusión todavía no validada: el director no mezclará estilos automáticamente')
 if selection:selection=exact(*selection)
 found=candidates(text)
 chosen=[]
 for lo,hi,opts in found:
  if selection:
   opts=[x for x in opts if x[0]==selection[0]]
   if not opts:raise ValueError('El prompt contradice el género seleccionado')
  if len(opts)>1:raise ValueError('Subgénero ambiguo; selecciona el género explícitamente')
  chosen.append(opts[0])
 genres={x[0] for x in chosen}
 if len(genres)>1:raise ValueError('Varios géneros sin fusión validada')
 styles={x[1] for x in chosen if x[1]}
 if len(styles)>1:raise ValueError('Varios subgéneros incompatibles')
 if selection:
  g,s=selection
  if s and styles and s not in styles:raise ValueError('El prompt contradice el subgénero seleccionado')
  s=s or next(iter(styles),None)
 elif chosen:g=chosen[0][0];s=next(iter(styles),None)
 else:raise ValueError('No se reconoce el género; selecciónalo o escríbelo expresamente')
 # Remove recognized style terms before passing canonical base genre to the old grammar.
 # fold() is length preserving for ordinary Spanish accented text; use folded input.
 body=fold(text)
 for lo,hi,_ in sorted(found,reverse=True):body=body[:lo]+(' '*(hi-lo))+body[hi:]
 body=re.sub(r'\s+',' ',body).strip(' ,;')
 return g,s,body
def load_profile(g,s=None):
 r=progress().get(g)
 if not r or 'profiles' not in r:raise ValueError('Perfil aún no disponible: '+g)
 with gzip.open(DATA/r['profiles'],'rt',encoding='utf-8') as f:z=json.load(f)
 prof=z['genre'] if s is None else z['subgenres'].get(s)
 if not prof and s is not None and r.get('rare_profiles'):
  with gzip.open(DATA/r['rare_profiles'],'rt',encoding='utf-8') as f:prof=json.load(f).get(s)
  if prof:r=dict(r,status='exploratory_rare_profile',weights=None)
 if not prof or not prof['works']:raise ValueError('Sin ejemplos de entrenamiento para '+g+' / '+str(s))
 return r,prof
def header(g,s=None):return 'Género: '+g+'; Subgénero: '+(s or 'General')+'; '
def prepare(text):
 g,s,body=resolve(text);r,prof=load_profile(g,s);base=BASE.get(g)
 if not base:raise ValueError('Perfil catalogado, pero generación completa todavía no compatible: '+g)
 # Explicitly selected style is preserved in request metadata; never silently changed.
 return g,s,(base+' '+body).strip(),r,prof
def install_hooks():
 import numpy as np,torch
 mods=[m for m in list(sys.modules.values()) if m is not None and getattr(m,'__file__',None)]
 engines=[m for m in mods if str(m.__file__).endswith('intensive_v380_prompt_to_composition/compose.py')]
 harmonies=[m for m in mods if str(m.__file__).endswith('intensive_v399_variable_harmonic_rhythm/planner.py')]
 if not engines or not harmonies:raise RuntimeError('No se localizaron los puntos de integración V380/V399')
 for v in engines:
  if getattr(v,'_catalog429',False):continue
  orig=v.request;old_select=v.policy.select
  def request(text,orig=orig):
   g,s,body,r,prof=prepare(text);req=orig(body);req.update(catalog_genre=g,catalog_subgenre=s,catalog_profile_works=prof['works'],catalog_status=r['status'])
   if not re.search(r'\b(?:en|tonalidad)\s+(?:de\s+)?(?:do|re|mi|fa|sol|la|si|[a-g])\s*(?:#|b|sostenido|bemol)?\s+(?:mayor|menor)\b',fold(body)):
    keys=np.asarray(prof['key_histogram'],float);present=np.asarray(prof['key_by_program'],float)
    for group in req['include']:
     group=[p for p in group if p<128]
     if group and present[group].sum()>0:keys=keys+.5*present[group].sum(0)
    k=int(keys.argmax());req['tonic']=k%12;req['minor']=k>=12;req['catalog_key_inferred']=True
   return req
  def select(router,bank,req,seed=42,old_select=old_select,v=v):
   if 'catalog_genre' not in req:return old_select(router,bank,req,seed)
   g,s=req['catalog_genre'],req['catalog_subgenre'];r,p=load_profile(g,s)
   pr=np.asarray(p['program_frequency'],float);co=np.asarray(p['cooccurrence'],float)
   # Use validated neural residual when available, otherwise empirical style profile.
   if r.get('weights') and s is not None:
    f=DATA/r['weights'];assert hashlib.sha256(f.read_bytes()).hexdigest()==r['weights_sha']
    with np.load(f) as z:
     styles=z['styles'].tolist();idx=styles.index(s);prior=torch.from_numpy(z['prior'][idx:idx+1].copy())
     emb=torch.from_numpy(z['emb.weight']);x=emb[idx:idx+1];x=torch.nn.functional.gelu(torch.nn.functional.linear(x,torch.from_numpy(z['net.0.weight']),torch.from_numpy(z['net.0.bias'])));res=torch.nn.functional.linear(x,torch.from_numpy(z['net.3.weight']),torch.from_numpy(z['net.3.bias']))
     pr=(torch.logit(prior[:,:129].clamp(.005,.995))+res[:,:129]).sigmoid().numpy()[0]
   rng=np.random.default_rng(seed+429);scores=np.log(np.clip(pr,.001,1))+rng.gumbel(0,.12,129);mandatory=v.policy.u.choose_mandatory(req,scores);exclude=set(req['exclude'])
   chosen=set(mandatory)
   if not req.get('only_requested'):
    optional=set(range(129))-exclude;allowed=v.policy.OPTIONAL.get(req['genre'])
    if g=='baladas' and s=='rock':allowed=set(allowed or ())|v.policy.OPTIONAL['rock']
    if allowed is not None:optional&=allowed
    # Retain exact genre policy and use learned co-occurrence for optional roles.
    optional={i for i in optional if pr[i]>=.12}
    target=max(len(chosen),min(10,int(round(np.sum(pr)))))
    while len(chosen)<target and optional-chosen:
     def value(i):
      affinity=np.mean([co[i,j]/max(pr[j],.01) for j in chosen]) if chosen else pr[i]
      return scores[i]+.7*np.log(max(.02,affinity))
     i=max(optional-chosen,key=value)
     if i!=128 and len(chosen-{128})>=15:break
     chosen.add(i)
    if req['genre'] in ('rock','metal','punk') and not chosen&set(range(26,32)) and not set(range(26,32))<=exclude:
     opts=(set(range(26,32))&optional)-exclude
     if opts:chosen.add(max(opts,key=lambda i:pr[i]))
   if not chosen or not chosen-{128}:raise ValueError('Sin conjunto instrumental tonal compatible')
   if len(chosen)>16 or len(chosen-{128})>15:raise ValueError('Demasiados instrumentos para General MIDI')
   a=v.policy.u.layout(router,req,seed,chosen,mandatory,'catalogo V429')
   a.update(only_requested=req['only_requested'],training_source_group=None,catalog_genre=g,catalog_subgenre=s,catalog_profile_works=p['works'],catalog_instruments=sorted(chosen))
   return a
  v.request=request;v.policy.select=select;v._catalog429=True
 for w in harmonies:
  if getattr(w,'_catalog429',False):continue
  old=w.probs;cache={};r427=json.loads((H/'intensive_v427_genre_catalog/PROGRESO.json').read_text())['results']
  def harmonic(cells,req,j,key,w=w,old=old,cache=cache,r427=r427):
   g=req.get('catalog_genre');r=r427.get(g,{})
   if r.get('status')!='candidate_verified' or req['genre'] not in w.q['genres']:return old(cells,req,j,key)
   if g not in cache:
    f=H/'intensive_v427_genre_catalog'/r['weights'];assert hashlib.sha256(f.read_bytes()).hexdigest()==r['weights_sha']
    with np.load(f) as z:
     if z['gen.weight'].shape[0]!=len(w.q['genres']):return old(cells,req,j,key)
     model=w.qmod.Net(len(w.q['genres']));model.load_state_dict({k:torch.from_numpy(z[k].copy()) for k in z.files});model.eval()
    cache[g]=model
   tonic,minor=key;gi=w.q['genres'].index(req['genre']);p=[w.h.idof(z,tonic) for z in ([cells[0]]*4+cells[:j])[-4:]];x=w.qmod.feat(j,req['bars']*4,minor,req['meter'])
   with torch.no_grad():a=cache[g](torch.tensor([p]),torch.tensor([gi]),torch.from_numpy(x[None])).softmax(-1).numpy()[0]
   b=w.prior[gi,int(minor),j%4,p[-1]];mix=w.q['selected']['mix'];return (1-mix)*b+mix*a
  w.probs=harmonic;w._catalog429=True
 return len(engines),len(harmonies)

def fix_feedback(lc):
 # V420 compares tuples from measure() with lists deserialized from JSON.
 # Canonicalize representation only; preserve every independent check.
 import ast
 source=(H/'intensive_v418_learning_lifecycle/lifecycle.py').read_text()
 node=next(x for x in ast.parse(source).body if isinstance(x,ast.FunctionDef) and x.name=='import_feedback')
 s=ast.get_source_segment(source,node)
 needle="assert rep['edits'] and not audit.inspect(z,new)['errors']"
 assert needle in s
 s=s.replace(needle,needle+"\n assert not audit.inspect(o,old)['errors']\n assert json.loads(json.dumps(r.measure(o['lead_events'])))==rep['before'] and json.loads(json.dumps(r.measure(z['lead_events'])))==rep['after'], 'Invalid claimed improvement'\n audit.a410.check(o,p,folder,folder)")
 exec(compile(s,'<verified_feedback_import_v429>','exec'),lc.__dict__)
