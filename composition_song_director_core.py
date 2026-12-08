"""Director local de canción: una línea temporal compartida, tres motores.

Motor de batería seleccionable (clásico/neuronal); armonía y melodía
proceden de la composición simbólica ya existente. No se identifica como
red neuronal completa ni realiza entrenamiento durante la generación.
Rollback completo si un componente falla o se cancela.
"""
from __future__ import annotations
import copy
import math
from collections import Counter
from dataclasses import dataclass

class CompositionCancelled(Exception):pass

def classify_source(editor,source):
    from composition_linked_rhythm import track_role
    if source=="Desde cero":return None
    role={"Base rítmica":"drum","Acordes":"harmony",
          "Melodía":"melody"}[source]
    candidates=[]
    for track in editor.tracks:
        if not track.get("notes"):continue
        guessed=track_role(track)
        if (guessed==role or
            (role=="harmony" and (guessed=="chords" or
             track.get("_composition_role") in ("chords","harmony")))):
            candidates.append(track)
        elif guessed is None and role=="melody" and (
            any(int(n.get("channel",0))!=9 for n in track["notes"])):
            candidates.append(track)
    if not candidates:
        raise ValueError(f"Seleccionaste «{source}», pero no hay una pista "
                         "MIDI de ese tipo. Cárgala primero.")
    return role

def _count(editor):
    return sum(len(t["notes"]) for t in editor.tracks)

def _role_counter(editor):
    from composition_linked_rhythm import track_role
    tally=Counter()
    for track in editor.tracks:
        role=track_role(track)
        tally[role or "other"]+=len(track.get("notes",()))
    return tally

def install_fade(editor,fade_seconds,total_bars,bpm):
    """MIDI CC11 ramp across the LAST user-specified seconds of a song."""
    from mido import Message
    tick_per_beat=int(editor.ticks_per_beat)
    end_tick=int(total_bars*editor.measure_ticks())
    window=round(float(fade_seconds)*float(bpm)/60*tick_per_beat)
    start=max(0,end_tick-window)
    if window<=0:return 0
    events=0
    for track in editor.tracks:
        channels={int(n.get("channel",0)) for n in track.get("notes",())}
        if not channels:continue
        for channel in channels:
            if not 0<=channel<=15:continue
            # CC11 affects the SoundFont output of melodic and
            # percussion channels when supported by their synth.
            # Never alter existing earlier automation in the arrangement.
            for point in range(17):
                tick=start+round((end_tick-start)*point/16)
                value=round(127*(1-point/16))
                track.setdefault("other",[]).append(
                    (tick,Message("control_change",control=11,
                                  channel=channel,value=value,time=0)))
                events+=1
            track["other"].sort(key=lambda item:item[0])
    return events

def run_plan(tab,plan,*,source="Desde cero",tempo=None,
             fade_seconds=0,progress=None,start_at_bar=None,
             engine="classic",neural_controls=None,only_role=None):
    """Run across three live generators and roll back ALL changes on error.

    Partial compositions and backups never replace user files. MIDI changes
    live only in editor memory until its normal save command.
    """
    editor=tab.piano
    tools=tab.tools
    # La salida MIDI usa el SoundFont real instalado; inicializarlo al
    # generar si el usuario aún no visitó la pestaña de sonido.
    tab._ensure_composer_soundfont()
    if editor.midi is None or not editor.tracks:
        if not hasattr(tab,"recorder") or not tab.recorder.new_roll():
            raise ValueError("Crea o abre primero un rollo MIDI.")
    meter=editor.current_meter()
    if meter!=(4,4):
        from drum_meter_inference import learned_meter_profile
        if learned_meter_profile(meter) is None:
            raise ValueError(
                f"No hay perfil aprendido para {meter[0]}/{meter[1]}")
        if engine=="neural":
            raise ValueError(
                "La red neuronal multipista se entrenó en 4/4. "
                f"Para {meter[0]}/{meter[1]}, elige Clásico coordinado: "
                "la batería utilizará el modelo estadístico de "
                "métrica aprendida sin alterar las notas existentes.")
    if getattr(tab,"_director_running",False):
        raise RuntimeError("Ya hay una composición en curso.")
    origin=classify_source(editor,source)
    original={
        "tracks":copy.deepcopy(editor.tracks),
        "history":copy.deepcopy(editor.history),
        "future":copy.deepcopy(editor.future),
        "track_index":editor.track_index,
        "dirty":editor.dirty,
        "seek":getattr(editor,"_live_seek_tick",0),
        "selected_indices":copy.deepcopy(editor.selected_indices),
        "selected_index":editor.selected_index
    }
    old_bars=tools.bars.value()
    old_drum_bars=tab.drum_ai_bars.value()
    old_section=tab.drum_ai_section.currentText()
    old_drum_follow=tab.drum_ai_follow.currentText()
    old_melody_harmony=tools.harmony_mode.currentIndex()
    old_chord_mode=tab.chord_mode.currentIndex()
    old_melody_follow=tab.melody_rhythm_source.currentIndex()
    old_chord_follow=tab.chord_rhythm_source.currentIndex()
    old_bpm=tools.tempo_bpm.value()
    old_drum_tempo=tab.drum_tempo.value()
    old_drum_engine=tab.drum_ai_engine.currentIndex()
    old_auto=tools.auto_quality.isChecked()
    old_seek=original["seek"]
    counts=Counter()
    neural=None
    if engine=="neural":
        from neural_song_generator import new_session
        controls=neural_controls or {}
        neural=new_session(tab,seed=controls.get("seed",1735),
            creativity=controls.get("creativity",100),
            density=controls.get("density",65))
    elif engine!="classic":
        raise ValueError("Motor de composición no reconocido")
    measure=editor.measure_ticks()
    base_bar=(int(old_seek)//measure
              if start_at_bar is None else int(start_at_bar))
    # A large full-song request is deliberately bounded so that Qt does
    # not sit in a single unstoppable event handler for an hour.
    total=sum(item.bars for item in plan)
    if len(plan)>32 or total>256:
        raise ValueError("Composición demasiado larga: máx. 256 compases")
    try:
        tab._director_running=True
        tab._shared_section_enabled=True
        if neural is not None:
            neural_index=tab.drum_ai_engine.findData("neural")
            if neural_index<0:
                raise ValueError(
                    "El motor neuronal de batería no está instalado")
            tab.drum_ai_engine.setCurrentIndex(neural_index)
        if tab._direct_transport is not None:
            tab._direct_transport.piano_live.stop()
        # Complete regeneration must not learn from the obsolete take.
        # Clear only the destination role windows in the private transaction.
        # Explicit source tracks and every note outside the window stay intact.
        if only_role is None:
            from composition_linked_rhythm import track_role
            lo=base_bar*measure
            hi=(base_bar+max(item.end_bar for item in plan))*measure
            for role in ("harmony","melody","drum","bass"):
                if role==origin or (role=="bass" and neural is None):continue
                if role=="drum":
                    candidates=[i for i,t in enumerate(editor.tracks) if track_role(t)=="drum"]
                elif role=="bass":
                    candidates=[i for i,t in enumerate(editor.tracks) if t.get("_composition_role")=="bass"]
                else:
                    candidates=[i for i,t in enumerate(editor.tracks) if tools._track_role(t)==role]
                if not candidates:continue
                ix=editor.track_index if editor.track_index in candidates else candidates[-1] if role=="drum" else candidates[0]
                tr=editor.tracks[ix];keep=[]
                for n in tr["notes"]:
                    a,b=int(n["start"]),int(n["end"])
                    if b<=lo or a>=hi:keep.append(dict(n));continue
                    if a<lo:keep.append(dict(n,end=lo))
                    if b>hi:keep.append(dict(n,start=hi))
                tr["notes"]=keep
        if tempo is not None:
            if not 35<=int(tempo)<=300:raise ValueError("Tempo no válido")
            from midi_tempo_utils import set_bpm_preserve_figures
            if abs(float(editor.current_bpm())-float(tempo))>.01:
                if not set_bpm_preserve_figures(editor.tracks,float(tempo)):
                    raise ValueError("No se pudo aplicar el BPM al MIDI")
                editor.tempo_bpm.setValue(float(tempo))
            tools.tempo_bpm.setValue(int(tempo))
            tab.drum_tempo.setValue(int(tempo))
            if hasattr(tab,"chord_tempo"):
                tab.chord_tempo.setValue(int(tempo))
        # Adapt melody to harmony after generating its actual chord notes.
        if tools.harmony_mode.count()>1:
            tools.harmony_mode.setCurrentIndex(0)
        tab.chord_mode.setCurrentIndex(
            1 if source in ("Melodía","Acordes") else 0)
        tab.drum_ai_follow.setCurrentText("Ambos")
        if source=="Base rítmica":
            tab.melody_rhythm_source.setCurrentText("Acordes y batería")
            tab.chord_rhythm_source.setCurrentText("Batería")
        elif source=="Melodía":
            tab.melody_rhythm_source.setCurrentText("Libre")
            tab.chord_rhythm_source.setCurrentText("Melodía")
        elif source=="Acordes":
            tab.melody_rhythm_source.setCurrentText("Acordes")
            tab.chord_rhythm_source.setCurrentText("Libre")
        else:
            tab.melody_rhythm_source.setCurrentText("Acordes")
            tab.chord_rhythm_source.setCurrentText("Libre")
        # The solo generators must NOT require companion tracks that have
        # not yet been generated, especially in an empty piano roll.
        if only_role=="drum":
            tab.drum_ai_follow.setCurrentText(old_drum_follow)
        elif only_role=="melody":
            tab.melody_rhythm_source.setCurrentIndex(old_melody_follow)
            tools.harmony_mode.setCurrentIndex(old_melody_harmony)
        elif only_role=="harmony":
            tab.chord_rhythm_source.setCurrentIndex(old_chord_follow)
            tab.chord_mode.setCurrentIndex(old_chord_mode)
        # Avoid 4 full candidates per section for a huge song: quality
        # can still be enabled per section via existing critical review.
        if len(plan)>12:tools.auto_quality.setChecked(False)
        for i,item in enumerate(plan):
            section_start=(base_bar+int(item.start_bar))*measure
            editor._live_seek_tick=int(section_start)
            bars=int(item.bars)
            tools.bars.setValue(bars)
            tab.drum_ai_bars.setValue(bars)
            tab.drum_ai_section.setCurrentText(item.kind)
            tab._shared_section_context={
                "section":item.kind,"bars":bars,
                "start":section_start,
                "source":source
            }
            before=_count(editor)
            if neural is not None:
                from neural_song_generator import generate_neural_section
                additions=generate_neural_section(
                    tab,item,neural,source=source,only_role=only_role)
                counts.update(additions)
                if not additions:
                    raise RuntimeError(item.label+
                        ": no hay nuevas notas neuronales")
            else:
                section_counts=Counter()
                for role,fn,skip in (
                    ("Acordes",tools.generate_chords,origin=="harmony"),
                    ("Melodía",tools.generate_melody,origin=="melody"),
                    ("Batería",tab._generate_drums_from_model,origin=="drum"),
                ):
                    if skip:continue
                    if only_role is not None and (
                        {"Acordes":"harmony","Melodía":"melody",
                         "Batería":"drum"}[role]!=only_role):
                        continue
                    changed=fn() or 0
                    if changed<=0:
                        reason=(tools.info.text() if role!="Batería"
                                else tab.drum_ai_status.text())
                        raise RuntimeError(
                            f"{item.label}: no se generó {role}. {reason}")
                    counts[role]+=changed
                    section_counts[role]+=changed
                if not section_counts:raise ValueError("Sección sin notas generadas: "+item.label)
            if not counts:
                raise ValueError("La sección no produjo notas: "+item.label)
            if progress is not None:
                if progress(i+1,len(plan),item.label) is False:
                    raise CompositionCancelled(
                        "Generación cancelada; no se guarda ningún cambio.")
        # A fade is based on the complete plan's actual end, including
        # cursor offset when building a later song section.
        if float(fade_seconds)>0 and only_role is None and source=="Desde cero":
            install_fade(editor,fade_seconds,
                         base_bar+plan[-1].end_bar,
                         int(tempo or editor.current_bpm()))
        editor.dirty=True
        editor.update_track_list()
        editor.redraw()
        tools._publish_preview()
        return {"sections":len(plan),"bars":total,
                "start_bar":base_bar,
                "counts":dict(counts),
                "fade_seconds":float(fade_seconds) if only_role is None and source=="Desde cero" else 0.0}
    except BaseException:
        editor.tracks=original["tracks"]
        editor.history=original["history"]
        editor.future=original["future"]
        editor.track_index=original["track_index"]
        editor.dirty=original["dirty"]
        editor.selected_indices=original["selected_indices"]
        editor.selected_index=original["selected_index"]
        editor._live_seek_tick=old_seek
        editor.update_track_list()
        editor.tempo_bpm.setValue(editor.current_bpm())
        editor.redraw()
        tools._publish_preview()
        raise
    finally:
        tools.bars.setValue(old_bars)
        tab.drum_ai_bars.setValue(old_drum_bars)
        tab.drum_ai_section.setCurrentText(old_section)
        tab.drum_ai_follow.setCurrentText(old_drum_follow)
        tools.harmony_mode.setCurrentIndex(old_melody_harmony)
        tab.chord_mode.setCurrentIndex(old_chord_mode)
        tab.melody_rhythm_source.setCurrentIndex(old_melody_follow)
        tab.chord_rhythm_source.setCurrentIndex(old_chord_follow)
        tools.tempo_bpm.setValue(old_bpm)
        tab.drum_tempo.setValue(old_drum_tempo)
        tab.drum_ai_engine.setCurrentIndex(old_drum_engine)
        tools.auto_quality.setChecked(old_auto)
        editor._live_seek_tick=old_seek
        tab._shared_section_context=None
        tab._shared_section_enabled=False
        tab._director_running=False
