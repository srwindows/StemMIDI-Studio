"""R74: shared non-destructive MIDI rhythm references and placement.

All three generators use the playhead/guide as the one start tick.
Past source tracks may supply a rhythmic motif without shifting that tick.
Only newly generated notes are processed; references and user MIDI never mutate.
"""
from __future__ import annotations
from collections import defaultdict

def track_role(track):
    from drum_arranger_musical import classify_track
    if str(track.get("_composition_role","")).lower()=="bass" or str(track.get("name","")).lower().startswith(("bajo","bass")):
        return "bass"
    role=classify_track(track)
    if role!="other":
        return role
    notes=[n for n in track.get("notes",()) if n.get("channel")!=9]
    if not notes:return "other"
    starts=defaultdict(set)
    for n in notes:starts[int(n["start"])].add(int(n["pitch"]))
    poly=sum(len(p)>=2 for p in starts.values())
    return "chords" if poly >= max(2,round(len(starts)*.25)) else "melody"

def roles_for(mode):
    return {
        "Libre":(),"Melodía":("melody",),"Acordes":("chords",),
        "Batería":("drum",),"Ambos":("melody","chords"),
        "Acordes y batería":("chords","drum"),
        "Melodía y batería":("melody","drum"),
    }.get(str(mode),())

def reference_tracks(tracks,mode,start_tick,span,measure_ticks,exclude_role=None):
    """Return temporary rhythm-only projections, never edit source tracks.

    Prefer actual events in target section. Otherwise repeat the last
    available four-bar phrase from BEFORE the cursor. No reference => error.
    A copied note carries original pitch/channel for rhythm analysis only.
    """
    roles=roles_for(mode)
    if not roles:return []
    start=int(start_tick);end=start+int(span);bar=max(1,int(measure_ticks))
    result=[]
    for role in roles:
        if role==("chords" if exclude_role=="harmony" else exclude_role):
            raise ValueError("No se puede seguir la misma pista que se genera.")
        candidates=[t for t in tracks if track_role(t)==role and t.get("notes")]
        if not candidates:
            raise ValueError("Falta una pista de "+{
                "melody":"melodía","chords":"acordes","drum":"batería"}[role]+
                " para seguir su base rítmica.")
        projected=[]
        for t in candidates:
            notes=t["notes"]
            in_window=[dict(n) for n in notes if start<=int(n["start"])<end]
            if in_window:
                projected.extend(in_window)
                continue
            past=[n for n in notes if int(n["start"])<start]
            if not past:continue
            last=max(int(n["start"]) for n in past)
            anchor=max(0,(last//bar-3)*bar)
            motif=[n for n in past if anchor<=int(n["start"])<anchor+4*bar]
            if not motif:continue
            period=max(bar,((last-anchor)//bar+1)*bar)
            for offset in range(0,int(span),period):
                for n in motif:
                    onset=start+offset+int(n["start"])-anchor
                    if onset>=end:continue
                    duration=max(1,int(n["end"])-int(n["start"]))
                    projected.append(dict(n,start=onset,end=onset+duration))
        if not projected:
            raise ValueError("No hay notas de "+{
                "melody":"melodía","chords":"acordes","drum":"batería"}[role]+
                " disponibles antes o después del cursor.")
        projected.sort(key=lambda n:(n["start"],n["pitch"]))
        result.append({"name":role,"_composition_role":
                       "harmony" if role=="chords" else role,
                       "notes":projected,"channels":[9] if role=="drum" else [0],
                       "other":[],"program":0})
    return result

def harmonic_reference_notes(tracks,generating_role,start_tick,span,
                             measure_ticks):
    """Get melodic/harmonic notes for composition at the user's cursor.

    Never change real MIDI data: first use the OTHER role's notes in the
    requested section; otherwise project its last four-bar phrase forward.
    Drums are rhythm-only; their GM pitches are never mistaken for harmony.
    The return notes use LOCAL ticks (0..span), as the music engine expects.
    """
    from composition_registers import local_context
    wanted=("chords" if generating_role=="melody" else "melody")
    if generating_role not in ("melody","harmony","chords"):
        return []
    sources=[t for t in tracks
             if track_role(t)==wanted and t.get("notes")]
    if not sources:return []
    start=max(0,int(start_tick))
    length=max(1,int(span))
    local=[dict(n) for t in sources for n in t["notes"]
           if int(n.get("channel",0))!=9
           and int(n["start"])<start+length
           and int(n["end"])>start]
    if local:
        return local_context(local,start,length)
    if start==0:return []
    # An explicit adaptation request does not become inert after the
    # reference track ends. Continue the last available harmonic motif.
    mode="Acordes" if wanted=="chords" else "Melodía"
    try:
        projected=reference_tracks(
            tracks,mode,start,length,int(measure_ticks),
            exclude_role=("melody" if generating_role=="melody"
                          else "chords"))
    except ValueError:
        # No earlier phrase: compose freely, never silently block.
        return []
    source_notes=[n for t in projected for n in t.get("notes",())
                  if int(n.get("channel",0))!=9]
    return local_context(source_notes,start,length)

def align_new_notes(notes,references,start_tick,span,measure_ticks,strength=75):
    """Quantize NEW melody/chord onsets toward the selected rhythmic groove.

    Chord notes that start together stay together; pitches/durations/velocity
    unchanged. Never mutate notes passed by the generator. Preserve order.
    """
    strength=max(0,min(100,int(strength)))
    if not notes or not references or strength==0:return [dict(n) for n in notes]
    start=int(start_tick);end=start+int(span);bar=max(1,int(measure_ticks))
    bybar=defaultdict(set)
    for tr in references:
        role=track_role(tr)
        for n in tr["notes"]:
            tick=int(n["start"])
            if not start<=tick<end:continue
            if role=="drum":
                # Kick, snare, toms and rhythmic accents take precedence
                # over continuous hi-hats/cymbals on every 16th.
                if int(n["pitch"]) not in (35,36,37,38,39,40,41,43,45,47,
                                          48,50,56,60,61,63,64,65):
                    continue
            bybar[(tick-start)//bar].add(tick)
    if not bybar:return [dict(n) for n in notes]
    shifts={}
    for onset in sorted({int(n["start"]) for n in notes}):
        absolute=start+onset
        bar_id=(absolute-start)//bar
        candidates=sorted(bybar.get(bar_id,()))
        if not candidates:continue
        nearest=min(candidates,key=lambda x:abs(x-absolute))
        # Do not drag a note across the musical pulse to force alignment.
        if abs(nearest-absolute)>max(1,bar//4):continue
        aligned=int(round(absolute+(nearest-absolute)*strength/100.0))
        aligned=max(start,min(end-1,aligned))
        shifts[onset]=aligned-start
    result=[]
    for note in notes:
        item=dict(note)
        old=int(item["start"])
        updated=shifts.get(old,old)
        item["start"]=updated
        item["end"]=updated+max(1,int(item["end"])-old)
        result.append(item)
    return sorted(result,key=lambda n:(n["start"],n["pitch"],n["end"]))

def preserving_merge(old,new):
    """Keep all existing MIDI notes, including those inside new section.

    Do not add duplicate or same-pitch overlapping note-on/off pairs.
    Returns a NEW list and only the notes actually inserted.
    """
    kept=[dict(n) for n in old]
    inserted=[]
    bypitch=defaultdict(list)
    for n in kept:
        bypitch[(int(n["channel"]),int(n["pitch"]))].append(n)
    for note in new:
        n=dict(note)
        key=(int(n["channel"]),int(n["pitch"]))
        if any(int(prev["start"])<int(n["end"]) and
               int(n["start"])<int(prev["end"])
               for prev in bypitch[key]):
            continue
        kept.append(n);inserted.append(n);bypitch[key].append(n)
    kept.sort(key=lambda n:(n["start"],n["pitch"],n["end"]))
    return kept,inserted

def drum_internal_pulse(notes,*,start_tick,beat_ticks,base_bpm,
                        pulse_bpm):
    """Convert a DRUM groove to slower/faster INTERNAL pulse, by beats.

    Never change MIDI global tempo or total bars. Each drum lane retains
    its kick/snare/hi-hat identity. Slower pulse omits intermediate
    triggers per pitch; faster pulse adds restrained hi-hat subdivisions.
    Applied to NEW notes only. No synthetic changes to other MIDI tracks.
    """
    result=[dict(n) for n in notes]
    if not result:return result
    from collections import defaultdict
    base=max(35,min(300,int(base_bpm)))
    chosen=max(35,min(300,int(pulse_bpm)))
    if chosen==base:return result
    beat=max(1,int(beat_ticks))
    anchor=int(start_tick)
    by_pitch=defaultdict(list)
    for n in sorted(result,key=lambda n:(int(n["pitch"]),int(n["start"]))):
        by_pitch[int(n["pitch"])].append(n)
    final=[]
    if chosen<base:
        ratio=base/chosen
        # Keep each pitch's first meaningful hit per variable pulse.
        # Never silence an entire drum lane in a 4-bar phrase.
        for pitch,events in by_pitch.items():
            # A half-time/snare/hat groove has individual instrument grids.
            min_gap=max(1,round(beat*ratio/2))
            last=-10**12
            kept=[]
            for note in events:
                onset=int(note["start"])
                # Preserve first event and first beat of each bar.
                on_bar=((onset-anchor)%(4*beat))<max(10,beat//8)
                if not kept or on_bar or onset-last>=min_gap:
                    kept.append(note)
                    last=onset
            final.extend(kept)
    else:
        final.extend(result)
        # Only hi-hat, ride and shaker may double articulate,
        # never invent extra kick/snare hits when speeding up.
        multiply=min(2.0,chosen/base)
        for pitch,events in by_pitch.items():
            if pitch not in (42,44,46,51,53,59,69,70,82):continue
            if len(events)<2:continue
            interval=max(1,round(beat*base/max(base,chosen)*.25))
            existing={int(n["start"]) for n in events}
            for a,b in zip(events,events[1:]):
                gap=int(b["start"])-int(a["start"])
                if gap<=1.3*interval or gap>2*beat:continue
                onset=int(a["start"])+interval
                if onset>=int(b["start"]) or onset in existing:continue
                copied=dict(a,start=onset,end=onset+max(
                    1,min(int(a["end"])-int(a["start"]),beat//8)),
                    velocity=max(22,round(int(a["velocity"])*.68)))
                final.append(copied)
                existing.add(onset)
    final.sort(key=lambda n:(int(n["start"]),int(n["pitch"]),
                             int(n["end"])))
    return final

def replace_window(old,new,start,end):
    """Replace only the selected role and time range; keep outside fragments.
    Never mutate inputs. Reject empty proposals before removing old notes.
    """
    start,end=int(start),int(end)
    if end<=start:raise ValueError("Intervalo de generación inválido")
    proposed=[]
    for n in new:
        q=dict(n);q['start']=max(start,int(q['start']));q['end']=min(end,int(q['end']))
        if q['end']>q['start']:proposed.append(q)
    if not proposed:return [dict(n) for n in old],[]
    kept=[]
    for n in old:
        a,b=int(n['start']),int(n['end'])
        if b<=start or a>=end:kept.append(dict(n));continue
        if a<start:kept.append(dict(n,end=start))
        if b>end:kept.append(dict(n,start=end))
    # Resolve incoming same-channel/pitch collisions by shortening earlier notes.
    bypitch=defaultdict(list)
    for n in sorted(proposed,key=lambda q:(q['start'],q['pitch'],q['end'])):
        key=(int(n['channel']),int(n['pitch']))
        seq=bypitch[key]
        if seq and seq[-1]['start']==n['start']:
            seq[-1]['end']=max(seq[-1]['end'],n['end'])
            seq[-1]['velocity']=max(seq[-1]['velocity'],n['velocity']);continue
        if seq:seq[-1]['end']=min(seq[-1]['end'],n['start'])
        seq.append(n)
    inserted=[q for seq in bypitch.values() for q in seq if q['end']>q['start']]
    return sorted(kept+inserted,key=lambda q:(q['start'],q['pitch'],q['end'])),inserted

def exact_follow(notes,references,start,span,bar,strength=75):
    """Align attack groups, preserving voicings and phrase order. 100% uses
    reference attacks exactly; missing bars stay silent at 100%, never invent a guide.
    """
    strength=max(0,min(100,int(strength)))
    if not notes or not references or not strength:return [dict(n) for n in notes]
    groups=defaultdict(list);anchors=defaultdict(set)
    for n in notes:
        if 0<=int(n['start'])<span:groups[int(n['start'])].append(n)
    for tr in references:
        ns=[n for n in tr['notes'] if start<=int(n['start'])<start+span]
        if track_role(tr)=='drum':
            accented=[n for n in ns if int(n['pitch']) in (35,36,37,38,39,40,41,43,45,47,48,50,56,60,61,63,64,65)]
            if accented:ns=accented
        for n in ns:
            t=int(n['start'])-start;anchors[t//bar].add(t)
    out=[]
    for j in sorted({t//bar for t in groups}):
        src=sorted(t for t in groups if t//bar==j);ref=sorted(anchors[j])
        if not ref:
            if strength<100:out.extend(dict(n) for t in src for n in groups[t])
            continue
        if strength==100:
            # At full adaptation, reuse the generated musical material over
            # every reference attack. Preserve ordered voicings and phrase rests.
            src=[src[round(i*(len(src)-1)/max(1,len(ref)-1))] for i in range(len(ref))]
            targets=ref
        else:targets=[round(t+(min(ref,key=lambda q:abs(q-t))-t)*strength/100) for t in src]
        for i,(t,new_t) in enumerate(zip(src,targets)):
            cap=min(span,targets[i+1]) if strength==100 and i+1<len(targets) else span
            for n in groups[t]:
                q=dict(n,start=new_t,end=min(cap,new_t+max(1,int(n['end'])-t)))
                if q['end']>q['start']:out.append(q)
    return sorted(out,key=lambda q:(q['start'],q['pitch'],q['end']))

# Public generation path uses the stricter following contract.
align_new_notes=exact_follow
