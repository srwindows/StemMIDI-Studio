"""Secciones musicales editables; no finge componer una canción completa.

Una plantilla de 1, 2 o 4 compases toma notas reales del modelo estadístico
o neuronal y adapta densidad, fills y dinámica a la función estructural.
Mantiene los mismos ticks, compás y pistas: nunca edita otras partes.
"""
from __future__ import annotations
import math
import random

SECTIONS=("Normal","Intro","Estrofa","Estribillo","Puente",
          "Variación","Salida")
def transform_notes(notes,*,section,bars,ticks_per_beat=480,
                    start_tick=0,variation=30,seed=17,
                    meter=(4,4)):
    if section not in SECTIONS:
        raise ValueError("Sección desconocida")
    if not 1<=int(bars)<=64:
        raise ValueError("Número de compases fuera de rango")
    if section=="Normal":
        return [dict(n) for n in notes]
    rng=random.Random(int(seed)^0x5273)
    num,den=map(int,meter)
    section_end=int(start_tick)+round(
        int(bars)*int(ticks_per_beat)*4*num/den)
    result=[]
    for item in notes:
        event=dict(item)
        tick=int(event["start"])
        if not int(start_tick)<=tick<section_end:continue
        fraction=(tick-int(start_tick))/max(1,section_end-int(start_tick))
        pitch=int(event.get("pitch",0))
        kick=pitch in (35,36)
        snare=pitch in (38,40)
        hat=pitch in (42,44,46)
        cymbal=pitch in (49,51,52,55,57)
        keep=True
        multiplier=1.
        if section=="Intro":
            # Empieza con poca instrumentación y construye un groove.
            multiplier=.40+.62*fraction
            if fraction<.28 and not hat and not kick:keep=False
            elif fraction<.50 and rng.random()<.40*(1-fraction):keep=False
        elif section=="Estrofa":
            multiplier=.76
            if cymbal and rng.random()<.55:keep=False
        elif section=="Estribillo":
            multiplier=1.13
        elif section=="Puente":
            # El puente contraste el patrón original y deja preparación
            # al final para regresar al estribillo.
            multiplier=.84+.30*fraction
            if hat and rng.random()<.25:keep=False
            if kick and fraction<.55 and rng.random()<.30:keep=False
        elif section=="Variación":
            multiplier=1.+(.16*(variation/100.))
            if hat and rng.random()<variation*.003:keep=False
        elif section=="Salida":
            multiplier=max(.08,1.-.92*fraction)
            if fraction>.50 and not (kick or cymbal) and rng.random()<fraction:
                keep=False
            if fraction>.85 and hat and rng.random()<.80:keep=False
        if not keep:continue
        event["velocity"]=max(1,min(127,round(
            int(event["velocity"])*multiplier)))
        result.append(event)
    if section in ("Puente","Variación","Estribillo") and notes:
        # Fill cerca del último compás, conservando el instrumento GM.
        last_beat=section_end-int(ticks_per_beat)*2
        for idx in range(4):
            if section=="Puente" or (section=="Variación" and variation>35):
                tick=last_beat+int(idx*ticks_per_beat/2)
                if tick>=section_end:break
                pitch=38 if idx%2==0 else 45
                result.append({
                   "start":tick,"end":min(section_end,
                       tick+int(ticks_per_beat/4)),
                   "pitch":pitch,"velocity":min(125,77+idx*6),
                   "channel":9})
    return sorted(result,key=lambda n:(n["start"],n["pitch"]))

def transform_step_matrix(matrix,notes,*,section,variation=30,seed=17):
    from compositor_sequencer import TICKS,PER_STEP
    events=[]
    for row,pitch in enumerate(notes):
        for step,val in enumerate(matrix[row]):
            if val:
                tick=step*PER_STEP
                events.append({"start":tick,"end":tick+PER_STEP-5,
                               "pitch":int(pitch),
                               "velocity":int(val),"channel":9})
    count=len(matrix[0]) if matrix else 16
    transformed=transform_notes(events,section=section,bars=count//16,
        ticks_per_beat=TICKS,variation=variation,seed=seed)
    expanded=list(dict.fromkeys(list(notes)+[
        int(n["pitch"]) for n in transformed if int(n["pitch"]) not in notes]))
    result=[[0]*count for _ in expanded]
    lanes={pitch:i for i,pitch in enumerate(expanded)}
    for event in transformed:
        col=round(event["start"]/PER_STEP)
        if 0<=col<count:
            row=lanes[int(event["pitch"])]
            result[row][col]=max(result[row][col],int(event["velocity"]))
    return expanded,result
