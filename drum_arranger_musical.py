"""Musically constrained, context-aware GM drum arranger for StemMIDI.

Style templates are explicit musical constraints, while drum_ai_generator's
learned MIDI statistics contribute optional rhythmic motif candidates and
velocities. Note names follow the GM Percussion Key Map (channel 10).

Inputs never mutate existing melody/chord tracks.
"""
from __future__ import annotations
from collections import defaultdict
import random
import math
import unicodedata

CORE = {35,36,37,38,40,41,42,43,44,45,46,47,48,49,50,51,53,57,59}
GM = set(range(35,82))
LATIN = {54,56,60,61,62,63,64,65,66,67,68,69,70,75}
ROLE_PITCH = {
    "kick": 36, "snare": 38, "hat": 42, "open": 46,
    "foot": 44, "ride":51, "crash":49, "tom":45,
    "clap":39, "conga":63, "shaker":70,
}
# These fields are derived from documented genre characteristics, not
# inferred from arbitrary note-number frequency alone.
STYLES = {
    "Jazz Fusión": ("fusion", CORE, 3, 5, "straight"),
    "Jazz Fusión Latina": ("latin_fusion", CORE|LATIN, 2, 4, "straight"),
    "Jazz": ("jazz", CORE, 1, 4, "swing"),
    "Jazz Swing": ("jazz", CORE, 1, 4, "swing"),
    "Blues Shuffle": ("shuffle", CORE, 2, 4, "swing"),
    "Blues": ("blues", CORE, 2, 5, "swing"),
    "Funk": ("funk", CORE|{54,56}, 3, 6, "straight"),
    "Funk Rock": ("funk", CORE|{54,56}, 3, 6, "straight"),
    "Rock": ("rock", CORE, 2, 5, "straight"),
    "Pop Rock": ("rock", CORE, 2, 5, "straight"),
    "Hard Rock / Metal": ("metal", CORE, 5, 9, "straight"),
    "Pop": ("pop", CORE|{39,54}, 2, 4, "straight"),
    "Dance": ("dance", CORE|{39,54,56}, 4, 6, "straight"),
    "Disco": ("disco", CORE|{39,54,56}, 4, 5, "straight"),
    "House": ("house", CORE|{39,54,56}, 4, 5, "straight"),
    "Techno / Trance": ("techno", CORE|{39,54,56}, 4, 7, "straight"),
    "New Wave": ("pop", CORE|{39,54}, 2, 5, "straight"),
    "Hip-Hop": ("hiphop", CORE|{39,54}, 2, 5, "straight"),
    "Rap": ("hiphop", CORE|{39,54}, 2, 5, "straight"),
    "Breakbeat": ("breakbeat", CORE|{39,54}, 3, 7, "straight"),
    "Alternative / Industrial": ("industrial", CORE|{39,54,56}, 3, 7, "straight"),
    "Soul / Motown": ("soul", CORE|{39,54}, 2, 5, "straight"),
    "Country": ("country", CORE, 2, 4, "straight"),
    "Folk": ("country", CORE, 2, 4, "straight"),
    "Marcha / Polca": ("march", CORE, 2, 4, "straight"),
    "Bossa Nova": ("bossa", CORE|{37,54,60,61,62,63,64,69,70,75}, 2, 4, "straight"),
    "Samba": ("samba", CORE|LATIN, 3, 6, "straight"),
    "Percusión latina": ("latin", CORE|LATIN, 2, 6, "straight"),
    "Salsa": ("salsa", CORE|LATIN, 2, 4, "straight"),
    "Rumba": ("rumba", CORE|LATIN, 2, 5, "straight"),
    "Mambo": ("mambo", CORE|LATIN, 2, 5, "straight"),
    "Merengue": ("merengue", CORE|LATIN, 4, 6, "straight"),
    "Cha-cha": ("chacha", CORE|LATIN, 2, 4, "straight"),
    "Batucada / Afro": ("afro", CORE|LATIN, 3, 6, "straight"),
    "Reggae": ("reggae", CORE|{54,56,70}, 1, 3, "straight"),
    "World": ("world", CORE|LATIN, 2, 5, "straight"),
}
GENERIC=("rock",CORE,2,5,"straight")

def _ascii(s):
    return "".join(c for c in unicodedata.normalize("NFKD", str(s).lower())
                   if not unicodedata.combining(c))

def genre_spec(style):
    if style in STYLES:return STYLES[style]
    from drum_style_catalog import base_family,role_for
    base=STYLES.get(base_family(style),GENERIC)
    category=role_for(style)
    if category is None:return base
    if category=="industrial":
        return ("industrial",CORE|{39,54,56},3,7,"straight")
    if category=="reggae":
        return ("reggae",CORE|{54,56,70},1,3,"straight")
    if category=="metal":
        return ("metal",CORE,5,9,"straight")
    if category in ("fusion","rock","pop","soul","house","jazz",
                    "country","hiphop","techno","dance","breakbeat",
                    "samba","latin","afro","blues"):
        # Preserve real family kit restrictions; only the groove changes.
        return (category,base[1],base[2],base[3],
                "swing" if category in ("jazz","blues") else base[4])
    return base

def classify_track(track):
    """Explicit MIDI roles precede incidental words in track titles.

    A drum track such as "Batería IA · sigue acordes" is still DRUM,
    even when empty (recorded rests, imported source or generated track).
    Searching for "acord" anywhere in the title previously mislabeled
    it as CHORDS; the three editor buttons then selected the wrong track.
    """
    name=_ascii(track.get("name","")).strip()
    role=_ascii(track.get("_composition_role","")).strip()
    if role in ("drum","drums","percussion","bateria"):
        return "drum"
    if role=="melody":
        return "melody"
    if role in ("harmony","chords"):
        return "chords"
    notes=track.get("notes",())
    if any(n.get("channel")==9 for n in notes):
        return "drum"
    channels=track.get("channels",())
    if 9 in channels and not any(n.get("channel")!=9 for n in notes):
        return "drum"
    if (name.startswith(("bateria","drums","drum ","percusion","percussion"))
        or "bateria ia" in name):
        return "drum"
    if (name.startswith(("melodia","melody","solo "))
        or "melodia" in name or "melody" in name):
        return "melody"
    if (name.startswith(("acordes","chords","armonia"))
        or "acord" in name or "chord" in name or "armoni" in name):
        return "chords"
    return "other"

def extract_context(tracks,mode,start_tick=0,end_tick=None):
    """Extract note attacks from marked MIDI melody/chord tracks, with no guessing."""
    mode=str(mode or "Libre")
    if mode in ("Libre","Ninguno","Sin adaptar"):
        return {"mode":"Libre","melody":(),"chords":(),"attack":{},"tracks":()}
    choose={
        "Melodía":("melody",),"Melodia":("melody",),
        "Acordes":("chords",),
        "Ambos":("melody","chords")
    }.get(mode)
    if not choose:raise ValueError("Modo de adaptación no reconocido")
    found={}
    for role in choose:
        matches=[t for t in tracks if classify_track(t)==role and t.get("notes")]
        if not matches:
            raise ValueError("No hay pista MIDI de "+(
                "melodía" if role=="melody" else "acordes")+
                ". Genérala o abre una pista identificada con ese nombre.")
        found[role]=matches
    collected={}
    for role,role_tracks in found.items():
        ns=[]
        for t in role_tracks:
            for n in t.get("notes",()):
                when=int(n["start"])
                if when>=start_tick and (end_tick is None or when<end_tick):
                    ns.append(dict(n))
        ns.sort(key=lambda n:(n["start"],n.get("pitch",0)))
        if not ns:
            raise ValueError("La pista de "+(
                "melodía" if role=="melody" else "acordes")+
                " no contiene notas en los compases elegidos.")
        collected[role]=tuple(ns)
    return {"mode":mode,"melody":collected.get("melody",()),
            "chords":collected.get("chords",()),"tracks":tuple(found)}

def _song_activity(context,bars,tpb,start):
    """Per-bar activity scores on 16th-note grid, chord attack clustering."""
    grid=float(tpb)/4.
    bybar=[{"melody":defaultdict(float),"chords":defaultdict(float),
            "changes":set(),"density":0} for _ in range(bars)]
    for role in ("melody","chords"):
        notes=context.get(role,())
        if not notes:continue
        grouped=defaultdict(list)
        for n in notes:
            onset=int(n["start"])-start
            if onset<0:continue
            bar=int(onset//(4*tpb))
            if bar>=bars:continue
            phase=(onset-bar*4*tpb)/grid
            step=int(round(phase))
            if step>15:continue
            vel=int(n.get("velocity",90))
            grouped[bar,step].append(vel)
        for (bar,step),vels in grouped.items():
            # One chord onset may contain many simultaneous notes.
            scale=1. if role=="melody" else min(1.35, .6+.14*len(vels))
            bybar[bar][role][step]=max(bybar[bar][role][step],
                                       min(1.35,max(vels)/100.)*scale)
            if role=="chords":bybar[bar]["changes"].add(step)
            bybar[bar]["density"]+=1
    return bybar

def _prior(model,style,roland=None):
    source=model.get("styles",{}).get(style) or model["global"]
    # Blend the previous aggregate GM drum priors without importing
    # proprietary source patterns, and never use labels as ground truth.
    mapped={
        "Jazz Fusión":"fusion","Jazz":"jazz","Jazz Swing":"jazz",
        "Rock":"rock","Pop":"pop","Blues":"blues","House":"house",
        "Hip-Hop":"hiphop","Rap":"hiphop","Hard Rock / Metal":"hard_rock",
        "Country":"country","Techno / Trance":"techno","Soul / Motown":"rnb",
    }.get(style)
    r=(roland or {}).get(mapped,{})
    return source,r

def _learned_mask(rng,source,role):
    data=source.get("roles",{}).get(role,{})
    motifs=data.get("motifs",[])
    if not motifs:return 0
    masks=[int(k) for k,v in motifs]
    weights=[max(.001,float(v)) for k,v in motifs]
    return rng.choices(masks,weights=weights,k=1)[0]&0xffff

def _learned_phase(source,role,step):
    d=source.get("roles",{}).get(role,{})
    arr=d.get("phase",[])
    return float(arr[step]) if len(arr)==16 else .0

def _gm_note(pitch,start,beat,velocity):
    duration=int(max(10,round(beat*(.14 if pitch in (42,44,46,51,53)
                                      else .20))))
    return {"pitch":int(pitch),"start":int(start),"end":int(start+duration),
            "velocity":int(max(1,min(127,velocity))),"channel":9}

def generate_arrangement(model,style,*,bars=4,ticks_per_beat=480,start_tick=0,
                         variation=30,seed=42,pattern_id=None,
                         accompaniment=None,follow_strength=75,
                         roland_profiles=None):
    """Build a coherent phrase with genre-appropriate kit and musical context.

    This is a transparent hybrid generative system; no claims of perfect
    stylistic accuracy or deep neural network inference are made.
    """
    bars=int(bars);tpb=int(ticks_per_beat);variation=int(variation)
    start_tick=int(start_tick)
    if not 1<=bars<=64 or tpb<24 or not 0<=variation<=100:
        raise ValueError("Compases, resolución o variación no válidos")
    from drum_style_catalog import (
        base_family,pattern_options,genre_substyles,roland_key)
    rng=random.Random(seed)
    original_style=style
    parent=base_family(style)
    category,allowed,kick_min,kick_max,feel=genre_spec(style)
    source,roland=_prior(model,parent,roland_profiles)
    source_roland=roland_key(style)
    if source_roland:
        roland=(roland_profiles or {}).get(source_roland,{})
    profile=None
    if pattern_id:
        entry=model.get("profiles",{}).get(pattern_id)
        if entry is None:raise ValueError("Patrón aprendido desconocido")
        candidates=pattern_options(model,original_style)
        if not any(key==pattern_id for key,_ in candidates):
            raise ValueError("El patrón no pertenece al subestilo elegido")
        profile=entry["model"]
    elif original_style in genre_substyles(model):
        choices=pattern_options(model,original_style)
        if choices:
            key=choices[rng.randrange(len(choices))][0]
            profile=model["profiles"][key]["model"]
    if profile is not None:
        source=profile
    ctx=accompaniment or {"mode":"Libre"}
    influence=max(0.,min(1.,follow_strength/100.))
    activity=_song_activity(ctx,bars,tpb,start_tick)
    ticks=tpb/4.
    notes=[]
    hats_waltz={"jazz","shuffle","blues"}
    swung=feel=="swing"
    backbeat={"rock","pop","metal","funk","soul","disco","dance","house",
              "hiphop","industrial","breakbeat","techno","country","march"}
    afro={"salsa","samba","latin","rumba","mambo","merengue","chacha","afro",
          "latin_fusion","bossa","world"}
    for bar in range(bars):
        bar_t=start_tick+bar*4*tpb
        prog=bar%4
        phrase_begin=(prog==0)
        phrase_end=(prog==3 or bar==bars-1)
        ctx_bar=activity[bar]
        # Four-bar phrases maintain a stable A/A/B/fill structure. Different
        # takes vary by seed without changing the beat every 16th note.
        if prog==0 or bar==0:
            phrase_seed=rng.randrange(1<<30)
        groove_rng=random.Random(phrase_seed)
        base_source=source if (profile or rng.random()<.72) else model["global"]
        learned={role:_learned_mask(groove_rng,base_source,role)
                 for role in ("kick","snare","hat_closed","hat_open",
                              "ride","tom","crash","percussion")}
        def pick(step,lo=.0,hi=1.,weight=1.):
            return rng.random()<min(hi,max(lo,weight))
        # Use structured skeleton as a constraint, never 9 separate random
        # instrument streams which would create unplayable combinations.
        kick={0};snare=set();hat=set();ride=set();openhat=set()
        foot=set();tom=set();crash=set();extra=[]
        if category=="fusion":
            kick={0,8} | ({6} if learned["kick"]&(1<<6) else set())
            snare={4,12}
            hat=set(range(0,16,2)) if bar%4 in (0,2) else {0,4,8,12}
            ride={0,3,4,8,11,12} if bar%4 in (1,3) else {0,4,8,12}
            foot={4,12} if ride else set()
            # Only primary acoustic kit; Latin percussion is not automatic.
        elif category=="jazz":
            kick={0} if bar%2==0 else set()
            snare={7} if rng.random()<.5 else {14}
            ride={0,4,8,12};foot={4,12}
        elif category in ("shuffle","blues"):
            kick={0,8};snare={4,12};ride={0,4,8,12}
            foot={4,12}
        elif category in ("house","techno","dance","disco"):
            kick={0,4,8,12};snare={4,12}
            hat={0,2,4,6,8,10,12,14}
            openhat={2,6,10,14} if category in ("house","disco") else set()
        elif category in ("funk","breakbeat","soul"):
            kick={0,6,10};snare={4,12};hat=set(range(0,16,2))
            if category=="breakbeat":kick={0,3,10,14}
        elif category=="hiphop":
            kick={0,7,10};snare={4,12};hat=set(range(0,16,2))
        elif category=="reggae":
            kick={8};snare={8};hat={2,6,10,14}
            foot={4,12}
        elif category in afro:
            kick={0,8};snare={4,12}
            hat=set(range(0,16,2))
            if category=="bossa":
                kick={0,6,8,14};snare={4,12}
                hat={0,2,4,6,8,10,12,14}
            elif category=="salsa":
                kick={0,10};snare={4,12}
                # Son clave 3:2 over a two-bar cycle: avoid inventing claves.
                clave=(0,6,12) if bar%2==0 else (4,8)
                for i in clave:extra.append((75,i,76))
                for i in (2,6,10,14):extra.append((63,i,66))
            elif category=="samba":
                kick={0,4,8,12}
                for i in (2,6,10,14):extra.append((69,i,58))
                for i in (0,7,10):extra.append((63,i,70))
            elif category=="bossa":
                # Soft cross-stick and gently articulated shaker/cabasa,
                # not a loud rock backbeat or unrelated agogó.
                for i in (2,6,10,14):extra.append((69,i,46))
            elif category=="latin_fusion":
                for i in (6,14):extra.append((63,i,55))
            elif category=="mambo":
                for i in (0,4,8,12):extra.append((56,i,65))
                for i in (2,6,10,14):extra.append((63,i,60))
            elif category=="chacha":
                for i in (0,6,10,14):extra.append((75,i,72))
                for i in (1,3,5,7,9,11,13,15):extra.append((69,i,50))
                for i in (2,10):extra.append((63,i,66))
            elif category=="merengue":
                for i in (0,2,4,6,8,10,12,14):extra.append((69,i,57))
                for i in (3,7,11,15):extra.append((63,i,64))
            elif category=="rumba":
                clave=(0,6,12) if bar%2==0 else (4,8)
                for i in clave:extra.append((75,i,75))
                for i in (3,7,11,15):extra.append((63,i,64))
            elif category=="latin":
                for i in (3,7,11,15):extra.append((63,i,63))
                clave=(0,6,12) if bar%2==0 else (4,8)
                for i in clave:extra.append((75,i,72))
            elif category=="afro":
                for i in (0,5,9,12):extra.append((67,i,62))
            elif category=="world":
                for i in (4,12):extra.append((64,i,58))
        elif category=="metal":
            kick={0,2,6,8,10,14};snare={4,12}
            hat=set(range(0,16,2))
        else:
            kick={0,8};snare={4,12};hat=set(range(0,16,2))
        # Swing by timing the second eight-note into a triplet late, without
        # distorting kick/backbeat or the underlying MIDI ticks-per-quarter.
        if swung:
            hat.clear()
            ride={0,4,8,12}
            foot={4,12}
        # Learned motifs may add ghost/fill/anticipation: controlled so the
        # fundamental backbeat and the character of each genre survive.
        boost=min(.40,.05+variation/320.)
        roland_kick=roland.get("groups",{}).get("kick",[0]*16)
        if source_roland:
            # Unlike ordinary styles, explicitly choosing a FANTOM profile
            # makes the existing recorded aggregate influence strong and
            # quiet attacks, without claiming a copied GM MIDI groove.
            samples=roland.get("groups",{})
            for group,beats in (("kick",kick),("snare",snare),("hat",hat)):
                series=samples.get(group,[])
                if len(series)!=16:continue
                # Per-slot count can exceed 1 in aggregate. Normalize it.
                ceiling=max(1.,max(float(v) for v in series))
                for i,value in enumerate(series):
                    chance=min(.72,.58*max(0.,float(value))/ceiling)
                    if rng.random()<chance:
                        if group=="kick" and len(kick)<kick_max+1:kick.add(i)
                        elif group=="snare" and len(snare)<6:snare.add(i)
                        elif group=="hat":hat.add(i)
        for i in range(16):
            if (learned["kick"]>>i)&1 and i not in kick and len(kick)<kick_max:
                # Where a previous FANTOM aggregate exists, use it as a
                # weak onset prior (56 source patterns, NOT the missing 59).
                reference=float(roland_kick[i]) if len(roland_kick)==16 else 0.
                learned_weight=boost*(.82+.18*min(2.0,reference))
                if rng.random()<learned_weight and (i%2==0 or category in ("fusion","funk","breakbeat")):
                    kick.add(i)
            if (learned["snare"]>>i)&1 and i not in snare:
                if rng.random()<boost*.72 and len(snare)<6:
                    snare.add(i)
        if category=="fusion" and rng.random()<.65:
            kick.add(11 if rng.random()<.5 else 14)
        # Follow melody and harmony *rhythm* (not pitches), preserving the
        # groove backbone; a chord change can create a downbeat crash.
        if ctx.get("mode")!="Libre" and influence:
            active=defaultdict(float)
            for role in ("melody","chords"):
                weight=.67 if role=="melody" else .95
                for step,accent in ctx_bar[role].items():
                    active[step]=max(active[step],accent*weight)
            changes=ctx_bar["changes"]
            order=sorted(active,key=lambda i:(active[i],i%4==0),reverse=True)
            for step in order[:max(1,round(3*influence))]:
                if step==0 or (active[step]>.6 and rng.random()<influence):
                    if len(kick)<kick_max+1:kick.add(step)
            if changes and phrase_begin and min(changes)<4:
                crash.add(0)
        # End-of-phrase fill remains sparse and uses true toms, not agogó.
        if phrase_end and variation>=12 and rng.random()<min(.92,variation/95.):
            snare.discard(14)
            tom.update(({12,14,15} if variation>=45 else {14,15}))
        if phrase_begin and bar>0:crash.add(0)
        if bar==0 and variation>40:crash.add(0)
        # Ornament ghost notes played quietly; strong hits use a clear dynamic
        # hierarchy, and a hi-hat and ride are not both machine-gunned.
        if category in ("fusion","funk","soul","hiphop") and variation>12:
            for i in (3,7,11,15):
                if i not in snare and rng.random()<variation/330:
                    snare.add(i)
        if category=="jazz":
            snare={i for i in snare if i not in (4,12)}
        kick={i for i in kick if 0<=i<16}
        # For home-style bossa/samba, hats and Latin percussion are separate.
        if category in ("jazz","fusion","latin_fusion"):
            hat=hat if bar%4 in (0,2) else set()
            ride=ride if bar%4 in (1,3) else set()
        # Prefer open hi-hat instead of closed at identical step, and suppress
        # excess ride/hat collisions.
        if len(openhat)>4:openhat=set(sorted(openhat)[:4])
        hat-=openhat
        if ride:hat-=ride
        if len(kick)>kick_max+2:
            anchors={0,8} if category not in ("reggae","jazz") else {8}
            ranked=sorted(kick,key=lambda i:(
                i not in anchors,-_learned_phase(source,"kick",i),i))
            kick=set(ranked[:kick_max+2])
        if len(snare)>7:
            ordered=sorted(snare,key=lambda i:(i not in (4,12),i))
            snare=set(ordered[:7])
        perbar=[]
        def hit(pitch,step,velocity,shift=0,ghost=False):
            if pitch not in allowed:return
            tick=max(start_tick,round(bar_t+step*ticks+shift))
            if tick>=bar_t+4*tpb:return
            entry=_gm_note(pitch,tick,tpb,int(velocity))
            if ghost:entry["velocity"]=max(21,min(48,entry["velocity"]))
            perbar.append(entry)
        for step in sorted(kick):
            hit(36,step,99+round(rng.uniform(-10,11)))
        for step in sorted(snare):
            strong=step in (4,12) or (category=="reggae" and step==8)
            snare_pitch=37 if category in ("bossa","country") else 38
            snare_level=(72 if category=="bossa" else 103)
            hit(snare_pitch,step,(snare_level if strong else 38)+
                round(rng.uniform(-10,8)),ghost=not strong)
        for step in sorted(tom):
            hit({12:48,14:45,15:43}.get(step,47),step,70+round(rng.uniform(-9,8)))
        for step in sorted(hat):
            hit(42,step,74+(-12 if step%4 else 8)+round(rng.uniform(-9,8)))
        for step in sorted(openhat):
            hit(46,step,76+round(rng.uniform(-8,8)))
        for step in sorted(ride):
            hit(51,step,86+(7 if step%4==0 else -9)+round(rng.uniform(-7,8)))
        for step in sorted(foot):
            hit(44,step,69+round(rng.uniform(-6,7)))
        if swung:
            # Jazz ride triplet skip after beats 2 and 4, 2/3 beat after them.
            for beat in (1,3):
                tick=bar_t+beat*tpb+round(tpb*2/3)
                if 51 in allowed:
                    perbar.append(_gm_note(51,tick,tpb,68+round(rng.uniform(-9,9))))
        for step in sorted(crash):
            hit(49,step,99+round(rng.uniform(-6,7)))
        for pitch,step,velocity in extra:
            hit(pitch,step,velocity+round(rng.uniform(-7,7)))
        # Explicit constraints for a real drum kit: no agogó/cabasa in
        # ordinary jazz-fusion; no impossible double-hit of the same pitch.
        perbar.sort(key=lambda n:(n["start"],n["pitch"]))
        notes.extend(perbar)
    notes.sort(key=lambda n:(n["start"],n["pitch"]))
    # Choke/open exclusion and repeated hit overlap.
    cleaned=[]
    prev={}
    for n in notes:
        before=prev.get(n["pitch"])
        if before is not None and before["end"]>=n["start"]:
            before["end"]=max(before["start"]+1,n["start"]-1)
        if any(k["start"]==n["start"] and k["pitch"]==n["pitch"] for k in cleaned[-6:]):
            continue
        cleaned.append(n);prev[n["pitch"]]=n
    return cleaned
