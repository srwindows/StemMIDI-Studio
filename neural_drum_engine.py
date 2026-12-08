"""Motor neuronal local de batería MIDI StemMIDI 1.0.

Red MLP de predicción por compás: 468 entradas (2 compases anteriores,
prior de estilo, género one-hot, posición de compás), 2 capas tanh
100/72 y 144 salidas de probabilidades (9 roles x 16 pasos).
Inferencia 100% NumPy/CPU, sin Torch, sin red y sin descargar IAs.

Utiliza los mismos estilos MIDI y reglas GM que el generador existente.
Para presets concretos, los motivos aprendidos sirven de SEMILLA temporal;
la red no memoriza ni reproduce exactamente los archivos originales.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import math
import sys

import numpy as np

MODEL_FILE="stemmidi_neural_drums_v1.npz"
ROLES=("kick","snare","clap","hat_closed","hat_open","tom","ride",
       "crash","percussion")
DEFAULT_NOTES=(36,38,39,42,46,45,51,49,63)
ROLE_NOTE=dict(zip(ROLES,DEFAULT_NOTES))
TOTAL=16*len(ROLES)
MIN_STYLE_BARS=30

def neural_model_path():
    from studio_paths import resource_root, external_music_model
    executable=Path(sys.executable).resolve()
    candidates=(
        external_music_model(__file__,MODEL_FILE),
        executable.parent.parent/"Resources"/MODEL_FILE,
        executable.parent.parent/"Frameworks"/MODEL_FILE,
        resource_root(__file__)/MODEL_FILE,
        Path(__file__).resolve().parent/MODEL_FILE,
    )
    for path in candidates:
        if path.is_file():return path.resolve()
    raise FileNotFoundError("No se instaló el motor neuronal: "+MODEL_FILE)

@lru_cache(maxsize=2)
def _load_frozen(path):
    with np.load(str(path),allow_pickle=False) as file:
        if str(file["version"])!="stemmidi-neural-drums-mlp-v1":
            raise ValueError("Modelo neuronal incompatible")
        keys=("W1","b1","W2","b2","W3","b3")
        params=tuple(file[k].astype(np.float32) for k in keys)
    expected=((468,100),(100,),(100,72),(72,),(72,144),(144,))
    for tensor,shape in zip(params,expected):
        if tensor.shape!=shape or not np.isfinite(tensor).all():
            raise ValueError("Pesos neuronales dañados")
    return params

def available():
    try:
        _load_frozen(str(neural_model_path()))
        return True
    except (OSError,ValueError,KeyError):
        return False

def _logit(p):
    p=np.clip(p,1e-5,1-1e-5)
    return np.log(p)-np.log1p(-p)

def _sigmoid(x):
    return 1/(1+np.exp(-np.clip(x,-30,30)))

def _forward(params,previous,previous2,prior,style_index,style_count,bar):
    vector=np.zeros((468,),dtype=np.float32)
    vector[:TOTAL]=previous
    vector[TOTAL:2*TOTAL]=previous2
    vector[2*TOTAL:3*TOTAL]=prior
    vector[3*TOTAL+style_index]=1.
    vector[3*TOTAL+style_count+(bar%4)]=1.
    w1,b1,w2,b2,w3,b3=params
    h1=np.tanh(vector@w1+b1)
    h2=np.tanh(h1@w2+b2)
    return _sigmoid(_logit(prior)+h2@w3+b3).astype(np.float32)

def _priors(model,family):
    global_base=model["global"]
    source=model["styles"].get(family,global_base)
    nbar=int(source.get("bars",0)) if source is not global_base else 0
    rate=nbar/(nbar+40.) if nbar>0 else 0.
    baseline=np.array([global_base["roles"][r]["phase"] for r in ROLES],
                      dtype=np.float32).reshape(-1)
    trained=np.array([source["roles"][r]["phase"] for r in ROLES],
                     dtype=np.float32).reshape(-1)
    return np.clip(rate*trained+(1-rate)*baseline,1e-5,1-1e-5)

def _start_from_preset(model,pattern_id,rng):
    if not pattern_id:return (
        np.zeros(TOTAL,np.float32),np.zeros(TOTAL,np.float32))
    entry=model.get("profiles",{}).get(pattern_id)
    if entry is None:raise ValueError("Preset MIDI desconocido")
    role_info=entry["model"]["roles"]
    result=[]
    for n in range(2):
        matrix=np.zeros(TOTAL,dtype=np.float32)
        for index,role in enumerate(ROLES):
            motifs=role_info[role].get("motifs",())
            if not motifs:continue
            masks=np.array([int(mask) for mask,count in motifs])
            weights=np.array([max(1,int(count)) for mask,count in motifs],
                             dtype=np.float64)
            mask=int(rng.choice(masks,p=weights/weights.sum()))
            for step in range(16):
                if mask&(1<<step):matrix[index*16+step]=1.
        result.append(matrix)
    return result[0],result[1]

def _pitch(model,family,role,rg):
    if role!="percussion":
        return ROLE_NOTE[role]
    source=model["styles"].get(family,model["global"])
    pitches=source["roles"][role]["pitches"]
    usable=[(int(p),max(1,int(w))) for p,w in pitches if 35<=int(p)<=81]
    if not usable:return 63
    options=np.array([pitch for pitch,_ in usable])
    weights=np.array([weight for _,weight in usable],dtype=np.float64)
    return int(rg.choice(options,p=weights/weights.sum()))

def _velocity(model,family,role,rg,bar,step,variation):
    source=model["styles"].get(family,model["global"])
    entries=source["roles"][role].get("vel",())
    if entries:
        levels=np.array([int(v) for v,w in entries])
        weights=np.array([max(1,int(w)) for v,w in entries],dtype=np.float64)
        val=int(rg.choice(levels,p=weights/weights.sum()))*8+int(rg.integers(0,8))
    else:val=88
    # Stable accents on beats; no artificial random velocity spikes.
    val+=5 if step%4==0 else (-5 if step%2 else 0)
    val+=int(rg.integers(-1,2)*max(0,variation//15))
    return max(22,min(127,val))

def supported_style(model,style):
    from drum_style_catalog import base_family,is_roland_aggregate
    parent=base_family(style)
    return (not is_roland_aggregate(style) and
            int(model.get("styles",{}).get(parent,{}).get("bars",0))
            >=MIN_STYLE_BARS)

def generate_neural_arrangement(model,style,*,bars=4,ticks_per_beat=480,
                                start_tick=0,variation=30,seed=42,
                                pattern_id=None,accompaniment=None,
                                follow_strength=75,roland_profiles=None,
                                temperature_percent=100,density_percent=100,
                                history_percent=100,humanize_ms=0):
    """Generate actual channel 10 MIDI notes via trained weights.

    Unavailable styles with fewer than 30 training bars keep the established
    musically-constrained engine, instead of claiming unlearned neural skills.
    """
    from drum_arranger_musical import (
        genre_spec,extract_context,_song_activity,_gm_note,
        generate_arrangement as classic)
    from drum_style_catalog import base_family,is_roland_aggregate
    bars=int(bars)
    variation=int(variation)
    ticks_per_beat=int(ticks_per_beat)
    temperature_percent=int(temperature_percent)
    density_percent=int(density_percent)
    history_percent=int(history_percent)
    humanize_ms=int(humanize_ms)
    if not (30<=temperature_percent<=200 and
            40<=density_percent<=180 and
            0<=history_percent<=100 and
            0<=humanize_ms<=40):
        raise ValueError("Parámetros neuronales fuera de rango")
    if not (1<=bars<=64 and 24<=ticks_per_beat<=9600
            and 0<=variation<=100):
        raise ValueError("Parámetros de composición neuronal inválidos")
    family=base_family(style)
    # Without enough original MIDI bars we MUST NOT invent neural ability.
    if not supported_style(model,style):
        return classic(model,style,bars=bars,ticks_per_beat=ticks_per_beat,
            start_tick=start_tick,variation=variation,seed=seed,
            pattern_id=pattern_id,accompaniment=accompaniment,
            follow_strength=follow_strength,roland_profiles=roland_profiles)
    params=_load_frozen(str(neural_model_path()))
    names=sorted(model["styles"])
    if len(names)!=32 or family not in names:
        raise ValueError("La configuración de estilos no coincide con la red")
    rng=np.random.default_rng(int(seed)&((1<<63)-1))
    prior=_priors(model,family)
    prev,prev2=_start_from_preset(model,pattern_id,rng)
    genre,allowed,min_kick,max_kick,feel=genre_spec(style)
    activity=_song_activity(accompaniment or {"mode":"Libre"},
                          bars,ticks_per_beat,int(start_tick))
    notes=[]
    beat_ticks=float(ticks_per_beat)
    sixteenth=beat_ticks/4
    for bar in range(bars):
        prob=_forward(params,prev,prev2,prior,names.index(family),len(names),bar)
        # Temperature controls learned sampling entropy. Independent of
        # the user's structural variation percentage.
        memory=history_percent/100.
        prob=memory*prob+(1.-memory)*prior
        temperature=(.70+variation*.007)*(temperature_percent/100.)
        prob=_sigmoid(_logit(prob)/max(.2,temperature))
        if density_percent!=100:
            prob=_sigmoid(_logit(prob)+math.log(density_percent/100.))
        if (accompaniment or {}).get("mode","Libre")!="Libre":
            ref=activity[bar]
            strength=max(0.,min(1.,follow_strength/100.))
            for step in range(16):
                follow=(float(ref["melody"].get(step,0.))+
                        float(ref["chords"].get(step,0.)))*.5
                if follow>0:
                    boost=min(.18,follow*.14*strength)
                    prob[step]=max(prob[step],min(.95,prob[step]+boost))
                    prob[3*16+step]=max(
                        prob[3*16+step],
                        min(.9,prob[3*16+step]+boost*.6))
        generated=(rng.random(TOTAL)<prob).astype(np.float32)
        # Learned probabilities can be sparse at first autoregressive
        # compasses. Enforce only the conservative kit limits already
        # documented in the established musical arranger.
        kicks=generated[:16]
        active=np.flatnonzero(kicks)
        if len(active)<min_kick:
            choices=[i for i in [0,8,4,12,2,10,6,14,3,7,11,15,1,5,9,13]
                     if not kicks[i]]
            ordered=sorted(choices,key=lambda i:(prob[i],i%4==0),
                           reverse=True)
            for step in ordered[:min_kick-len(active)]:
                kicks[step]=1.
        elif len(active)>max_kick:
            ordered=sorted(active,key=lambda i:(prob[i],i%4==0),
                           reverse=True)
            kicks[:]=0
            kicks[ordered[:max_kick]]=1.
        # Pop, rock, funk and dance need a recognisable snare backbeat.
        # Jazz/Latin are deliberately left untouched.
        if genre in ("rock","pop","metal","funk","disco","dance",
                     "house","soul","hiphop","industrial"):
            for step in (4,12):
                if generated[16+step]==0 and (
                        prob[16+step]>.18 or rng.random()<.72):
                    generated[16+step]=1.
        # Do not play open and closed hi-hat simultaneously.
        for step in range(16):
            closed=3*16+step
            opened=4*16+step
            if generated[closed] and generated[opened]:
                if prob[closed]>=prob[opened]:generated[opened]=0
                else:generated[closed]=0
        # Preserve kit roles. Synthetic neural prediction never changes GM
        # pitches to arbitrary melodic notes.
        for idx,role in enumerate(ROLES):
            for step in range(16):
                if generated[idx*16+step]<.5:continue
                pitch=_pitch(model,family,role,rng)
                if pitch not in allowed:continue
                when=int(round(int(start_tick)+bar*4*beat_ticks+
                               step*sixteenth))
                velocity=_velocity(model,family,role,rng,bar,step,variation)
                event=_gm_note(pitch,when,beat_ticks,velocity)
                if humanize_ms:
                    # Humanization bounded to one 16th; keep structure
                    # and original pitch, avoid negative/future drift.
                    max_jitter=min(beat_ticks*.18,
                                   beat_ticks*(humanize_ms/600.))
                    jitter=int(round(rng.uniform(-max_jitter,max_jitter)))
                    event["start"]=max(int(start_tick),event["start"]+jitter)
                    event["end"]=max(event["start"]+1,event["end"]+jitter)
                    event["velocity"]=max(1,min(127,
                        event["velocity"]+int(rng.integers(-6,7))))
                notes.append(event)
        prev2=prev
        prev=generated
    notes.sort(key=lambda x:(x["start"],x["pitch"]))
    return notes
