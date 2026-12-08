"""Puente explícito entre estilos del dataset de batería y estilos musicales.

No altera la estructura armónica, tonalidad o instrumentos seleccionados.
Escoge solo perfiles existentes, no crea estilos inexistentes.
"""
from __future__ import annotations
import unicodedata

def _lower(name):
    return "".join(x for x in
        unicodedata.normalize("NFKD",str(name)).casefold()
        if not unicodedata.combining(x))

GENRE_CODES=[
    ("flamenco","flamenco"),("rumba","flamenco"),
    ("reggaeton","reggaeton"),("regueton","reggaeton"),
    ("hip hop","hiphop"),("hiphop","hiphop"),
    ("trap","trap"),("funk","funk"),("disco","disco"),
    ("bossa","bossa"),("samba","samba"),("salsa","salsa"),
    ("cumbia","cumbia"),("merengue","merengue"),
    ("bachata","bachata"),("latin","salsa"),
    ("jazz","swing"),("swing","swing"),("blues","blues"),
    ("metal","rock16"),("punk","rock8"),("rock","rock8"),
    ("ballad","ballad"),("balada","ballad"),
    ("pop","pop"),("house","house"),("techno","techno"),
    ("electro","house"),("dance","house"),
    ("country","country"),("reggae","reggae"),
    ("afro","afrobeat"),("tango","tango"),("bolero","ballad"),
]

def matching_code(genre,groups):
    name=_lower(genre)
    # grouped_style_names stores real public codes such as
    # 'motor:Rock clásico', not raw internal PATTERNS keys like 'rock8'.
    catalog=[(group,str(title),str(code)) for group,items in groups.items()
             for code,title in items if code and title]
    # Exact substyle label first, then musical family mapped to existing
    # profile. No fabricated genre score or audio classifier.
    exact=next((code for group,title,code in catalog
                if _lower(title)==name),None)
    if exact:return exact
    mapping={
      "rock8":"rock clásico", "rock16":"rock 16 beat",
      "pop":"pop clásico", "ballad":"balada",
      "swing":"jazz swing", "afrobeat":"afrobeat",
      "hiphop":"hip hop", "reggaeton":"reguetón",
      "house":"house", "flamenco":"flamenco pop",
    }
    for fragment,target in GENRE_CODES:
        if fragment in name:
            looking=mapping.get(target,target)
            match=next((code for _group,label,code in catalog
                        if looking in _lower(label)),None)
            if match:return match
    # If genre is namespaced ("Rock · Alternativo"), partial match.
    partial=next((code for group,title,code in catalog
                  if name and (name in _lower(title)
                               or _lower(title) in name)),None)
    return partial

def apply_shared_style(tab,genre):
    tools=tab.tools
    code=matching_code(genre,tools._style_groups)
    if code is None:return None
    for family,entries in tools._style_groups.items():
        if any(value==code for value,title in entries):
            index=tools.style_group.findData(family)
            if index>=0:tools.style_group.setCurrentIndex(index)
            idx=tools.rhythm_style.findData(code)
            if idx>=0:tools.rhythm_style.setCurrentIndex(idx)
            if hasattr(tab,"chord_style_group"):
                group_index=tab.chord_style_group.findData(family)
                if group_index>=0:
                    tab.chord_style_group.setCurrentIndex(group_index)
                idx=tab.chord_rhythm_style.findData(code)
                if idx>=0:tab.chord_rhythm_style.setCurrentIndex(idx)
            return code
    return None
