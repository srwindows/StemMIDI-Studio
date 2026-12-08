"""StemMIDI coordinated neural music generation (MIDI, no vocals).

Three independently trained heads predict harmonic movement, lead-note
events and bass attacks. The pre-existing drum MLP supplies rhythm.
A single SongPlan manages all sections, original MIDI preservation and fade.
The model is experimental until the user accepts it in Review.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass,field
import math
import numpy as np
import mido
from neural_music_data import (
    chord_features,role_features,recognize_chord,
    estimate_key,percussion_grid,melodic_chroma,GRID)
from neural_music_model import NeuralMusicModel
from composition_song_plan import section_energy
from neural_musical_intelligence import (
    direct_harmony, realize_harmony, shape_role,
)
from composition_linked_rhythm import track_role,replace_window
from music_theory_knowledge import (
    phrase_plan,phrase_energy,melody_should_breathe,label_voicing,
    arpeggio_order,align_phrases_to_harmony
)

@dataclass
class NeuralSession:
    model:object
    key:int
    minor:int
    seed:int
    creativity:float=1.0
    density:float=.65
    chord_history:list=field(default_factory=list)
    note_history:dict=field(default_factory=lambda:{"melody":None,"bass":None})
    motifs:dict=field(default_factory=dict)
    grooves:list=field(default_factory=list)

def new_session(tab,*,seed=1711,creativity=100,density=65,
                model_path=None):
    tonic=int(tab.tools.tonic.currentIndex())%12
    scale=tab.tools.scale.currentText().lower()
    minor=int("menor" in scale or "minor" in scale)
    chosen_path=(model_path or getattr(tab,"_neural_model_path",None))
    return NeuralSession(NeuralMusicModel(chosen_path),tonic,minor,
                         int(seed),
                         max(.35,min(2.,float(creativity)/100)),
                         max(.25,min(1.,float(density)/100)))

def _notes_in_range(editor,role,start,end):
    notes=[]
    for t in editor.tracks:
        identified=track_role(t)
        if (identified==role or t.get("_composition_role")==role or
            (role=="harmony" and identified=="chords") or
            (role=="harmony" and t.get("_composition_role")=="chords")):
            notes.extend(n for n in t.get("notes",[])
                         if start<=int(n["start"])<end)
    return notes

def _chord_grid_from_existing(editor,start,bar_ticks,key,bars):
    mapping={}
    for bar in range(bars):
        lo=start+bar*bar_ticks
        hi=lo+bar_ticks
        acc=np.zeros(12,dtype=np.float32)
        for item in _notes_in_range(editor,"harmony",lo,hi):
            acc[int(item["pitch"])%12]+=max(.1,
                (int(item["end"])-int(item["start"]))/bar_ticks)*(
                 int(item["velocity"])/127.)
        if acc.sum()>.3:mapping[bar]=recognize_chord(acc,key)[0]
    return mapping

def _melody_context(editor,start,end,tpb):
    events=[]
    for n in _notes_in_range(editor,"melody",start,end):
        events.append(((int(n["start"])-start)/tpb,
                       (int(n["end"])-int(n["start"]))/tpb,
                       int(n["pitch"]),int(n["velocity"])))
    return events

def _drum_context(editor,start,bars,tpb):
    out=[]
    for bar in range(bars):
        at=start+bar*4*tpb
        events=[]
        for n in _notes_in_range(editor,"drum",at,at+4*tpb):
            events.append(((n["start"]-at)/tpb,
                           max(.1,(n["end"]-n["start"])/tpb),
                           int(n["pitch"]),int(n["velocity"])))
        out.append(percussion_grid(events))
    return out

def _triad(label,key,previous=None,register=(48,76)):
    root=(key+int(label)//2)%12
    minor=int(label)%2
    tones=[root,(root+(3 if minor else 4))%12,(root+7)%12]
    lo,hi=register
    candidates=[]
    for base in (48,52,55,60,64):
        anchor=base+(root-base)%12
        for inversion in range(3):
            pitches=sorted((anchor+(tone-root)%12 for tone in tones))
            for i in range(inversion):
                pitches[i]+=12
            pitches.sort()
            if min(pitches)<lo or max(pitches)>hi:continue
            cost=(abs(sum(pitches)/3-(sum(previous)/3
                    if previous else 60)) if previous else
                    abs(sum(pitches)/3-59))
            if previous:
                cost+=sum(min(abs(p-prev) for prev in previous)
                          for p in pitches)*.24
            candidates.append((cost,pitches))
    return min(candidates,key=lambda pair:pair[0])[1] if candidates else [
        48+root,52+root,55+root]

def _register(pc,previous,lo,hi,center,*,prefer_small=True):
    choices=[pitch for pitch in range(lo,hi+1) if pitch%12==pc]
    if not choices:return min(hi,max(lo,round(center)))
    if previous is None:return min(choices,key=lambda p:abs(p-center))
    return min(choices,key=lambda p:
               abs(p-previous)*(1 if prefer_small else .6)
               +.12*abs(p-center))

def _tune_probs(probs,relative_root,key,minor,role,slot,density,
                section,rng):
    p=np.maximum(np.asarray(probs,dtype=float),1e-9).copy()
    if role=="melody":
        key_pcs={(key+v)%12 for v in (
            (0,2,3,5,7,8,10) if minor else (0,2,4,5,7,9,11))}
        for value in range(1,13):
            if ((relative_root+value-1)%12) not in key_pcs:
                p[value]*=.25
        active_multiplier= (.47+.95*density) * (
            1.18 if section=="Estribillo" else
            .74 if section=="Intro" else 1.)
    else:
        # Bass is primarily chord-root/fifth/third; keep occasional passing
        # steps from model predictions rather than forcing tonic-only.
        p[0]*=1.25
        for value in range(1,13):
            if (value-1)%12 not in (0,3,4,7,9):
                p[value]*=.32
        active_multiplier=.65+min(1.,density)
        if slot in (0,4):active_multiplier*=1.7
    p[1:]*=active_multiplier
    p=p**(1/max(.4,min(1.85,float(density)*.1+1.)))
    p/=p.sum()
    return p

def _role_notes(model,role,chords,grooves,key,minor,section,
                tpb,tempo,rng,history,density,creativity,motifs):
    result=[]
    beat_ticks=int(tpb)
    previous_token=history
    previous_pitch=None
    motif_key=section if section in ("Estrofa","Estribillo") else None
    reusable=motifs.get((role,motif_key),[]) if motif_key else []
    new_motif=[]
    phrases=align_phrases_to_harmony(
        phrase_plan(len(chords),int(rng.integers(0,2**30)),
                    section=section,role=role),
        [(key+int(ch)//2)%12 for ch in chords],key)
    for bar,chord in enumerate(chords):
        root=(key+chord//2)%12
        groove=grooves[bar]
        from music_theory_knowledge import phrase_at
        current_phrase=phrase_at(phrases,bar)
        # El arpegio responde al desarrollo de la frase, de longitud
        # variable. No debe reaparecer mecánicamente cada 3 compases.
        melodic_arpeggio=(role=="melody" and
            section in ("Estribillo","Puente","Variación") and
            current_phrase.length>=3 and
            bar==current_phrase.start_bar+1)
        if melodic_arpeggio:
            voicing,chord_knowledge=label_voicing(
                chord,key,minor,section=section,bar=bar,
                seed=int(key*43+bar*77))
            pattern=arpeggio_order(len(voicing),
                        "up_down" if rng.random()<.62 else "alberti")
        for slot in range(GRID):
            context=role_features(chord,previous_token,slot,groove,
                  minor,section,density)
            probs=model.probabilities(role,context)[0]
            p=_tune_probs(probs,root,key,minor,role,slot,
                          density,section,rng)
            if reusable and len(reusable)>bar*GRID+slot and rng.random()>.18:
                chosen=int(reusable[bar*GRID+slot])
            else:
                # Apply temperature after chromatic harmony constraints.
                p=np.power(p,1/max(.35,min(1.9,creativity)))
                p/=p.sum()
                chosen=int(rng.choice(13,p=p))
            # En las secciones de desarrollo, usar arpegios intencionales
            # como variación del motivo: el modelo conserva la armonía
            # aprendida y el director simbólico controla el contorno.
            if melodic_arpeggio and slot in (1,2,3,4):
                wanted=voicing[pattern[(slot-1)%len(pattern)]]%12
                chosen=(wanted-root)%12+1
            if role=="melody" and melody_should_breathe(
                    phrases,bar+slot/GRID):
                chosen=0
            new_motif.append(chosen)
            if chosen==0:
                continue
            target_pc=(root+chosen-1)%12
            lo,hi,center=((59,87,72) if role=="melody" else
                          (35,59,45))
            pitch=_register(target_pc,previous_pitch,lo,hi,center)
            if section=="Salida" and bar>len(chords)*.8 and role=="melody":
                # Graceful release before final fade.
                if rng.random()<.65:continue
            on=int(round((bar*4+slot*.5)*beat_ticks))
            duration=.45
            if slot in (0,4) and role=="bass":duration=.75
            if slot in (0,4) and role=="melody" and rng.random()<.24:
                duration=.87
            if slot==7:duration=min(duration,.45)
            expressive=phrase_energy(phrases,bar+slot/GRID)
            if role=="melody":
                # Un clímax se resuelve con un ataque largo o una pausa.
                duration*=.82+.45*expressive
            velocity=round((76 if role=="melody" else 83)*
                       (0.84+.28*rng.random())*
                       (.55+.45*section_energy(section))*
                       (.70+.45*expressive))
            off=on+max(12,int(duration*beat_ticks))
            if role=="melody":
                from music_theory_knowledge import phrase_at
                phrase=phrase_at(phrases,bar+slot/GRID)
                breath_at=round((phrase.end_bar-phrase.breathing)*
                                4*tpb)
                if on<breath_at<off:
                    off=max(on+1,breath_at)
            result.append(dict(start=on,end=off,pitch=int(pitch),
               velocity=max(30,min(122,velocity)),channel=0))
            previous_token=chosen
            previous_pitch=pitch
    if motif_key and not reusable:
        motifs[(role,motif_key)]=new_motif
    return result,previous_token

def _notes_for_chords(chords,key,tpb,section,rng,previous=None,minor=False):
    """Conducción de voces, inversiones, séptimas y texturas variadas.

    El modelo sigue eligiendo las etiquetas armónicas; este realizador
    transforma cada etiqueta en escritura instrumental editable.
    """
    result=[]
    seed=int(rng.integers(0,2**30))
    phrases=align_phrases_to_harmony(
        phrase_plan(len(chords),seed,section=section,role="harmony"),
        [(key+int(ch)//2)%12 for ch in chords],key)
    for bar,chord in enumerate(chords):
        pitches,knowledge=label_voicing(chord,key,minor,previous,
                      section=section,bar=bar,seed=seed,
                      low=48,high=78)
        previous=pitches
        expressive=phrase_energy(phrases,bar)
        velocity=round((68+13*rng.random())*section_energy(section)*
                       (.76+.34*expressive))
        # Arpegios no obligatorios: contraste de textura en desarrollos
        # y estribillos; el bajo y la armonía siguen siendo independientes.
        from music_theory_knowledge import phrase_at
        phrase=phrase_at(phrases,bar)
        progress=(bar-phrase.start_bar)/max(1,phrase.length)
        changed=bar>0 and int(chord)!=int(chords[bar-1])
        development=section in ("Variación","Puente")
        # Planificar texturas según progreso de frase y novedad armónica,
        # nunca por una plantilla aritmética que vuelva cada 3/5 compases.
        chance=(.67 if development else .30 if
                section=="Estribillo" else .08)
        chance*=.6 if progress<.22 else 1.
        if changed:chance=min(.92,chance+.11)
        arpeggiate=rng.random()<chance
        if arpeggiate:
            variant=str(rng.choice(("alberti","up_down","broken","down")))
            order=arpeggio_order(len(pitches),variant)
            length=4*tpb
            step=length/len(order)
            for k,index in enumerate(order):
                on=round(bar*length+k*step)
                off=min((bar+1)*length,round(on+step*.91))
                result.append(dict(start=on,end=max(on+1,off),
                     pitch=int(pitches[index]),
                     velocity=max(33,min(110,round(velocity*
                              (1.08 if k==0 else .93)))),channel=0))
        else:
            # Ataques distintos para estrofa y estribillo sin ciclos
            # rígidos de ocho compases.
            beats=((0.,2.) if (section=="Estribillo" and
                   progress>.30 and rng.random()<.54) else (0.,))
            for k,beat in enumerate(beats):
                on=round((bar*4+beat)*tpb)
                next_beat=beats[k+1] if k+1<len(beats) else 4.
                off=round((bar*4+next_beat-.10)*tpb)
                for i,pitch in enumerate(pitches):
                    result.append(dict(start=on,end=max(on+1,off),
                      pitch=int(pitch),velocity=max(33,min(110,
                      round(velocity*(1.-.035*i)))),channel=0))
    return result

def _append_bass(tab,notes,start,span,program=33):
    if not notes:return 0
    editor=tab.piano
    existing=next((i for i,tr in enumerate(editor.tracks)
                   if tr.get("_composition_role")=="bass"),None)
    if existing is not None:
        tr=editor.tracks[existing]
        channel=int(tr["channels"][0])
    else:
        used={int(c) for track in editor.tracks
             for c in track.get("channels",[])}
        channel=next((c for c in range(16)
                      if c!=9 and c not in used),None)
        if channel is None:
            raise ValueError("Sin canales MIDI libres para el bajo")
        tr={"name":"Bajo · IA neuronal","notes":[],
            "other":[(start,mido.Message("program_change",channel=channel,
                                      program=program,time=0))],
            "channels":[channel],"program":program,
            "_composition_role":"bass"}
    incoming=[dict(n,start=int(n["start"])+start,
                   end=int(n["end"])+start,
                   channel=channel) for n in notes]
    new,added=replace_window(tr["notes"],incoming,start,start+span)
    if not added:return 0
    editor.snapshot()
    tr["notes"]=new
    if existing is None:
        editor.tracks.append(tr)
    editor.dirty=True
    editor.update_track_list()
    return len(added)

def generate_neural_section(tab,item,session,*,source="Desde cero",
                            only_role=None):
    """Generate one shared section. Caller owns the transaction and rollback.

    Original source tracks are never altered; if source notes exist in the
    section they are used as conditioning rather than being regenerated.
    """
    editor=tab.piano
    tools=tab.tools
    tpb=int(editor.ticks_per_beat)
    if editor.current_meter()!=(4,4):
        raise ValueError("Este modelo solo admite MIDI en 4/4")
    start=int(editor._live_seek_tick)
    bars=int(item.bars)
    end=start+bars*4*tpb
    rng=np.random.default_rng(session.seed+
          int(item.start_bar)*1009+len(session.chord_history))
    source_roles={"Melodía":"melody","Acordes":"harmony",
                  "Base rítmica":"drum"}
    source_role=source_roles.get(source)
    have_source={
      role: bool(_notes_in_range(editor,role,start,end))
      for role in ("melody","harmony","drum")}
    selected_src=(source_role is not None and
                   have_source.get(source_role,False))
    drum_before=sum(len(t.get("notes",())) for t in editor.tracks
                    if track_role(t)=="drum")
    if (only_role in (None,"drum") and
            (source_role!="drum" or not selected_src)):
        tab.drum_ai_bars.setValue(bars)
        tab.drum_ai_section.setCurrentText(item.kind)
        # The neural drum model remains the only percussion engine.
        # Drum generation precedes harmonic notes, so do not require
        # references that have not yet been generated.
        if only_role is None:tab.drum_ai_follow.setCurrentText({"melody":"Melodía","harmony":"Acordes"}.get(source_role,"Libre"))
        drum_inserted=tab._generate_drums_from_model() or 0
        if not drum_inserted:raise RuntimeError(tab.drum_ai_status.text())
    # Always align to the same starting tick after the drum generator.
    editor._live_seek_tick=start
    grooves=_drum_context(editor,start,bars,tpb)
    chord_map=_chord_grid_from_existing(editor,start,4*tpb,session.key,bars)
    chords=[]
    for bar in range(bars):
        if bar in chord_map and (
                source_role=="harmony" or
                only_role in ("melody","bass")):
            token=chord_map[bar]
        elif (item.kind=="Estribillo" and "chorus_chords" in session.motifs
              and bar<len(session.motifs["chorus_chords"])
              and rng.random()>.17):
            token=session.motifs["chorus_chords"][bar]
        else:
            previous=session.chord_history[-1] if session.chord_history else None
            prev2=session.chord_history[-2] if len(session.chord_history)>1 else None
            context_melody=_melody_context(editor,start+bar*4*tpb,
                                           start+(bar+1)*4*tpb,tpb)
            chroma=melodic_chroma(context_melody)
            features=chord_features(previous,prev2,session.minor,
                   grooves[bar],chroma,item.start_bar+bar,item.kind)
            token=session.model.sample("chord",features,rng,
                           temperature=session.creativity)
            # A resolved ending or opening is more musical and controllable.
            if (item.kind=="Salida" and bar==bars-1 or
                item.kind=="Intro" and bar==0):
                token=0 if session.minor==0 else 1
        chords.append(int(token))
        session.chord_history.append(int(token))
    chords=direct_harmony(chords,key=session.key,minor=session.minor,
        section=item.kind,seed=session.seed,start_bar=item.start_bar,
        protected=tuple(chord_map) if (source_role=="harmony" or
                  only_role in ("melody","bass")) else ())
    session.chord_history[-len(chords):]=chords
    if item.kind=="Estribillo" and "chorus_chords" not in session.motifs:
        session.motifs["chorus_chords"]=list(chords)
    counts={}
    if only_role in (None,"harmony") and (
            source_role!="harmony" or not have_source["harmony"]):
        notes=realize_harmony(chords,key=session.key,
            minor=session.minor,tpb=tpb,section=item.kind,
            seed=session.seed,start_bar=item.start_bar)
        notes=tools._linked_rhythmic_notes(notes,editor,"harmony",start,bars*4*tpb,(4,4))
        added=tools._append_notes(notes,"Armonía neuronal · "+item.kind,
                            role="harmony",start_tick=start,span=bars*4*tpb)
        if not added:raise RuntimeError("Armonía neuronal sin notas nuevas")
        counts["Acordes"]=added
    # Generate lead line conditioned on exactly those chord labels.
    if only_role in (None,"melody") and (
            source_role!="melody" or not have_source["melody"]):
        new,session.note_history["melody"]=_role_notes(
            session.model,"melody",chords,grooves,session.key,
            session.minor,item.kind,tpb,120,rng,
            session.note_history["melody"],session.density,
            session.creativity,session.motifs)
        new=shape_role(new,chords,role="melody",key=session.key,
            minor=session.minor,section=item.kind,seed=session.seed,
            tpb=tpb,start_bar=item.start_bar,density=session.density)
        if not new:
            raise RuntimeError("La red de melodía no ha producido notas")
        new=tools._linked_rhythmic_notes(new,editor,"melody",start,bars*4*tpb,(4,4))
        added=tools._append_notes(new,"Melodía neuronal · "+item.kind,
                 role="melody",start_tick=start,span=bars*4*tpb)
        if not added:raise RuntimeError("Melodía neuronal sin notas nuevas")
        counts["Melodía"]=added
    # Bass role is a separate editable GM track.
    if only_role in (None,"bass"):
        bass,session.note_history["bass"]=_role_notes(
            session.model,"bass",chords,grooves,session.key,
            session.minor,item.kind,tpb,120,rng,
            session.note_history["bass"],session.density,
            session.creativity,session.motifs)
        bass=shape_role(bass,chords,role="bass",key=session.key,
            minor=session.minor,section=item.kind,seed=session.seed,
            tpb=tpb,start_bar=item.start_bar,density=session.density)
        added=_append_bass(tab,bass,start,bars*4*tpb)
        if added:counts["Bajo"]=added
    drums_after=sum(len(t.get("notes",())) for t in editor.tracks
                    if track_role(t)=="drum")
    if "drum_inserted" in locals() and drum_inserted:counts["Batería"]=drum_inserted
    if not counts and not selected_src:
        raise RuntimeError("La sección no aportó notas nuevas")
    editor.dirty=True
    editor.update_track_list()
    editor.redraw()
    tools._publish_preview()
    editor._live_seek_tick=start
    return counts
