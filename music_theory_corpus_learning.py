"""Aprendizaje estadístico de métrica y respiración en OpenScore Lieder CC0.

El entrenamiento usa SOLO estadísticas agregadas, no retiene letras,
identidades, notas musicales completas, archivos MIDI ni partituras.
Separa obras completas antes de calcular train/validation.
"""
from __future__ import annotations
from collections import Counter
from hashlib import md5,sha256
import argparse
import json
import math
import os
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET
import zipfile

EXPECTED_RELEASE_MD5="5c48db6f4ac09e99843a4e24bedbfafe"
ZENODO="https://doi.org/10.5281/zenodo.15450144"


def _measure_meter(root):
    staff=root.find("Score/Staff")
    if staff is None:return "desconocido"
    values=[]
    for measure in staff.findall("Measure"):
        time=measure.find(".//TimeSig")
        if time is None:continue
        try:
            n=int(time.findtext("sigN","4"))
            d=int(time.findtext("sigD","4"))
            if 1<=n<=32 and d in (1,2,4,8,16,32):
                values.append(f"{n}/{d}")
        except ValueError:pass
    return values[-1] if values else "4/4 (presunto)"


def _legato_gaps(notes,bars):
    """Silencios de la voz: intervalos sin ninguna nota activa."""
    if not notes:return []
    events=sorted((int(a),int(b)) for a,b,_,_ in notes if b>a)
    gaps=[];covered=0
    for start,end in events:
        if start>covered:
            gaps.append((covered,start))
        covered=max(covered,end)
    end_of_piece=bars[-1][0]+bars[-1][1] if bars else covered
    if end_of_piece>covered:gaps.append((covered,end_of_piece))
    return gaps


def _summarize_score(melody,harmony,bars):
    gaps=_legato_gaps(melody,bars)
    beat=480
    meaningful=[(a,b) for a,b in gaps if b-a>=beat*.75]
    rests=[min(8.,round((b-a)/beat,2)) for a,b in meaningful]
    # Medir pausas en contexto de compás para no confundir silencio
    # de articulación con el descanso previo a una frase nueva.
    near_cadences=0
    for start,end in meaningful:
        following=next((idx for idx,(pos,size) in enumerate(bars)
                        if pos<=end<pos+size),None)
        if following is None:continue
        left,width=bars[following]
        fraction=(end-left)/max(1,width)
        if fraction<.20:near_cadences+=1
    intervals=[]
    unique_onsets=sorted(set(a for a,b,p,v in melody))
    for (a,b,p,v),(c,d,q,w) in zip(melody,melody[1:]):
        if c>a and c-a<=1920:
            intervals.append(max(-24,min(24,int(q)-int(p))))
    return {"notes_melody":len(melody),
            "notes_harmony":len(harmony),
            "bars":len(bars),
            "breaths":rests,
            "cadential_rest_candidates":near_cadences,
            "melodic_interval_histogram":Counter(intervals),
            "long_rests":len(meaningful),
            "total_rests":len(gaps)}


def learn_archive(archive,output,max_scores=0):
    from composition_corpus_training import parse_score
    path=Path(archive)
    h=md5()
    with path.open("rb") as f:
        while chunk:=f.read(1024*1024):h.update(chunk)
    digest=h.hexdigest()
    if digest!=EXPECTED_RELEASE_MD5:
        raise ValueError("La versión CC0 no coincide con Zenodo: "+digest)
    meters=Counter();train_meters=Counter();val_meters=Counter()
    breaths=Counter();intervals=Counter()
    validation_breaths=Counter();validation_intervals=Counter()
    stats=Counter()
    total=0;ok=0;errors=Counter()
    limit=int(max_scores)
    with zipfile.ZipFile(path) as archive_data:
        files=sorted((x for x in archive_data.infolist()
                   if x.filename.endswith(".mscx") and
                   "/scores/" in x.filename and
                   x.file_size<=5_000_000),
                  key=lambda x:x.filename)
        if limit:files=files[:limit]
        with tempfile.TemporaryDirectory(prefix="stemmidi_openscore_") as tmp:
            temp=Path(tmp)/"source_score.mscx"
            for entry in files:
                total+=1
                try:
                    raw=archive_data.read(entry)
                    # Directorio y contenido XML solo para parsear en RAM
                    # y en un temporal eliminado automáticamente.
                    temp.write_bytes(raw)
                    melody,harmony,tonic,mode,bars=parse_score(temp)
                    xml=ET.fromstring(raw)
                    meter=_measure_meter(xml)
                    summary=_summarize_score(melody,harmony,bars)
                    if not summary["notes_melody"] or not bars:
                        raise ValueError("Partitura sin voz melódica")
                except (ValueError,OSError,ET.ParseError,KeyError,IndexError) as e:
                    errors[type(e).__name__]+=1
                    continue
                ok+=1
                split="validation" if int.from_bytes(
                        sha256(raw).digest()[:4],"big")%10==0 else "train"
                meters[meter]+=1
                if split=="train":
                    train_meters[meter]+=1
                    stats["train"]+=1
                    stats["notes_melody"]+=summary["notes_melody"]
                    stats["notes_harmony"]+=summary["notes_harmony"]
                    stats["long_rests"]+=summary["long_rests"]
                    stats["total_rests"]+=summary["total_rests"]
                    stats["cadential_rest_candidates"]+=summary[
                            "cadential_rest_candidates"]
                    for r in summary["breaths"]:
                        breaths[f"{round(r*2)/2:g}"]+=1
                    intervals.update(summary["melodic_interval_histogram"])
                else:
                    val_meters[meter]+=1
                    stats["validation"]+=1
                    for r in summary["breaths"]:
                        validation_breaths[f"{round(r*2)/2:g}"]+=1
                    validation_intervals.update(
                            summary["melodic_interval_histogram"])
                if ok%100==0:
                    print("PROCESADAS",ok,"DE",total,flush=True)
    if ok<20 or stats["train"]<15 or stats["validation"]<1:
        raise ValueError("Corpus insuficiente para aprender estadística")
    def js_distance(train,test):
        """Jensen–Shannon divergence en bits; 0 = distribuciones iguales."""
        keys=set(train)|set(test)
        if not keys or not sum(train.values()) or not sum(test.values()):
            return None
        # Emparejar probabilidades en un soporte idéntico por obra,
        # regularizando probabilidades cero sin modificar los conteos.
        eps=1e-9
        n=sum(train.values())+eps*len(keys)
        m=sum(test.values())+eps*len(keys)
        result=0.
        for k in keys:
            p=(train.get(k,0)+eps)/n
            q=(test.get(k,0)+eps)/m
            center=(p+q)/2
            result+=.5*(p*math.log2(p/center)+q*math.log2(q/center))
        return round(result,6)

    model={
      "schema":"stemmidi_music_theory_corpus_priors_v1",
      "provenance":{
        "name":"OpenScore Lieder v3.0.0",
        "archive_md5":digest,"license":"CC0-1.0",
        "source":ZENODO,
        "scope":"estadísticas de escritura notada, NO interpretación humana"
      },
      "counts":{"scores_archived":len(files),
                "scores_parsed":ok,"train":stats["train"],
                "validation":stats["validation"],
                "parse_exceptions":dict(errors)},
      "meter_histogram":dict(meters.most_common()),
      "train_meter_histogram":dict(train_meters.most_common()),
      "validation_meter_histogram":dict(val_meters.most_common()),
      "melodic_rest_beats_histogram":dict(breaths.most_common()),
      "melodic_interval_histogram":{str(k):v for k,v in
                                  intervals.most_common()},
      "validation_metrics":{
        "rest_histogram_js_divergence_bits":
              js_distance(breaths,validation_breaths),
        "interval_histogram_js_divergence_bits":
              js_distance(intervals,validation_intervals),
        "validation_rests_ge_0_75_beats":sum(validation_breaths.values()),
        "validation_intervals":sum(validation_intervals.values()),
        "interpretation":"Diversidad estadística train/validation, no prueba de calidad artística"
      },
      "train_statistics":{
          "notes_melody":stats["notes_melody"],
          "notes_accompaniment":stats["notes_harmony"],
          "rests_ge_0_75_beats":stats["long_rests"],
          "rest_candidate_at_barline":stats["cadential_rest_candidates"],
          "total_rests":stats["total_rests"]},
      "limitations":[
         "En partituras notadas no hay microtiming ni dinámica interpretativa real",
         "Es un corpus de lieder; no representa por sí solo rock, jazz ni flamenco",
         "La identificación de descansos no demuestra frase o cadencia auténtica",
         "No contiene etiquetas fiables de estribillo, puente ni emoción",
         "La IA neuronal aprobada NO se reentrena en esta operación"
      ]
    }
    out=Path(output)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(model,ensure_ascii=False,indent=2)+"\n")
    return model


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("archive",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--max-scores",type=int,default=0)
    args=parser.parse_args()
    model=learn_archive(args.archive,args.output,max_scores=args.max_scores)
    print("TRAIN_COMPLETED",model["counts"],flush=True)
    print("METERS",model["meter_histogram"],flush=True)
