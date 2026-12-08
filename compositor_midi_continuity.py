"""Construye una secuencia MIDI única por bloques contiguos de una pista.

Permite conservar las voces y las colas de los instrumentos SF2 al
cruzar de un clip a otro. No cambia la sesión ni los originales.
"""
from __future__ import annotations
import hashlib
import json
import os
import tempfile
from pathlib import Path

import mido

from compositor_export import _midi_events

TICKS=480

def joinable(clip):
    return (
        abs(float(clip.get("offset",0.))) < 1e-8
        and abs(float(clip.get("gain",1.))-1.) < 1e-8
        and abs(float(clip.get("fade_in",0.))) < 1e-8
        and abs(float(clip.get("fade_out",0.))) < 1e-8
    )

def consecutive(previous, current, bpm):
    end=float(previous["beat"])+float(previous["duration"])*float(bpm)/60.
    # 3 ms tolerance only absorbs MIDI duration rounding.
    return abs(end-float(current["beat"])) <= max(.005,float(bpm)/60.*.003)

def materialize_group(session,track,group,bpm,paths=None):
    """SMF cero-basado de un único tramo continuo en la pista original."""
    sources=list(paths) if paths is not None else [
        session.file_for(clip) for clip in group]
    for path in sources:
        if not path.is_file():raise FileNotFoundError(path)
    signature={
        "bpm":bpm, "id":track["id"],
        "clips":[
            (clip["beat"],clip["duration"],clip["offset"],
             str(path.resolve()),path.stat().st_size,path.stat().st_mtime_ns)
            for clip,path in zip(group,sources)
        ]}
    key=hashlib.sha256(
        json.dumps(signature,sort_keys=True).encode("utf8")
    ).hexdigest()[:32]
    folder=Path(tempfile.gettempdir())/"StemMIDI_compositor_midi_continuo_v466"
    folder.mkdir(parents=True,exist_ok=True)
    output=folder/(key+".mid")
    if output.exists() and output.stat().st_size>60:
        return output

    start=float(group[0]["beat"])
    end=max(float(c["beat"])+float(c["duration"])*bpm/60.
            for c in group)
    first_tick=round(start*TICKS)
    end_tick=round((end-start)*TICKS)
    data=mido.MidiFile(type=0,ticks_per_beat=TICKS)
    tr=mido.MidiTrack()
    data.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo",tempo=mido.bpm2tempo(bpm)))
    events=[]
    for source,clip in zip(sources,group):
        for tick,event in _midi_events(source,clip,bpm):
            if event.is_meta:continue
            events.append((max(0,int(tick)-first_tick),event))
    events.sort(key=lambda item:(
        item[0],0 if item[1].type=="note_off" or
        (item[1].type=="note_on" and item[1].velocity==0)
        else 1))
    before=0
    for at,event in events:
        at=max(before,at)
        tr.append(event.copy(time=at-before))
        before=at
    tr.append(mido.MetaMessage("end_of_track",
                    time=max(0,end_tick-before)))
    partial=output.with_name(output.name+"."+str(os.getpid())+".part")
    try:
        data.save(str(partial))
        os.replace(partial,output)
    finally:
        partial.unlink(missing_ok=True)
    return output

def playback_sources(session,only_kind=None):
    """Tuplas (pista, clip virtual/original, archivo real).

    Solo agrupar clips consecutivos con trims/fades neutros, preservando
    el tratamiento de los clips editados o con ganancias individuales.
    """
    bpm=float(session.state["bpm"])
    from compositor_clip_loop_sources import effective_source
    for track in session.state["tracks"]:
        if only_kind is not None and track["type"]!=only_kind:
            continue
        original=sorted(track["clips"],
                        key=lambda clip:(float(clip["beat"]),clip["id"]))
        ordered=[effective_source(session,track,clip)
                 for clip in original]
        if track["type"]!="midi":
            for clip,path in ordered:
                yield track,clip,path
            continue
        group=[]
        original_sources={}
        for virtual,path in ordered:
            original_sources[virtual["id"]]=Path(path)
        def flush():
            if len(group)<2:
                clip=group[0]
                return track,clip,original_sources[clip["id"]]
            first=group[0]
            stop=max(c["beat"]+c["duration"]*bpm/60. for c in group)
            clip=dict(first)
            clip["id"]="__continuous__"+first["id"]
            clip["offset"]=0.
            clip["beat"]=float(first["beat"])
            clip["duration"]=(stop-float(first["beat"]))*60./bpm
            clip["source_duration"]=clip["duration"]
            clip["gain"]=1.
            clip["fade_in"]=clip["fade_out"]=0.
            # materialize_group usa rutas virtuales, no file_for(clip).
            return track,clip,materialize_group(session,track,group,bpm,
                 paths=[original_sources[c["id"]] for c in group])
        for clip,path in ordered:
            if group and (
                not joinable(clip) or not joinable(group[-1]) or
                not consecutive(group[-1],clip,bpm)
            ):
                yield flush()
                group=[]
            group.append(clip)
        if group:yield flush()
