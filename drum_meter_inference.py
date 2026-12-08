"""Metric-aware drum inference from private MIDI-trained aggregate profiles.

4/4 continues using the separately validated neural model. Non-4/4
profiles are statistical, not falsely claimed as 4/4 neural predictions.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import json,math,random,sys
from drum_meter_training import PITCH,ROLES,steps_for

FILE_NAME="stemmidi_drum_meters_v1.json"

def model_path():
    from studio_paths import resource_root, external_music_model
    candidates=[
        external_music_model(__file__,FILE_NAME),
        Path(sys.executable).resolve().parent.parent/"Resources"/FILE_NAME,
        resource_root(__file__)/FILE_NAME,
        Path(__file__).resolve().parent/FILE_NAME]
    for file in candidates:
        if file.is_file():return file
    return None

@lru_cache(maxsize=2)
def _read_model(path):
    path=Path(path)
    if path.stat().st_size>1_000_000:
        raise ValueError("Modelo métrico supera límite seguro")
    data=json.loads(path.read_text(encoding="utf8"))
    if data.get("version")!=1 or not isinstance(data.get("profiles"),dict):
        raise ValueError("Modelo de batería por compases incompatible")
    return data

def learned_meter_profile(meter):
    file=model_path()
    if not file:return None
    return _read_model(str(file))["profiles"].get(
        f"{int(meter[0])}/{int(meter[1])}")

def learned_meters():
    file=model_path()
    if not file:return []
    return [tuple(map(int,key.split("/"))) for key in
            _read_model(str(file))["profiles"]]

def generate_metered(*,meter,bars,ticks_per_beat,start_tick,
                     seed=17,variation=30,temperature_percent=100,
                     density_percent=100,humanize_ms=0,**_kwargs):
    meter=tuple(map(int,meter))
    profile=learned_meter_profile(meter)
    if profile is None:
        raise ValueError(
          f"No hay suficientes patrones MIDI para entrenar {meter[0]}/{meter[1]}. "
          "Selecciona uno de los compases marcados como aprendidos.")
    bars=int(bars)
    if not 1<=bars<=64:raise ValueError("Compases: rango 1–64")
    tpb=int(ticks_per_beat)
    if not 24<=tpb<=9600:raise ValueError("Resolución MIDI no admitida")
    steps=int(profile["steps"])
    assert steps==steps_for(meter)
    measure=round(tpb*4*meter[0]/meter[1])
    grid=measure/steps
    rng=random.Random(int(seed)&0xffffffffffffffff)
    temperature=max(.3,min(2.,int(temperature_percent)/100.))
    density=max(.4,min(1.8,int(density_percent)/100.))
    variability=max(0.,min(1.,int(variation)/100.))
    humanize=max(0,min(40,int(humanize_ms)))
    events=[]
    motifs={}
    for bar in range(bars):
        phrase=bar//4
        if phrase not in motifs:
            motifs[phrase]={}
            for role in ROLES:
                values=profile["roles"][role]["p"]
                # The only probabilistic information comes from actual
                # onsets in this meter, never from 4/4 template offsets.
                selected=[]
                for step,p in enumerate(values):
                    p=min(.98,max(.0001,float(p)))
                    logit=math.log(p/(1.-p))
                    probability=1/(1+math.exp(-max(-30,min(30,
                               logit/temperature+math.log(density)))))
                    if rng.random()<probability:selected.append(step)
                motifs[phrase][role]=selected
            if not motifs[phrase]["kick"]:
                # Select a learned kick peak rather than impose a 4/4 beat.
                peaks=profile["roles"]["kick"]["p"]
                motifs[phrase]["kick"]=[max(range(steps),
                    key=lambda i:peaks[i])]
        for role in ROLES:
            group=profile["roles"][role]
            mask=list(motifs[phrase][role])
            if bar%4 and variability:
                for step in range(steps):
                    if rng.random()<variability*.11:
                        probability=float(group["p"][step])
                        if step in mask:
                            if rng.random()>.42:mask.remove(step)
                        elif rng.random()<min(.75,probability*3):
                            mask.append(step)
            for step in sorted(set(mask)):
                when=round(int(start_tick)+bar*measure+step*grid)
                if humanize:
                    drift=round(rng.uniform(-1,1)*
                          min(grid*.30,humanize*tpb/60000.*120))
                    when=max(int(start_tick)+bar*measure,
                             min(int(start_tick)+(bar+1)*measure-1,
                                 when+drift))
                velocity=int(group["velocity"][step])
                velocity=max(20,min(127,velocity+
                    (8 if step==0 else 0)+rng.randint(-5,5)))
                span=max(1,round(grid*(.55 if role.startswith("hat")
                                       or role=="ride" else .75)))
                events.append(dict(start=when,end=min(
                    int(start_tick)+(bar+1)*measure,when+span),
                    pitch=PITCH[role],velocity=velocity,channel=9))
    # Never overlap the same GM voice across bar boundaries.
    events.sort(key=lambda x:(x["start"],x["pitch"],x["end"]))
    last={}
    for event in events:
        before=last.get(event["pitch"])
        if before and before["end"]>=event["start"]:
            before["end"]=max(before["start"]+1,event["start"]-1)
        last[event["pitch"]]=event
    return events
