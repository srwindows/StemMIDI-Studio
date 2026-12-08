"""Local review, explicit promotion and rollback for neural music models.

A candidate is NEVER promoted automatically. The only activation path
requires an explicit user's approval. No raw MIDI, paths to dataset or
audio are copied into this registry.
"""
from __future__ import annotations
from datetime import datetime,timezone
import hashlib,json,os
from pathlib import Path
import tempfile
from neural_music_model import active_model_dir,NeuralMusicModel

POINTER="approved_model.json"
def _hash(path):
    sha=hashlib.sha256()
    with open(path,"rb") as file:
        for chunk in iter(lambda:file.read(256*1024),b""):
            sha.update(chunk)
    return sha.hexdigest()

def _dir():
    root=active_model_dir()
    root.mkdir(parents=True,exist_ok=True)
    if root.is_symlink():raise ValueError("Almacén de modelos no seguro")
    return root

def _write_atomic(file,object):
    file=Path(file)
    fd,work=tempfile.mkstemp(prefix=".registry_",dir=file.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as stream:
            json.dump(object,stream,ensure_ascii=False,indent=2)
            stream.flush();os.fsync(stream.fileno())
        os.replace(work,file)
    finally:Path(work).unlink(missing_ok=True)

def _safe_model(name):
    root=_dir()
    if (not isinstance(name,str) or not name.startswith("candidate_neural_music_")
        or not name.endswith(".npz") or Path(name).name!=name):
        raise ValueError("Identificador de modelo inválido")
    file=root/name
    if file.is_symlink() or not file.is_file():
        raise FileNotFoundError("No existe modelo aprobado")
    if file.stat().st_size>25_000_000:
        raise ValueError("Modelo supera límite permitido")
    NeuralMusicModel(file)
    return file

def candidates():
    root=_dir()
    return [str(p.name) for p in sorted(
        root.glob("candidate_neural_music_*.npz"),
        key=lambda f:f.stat().st_mtime,reverse=True)
        if p.is_file() and not p.is_symlink()]

def read_pointer():
    path=_dir()/POINTER
    if not path.exists():
        return {"approved":None,"history":[]}
    if path.is_symlink() or path.stat().st_size>100_000:
        raise ValueError("Registro de modelos corrupto")
    data=json.loads(path.read_text("utf8"))
    if not isinstance(data,dict):raise ValueError("Registro inválido")
    if not isinstance(data.get("history",[]),list):
        raise ValueError("Historial inválido")
    return data

def get_approved():
    record=read_pointer()
    active=record.get("approved")
    if not active:return None
    model=_safe_model(active["filename"])
    if _hash(model)!=active["sha256"]:
        raise ValueError("Firma SHA-256 del modelo aprobado incorrecta")
    return model

def _test_report(model):
    path=model.with_suffix(".json")
    if not path.is_file() or path.stat().st_size>100_000:
        raise ValueError("Falta evaluación independiente")
    rep=json.loads(path.read_text("utf8"))
    if rep.get("holdout_integrity") is not True:
        raise ValueError("Partición de prueba no independiente")
    for role in ("chord","melody","bass"):
        row=rep.get("metrics",{}).get(role,{})
        if row.get("evaluated_tokens",0)<400:
            raise ValueError("Muestra de test insuficiente: "+role)
        if row.get("improvement_over_unigram_percent",0)<=0:
            raise ValueError("Sin mejora demostrada para "+role)
        if row.get("regression_vs_approved_percent",0)>2:
            raise ValueError("Regresión excesiva en "+role)
    if rep.get("automatic_promotion") is not False:
        raise ValueError("Modelo incompatible con la política Review")
    return rep

def promote(name,*,approved_by_user=False):
    if approved_by_user is not True:
        raise PermissionError(
            "Activación requiere aprobación manual expresa")
    file=_safe_model(name)
    _test_report(file)
    current=read_pointer()
    previous=current.get("approved")
    if previous and previous["filename"]==file.name:
        return file
    changes=list(current.get("history",[]))
    if previous:
        _safe_model(previous["filename"])
        changes.append(previous)
    next_record={
       "approved":{"filename":file.name,"sha256":_hash(file),
         "approved_at":datetime.now(timezone.utc).isoformat()},
       "history":changes[-5:],
       "auto_promote":False
    }
    _write_atomic(_dir()/POINTER,next_record)
    return file

def rollback(*,approved_by_user=False):
    if approved_by_user is not True:
        raise PermissionError("Rollback requiere solicitud expresa")
    state=read_pointer()
    history=list(state.get("history",[]))
    if not history:raise ValueError("No hay versiones anteriores aprobadas")
    previous=history.pop()
    file=_safe_model(previous["filename"])
    if _hash(file)!=previous["sha256"]:
        raise ValueError("La versión anterior no pasa SHA-256")
    _write_atomic(_dir()/POINTER,{
       "approved":previous,"history":history,"auto_promote":False})
    return file
