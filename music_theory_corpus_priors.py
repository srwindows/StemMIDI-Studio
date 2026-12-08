"""Prior estadístico opcional de pausas en el corpus CC0 OpenScore Lieder.

Sólo aplicable a estilos líricos/clásicos por limitación del corpus.
Nunca equivale a haber entrenado la red neuronal ni a identificar
cadencias reales. Las distribuciones de score son de notación, no audio.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import json
import math
import random
import sys

RESOURCE="music_theory_corpus_priors_v1.json"
LICENCE="CC0-1.0"
TAGS=("clasic","clásic","lied","romantic","romántic",
      "cámara","barroco","classical","lieder")


@lru_cache(maxsize=1)
def load_priors():
    roots=[]
    if getattr(sys,"frozen",False):
        roots.append(Path(getattr(sys,"_MEIPASS",Path(sys.executable).parent)))
    roots.append(Path(__file__).resolve().parent)
    for root in roots:
        file=root/RESOURCE
        if not file.is_file() or file.stat().st_size>120_000:continue
        try:
            obj=json.loads(file.read_text("utf8"))
            if (obj.get("schema")!="stemmidi_music_theory_corpus_priors_v1"
                or obj.get("provenance",{}).get("license")!=LICENCE
                or obj.get("counts",{}).get("train",0)<100
                or obj.get("counts",{}).get("validation",0)<10):
                continue
            return obj
        except (OSError,ValueError,TypeError):
            continue
    return None


def prior_is_applicable(style):
    """No extrapolar música vocal del XIX a jazz, pop, rock, flamenco."""
    if style is None:return False
    label=str(style).strip().lower()
    return any(tag in label for tag in TAGS)


def sample_written_rest_bars(*,seed,style,meter=(4,4),
                             min_beats=.75,max_beats=2.5):
    """Muestrea una longitud de pausa notada y la expresa en compases.

    Evita superar 2.5 negras de silencio por defecto para no transformar
    un compás entero de solo instrumental en un hueco enorme sin intención.
    """
    if not prior_is_applicable(style):return None
    prior=load_priors()
    if prior is None:return None
    beats_per_bar=4*meter[0]/meter[1]
    if not beats_per_bar:return None
    hist=prior.get("melodic_rest_beats_histogram",{})
    values=[];weights=[]
    for label,count in hist.items():
        try:
            beats=float(label);weight=int(count)
        except (ValueError,TypeError):continue
        if not min_beats<=beats<=max_beats or weight<=0:continue
        values.append(beats);weights.append(weight)
    if not values:return None
    beats=random.Random(int(seed)).choices(values,weights=weights,k=1)[0]
    return max(.02,min(.80,beats/beats_per_bar))
