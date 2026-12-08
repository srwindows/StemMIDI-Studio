"""Auditoría simbólica objetiva de composiciones MIDI.

Distingue hechos observables (silencios, diversidad de ataques, patrones de
CC11, acordes, arpegios) de las interpretaciones teóricas. No califica
emociones, género ni excelencia estética automáticamente.
"""
from __future__ import annotations
from collections import Counter, defaultdict
import json
from pathlib import Path
import statistics


def _simplify_notes(notes):
    result=[]
    for n in notes:
        try:
            start=int(n["start"]);end=int(n["end"])
            pitch=int(n["pitch"]);velocity=int(n.get("velocity",85))
            if end>start and 0<=pitch<=127:
                result.append((start,end,pitch,velocity))
        except (KeyError,ValueError,TypeError):
            continue
    return sorted(result)


def analyze_events(notes,*,ticks_per_beat=480,meter=(4,4),
                   cc11=(),total_bars=None):
    """Entrada: notas con start/end/pitch/velocity, CC11 (tick,value)."""
    ppq=int(ticks_per_beat)
    num,den=map(int,meter)
    if not 24<=ppq<=9600 or not 1<=num<=32 or den not in (1,2,4,8,16,32):
        raise ValueError("Resolución o compás inválido")
    bar_ticks=round(ppq*4*num/den)
    seq=_simplify_notes(notes)
    total_ticks=max((n[1] for n in seq),default=0)
    bars=int(total_bars) if total_bars is not None else (total_ticks+bar_ticks-1)//bar_ticks
    bars=max(0,min(4096,bars))
    result={
        "meter":f"{num}/{den}",
        "ticks_per_beat":ppq,
        "bars":bars,"notes":len(seq),
        "pitch_classes":sorted({p%12 for _,_,p,_ in seq}),
        "mean_notes_per_bar":round(len(seq)/bars,3) if bars else 0,
        "max_silence_beats":0.,
        "melodic_intervals":{},
        "arpeggio_candidate_segments":0,
        "inversion_distribution":{}, # solo con armonía etiquetada externamente
        "evidence":[],
    }
    if not seq or not bars:
        result["evidence"].append("No hay notas válidas para analizar")
        return result
    velocity=[v for _,_,_,v in seq]
    result["velocity_range"]=[min(velocity),max(velocity)]
    result["velocity_std"]=round(statistics.pstdev(velocity),2)
    attacks_by_bar=[0]*bars
    onsets=defaultdict(list)
    for on,off,p,v in seq:
        if 0<=on//bar_ticks<bars:
            attacks_by_bar[on//bar_ticks]+=1
        onsets[on].append(p)
    result["attacks_per_bar"]=attacks_by_bar
    result["active_bar_ratio"]=round(sum(n>0 for n in attacks_by_bar)/bars,4)
    result["attack_patterns_repeated_every_8_bars"]=(
        bars>=16 and all(attacks_by_bar[i]==attacks_by_bar[i+8]
                         for i in range(bars-8)))
    result["simultaneous_chord_attacks"]=sum(len(pitches)>=3
                                            for pitches in onsets.values())
    # Silencio genuino en la unión de notas: no confundir el espacio
    # entre ataques con silencio cuando hay notas aún sonando.
    gaps=[]
    covered_end=0
    for on,off,p,v in seq:
        if on>covered_end:
            gaps.append((covered_end,on))
        covered_end=max(covered_end,off)
    if covered_end<bars*bar_ticks:
        gaps.append((covered_end,bars*bar_ticks))
    result["rests"]= [{"at_bar":round(a/bar_ticks,3),
                        "duration_beats":round((b-a)/ppq,3)}
                       for a,b in gaps if b>a]
    result["max_silence_beats"]=max(
        (round((b-a)/ppq,3) for a,b in gaps),default=0.)
    starts=[on for on,_,_,_ in seq]
    interval_hist=Counter()
    for (_,_,p1,_),(_,_,p2,_) in zip(seq,seq[1:]):
        if p1!=p2:interval_hist[str(p2-p1)]+=1
    result["melodic_intervals"]=dict(interval_hist.most_common(20))
    # Evidencia de arpegio por ataques monofónicos sucesivos donde
    # tres pitch-classes pertenecen a una misma tríada 0/3/7 o 0/4/7.
    mono=sorted((t,p[0]) for t,p in onsets.items() if len(p)==1)
    candidates=0
    for window_start in range(len(mono)-3):
        group=mono[window_start:window_start+4]
        if group[-1][0]-group[0][0]>bar_ticks*1.5:
            continue
        pitches=[p%12 for _,p in group]
        if len(set(pitches))<3:
            continue
        if any({(r+x)%12 for x in iv}>=set(pitches)
               for r in range(12) for iv in ((0,4,7),(0,3,7))):
            candidates+=1
    result["arpeggio_candidate_segments"]=candidates
    # Una repetición exacta de CC11 es un dato, no una opinión.
    control=sorted((int(t),int(v)) for t,v in cc11 if int(t)>=0)
    result["cc11_events"]=len(control)
    value_at={t:v for t,v in control}
    # Comparación de bloques de igual duración relativos al comienzo.
    def periodicity(bars_period):
        period=bars_period*bar_ticks
        if not control or bars<bars_period*2:
            return None
        main=[(t%period,v) for t,v in control if t<period]
        if not main:return None
        comparisons=[]
        for block in range(1,bars//bars_period):
            target=[(t%period,v) for t,v in control
                    if block*period<=t<(block+1)*period]
            comparisons.append(main==target)
        return all(comparisons) if comparisons else None
    result["cc11_identical_8bar_blocks"]=periodicity(8)
    result["cc11_identical_4bar_blocks"]=periodicity(4)
    if result["attack_patterns_repeated_every_8_bars"]:
        result["evidence"].append("El número de ataques se repite cada 8 compases")
    if result["cc11_identical_8bar_blocks"]:
        result["evidence"].append("CC11 repite el mismo dibujo cada 8 compases")
    if result["max_silence_beats"]<.75 and bars>=8:
        result["evidence"].append("No existe un descanso conjunto de al menos 0,75 pulsos")
    if len(set(attacks_by_bar))<=2 and bars>=8:
        result["evidence"].append("Densidad rítmica muy uniforme")
    return result


def analyze_midi(path,max_bytes=12_000_000,max_events=500_000):
    """Análisis MIDI sin modificar el fichero; devuelve dict serializable."""
    import mido
    path=Path(path)
    if not path.is_file() or not 1<=path.stat().st_size<=max_bytes:
        raise ValueError("MIDI inexistente o demasiado grande")
    midi=mido.MidiFile(path,clip=True)
    if midi.type==2:
        raise ValueError("MIDI asíncrono tipo 2 no admitido")
    meter=(4,4);all_meters=[]
    groups=defaultdict(list)
    cc=defaultdict(list)
    active=defaultdict(list)
    tempo=[]
    for track_idx,track in enumerate(midi.tracks):
        tick=0
        for idx,msg in enumerate(track):
            if idx>max_events:raise ValueError("Demasiados eventos")
            tick+=int(msg.time)
            if msg.type=="time_signature":
                all_meters.append((tick,msg.numerator,msg.denominator))
            elif msg.type=="set_tempo":
                tempo.append((tick,msg.tempo))
            if not hasattr(msg,"channel"):continue
            k=(track_idx,msg.channel)
            if msg.type=="control_change" and msg.control==11:
                cc[k].append((tick,msg.value))
            elif msg.type=="note_on" and msg.velocity>0:
                active[(track_idx,msg.channel,msg.note)].append(
                    (tick,msg.velocity))
            elif msg.type=="note_off" or (
                  msg.type=="note_on" and msg.velocity==0):
                a=active[(track_idx,msg.channel,msg.note)]
                if a:
                    on,vel=a.pop(0)
                    if tick>on:groups[k].append(
                        dict(start=on,end=tick,pitch=msg.note,velocity=vel))
    different=sorted({(n,d) for t,n,d in all_meters})
    if len(different)>1:
        raise ValueError("Cambios de compás: se necesita análisis por segmentos")
    if different:meter=different[0]
    tracks=[]
    for key,notes in groups.items():
        if not notes:continue
        report=analyze_events(notes,ticks_per_beat=midi.ticks_per_beat,
                   meter=meter,cc11=cc[key])
        report["track_index"]=key[0]
        report["channel"]=key[1]
        tracks.append(report)
    controls={key:tuple(v for t,v in entries)
              for key,entries in cc.items() if entries}
    identical=[]
    for a in sorted(controls):
        for b in sorted(controls):
            if a<b and controls[a]==controls[b]:
                identical.append([list(a),list(b)])
    return {"file":path.name,"meter":f"{meter[0]}/{meter[1]}",
            "tempo_events":len(tempo),
            "tracks":tracks,
            "identical_cc11_tracks":identical,
            "scope":"métricas observables, no evaluación estética"}


if __name__=="__main__":
    import argparse
    ap=argparse.ArgumentParser(description="Auditoría musical no destructiva")
    ap.add_argument("midi",type=Path)
    ap.add_argument("--output",type=Path,default=None)
    args=ap.parse_args()
    result=json.dumps(analyze_midi(args.midi),ensure_ascii=False,indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(result+"\n",encoding="utf8")
    else:print(result)
