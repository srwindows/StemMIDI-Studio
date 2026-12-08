"""Conocimiento musical del pedal para el Director Predictivo (GM 0..127).

Distingue:
- Damper / resonancia (MIDI CC64): mantiene el apagador levantado.
- Sostenuto (MIDI CC66): conserva las notas YA pulsadas al activarlo.
- Una corda / soft (MIDI CC67): modifica timbre/intensidad al tocar.
- Half pedal: valores continuos CC64 SOLO si la fuente los interpreta.

No confundir con ligadura de unión, slur, legato o sustain de la envolvente
ADSR. Los CC son POR CANAL; una misma pista/canal no puede aplicar dos
pedales a voces diferentes sin separarlas por canal.

Este módulo es conservador: no asume que un SF2 implemente CC66, CC67 ni
half-pedal, no modifica notas MIDI originales y no instala automatismos
en el reproductor hasta validar el motor/timbre concreto.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from collections import Counter

import mido

from instrument_knowledge_gm import profile_for

PedalKind = Literal["damper", "sostenuto", "soft"]
PEDAL_CC={"damper":64,"sostenuto":66,"soft":67}


@dataclass(frozen=True)
class PedalKnowledge:
    program: int
    source: str
    damper: str            # customary | optional | inappropriate | patch_specific
    sostenuto: str         # optional | unavailable | patch_specific
    soft: str              # optional | unavailable | patch_specific
    half_damper: str       # patch_specific | unavailable
    rationale: str


@dataclass(frozen=True)
class PedalAnalysis:
    channel: int
    controller: int
    pushes: int
    releases: int
    intermediate_values: int
    still_engaged_at_end: bool
    crossing_changes: tuple[int,...]


def pedal_knowledge(program:int, channel:int=0) -> PedalKnowledge:
    """Capacidades musicales, NO afirmación de soporte de un banco SF2."""
    if not 0<=channel<16:raise ValueError("Canal MIDI fuera de rango")
    p=profile_for(program,channel=channel)
    if channel==9:
        return PedalKnowledge(program,p.source,"inappropriate","unavailable",
               "unavailable","unavailable",
               "La percusión GM 10 no usa pedal de resonancia de piano.")
    if 0<=program<=5:
        return PedalKnowledge(program,p.source,"customary","optional","optional",
            "patch_specific",
            "Piano acústico/eléctrico: sincronizar CC64 con armonía y fraseo. "
            "La respuesta real de CC66/CC67 y medio pedal depende del instrumento.")
    if program==11:
        return PedalKnowledge(program,p.source,"optional","unavailable",
            "unavailable","patch_specific",
            "Vibráfono: un pedal amortiguador físico controla la resonancia; "
            "el parche GM/SF2 puede no implementar CC64.")
    if program in (6,7):
        return PedalKnowledge(program,p.source,"inappropriate","unavailable",
            "unavailable","unavailable",
            "Clavecín/clavicordio no funcionan como piano moderno de apagadores.")
    if p.source in ("organ","free_reed","mouth_reed","bowed_string","wind",
                    "reed","brass","brass_section","guitar","acoustic_guitar",
                    "electric_guitar","bass_string","acoustic_bass","harp",
                    "plucked_string","timpani","drum_kit"):
        return PedalKnowledge(program,p.source,"inappropriate","unavailable",
            "unavailable","unavailable",
            "Sostén por respiración, arco, pulsación, fuelle o tecla. "
            "No simular el pedal de piano sobre el canal de este instrumento.")
    if p.sustain=="patch" or p.source.startswith("synth"):
        return PedalKnowledge(program,p.source,"patch_specific",
            "patch_specific","patch_specific","patch_specific",
            "Sintetizador/efecto: CC64 puede funcionar como hold en algunos "
            "parches; verificar MIDI y el comportamiento del banco antes de generarlo.")
    return PedalKnowledge(program,p.source,"inappropriate","unavailable",
        "unavailable","unavailable",
        "No atribuir el pedal de un piano a este instrumento.")


def supports_generated_damper(program:int,channel:int=0,
                              patch_verified:bool=False)->bool:
    """Solo pianísticos de forma predeterminada; otros requieren verificación."""
    cap=pedal_knowledge(program,channel)
    return cap.damper=="customary" or (
        patch_verified and cap.damper in ("optional","patch_specific"))


def _valid_notes(notes,span:int,channel:int):
    return sorted(
        (dict(n) for n in notes
         if int(n["start"])<span
         and int(n["end"])>int(n["start"])
         and int(n.get("channel",channel))==channel),
        key=lambda n:(int(n["start"]),int(n["end"]),int(n["pitch"])))


def plan_damper(notes,*,program:int,channel:int,bar_chords,beats_per_quarter:int,
                meter:tuple[int,int]=(4,4),intensity:float=0.7,
                patch_verified:bool=False,half_pedal_verified:bool=False,
                half_pedal_value:int|None=None,
                existing_events=(),preserve_existing=True):
    """Proponer CC64 de piano, con repedaleo y limpieza armónica.

    Conserva eventos existentes: si ya hay CC64 en ese canal no genera otros
    que podrían pisarlos. Evita mantener graves a través de otra armonía y
    corta al dejar un espacio musical largo; el pedal se levanta ANTES
    del cambio armónico. Nunca toca notas ni usa CC64 como duración MIDI.

    Entradas en ticks relativos al comienzo de la sección.
    """
    if half_pedal_value is not None and not (
        half_pedal_verified and patch_verified and
        isinstance(half_pedal_value,int) and 0<=half_pedal_value<=127):
        raise ValueError("Medio pedal necesita valores de un patch verificado")
    if not supports_generated_damper(program,channel,patch_verified):
        return []
    if not 0<=float(intensity)<=1:raise ValueError("Intensidad fuera de 0..1")
    if not 0<=channel<16 or channel==9:
        raise ValueError("Canal melódico MIDI requerido")
    if not isinstance(beats_per_quarter,int) or beats_per_quarter<24:
        raise ValueError("Resolución MIDI inválida")
    if (len(meter)!=2 or not 1<=int(meter[0])<=32
            or int(meter[1]) not in (2,4,8,16,32)):
        raise ValueError("Compás incompatible")
    if intensity==0 or not bar_chords:return []
    if preserve_existing and any(
        getattr(msg,"type",None)=="control_change" and
        msg.channel==channel and msg.control==64
        for _tick,msg in existing_events):
        return []
    tpb=beats_per_quarter
    bar=max(1,round(tpb*4*meter[0]/meter[1]))
    end=len(bar_chords)*bar
    data=_valid_notes(notes,end,channel)
    if not data:return []
    # El uso expresivo del pedal es por frases. Permitir sostener notas
    # entre ataques (incluidos los acordes) pero no rellenar pausas largas.
    # La sección solo contiene cambios no ambiguos; la armonía se conserva.
    boundaries=[0]
    for index in range(1,len(bar_chords)):
        if bar_chords[index]!=bar_chords[index-1]:
            boundaries.append(index*bar)
    boundaries.append(end)
    intervals=[]
    for start,end_tick in zip(boundaries,boundaries[1:]):
        members=[n for n in data if start<=n["start"]<end_tick]
        if not members:continue
        onsets=sorted(set(int(n["start"]) for n in members))
        # Nuevo ataque de acorde: recambio armónico incluso sin cambio
        # de etiqueta de acorde, pero solo ante grupo de >=2 notas.
        counter=Counter(int(n["start"]) for n in members)
        splits=[start]+[t for t in onsets if
            t>start+round(.20*tpb) and counter[t]>=2]+[end_tick]
        splits=sorted(set(splits))
        for left,right in zip(splits,splits[1:]):
            cluster=[n for n in members if left<=n["start"]<right]
            if not cluster:continue
            earliest=min(int(n["start"]) for n in cluster)
            # El pedal tiene que sostener REALMENTE algo después de note_off.
            # Una duración de CC64 más corta que las propias notas apenas
            # produciría resonancia y enseñaría un gesto musical equivocado.
            # Si queda una pausa larga, liberar tras la caída natural sin
            # arrastrar el sonido hasta el siguiente ataque.
            last_release=max(min(int(n["end"]),right) for n in cluster)
            low=min(int(n["pitch"]) for n in cluster)
            # Gravedad del registro: no ensuciar graves con resonancia larga.
            tail_factor=(.38 if low<48 else .52 if low<60 else
                         .78 if low<72 else 1.12)*intensity
            if tail_factor<.08:continue
            on=max(left,earliest+max(1,round(.02*tpb)))
            next_attack=next((t for t in onsets if t>earliest and t>=last_release),None)
            cutoff=min(right,next_attack) if next_attack is not None else right
            # Retardar el apagador aproximadamente 0.25–1.12 negras
            # DESPUÉS de que se suelta la última tecla si hay espacio.
            # Límite antes de cambiar de acorde/ataque y sin pedal colgante.
            release=min(cutoff-max(1,round(.045*tpb)),
                        last_release+round(tpb*tail_factor))
            if release-on<round(.1*tpb):continue
            intervals.append((on,release))
    if not intervals:return []
    result=[]
    previous_off=-1
    for on,off in sorted(intervals):
        if on<previous_off:
            raise AssertionError("Dos pedalizaciones superpuestas")
        previous_off=off
        # Nunca inventar una posición de medio pedal. Solo si fue elegida
        # explícitamente y el banco verificado reconoce CC64 continuo.
        value=half_pedal_value if half_pedal_value is not None else 127
        result.append((on,mido.Message("control_change",channel=channel,
                                  control=64,value=value,time=0)))
        result.append((off,mido.Message("control_change",channel=channel,
                                  control=64,value=0,time=0)))
    return result


def analyse_pedal(events,*,channel:int,controller:int=64,
                  harmonic_changes=(),continuous_verified:bool=False) -> PedalAnalysis:
    """Análisis no destructivo de pedagogía/entrenamiento de pedales MIDI."""
    if controller not in (64,66,67):
        raise ValueError("Solo CC64, CC66 y CC67")
    ordered=sorted(((int(t),m) for t,m in events
                    if getattr(m,"type",None)=="control_change"
                    and m.channel==channel and m.control==controller),
                   key=lambda x:x[0])
    on_tick=None
    pushes=releases=intermediate=0
    crossed=set()
    for tick,msg in ordered:
        value=int(msg.value)
        if controller==64 and 0<value<127:intermediate+=1
        # La semántica habitual ON/OFF está en 64, pero un piano con
        # medio pedal VERIFICADO puede sostener parcialmente con valores
        # intermedios por debajo de 64. No confundir ambas modalidades.
        engaged=(value>0 if controller==64 and continuous_verified
                 else value>=64)
        if engaged and on_tick is None:
            on_tick=tick;pushes+=1
        elif not engaged and on_tick is not None:
            releases+=1
            crossed.update(c for c in harmonic_changes if on_tick<c<tick)
            on_tick=None
    if on_tick is not None:
        crossed.update(c for c in harmonic_changes if c>on_tick)
    return PedalAnalysis(channel,controller,pushes,releases,intermediate,
                         on_tick is not None,tuple(sorted(crossed)))
