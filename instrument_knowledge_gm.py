"""Conocimientos instrumentales GM1 para composición y orquestación predictiva.

Catálogo declarativo y conservador: los 128 programas GM1 (0..127) +
percusión del canal 10 (índice 9). NO interpreta el nombre de un parche
SF2 como prueba de que implemente técnicas como hammer-on, cambio de arco
o vibrato. Los límites acústicos se usan como sugerencias/puntuaciones;
no se borran notas existentes ni se fuerza una articulación.

Modelo de futuro: las reglas fisiológicas y de fraseo condicionan las
propuestas; un evaluador multipista decide qué combinación es musical.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Optional

from midi_gm_programs import GM_GROUPS, GM_NAMES

# sustain: decaying = ataque y caída, held = mantenido mientras actúa fuente,
# breath = requiere renovación de aire, bow = sostenido con cambio de arco,
# transient = percusivo, voice = depende de respiración,
# patch = variable según programación del sintetizador o SF2.
@dataclass(frozen=True)
class InstrumentProfile:
    program: int
    name: str
    family: str
    source: str
    sustain: str
    polyphony: Optional[int]             # None: según intérprete/parche
    comfort_range: Optional[tuple[int,int]]  # aproximado, no límite MIDI
    dynamic_after_attack: Optional[bool]
    continuous_pitch: Optional[bool]
    legato_methods: tuple[str,...]
    articulations: tuple[str,...]
    typical_roles: tuple[str,...]
    breath_phrase_beats: Optional[float]=None
    note: str=""
    # CC 1/11/64, aftertouch, pitch bend dependen del banco y su mapeo real.
    expressive_midi: tuple[str,...]=("velocity","CC11_if_supported",)


@dataclass(frozen=True)
class TechniqueDecision:
    allowed: bool
    method: str
    midi_implementation: str
    reason: str
    requires_patch_support: bool=False


@dataclass(frozen=True)
class MusicalWarning:
    code: str
    program: int
    track_name: str
    start: int
    detail: str
    severity: str="advisory"


def _new(program,*,source,sustain,polyphony,comfort,change_dynamic,glide,
         legato,articulations,roles,breath=None,note="",midi=()):
    return InstrumentProfile(
        program, GM_NAMES[program],GM_GROUPS[program//8], source,sustain,
        polyphony,comfort,change_dynamic,glide,
        tuple(legato),tuple(articulations),tuple(roles),
        breath,note,tuple(midi) or ("velocity","CC11_if_supported"))


@lru_cache(maxsize=1)
def gm_catalog():
    out={}
    for p in range(128):
        g=p//8
        if g==0: # piano/clavecín/clavicordio/electric pianos
            entry=_new(p,source="keyboard",sustain="decaying",polyphony=10,
                comfort=(21,108) if p<6 else (36,96),
                change_dynamic=False,glide=False,
                legato=("finger_overlap","pedal_if_supported","repeated_attack"),
                articulations=("staccato","legato_touch","tenuto","arpeggio"),
                roles=("melody","chords","accompaniment"),
                note="La nota decae tras el ataque; CC64 cambia el apagado, no crea un nuevo ataque.",
                midi=("velocity","CC64_if_supported","CC67_if_supported"))
        elif g==1:
            entry=_new(p,source="struck",sustain="decaying",polyphony=4,
                comfort=(48,96),change_dynamic=False,glide=False,
                legato=("ring_out","overlap_if_resonant"),
                articulations=("mallet_attack","tremolo_rearticulation","roll"),
                roles=("melody","ornament","texture"),
                note="La resonancia puede prolongarse, pero el timbre no equivale a una nota de arco.")
        elif g==2:
            entry=_new(p,source="organ",sustain="held",polyphony=10,
                comfort=(36,96),change_dynamic=True,glide=False,
                legato=("overlap","held_fingering","repeated_attack"),
                articulations=("staccato","legato","tremolo"),
                roles=("chords","melody","pad","accompaniment"),
                note="Órgano y acordeón no comparten necesariamente capacidad de respiración.",
                midi=("velocity","CC11_if_supported","CC1_if_supported"))
        elif g==3:
            entry=_new(p,source="fretted",sustain="decaying",polyphony=6,
                comfort=(40,88),change_dynamic=False,glide=True,
                legato=("hammer_on","pull_off","slide","let_ring","rearticulation"),
                articulations=("picked","fingerstyle","strum","palm_mute","harmonics"),
                roles=("melody","chords","countermelody","rhythm"),
                note="Hammer-on/pull-off reales requieren digitación; GM no los articula automáticamente.",
                midi=("velocity","pitch_bend_if_supported","CC11_if_supported"))
        elif g==4:
            entry=_new(p,source="bass_string",sustain="decaying",polyphony=2,
                comfort=(28,72),change_dynamic=False,glide=True,
                legato=("slide","hammer_on","pull_off","let_ring"),
                articulations=("finger","pick","slap","mute"),
                roles=("bass","rhythm"),
                note="Registro/alcance orientativos; depende de número de cuerdas, trastes y afinación.",
                midi=("velocity","pitch_bend_if_supported"))
        elif g==5:
            entry=_new(p,source="bowed_string",sustain="bow",polyphony=2,
                comfort=(36,103),change_dynamic=True,glide=True,
                legato=("bowed_legato","bow_change","portamento"),
                articulations=("arco","pizzicato","spiccato","tremolo","vibrato"),
                roles=("melody","countermelody","pad"),
                breath=None,
                note="Un legato de arco no es prolongar una cuerda pulsada.",
                midi=("velocity","CC1_if_supported","CC11_if_supported",
                      "pitch_bend_if_supported"))
        elif g==6:
            entry=_new(p,source="ensemble",sustain="held",polyphony=None,
                comfort=(40,96),change_dynamic=True,glide=None,
                legato=("phrase_overlap","rearticulation","expressive_swell"),
                articulations=("sustain","staccato","accent","crescendo"),
                roles=("harmony","pad","countermelody"),
                note="Un conjunto no equivale a un único instrumentista ni tiene una sola polifonía.")
        elif g==7:
            entry=_new(p,source="brass",sustain="breath",polyphony=1,
                comfort=(45,86),change_dynamic=True,glide=True,
                legato=("slur","tongue_rearticulation","breath"),
                articulations=("legato","staccato","accent","flutter","vibrato"),
                roles=("melody","countermelody","harmonic_stab"),
                breath=16,
                note="La respiración y el ataque de lengua delimitan frases.")
        elif g==8:
            entry=_new(p,source="reed",sustain="breath",polyphony=1,
                comfort=(46,88),change_dynamic=True,glide=True,
                legato=("fingered_slur","tongue_rearticulation","breath"),
                articulations=("legato","staccato","vibrato","trill"),
                roles=("melody","countermelody","solo"),
                breath=16,
                note="Las transiciones ligadas dependen de digitación y respiración.")
        elif g==9:
            entry=_new(p,source="wind",sustain="breath",polyphony=1,
                comfort=(55,96),change_dynamic=True,glide=True,
                legato=("fingered_slur","tongue_rearticulation","breath"),
                articulations=("legato","staccato","flutter","vibrato"),
                roles=("melody","solo","countermelody"),
                breath=15,
                note="Los instrumentos de viento necesitan pausas de respiración, salvo efectos sintéticos.")
        elif g==10:
            entry=_new(p,source="synth_lead",sustain="patch",polyphony=None,
                comfort=None,change_dynamic=None,glide=None,
                legato=("retrigger","glide_if_patch","mono_legato_if_patch"),
                articulations=("attack","portamento_if_patch","modulation_if_patch"),
                roles=("melody","riff","bass"),
                note="Modos mono/legato, glide, pitch-bend y vibrato dependen del parche.")
        elif g==11:
            entry=_new(p,source="synth_pad",sustain="patch",polyphony=None,
                comfort=None,change_dynamic=None,glide=None,
                legato=("held_overlap","glide_if_patch"),
                articulations=("attack_swell","release_tail","filter_motion"),
                roles=("pad","harmony","texture"),
                note="No asumir ataque inmediato ni variación continua: depende del SF2.")
        elif g==12:
            entry=_new(p,source="synth_fx",sustain="patch",polyphony=None,
                comfort=None,change_dynamic=None,glide=None,
                legato=("texture_transition","retrigger"),
                articulations=("effect_envelope","modulation_if_patch"),
                roles=("effect","transition","texture"),
                note="Los efectos afinados no deben recibir automáticamente reglas de instrumentos acústicos.")
        elif g==13:
            entry=_new(p,source="world",sustain="decaying",polyphony=3,
                comfort=(48,90),change_dynamic=False,glide=None,
                legato=("rearticulation","let_ring"),
                articulations=("plucking","ornament","tremolo"),
                roles=("melody","accompaniment","texture"),
                note="El detalle técnico depende del instrumento étnico concreto.")
        elif g==14:
            entry=_new(p,source="tuned_percussion",sustain="transient",polyphony=3,
                comfort=(48,90),change_dynamic=False,glide=False,
                legato=("rearticulation","roll"),
                articulations=("stroke","accent","roll"),
                roles=("rhythm","punctuation","ornament"),
                note="No transformar golpes de percusión en notas legato prolongadas.")
        else:
            entry=_new(p,source="sound_fx",sustain="patch",polyphony=None,
                comfort=None,change_dynamic=None,glide=None,
                legato=("effect_transition",),
                articulations=("trigger","effect_envelope"),
                roles=("effect","transition"),
                note="Un efecto de sonido GM no representa una técnica de instrumento acústico.")
        out[p]=entry

    def patch(p,**kw):out[p]=replace(out[p],**kw)

    # Diferencias reales entre programas de la misma familia:
    patch(6,source="plucked_keyboard",polyphony=10,comfort_range=(36,96),
          legato_methods=("finger_overlap","repeated_attack"),
          expressive_midi=("velocity_if_supported",),
          note="Clavecín: dinámica de ataque limitada; no sostener mediante CC64 como piano.")
    patch(7,source="plucked_keyboard",polyphony=10,
          legato_methods=("finger_overlap","repeated_attack"),
          expressive_midi=("velocity_if_supported",),
          note="Clavicordio: control de presión históricamente posible, no inferible del patch GM.")
    patch(8,source="struck",comfort_range=(60,108),polyphony=3)
    patch(9,source="struck",comfort_range=(53,96),polyphony=2)
    patch(11,source="struck",comfort_range=(48,96),
          articulations=("mallet_attack","damper","bowed_vibes_if_sampled"),
          legato_methods=("ring_out","damper_release"))
    patch(13,source="struck",comfort_range=(48,96),polyphony=2)
    patch(14,source="struck",sustain="decaying",polyphony=3,
          note="Campanas: cola larga natural, sin control continuo del ataque ya producido.")
    # Lengüetas de teclado accionadas por fuelle, no órgano de tubos.
    for p in (20,21,23):
        patch(p,source="free_reed",sustain="held",polyphony=10,
              dynamic_after_attack=True,continuous_pitch=False,
              legato_methods=("bellows_legato","key_rearticulation"),
              articulations=("bellows_swell","staccato","legato"),
              note="El fuelle permite variación dinámica sostenida, según el instrumento real.")
    patch(22,source="mouth_reed",sustain="breath",polyphony=1,
          breath_phrase_beats=16,
          legato_methods=("breath_legato","tongued_rearticulation","bend"),
          articulations=("vibrato","bend","hand_cup"),
          note="Armónica: respiración, bend y notas simultáneas dependen del modelo físico.")
    for p in (24,25):patch(p,source="acoustic_guitar",polyphony=6)
    for p in (26,27,28,29,30,31):
        patch(p,source="electric_guitar",polyphony=6,
              continuous_pitch=True,
              articulations=("pick","hammer_on","pull_off","slide","bend",
                             "vibrato","palm_mute","harmonics"),
              note="Las técnicas de guitarra no aparecen por solapar notas MIDI; requieren articulación/timbre disponible.")
    patch(28,articulations=("palm_mute","pick","staccato"),
          note="Guitarra muteada GM: sonido del parche, no alternancia automática palm mute/abierto.")
    patch(31,articulations=("natural_harmonics","artificial_harmonics","picked"),
          note="El programa 31 ya representa armónicos; no convertir todas las notas normales en armónicos.")
    patch(32,source="acoustic_bass",comfort_range=(28,72),polyphony=1,
          articulations=("finger","pizzicato","bowed_if_appropriate"))
    for p in (33,34,35):patch(p,polyphony=2,
          articulations=("finger","pick","mute","slide","hammer_on","pull_off",
                         "vibrato"))
    for p in (36,37):patch(p,polyphony=1,
          articulations=("slap","pop","dead_note","mute"),
          legato_methods=("rearticulation","short_slide"))
    for p in (38,39):patch(p,source="synth_bass",sustain="patch",
                           polyphony=None,comfort_range=None,
                           dynamic_after_attack=None,continuous_pitch=None,
                           legato_methods=("glide_if_patch","retrigger"),
                           articulations=("filter_envelope","attack","modulation_if_patch"))
    for p,lo,hi in ((40,55,103),(41,48,96),(42,36,84),(43,28,76)):
        patch(p,comfort_range=(lo,hi),polyphony=2)
    patch(44,source="bowed_string",sustain="bow",polyphony=None,
          legato_methods=("bowed_repetition","bow_change","phrase_overlap"),
          articulations=("tremolo","bow_change","accent"),
          note="Tremolo de cuerdas GM es un sonido ya interpretado, no una técnica opcional por CC.")
    patch(45,source="plucked_string",sustain="decaying",polyphony=None,
          dynamic_after_attack=False,continuous_pitch=False,
          legato_methods=("let_ring","rearticulation"),
          articulations=("pizzicato","short_note"),
          note="Pizzicato: tras el ataque la energía decae; no sostener como arco.")
    patch(46,source="harp",sustain="decaying",polyphony=8,
          comfort_range=(24,103),continuous_pitch=False,
          legato_methods=("ring_out","rearticulation"),
          articulations=("arpeggio","rolled_chord","glissando","damping"),
          note="Arpa: notas pulsadas y resonancia; pedales de alteración NO son el CC64 del piano.")
    patch(47,source="timpani",sustain="transient",polyphony=2,
          comfort_range=(36,72),dynamic_after_attack=False,
          continuous_pitch=False,
          legato_methods=("roll","rearticulation"),
          articulations=("mallet_attack","roll","damping"),
          typical_roles=("rhythm","accent","transition"))
    for p in (48,49):
        patch(p,source="string_ensemble",sustain="bow",polyphony=None,
              continuous_pitch=True,
              legato_methods=("bowed_legato","phrase_overlap","bow_change"),
              articulations=("arco","tremolo","spiccato","pizzicato_if_patch"))
    for p in (50,51):
        patch(p,source="synth_strings",sustain="patch",polyphony=None,
              dynamic_after_attack=None,continuous_pitch=None)
    for p in (52,53):
        patch(p,source="choir",sustain="voice",polyphony=None,
              breath_phrase_beats=18,
              legato_methods=("vowel_legato","breath","phrase_overlap"),
              articulations=("legato","swell","consonant_reattack"),
              note="Un coro requiere respiraciones por voces; el GM no codifica sílabas.")
    patch(54,source="synth_voice",sustain="patch",polyphony=None,
          breath_phrase_beats=None)
    patch(55,source="orchestra_hit",sustain="transient",polyphony=None,
          dynamic_after_attack=False,continuous_pitch=False,
          legato_methods=("rearticulation",))
    patch(56,comfort_range=(55,84),polyphony=1)
    patch(57,comfort_range=(40,78),polyphony=1)
    patch(58,comfort_range=(28,67),polyphony=1)
    patch(59,comfort_range=(55,84),polyphony=1,
          articulations=("muted_attack","legato","staccato"))
    patch(60,comfort_range=(41,84),polyphony=1)
    for p in (61,):
        patch(p,source="brass_section",polyphony=None,breath_phrase_beats=None,
              legato_methods=("section_legato","unison","rearticulation"))
    for p in (62,63):
        patch(p,source="synth_brass",sustain="patch",polyphony=None,
              breath_phrase_beats=None,dynamic_after_attack=None,
              continuous_pitch=None,
              legato_methods=("retrigger","glide_if_patch","mono_legato_if_patch"),
              articulations=("filter_envelope","accent","glide_if_patch"))
    for p,lo,hi in ((64,58,89),(65,49,82),(66,46,79),(67,37,72),
                    (68,58,88),(69,53,86),(70,35,77),(71,49,92)):
        patch(p,comfort_range=(lo,hi))
    for p,lo,hi in ((72,74,108),(73,60,96),(74,60,89),(75,60,93),
                    (76,60,93),(77,55,93),(78,65,100),(79,60,91)):
        patch(p,comfort_range=(lo,hi))
    patch(78,source="human_whistle",sustain="breath",polyphony=1,
          legato_methods=("whistle_glide","breath"))
    for p in (88,89,90,91,92,93,94,95):
        patch(p,typical_roles=("pad","texture","harmony","transition"))
    for p in (104,105,106,107):
        patch(p,source="plucked_world",sustain="decaying",
              dynamic_after_attack=False,continuous_pitch=True,
              legato_methods=("slide","pluck_rearticulation","let_ring"),
              articulations=("ornament","plucking","tremolo","bend"))
    patch(108,source="kalimba",sustain="decaying",
          continuous_pitch=False,polyphony=2,
          articulations=("thumb_pluck","rearticulation","ring_out"))
    patch(109,source="bagpipe",sustain="breath",polyphony=2,
          dynamic_after_attack=True,continuous_pitch=False,
          legato_methods=("fingered_ornament","continuous_air"),
          articulations=("grace_notes","drone","legato"),
          breath_phrase_beats=None,
          note="La gaita puede sostener con fuelle/aire; la tesitura y notas cromáticas son específicas.")
    patch(110,source="bowed_string",sustain="bow",polyphony=2,
          dynamic_after_attack=True,continuous_pitch=True,
          legato_methods=("bowed_legato","bow_change","portamento"),
          articulations=("fiddle_slide","bowed_tremolo","ornament"))
    patch(111,source="reed",sustain="breath",polyphony=1,
          dynamic_after_attack=True,continuous_pitch=True,
          legato_methods=("fingered_slur","tongue_rearticulation","breath"),
          breath_phrase_beats=16)
    for p in (112,113,114,115,116,117,118,119):
        patch(p,sustain="decaying" if p in (112,113,114,115,116,117) else "transient",
              note="Percusión afinada/efecto; no es voz cantabile sostenida.",
              continuous_pitch=False,dynamic_after_attack=False)
    patch(119,source="reversed_cymbal",sustain="patch",polyphony=None,
          dynamic_after_attack=None,continuous_pitch=False,
          legato_methods=("effect_transition",),
          articulations=("reverse_swell","effect_envelope"),
          note="Plato invertido: posible aumento de energía hasta el ataque; depende del sample.")
    for p in range(120,128):
        patch(p,source="sound_fx",sustain="transient" if p in (120,123,124,126,127)
              else "patch",continuous_pitch=False,
              dynamic_after_attack=False,polyphony=None,comfort_range=None)

    assert len(out)==128 and all(out[i].program==i for i in range(128))
    return out


def profile_for(program,channel=None):
    if channel==9:
        return GM_DRUM_PROFILE
    if not isinstance(program,int) or not 0<=program<128:
        raise ValueError("Programa GM1 inválido: 0..127")
    return gm_catalog()[program]


GM_DRUM_PROFILE=InstrumentProfile(
    -1,"Percusión General MIDI, canal 10","Percusión",
    "drum_kit","transient",None,None,False,False,
    ("rearticulation","roll"),("stroke","accent","flam","ghost_note"),
    ("rhythm","groove","transition"),None,
    "Cada nota MIDI es un elemento de la batería, no una altura cromática.",
    ("velocity","note_on","note_off_if_patch"))


# Percusión GM1 estándar en canal MIDI 10. No presumir que una SF2 tenga
# articulaciones alternativas más allá de su programa de batería.
GM_PERCUSSION={
    35:"Bombo acústico",36:"Bombo 1",37:"Rimshot",38:"Caja acústica",
    39:"Palmada",40:"Caja eléctrica",41:"Tom suelo grave",
    42:"Charles cerrado",43:"Tom suelo agudo",44:"Charles pedal",
    45:"Tom grave",46:"Charles abierto",47:"Tom medio-grave",
    48:"Tom medio-agudo",49:"Crash 1",50:"Tom agudo",51:"Ride 1",
    52:"Plato chino",53:"Campana ride",54:"Pandereta",55:"Splash",
    56:"Cencerro",57:"Crash 2",58:"Vibraslap",59:"Ride 2",
    60:"Bongó agudo",61:"Bongó grave",62:"Conga aguda apagada",
    63:"Conga aguda abierta",64:"Conga grave",65:"Timbal agudo",
    66:"Timbal grave",67:"Agogó agudo",68:"Agogó grave",
    69:"Cabasa",70:"Maracas",71:"Silbato corto",72:"Silbato largo",
    73:"Güiro corto",74:"Güiro largo",75:"Claves",
    76:"Woodblock agudo",77:"Woodblock grave",
    78:"Cuica apagada",79:"Cuica abierta",
    80:"Triángulo apagado",81:"Triángulo abierto"
}
assert len(GM_PERCUSSION)==47


def technique_for(program,technique,*,channel=None,verified_patch=False):
    """¿Es físicamente lógico? ¿Puede pedirse mediante MIDI GM/SF2?

    Una técnica física puede ser válida, pero NO garantizada por el SF2.
    No inventa keyswitches ni asume que pitch-bend afecte a solo una voz.
    """
    profile=profile_for(program,channel)
    name=str(technique).strip().lower().replace("-","_")
    if name in ("tie","ligadura_union"):
        if profile.source in ("drum_kit","sound_fx","timpani"):
            return TechniqueDecision(False,"tie","Ninguno",
                "No confundir golpe MIDI con tono sostenido.")
        return TechniqueDecision(True,"tie",
            "Conservar una sola note_on/note_off del mismo pitch y canal.",
            "La ligadura de unión no representa una nueva articulación.")
    if name in ("legato","ligadura_expresion","slur"):
        if profile.source in ("sound_fx","drum_kit","timpani","tuned_percussion"):
            return TechniqueDecision(False,"legato","Ninguno",
                "El sonido es percusivo o un efecto; preferir redobles o reataques.")
        if profile.sustain in ("decaying","transient"):
            return TechniqueDecision(True,"connected_articulation",
                "Coordinar note_off/note_on, sin asumir que un sonido pulsado se sostenga.",
                "Legato de frase: no convierte piano/guitarra en una nota de arco.")
        return TechniqueDecision(True,"legato_phrasing",
            "Planificar unión de voces y respiración; cambio SF2 solo si admite articulación.",
            "El legato continuo real depende de instrumento y parche.",
            True)
    if name in ("hammer_on","pull_off"):
        guitar=profile.source in ("acoustic_guitar","electric_guitar","bass_string",
                                  "plucked_world")
        return TechniqueDecision(guitar,name,
            "Notas y timing adecuados; timbre articulado SOLO si el banco ofrece mapeo.",
            "Técnica de cuerdas pulsadas, no aplicable al piano o al violín.",
            guitar)
    if name in ("bow_change","bowed_legato"):
        allowed=profile.sustain=="bow"
        return TechniqueDecision(allowed,"bow",
            "Superposición/expresión; keyswitch o CC únicamente con mapa del parche.",
            "Cambio de arco solo para cuerdas frotadas.",allowed)
    if name in ("sustain_pedal","cc64","damper_pedal",
                "sostenuto_pedal","cc66","soft_pedal","cc67",
                "half_pedal"):
        from instrument_pedal_knowledge import pedal_knowledge
        cap=pedal_knowledge(program,channel if channel is not None else 0)
        if name in ("sostenuto_pedal","cc66"):
            enabled=(cap.sostenuto=="optional" or
                     cap.sostenuto=="patch_specific")
            return TechniqueDecision(enabled,"selective_sostenuto",
                "CC66: sostener solo notas ya pulsadas al activar; por canal.",
                "No confundir con CC64: no retiene notas que empiecen después. "
                "Exige soporte del banco y motor.",enabled)
        if name in ("soft_pedal","cc67"):
            enabled=(cap.soft=="optional" or cap.soft=="patch_specific")
            return TechniqueDecision(enabled,"soft_pedal",
                "CC67: timbre/sonoridad suave si el banco responde.",
                "Una corda no equivale a bajar volumen máster; requiere soporte.",
                enabled)
        if name=="half_pedal":
            enabled=(cap.half_damper=="patch_specific")
            return TechniqueDecision(enabled,"half_damper",
                "CC64 continuo 0–127 solo si se ha verificado medio pedal.",
                "La mayoría de los SF2 no garantizan sensibilidad de medio pedal.",
                enabled)
        enabled=cap.damper in ("customary","optional","patch_specific")
        return TechniqueDecision(enabled,"damper_pedal",
            "CC64 sobre el canal completo; planificar repedaleo y cambios de armonía.",
            "No sustituye a ligaduras ni convierte notas pulsadas en sostenidas. "
            "Para instrumentos no pianísticos, verificar compatibilidad.",enabled)
    if name in ("bend","pitch_bend","portamento"):
        allowed=profile.continuous_pitch is not False
        return TechniqueDecision(allowed,"continuous_pitch",
            "Pitch-bend es POR CANAL MIDI; aislar voces si tienen curvas diferentes.",
            "El rango y la ejecución requieren banco/configuración comprobados.",
            allowed)
    if name == "vibrato":
        allowed=(profile.continuous_pitch is not False and
                 profile.source not in ("sound_fx","synth_fx","drum_kit"))
        return TechniqueDecision(allowed,"pitch_vibrato",
            "Curva de pitch bend POR CANAL; curva aislada si varias voces.",
            "Guitarra, violín o voz pueden hacer vibrato con técnicas distintas; "
            "el SF2 debe responder al control adecuado.",allowed)
    if name in ("crescendo","dynamic_swell"):
        allowed=(profile.dynamic_after_attack is not False and
                 profile.sustain not in ("transient","decaying"))
        return TechniqueDecision(allowed,"sustained_expression",
            "CC11/CC1/aftertouch únicamente si el parche y motor responden.",
            "Una cuerda pulsada puede decaer y hacer vibrato, pero no "
            "aumentar naturalmente el ataque ya realizado.",allowed)
    return TechniqueDecision(False,name,"Sin implementación",
        "Técnica desconocida: no generar MIDI especulativo.")


def advisory_arrangement(notes,program,*,tpb=480,bpm=120,
                          channel=None,track_name=""):
    """Avisos musicales de instrumentación. No muta las notas ni las descarta.

    Silencios, polifonía y capacidad de sostén se valoran en contexto.
    Los umbrales son heurísticos, no leyes universales de interpretación.
    """
    p=profile_for(int(program),channel)
    if channel==9 or p.source in ("sound_fx","synth_fx"):return []
    beat=max(1,int(tpb))
    data=sorted((n for n in notes if int(n["end"])>int(n["start"])),
                key=lambda n:(int(n["start"]),int(n["end"])))
    if not data:return []
    warnings=[]
    if p.comfort_range:
        low,high=p.comfort_range
        for n in data:
            pitch=int(n["pitch"])
            if not low<=pitch<=high:
                warnings.append(MusicalWarning(
                    "register_review",p.program,track_name,int(n["start"]),
                    f"Nota {pitch} fuera del registro orientativo {low}–{high}."))
    if p.polyphony:
        ends=[]
        for n in data:
            t=int(n["start"])
            ends=[e for e in ends if e>t]
            ends.append(int(n["end"]))
            if len(ends)>p.polyphony:
                warnings.append(MusicalWarning(
                    "polyphony_review",p.program,track_name,t,
                    f"{len(ends)} notas simultáneas, referencia {p.polyphony}."))
    if p.breath_phrase_beats:
        # Un único tramo de notas casi contiguas puede sugerir ausencia de
        # respiración. No exigir pausas para flautas con respiración circular.
        phrase_start=int(data[0]["start"])
        last_end=int(data[0]["end"])
        for n in data[1:]:
            start=int(n["start"])
            if start-last_end>round(.45*beat):
                if (last_end-phrase_start)/beat>p.breath_phrase_beats:
                    warnings.append(MusicalWarning(
                        "breath_review",p.program,track_name,phrase_start,
                        "Frase larga sin respiración: revisar fraseo."))
                phrase_start=start
            last_end=max(last_end,int(n["end"]))
        if (last_end-phrase_start)/beat>p.breath_phrase_beats:
            warnings.append(MusicalWarning(
                "breath_review",p.program,track_name,phrase_start,
                "Frase larga sin respiración: revisar fraseo."))
    if p.sustain in ("decaying","transient"):
        for n in data:
            if (int(n["end"])-int(n["start"]))>16*beat and p.source not in (
                    "string_ensemble","synth_pad"):
                warnings.append(MusicalWarning(
                    "decay_review",p.program,track_name,int(n["start"]),
                    "MIDI prolongado no implica sonido sostenido; revisar timbre y reataques."))
    return warnings


def validate_catalog():
    profiles=gm_catalog()
    assert tuple(sorted(profiles))==tuple(range(128))
    assert all(GM_NAMES[i]==profiles[i].name for i in range(128))
    assert all(profiles[i].family==GM_GROUPS[i//8] for i in range(128))
    assert all(profiles[i].sustain in (
        "decaying","held","breath","bow","transient","voice","patch")
        for i in range(128))
    assert all(profiles[i].legato_methods and profiles[i].articulations
               for i in range(128))
    assert len(GM_PERCUSSION)==47
    return True
