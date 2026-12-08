"""Dirección musical simbólica para la generación neuronal de StemMIDI.

Trabaja con eventos MIDI generados, no con grabaciones del usuario.
Las decisiones son dependientes de frases y secciones, no un patrón fijo.
El aprendizaje estadístico sigue en neural_music_model.py.
"""
from __future__ import annotations

import random
from music_theory_knowledge import (
    chord_on_degree, label_voicing, phrase_plan, phrase_at, phrase_energy,
    melody_should_breathe, arpeggio_order,
)


def _token(root, key, is_minor):
    return ((int(root) - int(key)) % 12) * 2 + int(bool(is_minor))


def _functional_tokens(key, minor):
    """Vocabulario tonal para modelos de 24 clases (raíces, mayor/menor).

    La reducción es explícita: no pretende etiquetar como tríadas
    mayores/menores los acordes disminuidos o aumentados.
    """
    mode = "harmonic_minor" if minor else "major"
    out = {}
    for degree in range(7):
        ch = chord_on_degree(key, mode, degree, 5)
        if ch.quality in ("mayor", "menor"):
            out[degree] = _token(ch.root, key, ch.quality == "menor")
    return out


def direct_harmony(predicted, *, key, minor, section, seed, start_bar=0,
                   protected=()):
    """Conserva predicciones útiles y anticipa cadencias de frases.

    protected: compases cuya armonía procede de un MIDI original.
    Las anclas se eligen antes de escribir notas, con visión de la frase.
    """
    out = list(map(int, predicted))
    if not out:
        return out
    protected = set(protected)
    rng = random.Random(int(seed) + 313 * int(start_bar) +
                        sum(map(ord, str(section))) * 37)
    vocab = _functional_tokens(key, minor)
    tonic = vocab[0]
    dominant = vocab[4]
    predominant = vocab.get(1, vocab.get(3, tonic))
    phrases = phrase_plan(len(out), seed + start_bar, section, "harmony")
    allowed = set(vocab.values())
    for b, old in enumerate(out):
        if b in protected:
            continue
        # Los préstamos cromáticos del modelo no se prohíben: se moderan.
        if old not in allowed and rng.random() < .63:
            predecessor = out[b - 1] if b else tonic
            pool = [tonic, vocab.get(3, predominant), predominant,
                    vocab.get(5, tonic), dominant]
            out[b] = min(pool, key=lambda candidate: (
                (candidate == predecessor) * 1.6 +
                abs(candidate // 2 - predecessor // 2) % 6 +
                rng.random() * 4.0
            ))
        if b >= 2 and out[b] == out[b - 1] == out[b - 2]:
            if rng.random() < .8:
                pool = [vocab.get(3, predominant),
                        vocab.get(5, tonic), predominant, dominant]
                out[b] = rng.choice([p for p in pool if p != out[b]] or pool)
    for phrase in phrases:
        finish = phrase.end_bar - 1
        before = finish - 1
        if finish < 0:
            continue
        last = finish == len(out) - 1
        if last:
            end_on_dominant = section in ("Intro", "Puente", "Estrofa")
            target = dominant if end_on_dominant else tonic
        elif "semicadencia" in phrase.goal:
            target = dominant
        elif phrase.goal in ("cadencia", "cierre_previsto",
                             "cadencia_autentica") or (
                              "cadencia" in phrase.goal):
            target = tonic
        else:
            continue
        if finish not in protected:
            out[finish] = target
        if before >= phrase.start_bar and before not in protected:
            # La dominante antecede a la tónica; la predominante prepara V.
            if target == tonic:
                out[before] = dominant
            elif phrase.length >= 3:
                out[before] = predominant
        if target == tonic and phrase.length >= 4:
            pre_before = finish - 2
            if pre_before >= phrase.start_bar and pre_before not in protected:
                if rng.random() < .7:
                    out[pre_before] = predominant
    if section == "Intro" and 0 not in protected:
        out[0] = tonic
    return out


def realize_harmony(chords, *, key, minor, tpb, section, seed, start_bar=0,
                    previous=()):
    """Conducción de voces, inversiones, séptimas y acordes desplegados."""
    rng = random.Random(int(seed) + 391 * int(start_bar) +
                        sum(map(ord, str(section))))
    phrase_map = phrase_plan(len(chords), seed + start_bar,
                             section, "harmony") if chords else ()
    result = []
    prev = tuple(previous or ())
    # Elegir texturas por la forma completa, no a intervalos fijos.
    # La proporción está garantizada incluso en ejecuciones con poca suerte.
    proportion = (.40 if section in ("Intro", "Variación", "Puente")
                  else .27)
    desired = min(len(chords), max(1, round(len(chords) * proportion)))
    eligible = list(range(len(chords)))
    if len(eligible) > 3 and section in ("Salida", "Estribillo"):
        eligible = eligible[:-1]  # Mantener una resolución final clara.
    arp_bars = set(rng.sample(eligible, min(desired, len(eligible))))
    for bar, token in enumerate(chords):
        voicing, theory = label_voicing(
            token, key, bool(minor), prev, section,
            start_bar + bar, seed, low=48, high=79)
        prev = voicing
        energy = phrase_energy(phrase_map, bar + .5)
        root = int(bar * 4 * tpb)
        # Una voz armónica no toca siempre negras ni siempre acordes bloque.
        arpeggiated = len(voicing) >= 3 and bar in arp_bars
        if arpeggiated:
            order = arpeggio_order(len(voicing),
                                  rng.choice(("up", "up_down",
                                              "alberti", "down")))
            pulses = rng.choice((6, 8))
            step = 4. / pulses
            for idx in range(pulses):
                pitch = voicing[order[idx % len(order)]]
                start = root + round(idx * step * tpb)
                duration = max(1, round(step * rng.uniform(.78, 1.25) * tpb))
                result.append(dict(start=start, end=min(root+4*tpb,
                       start+duration), pitch=pitch,
                       velocity=max(35, min(110, round(
                           (65 + rng.uniform(-7, 9)) * (.73+.34*energy)))),
                       channel=0))
        else:
            strokes = (0., 2.) if (section in
                       ("Estribillo", "Puente") and rng.random() < .40) else (0.,)
            for pos in strokes:
                start = root + round(pos * tpb)
                duration = round((1.83 if len(strokes) > 1 else
                                  rng.uniform(3.65, 3.93)) * tpb)
                for voice_num, pitch in enumerate(voicing):
                    result.append(dict(start=start, end=start+duration,
                        pitch=pitch,
                        velocity=max(33, min(110, round(
                            (66 + rng.uniform(-5, 8) - voice_num) * (.73+.34*energy)))),
                        channel=0))
    return result


def shape_role(events, chords, *, role, key, minor, section, seed,
               tpb, start_bar=0, density=.65):
    """Fraseo post-neuronal: silencios con propósito, clímax y resoluciones.

    Preserva las probabilidades aprendidas como punto de partida; la capa
    simbólica no reemplaza el motor por música aleatoria a intervalos fijos.
    """
    if not events or not chords:
        return list(events)
    rng = random.Random(int(seed) + int(start_bar) * 907 +
                        sum(map(ord, section)) * 11 +
                        (0 if role == "melody" else 500))
    phrases = phrase_plan(len(chords), seed + start_bar, section, role)
    result = []
    last_pitch = None
    for n in sorted(events, key=lambda note: (note["start"], note["pitch"])):
        out = dict(n)
        start = max(0, int(n["start"]))
        pos = start / (4. * tpb)
        bar = max(0, min(len(chords)-1, int(pos)))
        phase = phrase_at(phrases, pos)
        in_phrase = (pos - phase.start_bar) / max(1, phase.length)
        beat = (start / tpb) % 4
        if role == "melody":
            if melody_should_breathe(phrases, pos):
                continue
            # Retirar ataques débiles crea motivos y preguntas/respuestas.
            offbeat = abs(beat - round(beat)) > .15
            drop = (.08 if not offbeat else .16) * (1.12-density*.35)
            if section == "Intro":
                drop += .08
            if in_phrase < .12:
                drop *= .4
            if rng.random() < drop:
                continue
        elif role == "bass" and beat >= 3.5 and rng.random() < .22:
            continue
        root = (key + int(chords[bar]) // 2) % 12
        triad = (root, (root + (3 if int(chords[bar]) % 2 else 4)) % 12,
                 (root + 7) % 12)
        strong = abs(beat - round(beat)) < .1 and int(round(beat)) % 2 == 0
        if role == "melody" and strong and rng.random() < .42:
            # En tiempos acentuados preferir notas de acorde; no siempre raíz.
            best = min((p for p in range(59, 89) if p % 12 in triad),
                       key=lambda p: (abs(p-out["pitch"]),
                                      abs(p-(last_pitch or 72))*.25))
            out["pitch"] = best
        elif role == "bass" and (beat < .1 or abs(beat-2.) < .1):
            preferred = root if beat < .1 else (root + 7) % 12
            lo, hi = 35, 60
            out["pitch"] = min((p for p in range(lo, hi)
                                if p % 12 == preferred),
                               key=lambda p: abs(p-(last_pitch or 45)))
        # El salto amplio exige una dirección de recuperación cuando procede.
        if role == "melody" and last_pitch is not None:
            interval = out["pitch"] - last_pitch
            if abs(interval) > 9 and rng.random() < .65:
                choices = [p for p in range(59, 89)
                           if p % 12 in triad and abs(p-last_pitch) <= 7]
                if choices:
                    out["pitch"] = min(choices, key=lambda p:
                                       abs(p-out["pitch"]))
        energy = phrase_energy(phrases, pos)
        accent = 1.08 if strong else .95
        out["velocity"] = max(32, min(125, round(
            int(out["velocity"]) * (.78+.32*energy) * accent *
            rng.uniform(.94, 1.055))))
        if role == "melody":
            # Longitudes expresivas, no todas idénticas.
            duration = max(1, int(out["end"])-int(out["start"]))
            if rng.random() < .29:
                duration = round(duration * rng.choice((.7, 1.4, 1.8)))
            # Evitar finales de nota fuera de la sección.
            out["end"] = min(len(chords)*4*tpb, start + max(1, duration))
            # Anticipaciones y pequeños retrasos: evita ocho ataques
            # invariablemente colocados en las corcheas exactas.
            if not strong and rng.random() < .23:
                move = rng.choice((-tpb//4, -tpb//8, tpb//8, tpb//4))
                shifted = max(bar*4*tpb, min((bar+1)*4*tpb-1,
                            start + move))
                out["start"] = int(shifted)
                out["end"] = min(len(chords)*4*tpb,
                                 int(out["end"]) + shifted - start)
            if out["end"] <= out["start"]:
                continue
        last_pitch = out["pitch"]
        result.append(out)
    # Mantener la melodía audible incluso en una frase muy corta.
    if not result and events:
        result = [dict(events[0])]
    return result
