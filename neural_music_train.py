#!/usr/bin/env python3
"""Offline training: valid-only local MIDI, three neural heads, file-level holdout.

No raw MIDI files or filenames will be copied into the output model.
Review is mandatory; automatic model promotion remains forbidden.
"""
from __future__ import annotations
from collections import Counter
from datetime import datetime,timezone
import argparse,hashlib,json,os,random,sys,time
from pathlib import Path
import numpy as np
from neural_music_data import collect_files,parse_midi,examples_for_song,fingerprint
from neural_music_model import (
    train_head,evaluate,unigram_baseline,save_candidate,candidate_path)

def train(*,folders,max_files=1500,epochs=5,seed=1729,
          out=None):
    filenames=collect_files(folders,max_files,seed)
    print("FILES_AVAILABLE",len(filenames),flush=True)
    counts=Counter()
    seen=set()
    split_data={
        role:{p:{"x":[],"y":[]} for p in ("train","validation","test")}
        for role in ("chord","melody","bass")}
    fp_per_split={p:[] for p in ("train","validation","test")}
    chrono=time.monotonic()
    for index,filename in enumerate(filenames):
        try:
            digest=fingerprint(filename)
            if digest in seen:
                counts["duplicate"]+=1;continue
            seen.add(digest)
            song=parse_midi(filename)
            if song is None:
                counts["unsupported"]+=1;continue
            # Entire song always belongs to only one split.
            bucket=int(digest[:8],16)%100
            split=("train" if bucket<80 else
                   "validation" if bucket<90 else "test")
            examples=examples_for_song(song)
            if len(examples["chord"][1])<5:
                counts["insufficient_harmony"]+=1;continue
            for role,(features,target) in examples.items():
                split_data[role][split]["x"].extend(features)
                split_data[role][split]["y"].extend(target)
            counts["accepted"]+=1
            counts[split]+=1
            counts["total_bars"]+=song.bars
            fp_per_split[split].append(digest)
        except (OSError,ValueError,EOFError,TypeError,IndexError,
                ZeroDivisionError,OverflowError) as error:
            counts["parse_error"]+=1
        if (index+1)%125==0:
            print("PARSED",index+1,"ACCEPTED",counts["accepted"],
                  "BAR",counts["total_bars"],
                  "SECONDS",round(time.monotonic()-chrono,1),flush=True)
    models={}
    results={}
    training_curves={}
    # If the user manually approved an earlier model, start the next
    # training round from its weights and audit regression on new holdout.
    from neural_music_registry import get_approved
    approved_path=get_approved()
    approved_model=None
    if approved_path is not None:
        from neural_music_model import NeuralMusicModel
        approved_model=NeuralMusicModel(approved_path)
    if min(counts["validation"],counts["test"])<12:
        raise RuntimeError("Not enough independent held-out MIDI files")
    for role in ("chord","melody","bass"):
        rows=split_data[role]
        tr=rows["train"];va=rows["validation"];te=rows["test"]
        if len(tr["y"])<5000 or len(va["y"])<400 or len(te["y"])<400:
            raise RuntimeError(f"Insufficient data for role {role}")
        t=time.monotonic()
        print("TRAIN_ROLE",role,
              "train",len(tr["y"]),
              "val",len(va["y"]),
              "test",len(te["y"]),flush=True)
        params,history=train_head(tr["x"],tr["y"],va["x"],va["y"],
            role=role,seed=seed+len(models),epochs=epochs,
            initial_params=(approved_model.params[role]
                            if approved_model is not None else None))
        metrics=evaluate(params,te["x"],te["y"])
        if approved_model is not None:
            previous=evaluate(approved_model.params[role],
                              te["x"],te["y"])
            metrics["previous_approved_cross_entropy"]=previous[
                "cross_entropy"]
            metrics["regression_vs_approved_percent"]=round(
                100*(metrics["cross_entropy"]/
                     previous["cross_entropy"]-1),3)
        baseline=unigram_baseline(tr["y"],te["y"],
                                 24 if role=="chord" else 13)
        metrics["unigram_baseline"]=baseline
        metrics["improvement_over_unigram_percent"]=round(
           100*(1-metrics["cross_entropy"]/baseline["cross_entropy"]),2)
        metrics["seconds"]=round(time.monotonic()-t,1)
        results[role]=metrics
        training_curves[role]=history
        models[role]=params
        print("TEST_ROLE",role,json.dumps(metrics),flush=True)
    report={
        "model_family":"StemMIDI symbolic conditional neural music v1",
        "backend":"NumPy / 2-layer trained MLP / 3 token heads",
        "status":"candidate_requires_review",
        "automatic_promotion":False,
        "source_policy":"local_only_no_midi_redistribution",
        "created_at":datetime.now(timezone.utc).isoformat(),
        "data_groups":{"train_files":counts["train"],
                      "validation_files":counts["validation"],
                      "test_files":counts["test"],
                      "unique_valid_midi":counts["accepted"],
                      "duplicate_identical":counts["duplicate"],
                      "unsupported":counts["unsupported"],
                      "parse_errors":counts["parse_error"],
                      "bars":counts["total_bars"]},
        "trained_from_previous_approved":bool(approved_model is not None),
        "holdout_integrity":bool(
            not set(fp_per_split["train"])&set(fp_per_split["test"]) and
            not set(fp_per_split["train"])&set(fp_per_split["validation"]) and
            not set(fp_per_split["test"])&set(fp_per_split["validation"])),
        "metrics":results,
        "learning_curves":training_curves,
        "limitations":[
           "MIDI symbolic models, no audio waveform generation or singing",
           "Song sections inferred heuristically, not labeled",
           "Training corpus may lack verified genre labels",
           "Chord labels inferred from chroma, not ground-truth annotations",
           "Not proof of professional-quality full-song composition"
        ]
    }
    target=Path(out or candidate_path())
    save_candidate(target,models,report)
    print("CANDIDATE_SAVED",target,
          "MODEL_BYTES",target.stat().st_size,
          "RUNTIME_SECONDS",round(time.monotonic()-chrono,1),flush=True)
    return report

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--folder",action="append",required=True)
    ap.add_argument("--max-files",type=int,default=1600)
    ap.add_argument("--epochs",type=int,default=5)
    ap.add_argument("--output")
    args=ap.parse_args()
    train(folders=args.folder,max_files=args.max_files,epochs=args.epochs,
          out=args.output)
