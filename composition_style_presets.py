"""Presets instrumentales del director, fundamentados en patrones disponibles.

No presenta un alias como una nueva red entrenada: un subestilo
selecciona un patrón simbólico original y una familia REAL de batería.
"""
from __future__ import annotations
from collections import OrderedDict

SONG_GENRES=OrderedDict((
 ("Balada",(
    "Balada romántica","Balada pop","Balada rock","Power ballad",
    "Balada de piano","Balada acústica","Balada lenta")),
 ("Pop",(
    "Pop clásico","Pop rock","Pop moderno","Synth pop",
    "Indie pop","Pop latino","Pop acústico","Pop electrónico")),
 ("Rock",(
    "Rock clásico","Rock suave","Rock 8 beat","Rock 16 beat",
    "Rock alternativo","Hard rock","Heavy metal","Punk rock",
    "Indie rock","Rock and roll")),
 ("Jazz",(
    "Jazz swing","Jazz balada","Jazz fusión","Jazz acústico",
    "Bossa nova")),
 ("Blues",("Blues","Blues shuffle","Blues rock")),
 ("Funk / Soul",("Funk","Soul","R&B","Funky pop","Góspel")),
 ("Hip-Hop / Rap",("Hip hop","Boom bap","Trap","Trap latino","Drill")),
 ("Electrónica",(
    "House","Deep house","Techno","Trance","Disco",
    "Electro dance","EDM","Lo-fi","Chillout","Downtempo")),
 ("Latina",(
    "Salsa","Salsa romántica","Cumbia","Bachata","Merengue",
    "Reguetón","Son cubano","Pop latino","Bolero")),
 ("Flamenco",("Flamenco pop","Rumba flamenca")),
 ("Brasil",("Bossa nova","Samba")),
 ("Country",("Country","Country rock")),
 ("Reggae",("Reggae","Ska")),
 ("Cinemática",(
    "Cinemático ambiental","Cinemático épico",
    "Cinemático intimista","Minimalista")),
 ("Clásica / Orquestal",(
    "Clásica / orquestal","Vals","Vals lento")),
))

# El ritmo base existe ya en el motor clásico. Son nuevas variaciones
# de patrones, NO nuevas grabaciones ni redes entrenadas.
SYMBOLIC_ALIASES={
 "Balada de piano":("Rock y Pop","ballad"),
 "Balada acústica":("Rock y Pop","ballad"),
 "Balada lenta":("Rock y Pop","ballad"),
 "Rock suave":("Rock y Pop","ballad"),
 "Indie rock":("Rock y Pop","rock16"),
 "Pop latino":("Latinos y Caribe","pop"),
 "Pop acústico":("Rock y Pop","pop"),
 "Pop electrónico":("Urbano y Electrónica","house"),
 "Jazz acústico":("Jazz, Blues y Otros","swing"),
 "Blues rock":("Rock y Pop","blues"),
 "Funky pop":("Rock y Pop","funk"),
 "Trance":("Urbano y Electrónica","techno"),
 "Lo-fi":("Urbano y Electrónica","hiphop"),
 "Chillout":("Urbano y Electrónica","ballad"),
 "Cinemático ambiental":("Cinemática y Orquestal","ballad"),
 "Cinemático épico":("Cinemática y Orquestal","rock16"),
 "Cinemático intimista":("Cinemática y Orquestal","ballad"),
 "Minimalista":("Cinemática y Orquestal","ballad"),
 "Clásica / orquestal":("Cinemática y Orquestal","waltz"),
 "Afrobeat acústico":("Jazz, Blues y Otros","afrobeat"),
}

# Familia de batería real disponible en la IA 4/4. No se presume que
# exista un perfil aprendido para cada alias simbólico.
DRUM_FAMILIES={
 "Balada":"Balada","Pop":"Pop","Rock":"Rock","Jazz":"Jazz",
 "Blues":"Blues","Funk / Soul":"Funk","Hip-Hop / Rap":"Hip-Hop",
 "Electrónica":"House","Latina":"Salsa","Flamenco":"Rumba",
 "Brasil":"Bossa Nova","Country":"Country","Reggae":"Reggae",
 "Cinemática":"Balada","Clásica / Orquestal":"Balada"
}
def register_symbolic_aliases(groups):
    """Expandir presets antes de crear el catálogo original."""
    for label,(group,pattern) in SYMBOLIC_ALIASES.items():
        options=groups.setdefault(group,[])
        if not any(title==label for title,_ in options):
            options.append((label,pattern))
    return groups

def genre_for_substyle(substyle):
    for genre,choices in SONG_GENRES.items():
        if substyle in choices:return genre
    return None

def available_song_genres():
    return SONG_GENRES

def drum_style_for(substyle,available):
    """Devuelve nombre de un perfil real y aviso cuando es aproximado."""
    from composition_song_style import _lower
    available=list(available)
    if not available:return "General (aprendido)","Modelos de batería aún no disponibles; instala los paquetes de IA antes de usar batería aprendida."
    if substyle in available:return substyle,None
    genre=genre_for_substyle(substyle)
    preferred=DRUM_FAMILIES.get(genre,"General (aprendido)")
    # Strong substyle choice when a verified matching family is present.
    text=_lower(substyle)
    for title in available:
        if title==substyle or (title.startswith("FANTOM · ") and
                              _lower(title[9:])==text):
            return title,None
    if preferred in available:
        return preferred,(f"Batería: perfil {preferred} "
            f"(aproximación para «{substyle}», no entrenamiento específico).")
    candidate=next((name for name in available
                    if _lower(name).startswith(_lower(preferred))),None)
    if candidate:
        return candidate,(f"Batería: perfil {candidate} "
                f"(aproximación para «{substyle}»).")
    return ("General (aprendido)" if "General (aprendido)" in available
            else available[0]),("Sin modelo específico de batería: "
                                  "perfil aprendido general.")
