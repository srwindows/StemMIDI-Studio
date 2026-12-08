"""Estimaciones musicales locales de stems. No confundir con metadatos verificados.

Se ejecuta en un proceso externo para no bloquear la GUI. Las métricas
inciertas se devuelven como None; ninguna cifra se inventa.
"""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

PITCHES = ("Do", "Do♯", "Re", "Mi♭", "Mi", "Fa",
           "Fa♯", "Sol", "La♭", "La", "Si♭", "Si")
MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]


def detect(path: Path, ffmpeg: str):
    import numpy as np
    import librosa
    import soundfile as sf
    result={"path":str(path),"tonality":None,"chords":None,
            "bpm":None,"meter":None,"duration":None,
            "note":"Análisis estimativo de audio; compás no garantizado"}
    info=sf.info(str(path))
    result["duration"]=round(float(info.duration),3)
    if not info.duration or info.duration<0.20:
        result["note"]="Archivo demasiado corto para análisis"
        return result
    sr=11025
    cmd=[ffmpeg,"-nostdin","-hide_banner","-loglevel","error",
         "-i",str(path),"-t","180","-vn","-ac","1",
         "-ar",str(sr),"-f","f32le","pipe:1"]
    pcm=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                       check=True,timeout=130).stdout
    y=np.frombuffer(pcm,dtype="<f4")
    if y.size < sr or float(np.sqrt(np.mean(y.astype(np.float64)**2)))<0.004:
        result["note"]="Sin señal suficiente para un análisis musical fiable"
        return result
    y=y.astype(np.float32,copy=False)
    hop=512
    # Chroma/CQT estimada: una guitarra sola no siempre define la tonalidad.
    chroma=librosa.feature.chroma_stft(y=y,sr=sr,
                   n_fft=2048,hop_length=hop,tuning=None)
    score=np.mean(chroma,axis=1).astype(float)
    if np.sum(score)>1e-8 and result["duration"]>=8:
        score=score/(np.linalg.norm(score)+1e-9)
        ranking=[]
        for is_minor,profile in [(False,MAJOR),(True,MINOR)]:
            for root in range(12):
                tpl=np.roll(np.array(profile,dtype=float),root)
                similarity=float(np.corrcoef(score,tpl)[0,1])
                ranking.append((similarity,root,is_minor))
        ranking.sort(reverse=True)
        best,second=ranking[0],ranking[1]
        if best[0]>.60 and best[0]-second[0]>.045:
            result["tonality"]=PITCHES[best[1]]+(" menor" if best[2] else " mayor")
    # Número de acordes distintos (estimación por tríadas claramente dominantes).
    if result["duration"]>=10:
        templates=[]
        for root in range(12):
            for minor in (False,True):
                t=np.zeros(12,dtype=float)
                t[[root,(root+(3 if minor else 4))%12,(root+7)%12]]=1.
                templates.append((t/(np.linalg.norm(t)+1e-9),root,minor))
        spectra=np.maximum(chroma,0)
        step=max(1,round(0.55*sr/hop))
        sequence=[]
        for i in range(0,spectra.shape[1],step):
            vec=np.mean(spectra[:,i:i+step],axis=1)
            norm=np.linalg.norm(vec)
            if norm<0.15:continue
            vec=vec/norm
            ranks=sorted(((float(np.dot(vec,t)),root,minor)
                         for t,root,minor in templates),reverse=True)
            if ranks[0][0]<.72 or ranks[0][0]-ranks[1][0]<.07:continue
            sequence.append((ranks[0][1],ranks[0][2]))
        # Dos medias-segundos consecutivos para validar cambios.
        confirmed=set()
        for i in range(1,len(sequence)):
            if sequence[i]==sequence[i-1]:
                confirmed.add(sequence[i])
        if confirmed:
            result["chords"]=len(confirmed)
    # Tempo inferido de transitorios; si no hay ritmo suficiente dejar en blanco.
    if result["duration"]>=16:
        onset=librosa.onset.onset_strength(y=y,sr=sr,hop_length=hop)
        tempo,beats=librosa.beat.beat_track(onset_envelope=onset,
                                            sr=sr,hop_length=hop,trim=True)
        bp=float(np.asarray(tempo).ravel()[0]) if np.size(tempo) else 0
        if len(beats)>=12:
            seconds=librosa.frames_to_time(beats,sr=sr,hop_length=hop)
            gaps=np.diff(seconds)
            variability=float(np.std(gaps)/(np.mean(gaps)+1e-9))
            if 45<=bp<=230 and variability<.26:
                result["bpm"]=round(bp,1)
                # La métrica es menos fiable que el tempo. Dar candidato solo
                # cuando un acento de compás se repite en múltiples barras.
                if len(beats)>=32:
                    powers=onset[np.minimum(beats,len(onset)-1)]
                    candidates=[]
                    for n in (3,4,6):
                        if len(powers)<n*7:continue
                        groups=[]
                        for offset in range(n):
                            bars=[powers[i:i+n] for i in range(offset,len(powers)-n+1,n)]
                            if len(bars)<6:continue
                            vals=np.stack(bars)
                            profile=np.mean(vals,axis=0)
                            prominence=(float(profile.max()-profile.mean())/
                                        (float(profile.mean())+1e-8))
                            consistency=float(np.mean(np.argmax(vals,axis=1)==
                                                       np.argmax(profile)))
                            groups.append(prominence*consistency)
                        if groups:candidates.append((max(groups),n))
                    candidates.sort(reverse=True)
                    if (len(candidates)>=2 and candidates[0][0]>.37
                        and candidates[0][0]>candidates[1][0]*1.30):
                        n=candidates[0][1]
                        result["meter"]={3:"3/4?",4:"4/4?",6:"6/8?"}[n]
    return result


def main():
    args=argparse.ArgumentParser()
    args.add_argument("path")
    args.add_argument("--ffmpeg",default="ffmpeg")
    options=args.parse_args()
    try:
        data=detect(Path(options.path).resolve(),options.ffmpeg)
        print(json.dumps(data,ensure_ascii=False),flush=True)
    except Exception as exc:
        print(json.dumps({"path":str(Path(options.path).resolve()),
                          "tonality":None,"chords":None,"bpm":None,"meter":None,
                          "duration":None,"note":str(exc)[:150]},
                         ensure_ascii=False),flush=True)


if __name__=="__main__":
    main()
