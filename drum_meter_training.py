"""Private multi-meter GM drum corpus: learns metrical attack probabilities.

The application ships ONLY compact aggregated statistics, never original
MIDI, absolute paths, filenames or reversible patterns.
A 4/4 neural model cannot be claimed to be a trained 6/8 network:
non-4/4 uses this separately learned statistical engine instead.
"""
from __future__ import annotations
from collections import Counter,defaultdict
from pathlib import Path
import json,math,random,sys
import mido

DEFAULT_CORPUS=Path.home()/"Documents/StemMIDI Studio/Training/DrumKit"
VALID_DEN=(4,8,16)
ROLES=("kick","snare","hat_closed","hat_open","tom",
       "ride","crash","clap","percussion")
PITCH={"kick":36,"snare":38,"hat_closed":42,"hat_open":46,
       "tom":45,"ride":51,"crash":49,"clap":39,"percussion":63}

def role_for_pitch(p):
    p=int(p)
    if p in (35,36):return "kick"
    if p in (37,38,40):return "snare"
    if p==39:return "clap"
    if p in (42,44):return "hat_closed"
    if p==46:return "hat_open"
    if p in (41,43,45,47,48,50):return "tom"
    if p in (51,53,59):return "ride"
    if p in (49,52,55,57):return "crash"
    if 35<=p<=81:return "percussion"
    return None

def steps_for(meter):
    n,d=map(int,meter)
    if not (1<=n<=16 and d in VALID_DEN):return 0
    steps=16*n//d
    if steps<2 or (16*n)%d:return 0
    return steps

def _file_bars(path):
    try: mid=mido.MidiFile(str(path),clip=True)
    except (OSError,ValueError,EOFError):return None
    signatures={(int(msg.numerator),int(msg.denominator))
                for track in mid.tracks for msg in track
                if msg.type=="time_signature"}
    if len(signatures)>1:return None
    meter=next(iter(signatures),(4,4))
    if meter==(4,4):return None
    steps=steps_for(meter)
    if steps==0:return None
    ticks=mid.ticks_per_beat
    if ticks<24:return None
    bar_ticks=ticks*meter[0]*4/meter[1]
    sixteenth=ticks/4
    # Different MIDI tracks each start their own delta clock.
    bars=defaultdict(lambda:defaultdict(dict))
    note_count=0
    for track in mid.tracks:
        absolute=0
        for msg in track:
            absolute+=int(msg.time)
            if msg.type!="note_on" or not msg.velocity or msg.channel!=9:
                continue
            role=role_for_pitch(msg.note)
            if role is None:continue
            bar=int(absolute//bar_ticks)
            if not 0<=bar<256:continue
            step=int(round((absolute-bar*bar_ticks)/sixteenth))
            if step==steps:
                bar+=1;step=0
            if bar>=256 or step>=steps:continue
            # A single tick/role in the same bar is one onset.
            bars[bar][role][step]=max(
                int(msg.velocity),bars[bar][role].get(step,0))
            note_count+=1
    if note_count<8:return None
    usable=min(128,max(bars.keys(),default=-1)+1)
    if usable<1:return None
    return meter,[bars.get(bar,{}) for bar in range(usable)]

def train(corpus=DEFAULT_CORPUS):
    files=[p for p in Path(corpus).rglob("*") if p.is_file()
           and p.suffix.lower() in (".mid",".midi")]
    grouped=defaultdict(list)
    ignored=0
    for path in files:
        found=_file_bars(path)
        if found is None:ignored+=1;continue
        meter,bars=found
        grouped["%d/%d"%meter].append(bars)
    model={"version":1,"source":"aggregated-private-GM-drums",
           "resolution":"sixteenth","profiles":{}}
    for meter,items in sorted(grouped.items()):
        if len(items)<3:continue  # no false claim from 1 or 2 songs
        n,d=map(int,meter.split("/"));steps=steps_for((n,d))
        # Prevent a large single file from dominating the distribution.
        totals={role:[0]*steps for role in ROLES}
        sums={role:[0]*steps for role in ROLES}
        bar_count=0
        for file_bars in items:
            for bar in file_bars[:64]:
                bar_count+=1
                for role in ROLES:
                    for step,velocity in bar.get(role,{}).items():
                        if step<steps:
                            totals[role][step]+=1
                            sums[role][step]+=int(velocity)
        if bar_count<12:continue
        # Beta smoothing; no source pattern masks, MIDI file names or paths.
        profiles={}
        for role in ROLES:
            values=totals[role]
            profiles[role]={
                "p":[round((value+.12)/(bar_count+1.),5)
                     for value in values],
                "velocity":[round(sums[role][i]/max(1,values[i]))
                            if values[i] else 79 for i in range(steps)]
            }
        model["profiles"][meter]={
           "meter":[n,d],"steps":steps,"files":len(items),
           "bars":bar_count,"roles":profiles}
    return model,{"input_files":len(files),"ignored":ignored,
                  "meters":{m:{"files":p["files"],"bars":p["bars"]}
                            for m,p in model["profiles"].items()}}

def save_model(model,path):
    path=Path(path)
    path.write_text(json.dumps(model,ensure_ascii=False,
                  sort_keys=True,separators=(",",":")),encoding="utf8")

if __name__=="__main__":
    out=Path(sys.argv[1])
    corpus=Path(sys.argv[2]) if len(sys.argv)>2 else DEFAULT_CORPUS
    model,stats=train(corpus)
    save_model(model,out)
    print(json.dumps(stats,ensure_ascii=False,indent=2))
