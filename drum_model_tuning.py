"""Controles reales y separados para batería simbólica y neuronal."""
from __future__ import annotations
import math
import random

def classic_adjust(notes,*,swing_percent=0,ghost_probability=0,
                   fill_percent=30,density_percent=100,
                   beats_per_bar=4,ticks_per_beat=480,
                   start_tick=0,seed=1):
    """Swing, densidad, ghost notes y fills explícitos del motor clásico."""
    rng=random.Random(int(seed)^0xA05)
    base=int(start_tick)
    tpb=int(ticks_per_beat)
    bars=int(beats_per_bar)*tpb
    result=[]
    for n in notes:
        event=dict(n)
        pitch=int(event["pitch"])
        start=int(event["start"])
        # Density changes only the discretionary high hats/percussion
        # and never removes every downbeat of a song.
        optional=pitch in (42,44,46,49,51,52,55,57,70,75)
        density=float(density_percent)/100.
        if optional and density<1 and rng.random()>(density):
            continue
        if optional and pitch in (42,44,46) and float(swing_percent)>0:
            # Shift alternating eighth offbeats (step 2 of each beat).
            step=round(((start-base)%max(1,bars))/max(1,tpb/4))
            if step%4==2:
                shift=round((float(swing_percent)/100.)*tpb/3)
                event["start"]+=shift
                event["end"]+=shift
        result.append(event)
    if not notes:return result
    end=max(int(n["end"]) for n in notes)
    if density_percent>100:
        # Add restrained sixteenth-note hi-hat embellishments at empty
        # onsets, without creating simultaneous open/closed cymbals.
        # 100% is the unmodified model; 150% adds up to 50% of hat attacks.
        hats=[n for n in notes if int(n["pitch"]) in (42,44,46)]
        occupied={int(n["start"]) for n in result if int(n["pitch"]) in (42,44,46)}
        step=max(1,round(tpb/4))
        candidates=[]
        for n in hats:
            tick=int(n["start"])+step
            if tick<end and all(abs(tick-t)>step//3 for t in occupied):
                candidates.append((tick,n))
        rng.shuffle(candidates)
        count=round(len(hats)*(float(density_percent)-100.)/100.)
        for tick,n in candidates:
            if count<=0:break
            if any(abs(tick-t)<=step//3 for t in occupied):continue
            result.append(dict(n,start=tick,end=min(end,tick+max(1,tpb//12)),
                               pitch=42,velocity=max(1,round(int(n["velocity"])*.65))))
            occupied.add(tick);count-=1
    if ghost_probability:
        # Low-velocity snare ornaments on syncopated eighths only.
        for start in range(base,end,tpb):
            if rng.random()<float(ghost_probability)/100.:
                tick=start+tpb//2
                if tick>=end:continue
                result.append({
                    "start":tick,"end":tick+max(12,tpb//8),
                    "velocity":rng.randint(24,46),
                    "pitch":38,"channel":9})
    if fill_percent and rng.random()<float(fill_percent)/100.:
        final=max(base,end-tpb)
        for i,pitch in enumerate((45,47,48,50)):
            tick=final+round(i*tpb/4)
            result.append({
                "start":tick,"end":tick+max(12,tpb//6),
                "pitch":pitch,"velocity":min(117,75+i*6),
                "channel":9})
    return sorted(result,key=lambda n:(n["start"],n["pitch"]))
