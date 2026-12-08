"""Last accepted directory per operation, persisted in the active workspace."""
import json,os,re,tempfile,unicodedata
from pathlib import Path
from studio_paths import workspace_root

def store_path():
    return workspace_root(__file__)/"ultimas_rutas_finder.json"

def _read():
    try:
        data=json.loads(store_path().read_text(encoding="utf-8"))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError,TypeError):return {}

def normalized(value):
    return "".join(c for c in unicodedata.normalize("NFKD",str(value or "").casefold()) if not unicodedata.combining(c))

def key(caption,filters,kind):
    title=normalized(caption);mask=normalized(filters)
    mode="open" if kind in ("open","multi") else kind
    extensions=set(re.findall(r"\*\.([a-z0-9.]+)",mask))
    if mode=="dir":
        category="project" if "proyecto" in title else re.sub(r"[^a-z0-9]+","_",title).strip("_") or "general"
    elif any(x in mask for x in ("*.stemmidi","*.stemstudio.json")) or "abrir proyecto" in title:category="project"
    elif extensions & {"sf2","sf3","dls"} or "soundfont" in title or "banco de sonidos" in title:category="soundfont"
    elif extensions and extensions.issubset({"mid","midi","kar"}):category="midi"
    elif extensions & {"wav","wave","mp3","flac","aiff","aif","m4a","ogg","aac","opus","wma","mp4"}:category="media" if extensions & {"mid","midi","kar"} else "audio"
    elif extensions:category="extensions_"+"_".join(sorted(extensions))
    else:category=re.sub(r"[^a-z0-9]+","_",title).strip("_") or "general"
    return mode+":"+category

def start(caption,filters,kind,default=""):
    data=_read(); entry=data.get(key(caption,filters,kind),{})
    if not isinstance(entry,dict):return str(default)
    folder=entry.get("folder")
    if not folder or not Path(folder).is_dir():return str(default)
    if kind=="save":
        original=Path(str(default or "")).expanduser()
        if original.name and (original.is_file() or (not original.is_dir() and original.suffix)):
            return str(Path(folder)/original.name)
    if kind=="open" and key(caption,filters,kind)=="open:project":
        last=entry.get("file")
        if last and Path(last).is_file() and Path(last).parent==Path(folder):return last
    return folder

def remember(caption,filters,kind,paths):
    if not paths:return
    path=Path(paths[0]).expanduser().absolute()
    folder=path if kind=="dir" else path.parent
    if not folder.is_dir():return
    file=store_path()
    try:
        data=_read()
        data[key(caption,filters,kind)]={"folder":str(folder),"file":str(path) if kind!="dir" else None}
        file.parent.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(prefix=".rutas_",dir=file.parent)
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as stream:
                json.dump(data,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
            os.replace(name,file)
        finally:Path(name).unlink(missing_ok=True)
    except OSError as exc:
        print("StemMIDI: no se pudo guardar la última ruta:",exc,flush=True)
