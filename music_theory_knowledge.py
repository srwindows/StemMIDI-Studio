"""Núcleo explícito de conocimiento tonal y fraseo para StemMIDI Studio.

No pretende ser un músico ni un modelo entrenado: codifica principios
verificables de armonía tonal, conducción de voces y organización de frases.
Las normas dependen del estilo y del contexto, nunca son requisitos absolutos.
No importa PySide6, NN, mido ni material con derechos de terceros.
"""
from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
import math
import random

SCALES = {
    "major": (0, 2, 4, 5, 7, 9, 11),
    "natural_minor": (0, 2, 3, 5, 7, 8, 10),
    "harmonic_minor": (0, 2, 3, 5, 7, 8, 11),
    "melodic_minor_ascending": (0, 2, 3, 5, 7, 9, 11),
    "dorian": (0, 2, 3, 5, 7, 9, 10),
    "phrygian": (0, 1, 3, 5, 7, 8, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11),
    "mixolydian": (0, 2, 4, 5, 7, 9, 10),
    "locrian": (0, 1, 3, 5, 6, 8, 10),
}
QUALITY = {
    (3, 6): ("disminuido", "dim"),
    (3, 7): ("menor", "m"),
    (4, 7): ("mayor", ""),
    (4, 8): ("aumentado", "+"),
}
# Los grados se etiquetan por su posición en la escala; su función musical
# real depende del modo, del contexto y de las inversiones.
FUNCTIONS_MAJOR = ("tónica", "predominante", "tónica", "predominante",
                   "dominante", "tónica", "dominante")
FUNCTIONS_MINOR = ("tónica", "predominante", "tónica", "predominante",
                   "dominante", "predominante", "dominante")
ROMAN = ("I", "II", "III", "IV", "V", "VI", "VII")


@dataclass(frozen=True)
class ChordTheory:
    tonic: int
    mode: str
    degree: int
    root: int
    pitches: tuple[int, ...]
    quality: str
    symbol: str
    numeral: str
    function: str
    extension: int

    @property
    def pitch_classes(self):
        return frozenset(self.pitches)


def _triad_quality(root, third, fifth):
    return QUALITY.get(((third-root) % 12, (fifth-root) % 12),
                       ("otra", "?"))


def chord_on_degree(tonic: int, mode: str, degree: int,
                    extension: int = 7) -> ChordTheory:
    """Apila terceras diatónicas; no confunde Imaj7, V7 e iim7."""
    if mode not in SCALES:
        raise ValueError("Modo desconocido: " + str(mode))
    if extension not in (5, 7, 9, 11, 13):
        raise ValueError("Extensión admitida: 5, 7, 9, 11, 13")
    if not 0 <= degree < 7:
        raise ValueError("Grado fuera de 1..7")
    steps = SCALES[mode]
    root = (int(tonic) + steps[degree]) % 12
    num = (extension - 1) // 2 + 1
    pitches = tuple((int(tonic) +
                     steps[(degree+2*i) % 7]) % 12 for i in range(num))
    quality, short = _triad_quality(*pitches[:3])
    seventh = (pitches[3] - root) % 12 if num >= 4 else None
    if seventh == 11: suffix = "maj7"
    elif seventh == 10: suffix = "7"
    elif seventh == 9: suffix = "dim7"
    else: suffix = ""
    if quality == "menor" and suffix == "7": suffix = "m7"
    elif quality == "menor" and suffix == "maj7": suffix = "m(maj7)"
    elif quality == "disminuido" and suffix == "7": suffix = "ø7"
    elif quality == "disminuido" and suffix == "dim7": suffix = "°7"
    elif quality == "aumentado" and suffix == "maj7": suffix = "+maj7"
    if extension == 5: suffix = short
    if extension > 7:
        # En cifrado armónico, 9/11/13 incluyen séptima; add9 la omite.
        if suffix=="maj7":suffix="maj9" if extension==9 else f"maj{extension}"
        elif suffix=="m7":suffix=f"m{extension}"
        elif suffix=="7":suffix=str(extension)
        else:suffix+=f"({extension})"
    numeral = ROMAN[degree] if quality in ("mayor", "aumentado") else ROMAN[degree].lower()
    if quality == "disminuido": numeral += "°"
    if quality == "aumentado": numeral += "+"
    fn = (FUNCTIONS_MAJOR if mode == "major" else FUNCTIONS_MINOR)[degree]
    return ChordTheory(int(tonic) % 12, mode, degree, root, pitches,
                       quality, suffix, numeral, fn, extension)


def analyze_voicing(notes, chord: ChordTheory):
    """Inversión por bajo real; None si el bajo no pertenece al acorde."""
    if not notes:return None
    bass = min(int(n) for n in notes)
    pcs = list(chord.pitches[:4])
    try:return pcs.index(bass % 12)
    except ValueError:return None


def realize_voicing(chord: ChordTheory, previous=(), low=48, high=81,
                    center=61, preferred_inversion=None):
    """Busca las voces con mínima distancia, registro y bajo controlados.

    Sonoridad cerrada: el algoritmo no fuerza octavas idénticas para
    guitarras, grandes conjuntos ni escrituras contrapuntísticas.
    """
    if high < low or high-low < 12:
        raise ValueError("Registro armónico demasiado estrecho")
    tones = tuple(dict.fromkeys(chord.pitches[:4]))
    if len(tones)<3:raise ValueError("Acorde incompleto")
    previous = tuple(sorted(int(v) for v in (previous or ())))
    candidates=[]
    for inversion in range(len(tones)):
        if preferred_inversion is not None and inversion != preferred_inversion % len(tones):
            continue
        rotated = tones[inversion:] + tones[:inversion]
        for bass in range(low, min(high,low+27)+1):
            if bass%12 != rotated[0]:continue
            voice=[bass]
            for pc in rotated[1:]:
                upper=next((m for m in range(voice[-1]+1, high+1)
                            if m%12==pc),None)
                if upper is None:
                    voice=[]
                    break
                voice.append(upper)
            if not voice:continue
            if voice[-1]-voice[0]>22:continue
            middle=sum(voice)/len(voice)
            leading=0.
            if previous:
                # Ordena voces por registro; penaliza saltos excesivos.
                for i,pitch in enumerate(voice):
                    ref=previous[min(i,len(previous)-1)]
                    distance=abs(pitch-ref)
                    leading+=distance + max(0,distance-7)*.85
            inversion_cost=.14*inversion if preferred_inversion is None else 0.
            # Prioridad por rango estable; permitir movimientos razonables.
            cost=leading*.85 + abs(middle-center)*.56 + inversion_cost
            candidates.append((cost,voice))
    if not candidates:
        raise ValueError("Imposible colocar las voces en este registro")
    return tuple(min(candidates,key=lambda x:(x[0],x[1]))[1])


@dataclass(frozen=True)
class Phrase:
    start_bar:int
    end_bar:int
    goal:str
    breathing:float
    peak:float
    intensity:float
    @property
    def length(self):return self.end_bar-self.start_bar


def phrase_plan(bars:int, seed:int, section="Estrofa", role="melody",
                meter=(4,4), style=None):
    """Forma variable por frase, no ciclos fijos de 5+3 ni 8 compases.

    El objetivo (semicadencia/cadencia/continuación), las respiraciones
    y la expresividad se organizan ANTES de generar ataques individuales.
    """
    if not 1<=bars<=512:raise ValueError("Número de compases inválido")
    rng=random.Random(int(seed)+sum(map(ord,str(section)))*131+
                      sum(map(ord,str(role)))*17)
    remaining=bars;cursor=0;plan=[]
    sizes=(3,4,5,6,7)
    while remaining:
        if remaining<=7:span=remaining
        else:
            span=rng.choices(sizes,weights=(1,5,2,3,1),k=1)[0]
            if 0<remaining-span<3:span=remaining
        index=len(plan)
        last=span==remaining
        goal=("objetivo_tonico" if last and
              section in ("Salida","Estribillo","Final") else
              "semicadencia_prevista" if index%3==0 and not last else
              "continuacion" if index%3==1 and not last else
              "cierre_previsto")
        # Silencios más cortos en la armonía; aire en melodía.
        breath=(rng.uniform(.24,.49) if role=="melody" else
                rng.uniform(.015,.08))
        if role=="melody" and section=="Puente":
            breath=rng.uniform(.31,.55)
        if last and section=="Salida":
            breath=rng.uniform(.18,.37)
        if role=="melody" and style is not None:
            from music_theory_corpus_priors import sample_written_rest_bars
            learned=sample_written_rest_bars(
                seed=int(seed)+index*1009,style=style,meter=meter)
            if learned is not None:
                breath=learned
        plan.append(Phrase(cursor,cursor+span,goal,breath,
                           rng.uniform(.53,.82),
                           max(.38,min(1.1,(.70 if section=="Intro" else
                               1. if section=="Estribillo" else
                               .77 if section=="Puente" else .85)
                               +rng.uniform(-.13,.13)))))
        cursor+=span;remaining-=span
    return tuple(plan)



def align_phrases_to_harmony(phrases, harmonic_roots, tonic):
    """Mirar hacia delante para colocar cierres cerca de la armonía prevista.

    Solo se usan raíces de acordes YA planificados. Una sucesión V-I ofrece
    una posible cadencia auténtica, pero sin soprano/bajo no puede afirmarse
    que sea una cadencia auténtica perfecta. No inventar esa categoría.
    """
    roots=tuple(int(p)%12 for p in harmonic_roots)
    if not phrases or len(roots)<phrases[-1].end_bar:
        return tuple(phrases)
    tonic=int(tonic)%12
    dominant=(tonic+7)%12
    bounds=[p.end_bar for p in phrases]
    total=bounds[-1]

    def evidence(end):
        if end<=0 or end>len(roots):return 0.
        if end>=2 and roots[end-2]==dominant and roots[end-1]==tonic:
            return 4.0
        if roots[end-1]==dominant:
            return 2.0
        if roots[end-1]==tonic:
            return 1.25
        return 0.

    for j in range(len(bounds)-1):
        left=bounds[j-1] if j else 0
        right=bounds[j+1]
        orig=bounds[j]
        candidates=[n for n in range(max(left+3,orig-2),
                    min(right-3,orig+2)+1)]
        if not candidates:continue
        choice=max(candidates,key=lambda n:(
                   evidence(n)-.22*abs(n-orig),-abs(n-orig)))
        if evidence(choice)-.22*abs(choice-orig)>evidence(orig)+.75:
            bounds[j]=choice

    result=[];cursor=0
    for j,original in enumerate(phrases):
        end=bounds[j]
        if end<=cursor:raise ValueError("Frases armonizadas no crecientes")
        if end>=2 and roots[end-2]==dominant and roots[end-1]==tonic:
            goal="resolucion_dominante_tonica"
        elif roots[end-1]==dominant:
            goal="semicadencia_posible"
        elif roots[end-1]==tonic:
            goal="reposo_tonico"
        else:
            goal=original.goal
        result.append(Phrase(cursor,end,goal,original.breathing,
                             original.peak,original.intensity))
        cursor=end
    if cursor!=total:raise AssertionError("Estructura alterada")
    return tuple(result)


def phrase_at(phrases, position_bars):
    if not phrases:raise ValueError("Falta plan de frase")
    for phrase in phrases:
        if position_bars < phrase.end_bar:
            return phrase
    return phrases[-1]


def phrase_energy(phrases, position_bars):
    """Curva contextual continua en cada frase, sin onda 8/4 en bucle."""
    phrase=phrase_at(phrases,position_bars)
    x=max(0.,min(1.,(position_bars-phrase.start_bar)/phrase.length))
    # Ascenso al clímax y resolución cadencial: contorno no periódico.
    peak=phrase.peak
    if x<peak:
        contour=(x/max(.01,peak))**.85
    else:
        contour=max(0.,(1-x)/max(.01,1-peak))**.62
    return max(.12,min(1.15,phrase.intensity*(.54+.46*contour)))


def melody_should_breathe(phrases, position_bars):
    """Decide silencios por cierre de frase (y no por módulo 8)."""
    phrase=phrase_at(phrases,position_bars)
    if phrase.length<2:return False
    return position_bars >= phrase.end_bar-phrase.breathing


def arpeggio_order(count, variant="up_down"):
    if count<2:raise ValueError("Arpegio requiere >=2 notas")
    if variant=="up":return tuple(range(count))
    if variant=="down":return tuple(reversed(range(count)))
    if variant=="alberti":
        return (0,count-1,1,count-1) if count>=3 else (0,1,0,1)
    if variant=="broken":
        return tuple(list(range(0,count,2))+list(range(1,count,2)))
    if variant=="up_down":
        return tuple(list(range(count))+list(range(count-2,0,-1)))
    raise ValueError("Patrón de arpegio desconocido")


def label_voicing(token:int, key:int, minor:bool, previous=(),
                  section="Estrofa", bar=0, seed=0,
                  low=48,high=78):
    """Capa tonal sobre 24 etiquetas heredadas (raíz+modo) del modelo.

    No inventa una predicción neuronal de acordes extendidos: elige
    extensión/inversión mediante conocimiento simbólico verificable.
    """
    root=(int(key)+int(token)//2)%12
    label_minor=bool(int(token)%2)
    scale="harmonic_minor" if minor else "major"
    matching=[chord_on_degree(key,scale,d,5) for d in range(7)]
    known=next((c for c in matching if c.root==root and
                (c.quality=="menor")==label_minor and
                c.quality in ("mayor","menor")),None)
    rng=random.Random(seed+bar*233+token*17)
    active=section in ("Estribillo","Variación","Puente")
    if known and active and rng.random()<(.67 if previous else .50):
        extended=chord_on_degree(key,scale,known.degree,7)
    elif known:
        extended=known
    else:
        intervals=(0,3,7) if label_minor else (0,4,7)
        pitches=tuple((root+i)%12 for i in intervals)
        extended=ChordTheory(int(key)%12,scale,-1,root,pitches,
                         "menor" if label_minor else "mayor","m" if label_minor else "",
                         "?","indeterminado",5)
    # La inversión aparece por conducción de voces: escoger el enlace
    # menos brusco en lugar de invertir cada cuarto compás por plantilla.
    voice=realize_voicing(extended,previous,low,high,62)
    return voice,extended
