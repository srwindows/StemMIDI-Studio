"""User-owned MIDI corpus registry: local-only, explicit consent.

"imported" remains pending review; "private" needs separate permission
for on-device training. No source directory is bundled or uploaded.
"""
from __future__ import annotations
from datetime import datetime,timezone
import hashlib,json,os
from pathlib import Path
import tempfile
from neural_music_model import active_model_dir

VALID=("accepted","private","imported")
FILE="training_sources.json"

def _path():
    root=active_model_dir()
    root.mkdir(parents=True,exist_ok=True)
    if root.is_symlink():raise ValueError("Ruta de modelos no confiable")
    return root/FILE

def read():
    file=_path()
    if not file.exists():return []
    if file.is_symlink() or file.stat().st_size>150_000:
        raise ValueError("Registro de fuentes inválido")
    data=json.loads(file.read_text("utf8"))
    if not isinstance(data,list) or len(data)>100:
        raise ValueError("Fuentes no válidas")
    return data

def _save(items):
    file=_path()
    fd,temp=tempfile.mkstemp(prefix=".sources_",dir=file.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as out:
            json.dump(items,out,ensure_ascii=False,indent=2)
            out.flush();os.fsync(out.fileno())
        os.replace(temp,file)
        os.chmod(file,0o600)
    finally:Path(temp).unlink(missing_ok=True)

def register(folder,*,status="imported",consent=False,
             approved_by_user=False):
    if status not in VALID:
        raise ValueError("Origen desconocido")
    path=Path(folder).expanduser()
    if not path.is_dir() or path.is_symlink():
        raise ValueError("Se necesita carpeta MIDI real y accesible")
    path=path.resolve()
    if path in (Path("/"),Path.home(),Path("/Volumes")):
        raise ValueError("Carpeta demasiado amplia")
    if (status=="accepted" or (status=="private" and consent)):
        if approved_by_user is not True:
            raise PermissionError("Autorización explícita obligatoria")
    old=read()
    old=[p for p in old if p.get("path")!=str(path)]
    old.append({
       "path":str(path),"source":status,
       "consent":bool(status=="accepted" or
                      (status=="private" and consent)),
       "reviewed":bool(approved_by_user),
       "added_at":datetime.now(timezone.utc).isoformat(),
       "local_only":True
    })
    _save(old)
    return old[-1]

def review_source(folder,*,accept=False,private=False,consent=False):
    if not accept:
        raise PermissionError("Revisión no aprobada")
    return register(folder,
           status=("private" if private else "accepted"),
           consent=consent,approved_by_user=True)

def forget_source(folder):
    path=str(Path(folder).expanduser().resolve())
    items=[x for x in read() if x.get("path")!=path]
    _save(items)
    return len(items)

def allowed_folders():
    paths=[]
    for source in read():
        if not isinstance(source,dict):continue
        if source.get("source")=="imported":continue
        if not source.get("reviewed") or not source.get("consent"):continue
        if not source.get("local_only"):continue
        path=Path(str(source.get("path","")))
        if (path.is_dir() and not path.is_symlink() and
                path.resolve()==path):
            paths.append(str(path))
    return paths

def dataset_signature(paths):
    """Stable change detection; fingerprint only, never dataset contents."""
    h=hashlib.sha256()
    count=0
    for path in sorted(map(Path,paths)):
        if not path.is_dir() or path.is_symlink():continue
        for base,dirs,names in os.walk(path):
            dirs[:]=[x for x in dirs if not x.startswith(".")]
            for n in sorted(names):
                if not n.lower().endswith((".mid",".midi",".kar")):
                    continue
                entry=Path(base)/n
                try:stat=entry.stat()
                except OSError:continue
                h.update(str(entry.relative_to(path)).encode("utf8",
                         errors="replace"))
                h.update(f":{stat.st_size}:{stat.st_mtime_ns}".encode())
                count+=1
    return {"fingerprint":h.hexdigest(),"midi_files":count}
