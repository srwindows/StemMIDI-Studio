"""StemMIDI: extract supervised symbolic music examples from local MIDI.

No user notes, paths, lyrics or source-file bytes are included in the
training artifact. Each complete MIDI is assigned one split before any
example extraction to avoid bar/phrase leakage.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
import hashlib,math,os
from pathlib import Path
import numpy as np
import mido

CHORD_LABELS=24
TONE_LABELS=13   # 0: silence, 1..12 pitch class relative to chord root
GRID=8           # eighth-note grid per 4/4 bar
SECTIONS=("Intro","Estrofa","Estribillo","Puente","Variación","Salida")
MAJOR_PROFILE=np.array([6.35,2.23,3.48,2.33,4.38,4.09,2.52,
                        5.19,2.39,3.66,2.29,2.88],dtype=np.float32)
MINOR_PROFILE=np.array([6.33,2.68,3.52,5.38,2.60,3.53,2.54,
                        4.75,3.98,2.69,3.34,3.17],dtype=np.float32)

@dataclass
class ExtractedSong:
    key:int
    minor:int
    bars:int
    chords:list
    melody:list
    bass:list
    drums:list
    chord_quality:float

def parse_midi(path,max_bars=64):
    """Return tempo-independent voices in beat units; skip ambiguous MIDI."""
    path=Path(path)
    if path.stat().st_size>9_000_000 or path.stat().st_size<80:
        return None
    mid=mido.MidiFile(str(path),clip=True)
    if mid.type==2 or not mid.ticks_per_beat or mid.ticks_per_beat>9600:
        return None
    sig=[]
    voices=defaultdict(list)
    all_events=0
    for index,track in enumerate(mid.tracks):
        tick=0
        running={}
        programs={}
        for msg in track:
            tick+=int(msg.time)
            if msg.type=="time_signature":
                sig.append((tick,msg.numerator,msg.denominator))
            if not hasattr(msg,"channel"):continue
            channel=int(msg.channel)
            if msg.type=="program_change":
                programs[channel]=int(msg.program)
            if msg.type=="note_on" and int(msg.velocity)>0:
                key=(channel,int(msg.note))
                if key in running:
                    at,velocity,program=running.pop(key)
                    if tick>at:
                        voices[(index,channel,program)].append(
                           (at/mid.ticks_per_beat,tick/mid.ticks_per_beat,
                            key[1],velocity))
                        all_events+=1
                running[key]=(tick,int(msg.velocity),programs.get(channel,0))
            elif msg.type=="note_off" or (
                 msg.type=="note_on" and int(msg.velocity)==0):
                key=(channel,int(msg.note))
                if key in running:
                    at,velocity,program=running.pop(key)
                    if tick>at:
                        voices[(index,channel,program)].append(
                           (at/mid.ticks_per_beat,tick/mid.ticks_per_beat,
                            key[1],velocity))
                        all_events+=1
                if all_events>30000:return None
    if sig:
        sig.sort()
        if any((n,d)!=(4,4) for at,n,d in sig if at==0):
            return None
        if any((n,d)!=(4,4) for at,n,d in sig):
            return None
    groups=[]
    for (_,channel,program),notes in voices.items():
        if not notes:continue
        notes.sort(key=lambda n:n[0])
        if notes[-1][1]<2 or len(notes)<12:continue
        pitch=np.array([item[2] for item in notes])
        unique_starts=len({round(a*4) for a,_,_,_ in notes})
        poly=max(0,1-unique_starts/len(notes))
        groups.append({"ch":channel,"program":program,"notes":notes,
                       "mean":float(np.median(pitch)),"poly":poly,
                       "count":len(notes)})
    if len([g for g in groups if g["ch"]!=9])<2:return None
    def melody_rating(g):
        program=g["program"]
        preferred=program in list(range(64,88))+list(range(104,112))
        return (140*int(preferred)+
                min(80,g["count"]/12)+
                (48 if 58<=g["mean"]<=92 else -15)-
                g["poly"]*95)
    melodic=[g for g in groups if g["ch"]!=9 and
             57<=g["mean"]<=95 and g["poly"]<.37]
    if not melodic:return None
    melodic.sort(key=melody_rating,reverse=True)
    melody=melodic[0]["notes"]
    # Named bass programs first. Low-register non-percussive alternative.
    bass_options=[g for g in groups if g["ch"]!=9 and g is not melodic[0]
                  and (32<=g["program"]<=39 or g["mean"]<53)]
    bass_options.sort(key=lambda g:(
        32<=g["program"]<=39,g["count"],-g["mean"]),reverse=True)
    bass=bass_options[0]["notes"] if bass_options else []
    # Favor polyphonic piano/guitar/pads or strings for harmonic evidence.
    harmonic=[g for g in groups if g["ch"]!=9 and g is not melodic[0] and
        (g is not (bass_options[0] if bass_options else None)) and
        (g["poly"]>.1 or g["program"] in range(0,32)
         or g["program"] in range(40,64) or
         g["program"] in range(88,104))]
    harmonic.sort(key=lambda g:(g["poly"],g["count"]),reverse=True)
    harmony=[note for g in harmonic[:3] for note in g["notes"]]
    if not harmony and not bass:return None
    drum=[n for g in groups if g["ch"]==9 for n in g["notes"]]
    end=min(float(max_bars)*4,
            max((notes[-1][1] for notes in (melody,bass,harmony,drum)
                 if notes),default=0))
    nbars=min(int(max_bars),int(end//4))
    if nbars<8:return None
    # Estimate key from melodic + chord pitch classes, not lyrics/path.
    chroma=np.zeros(12,dtype=np.float32)
    for a,b,p,v in melody+harmony:
        if a>nbars*4:continue
        chroma[p%12]+=min(2.,max(.1,b-a))*.2+.2
    if chroma.sum()<50:return None
    root,minor=estimate_key(chroma)
    chord_data=[]
    consistency=0.
    for bar in range(nbars):
        hist=np.zeros(12,dtype=np.float32)
        for a,b,p,v in harmony:
            duration=min(b,(bar+1)*4)-max(a,bar*4)
            if duration>0:
                hist[p%12]+=min(2.,duration)*(max(40,v)/100)
        if hist.sum()<.8:
            chord_data.append(None)
        else:
            label,confidence=recognize_chord(hist,root)
            consistency+=confidence
            chord_data.append(label)
    if sum(item is not None for item in chord_data)<nbars*.55:
        return None
    def events_per_bar(notes):
        out=[[] for _ in range(nbars)]
        for a,b,p,v in notes:
            index=int(a//4)
            if 0<=index<nbars:
                out[index].append((float(a-index*4),
                                   max(.07,min(5.,b-a)),int(p),int(v)))
        return out
    return ExtractedSong(root,minor,nbars,chord_data,
               events_per_bar(melody),events_per_bar(bass),
               events_per_bar(drum),consistency/nbars)

def estimate_key(hist):
    h=np.asarray(hist,dtype=np.float32)
    best=(-float("inf"),0,0)
    for root in range(12):
        for minor,profile in ((0,MAJOR_PROFILE),(1,MINOR_PROFILE)):
            template=np.roll(profile,root)
            # normalized correlation
            score=float(np.corrcoef(h,template)[0,1])
            if score>best[0]:best=(score,root,minor)
    return best[1],best[2]

def recognize_chord(chroma,key=0):
    h=np.asarray(chroma,dtype=np.float32)
    total=float(h.sum())
    best=(-1e6,0)
    for pc in range(12):
        for minor in (0,1):
            tones={(pc)%12,(pc+(3 if minor else 4))%12,
                   (pc+7)%12}
            score=(1.35*h[pc]+h[(pc+3 if minor else pc+4)%12]
                   +.75*h[(pc+7)%12]
                   -.30*sum(h[i] for i in range(12) if i not in tones))
            score/=max(.01,total)
            if score>best[0]:best=(float(score),(pc-key)%12*2+minor)
    return best[1],best[0]

def percussion_grid(notes):
    arr=np.zeros(8,dtype=np.float32)
    for at,duration,pitch,velocity in notes:
        idx=min(7,max(0,round(at*2)))
        weight=(1 if pitch in (35,36,38,40) else
                .65 if pitch in (42,44,46,49,51) else .4)
        arr[idx]=max(arr[idx],weight*(velocity/127))
    return arr

def melodic_chroma(notes):
    arr=np.zeros(12,dtype=np.float32)
    for at,dur,pitch,vel in notes:
        arr[pitch%12]+=min(2,dur)*vel/127
    if arr.sum():arr/=arr.sum()
    return arr

def section_guess(bar,total,drums):
    if bar<min(3,max(1,total//8)):return "Intro"
    if bar>=total-min(3,max(1,total//8)):return "Salida"
    density=sum(len(x) for x in drums[max(0,bar-1):min(total,bar+2)])/3
    if density>=13:return "Estribillo"
    if density<=5:return "Puente"
    return "Estrofa"

def chord_features(prev1,prev2,minor,groove,melody_chroma,bar,section):
    out=np.zeros(2*25+1+8+12+4+6,dtype=np.float32)
    if prev1 is not None:out[int(prev1)]=1
    else:out[24]=1
    if prev2 is not None:out[25+int(prev2)]=1
    else:out[49]=1
    out[50]=int(minor)
    out[51:59]=np.asarray(groove,dtype=np.float32)
    out[59:71]=np.asarray(melody_chroma,dtype=np.float32)
    out[71]=math.sin(2*math.pi*bar/4)
    out[72]=math.cos(2*math.pi*bar/4)
    out[73]=math.sin(2*math.pi*bar/16)
    out[74]=math.cos(2*math.pi*bar/16)
    out[75+SECTIONS.index(section)]=1
    return out

def role_features(chord,previous,slot,groove,minor,section,
                  density=.5):
    out=np.zeros(24+13+8+8+1+6+1,dtype=np.float32)
    out[int(chord)]=1
    out[24+int(previous) if previous is not None else 36]=1
    out[37+int(slot)]=1
    out[45:53]=np.asarray(groove,dtype=np.float32)
    out[53]=float(minor)
    out[54+SECTIONS.index(section)]=1
    out[60]=float(density)
    return out

def grid_notes(events,chord_root):
    data=[0]*GRID
    strengths=[0]*GRID
    for at,duration,pitch,velocity in events:
        slot=int(round(float(at)*2))
        if 0<=slot<GRID and velocity>=strengths[slot]:
            data[slot]=1+((int(pitch)-int(chord_root))%12)
            strengths[slot]=velocity
    return data

def examples_for_song(song):
    chord_features_list=[]; chord_y=[]
    melody_features_list=[]; melody_y=[]
    bass_features_list=[]; bass_y=[]
    prev1=None;prev2=None;prevm=None;prevb=None
    for bar in range(song.bars):
        chord= song.chords[bar]
        if chord is None:continue
        groove=percussion_grid(song.drums[bar])
        chroma=melodic_chroma(song.melody[bar])
        section=section_guess(bar,song.bars,song.drums)
        if prev1 is not None:
            chord_features_list.append(chord_features(
                prev1,prev2,song.minor,groove,chroma,bar,section))
            chord_y.append(chord)
        root=(song.key+chord//2)%12
        density=min(1.,len(song.melody[bar])/8)
        for role,outx,outy,previous in (
            ("melody",melody_features_list,melody_y,prevm),
            ("bass",bass_features_list,bass_y,prevb)):
            notes=getattr(song,role)[bar]
            # If there is no melody/bass track, do not train "all rests".
            if not notes:continue
            labels=grid_notes(notes,root)
            for slot,target in enumerate(labels):
                outx.append(role_features(chord,previous,slot,groove,
                                          song.minor,section,density))
                outy.append(target)
                if role=="melody":prevm=target if target else prevm
                else:prevb=target if target else prevb
        prev2=prev1
        prev1=chord
    return {
      "chord":(chord_features_list,chord_y),
      "melody":(melody_features_list,melody_y),
      "bass":(bass_features_list,bass_y)
    }

def collect_files(folders,limit=1500,seed=1729):
    import random
    root=[]
    seen=set()
    for folder in folders:
        for base,dirs,names in os.walk(folder):
            dirs[:]=[n for n in dirs if not n.startswith(".")]
            for n in names:
                if not n.lower().endswith((".mid",".midi",".kar")):continue
                path=os.path.join(base,n)
                if path in seen:continue
                seen.add(path)
                root.append(path)
    rng=random.Random(seed)
    rng.shuffle(root)
    return root[:limit]

def fingerprint(path):
    h=hashlib.sha256()
    with open(path,"rb") as stream:
        for chunk in iter(lambda:stream.read(512*1024),b""):
            h.update(chunk)
    return h.hexdigest()
