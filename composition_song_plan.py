"""Plan único de secciones para batería, acordes y melodía.

No es un modelo neuronal de canción completa. Reutiliza los tres motores
locales en una línea temporal musical compartida, sin copiar MIDI privados.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import NamedTuple

@dataclass(frozen=True)
class SongSection:
    kind: str
    start_bar: int
    bars: int
    index: int
    @property
    def end_bar(self):return self.start_bar+self.bars
    @property
    def label(self):return f"{self.kind} {self.index}" if self.index>1 else self.kind

TYPES=("Intro","Estrofa","Estribillo","Puente","Variación","Salida")
def plan_song(*,intro_bars=4,verse_bars=8,verses=2,
              chorus_bars=8,choruses=2,bridges=1,bridge_bars=4,
              variations=1,variation_bars=4,outro_bars=4,
              fade_seconds=4.0,tempo=120,style="Rock",
              source="Desde cero",max_bars=256):
    values=dict(intro_bars=intro_bars,verse_bars=verse_bars,
        verses=verses,chorus_bars=chorus_bars,choruses=choruses,
        bridges=bridges,bridge_bars=bridge_bars,
        variations=variations,variation_bars=variation_bars,
        outro_bars=outro_bars)
    valid={"intro_bars":(0,32),"verse_bars":(1,32),"verses":(1,8),
           "chorus_bars":(1,32),"choruses":(1,8),
           "bridges":(0,4),"bridge_bars":(1,32),
           "variations":(0,4),"variation_bars":(1,16),
           "outro_bars":(0,32)}
    for key,(low,high) in valid.items():
        value=values[key]
        if isinstance(value,bool) or not isinstance(value,int) or not low<=value<=high:
            raise ValueError("Valor musical fuera de rango: "+key)
    if not isinstance(tempo,(int,float)) or not 35<=tempo<=300:
        raise ValueError("El tempo debe estar entre 35 y 300 BPM")
    if not 0<=float(fade_seconds)<=30:
        raise ValueError("El fundido debe estar entre 0 y 30 segundos")
    if source not in ("Desde cero","Base rítmica","Acordes","Melodía"):
        raise ValueError("Base musical no admitida")
    planned=[]
    cursor=0
    counts={}
    def add(kind,bars):
        nonlocal cursor
        if bars<=0:return
        counts[kind]=counts.get(kind,0)+1
        planned.append(SongSection(kind,cursor,bars,counts[kind]))
        cursor+=bars
    add("Intro",intro_bars)
    # Intercalamos estrofas, estribillos y puentes, sin agrupar todos los
    # puentes al final. Los puentes se colocan después de una estrofa.
    verses_left=verses
    choruses_left=choruses
    bridges_left=bridges
    variations_left=variations
    rounds=max(verses,choruses)
    for idx in range(rounds):
        if idx<verses:add("Estrofa",verse_bars)
        if bridges_left and idx>=0 and (idx+1)*bridges>=rounds*(
                bridges-bridges_left+1):
            add("Puente",bridge_bars);bridges_left-=1
        if idx<choruses:add("Estribillo",chorus_bars)
        if variations_left and idx+1<rounds and (idx+1)*variations>=rounds*(
                variations-variations_left+1):
            add("Variación",variation_bars);variations_left-=1
    for _ in range(bridges_left):add("Puente",bridge_bars)
    for _ in range(variations_left):add("Variación",variation_bars)
    add("Salida",outro_bars)
    if not planned or cursor>int(max_bars):
        raise ValueError(f"Proyecto demasiado largo ({cursor} compases); "
                         f"máximo {max_bars}")
    if fade_seconds and not outro_bars:
        raise ValueError("El fundido necesita una salida de al menos un compás")
    return tuple(planned)

def song_bars(plan):
    return plan[-1].end_bar if plan else 0

def section_energy(kind):
    return {"Intro":.57,"Estrofa":.79,"Estribillo":1.0,
            "Puente":.68,"Variación":.92,"Salida":.64}.get(kind,1.)

def reshape_role_notes(notes,role,kind,*,bars,seed=0):
    """Transforma una sección sobre ticks relativos de cada motor.

    Acordes: conservar eventos esenciales; melodía: variar la dinámica y
    espacios, sin sustituir notas de otro generador ni su tonalidad.
    """
    import random
    rng=random.Random(int(seed)+int(bars)*13)
    energy=section_energy(kind)
    result=[]
    for note in notes:
        event=dict(note)
        tick=max(0,int(event.get("start",0)))
        velocity=int(event.get("velocity",84))
        fraction=tick/max(1,int(bars)*1920)
        if kind=="Intro":
            gain=.38+.6*fraction
            if role=="melody" and fraction<.15 and rng.random()<.65:continue
        elif kind=="Salida":
            gain=max(.08,1.-.88*fraction)
            if role=="melody" and fraction>.8 and rng.random()<.48:continue
        elif kind=="Puente":
            gain=.83
            if role=="melody" and rng.random()<.17:continue
        elif kind=="Variación":
            gain=.96+(.08 if tick%960==0 else 0.)
        else:
            gain=energy
        event["velocity"]=max(14,min(127,round(velocity*gain)))
        result.append(event)
    # Una sección armónica conserva al menos un acorde si había notas.
    if role=="harmony" and notes and not result:
        result=[dict(notes[0])]
    return result
