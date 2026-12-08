"""Documento StemMIDI (.stemmidi): puerta de entrada segura al proyecto.

El documento no duplica audio ni MIDI. Vive al lado del manifiesto legacy,
incluye una previsualización PNG REAL obtenida de la sesión de compositor
y abre la carpeta histórica validada. Mover solo .stemmidi sin el resto de
la carpeta produce un error claro; nunca crea una sesión vacía.
"""
from __future__ import annotations
import base64
from datetime import datetime,timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sys
import tempfile

EXTENSION=".stemmidi"
FORMAT="com.srwindows.stemmidi.project-document.v1"
MAX_DOCUMENT_SIZE=3_000_000
MAX_PREVIEW_BYTES=1_500_000

def _inside(root,child):
    root=Path(root).resolve()
    child=Path(child).resolve()
    return child.parent==root and child!=root

def _safe_manifest(path):
    path=Path(path).expanduser()
    if not path.is_file() or path.is_symlink() or path.suffix.lower()!=".json":
        raise ValueError("No se encuentra el manifiesto del proyecto")
    if not path.name.endswith(".stemstudio.json"):
        raise ValueError("El proyecto no tiene el manifiesto StemMIDI esperado")
    if path.parent.is_symlink():
        raise ValueError("No se admiten enlaces de directorio")
    if path.stat().st_size>24*1024*1024:
        raise ValueError("Manifiesto demasiado grande")
    root=path.parent.resolve()
    path=path.resolve()
    if not _inside(root,path):
        raise ValueError("Manifiesto fuera del proyecto")
    data=json.loads(path.read_text("utf8"))
    if (not isinstance(data,dict) or
            data.get("application")!="StemMIDI Studio" or
            not isinstance(data.get("project_name"),str) or
            not isinstance(data.get("project_id"),str) or
            not data.get("project_id")):
        raise ValueError("El manifiesto no corresponde a StemMIDI Studio")
    return path,data

def render_preview(root,info,maximum=(960,600)):
    """PNG limpio basado SOLO en información guardada en disco."""
    from PySide6.QtCore import Qt,QRectF,QBuffer,QIODevice
    from PySide6.QtGui import (QImage,QPainter,QColor,QPen,QBrush,
                              QLinearGradient,QFont,QFontMetrics)
    w,h=maximum
    canvas=QImage(w,h,QImage.Format_ARGB32_Premultiplied)
    canvas.fill(QColor("#061426"))
    painter=QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing)
    gradient=QLinearGradient(0,0,w,h)
    gradient.setColorAt(0,QColor("#06172d"))
    gradient.setColorAt(.75,QColor("#12365c"))
    gradient.setColorAt(1,QColor("#111e43"))
    painter.fillRect(canvas.rect(),gradient)
    painter.setPen(QColor("#e5f9ff"))
    painter.setFont(QFont("Arial",26,QFont.Bold))
    painter.drawText(QRectF(34,22,w-90,50),
                     Qt.AlignVCenter|Qt.AlignLeft,"StemMIDI Studio")
    painter.setPen(QColor("#8ce6f7"))
    painter.setFont(QFont("Arial",22,QFont.Bold))
    title=str(info.get("project_name") or root.name)
    title=QFontMetrics(painter.font()).elidedText(title,Qt.ElideRight,w-80)
    painter.drawText(QRectF(36,80,w-72,45),Qt.AlignVCenter,title)
    session=root/"compositor"/"arreglo.json"
    tracks=[]
    bpm=120.
    if session.is_file() and session.stat().st_size<12*1024*1024:
        try:
            arrangement=json.loads(session.read_text("utf8"))
            if isinstance(arrangement,dict):
                tracks=[t for t in arrangement.get("tracks",[])
                        if isinstance(t,dict)]
                bpm=float(arrangement.get("bpm",120))
        except (OSError,ValueError,TypeError):tracks=[]
    painter.setPen(QColor("#b2d8e8"))
    painter.setFont(QFont("Arial",13))
    info_line=(f"{len(tracks)} pistas de arreglo  ·  {bpm:g} BPM"
               if tracks else "Proyecto guardado · datos de la sesión")
    painter.drawText(38,158,info_line)
    painter.fillRect(QRectF(34,181,w-68,349),QColor("#09172b"))
    maxbeat=max((float(c.get("beat",0))+float(c.get("duration",0))*bpm/60
                 for t in tracks for c in t.get("clips",[])
                 if isinstance(c,dict)),default=32.)
    maxbeat=max(16.,min(maxbeat,2048.))
    grid_left=208
    grid_width=w-260
    for i in range(17):
        x=grid_left+i*grid_width/16
        painter.setPen(QPen(QColor("#1f3d59"),1))
        painter.drawLine(int(x),192,int(x),514)
    if tracks:
        show=tracks[:8]
        row_height=315/max(len(show),1)
        for idx,track in enumerate(show):
            y=199+idx*row_height
            painter.fillRect(QRectF(38,y,w-75,row_height-2),
                             QColor("#11263b" if idx%2==0 else "#173047"))
            title=str(track.get("name") or f"Pista {idx+1}")[:27]
            painter.setPen(QColor("#d4ecf7"))
            painter.setFont(QFont("Arial",12))
            painter.drawText(QRectF(44,y,154,row_height-2),
                             Qt.AlignVCenter,title)
            for clip in list(track.get("clips",[]))[:200]:
                try:
                    beat=float(clip["beat"])
                    duration=float(clip["duration"])*bpm/60
                    if duration<=0 or not math.isfinite(duration):continue
                    x=grid_left+max(0,beat)/maxbeat*grid_width
                    width=min(grid_width,max(3,duration/maxbeat*grid_width))
                    if x+width>grid_left+grid_width:
                        width=max(2,grid_left+grid_width-x)
                    color=QColor(str(track.get("color") or (
                        "#a98bf3" if track.get("type")=="midi"
                        else "#60cbdc")))
                    color.setAlpha(207)
                    painter.setPen(QPen(color.lighter(140),1))
                    painter.setBrush(color)
                    painter.drawRoundedRect(QRectF(x,y+5,width,
                                               max(8,row_height-12)),2,2)
                except (KeyError,ValueError,TypeError,OverflowError):
                    continue
    else:
        labels=[("Grabaciones","grabaciones"),("Stems","stems"),
                ("Piano Roll","piano_roll"),("Resultados","resultados")]
        painter.setFont(QFont("Arial",17,QFont.Bold))
        for idx,(label,folder) in enumerate(labels):
            y=212+idx*70
            child=root/folder
            total=0
            if child.is_dir() and not child.is_symlink():
                try:total=sum(1 for p in child.iterdir() if p.is_file())
                except OSError:pass
            painter.setPen(QColor("#7bdeeb"))
            painter.drawText(QRectF(50,y,680,40),Qt.AlignVCenter,
                             f"{label}   ·   {total} archivos")
    painter.setPen(QColor("#8bc1d7"))
    painter.setFont(QFont("Arial",11))
    painter.drawText(QRectF(36,551,w-70,27),
                     Qt.AlignVCenter,
                     "Vista previa del proyecto guardado · no incluye audio")
    painter.end()
    buffer=QBuffer()
    if not buffer.open(QIODevice.WriteOnly) or not canvas.save(buffer,"PNG"):
        raise OSError("No se pudo generar la vista previa")
    content=bytes(buffer.data())
    buffer.close()
    if len(content)>MAX_PREVIEW_BYTES:
        raise ValueError("Vista previa demasiado grande")
    return content

def create_document(manifest_path,*,set_icon=True):
    path,project=_safe_manifest(manifest_path)
    root=path.parent
    from project_layout import project_folder_name
    name=project_folder_name(project["project_name"])
    target=root/(name+EXTENSION)
    if target.is_symlink():
        raise ValueError("Archivo de proyecto es un enlace")
    if target.exists():
        # No pisar un documento diferente que ocupe ese nombre.
        try:
            existing=json.loads(target.read_text("utf8"))
        except (OSError,UnicodeError,ValueError) as e:
            raise ValueError("Ya existe un documento .stemmidi ajeno") from e
        if (existing.get("format")!=FORMAT or
                existing.get("project_id")!=project["project_id"]):
            raise FileExistsError("El archivo .stemmidi pertenece a otro proyecto")
    preview=render_preview(root,project)
    content={
        "format":FORMAT,
        "project_id":project["project_id"],
        "project_name":project["project_name"],
        "manifest":path.name,
        "manifest_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
        "updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "preview_format":"image/png",
        "preview_png_base64":base64.b64encode(preview).decode("ascii"),
        "storage":"adjacent-project-directory",
        "warning":"Mantén este archivo junto a la carpeta de medios del proyecto."
    }
    output=json.dumps(content,ensure_ascii=False,separators=(",",":")).encode()
    if len(output)>MAX_DOCUMENT_SIZE:raise ValueError("Documento demasiado grande")
    handle,temp=tempfile.mkstemp(prefix=".stemmidi_doc_",suffix=".tmp",
                                  dir=root)
    try:
        with os.fdopen(handle,"wb") as file:
            file.write(output)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp,target)
    finally:
        Path(temp).unlink(missing_ok=True)
    if set_icon:
        try:assign_finder_preview_icon(target,preview)
        except (OSError,RuntimeError,ValueError):pass
    return target

def resolve_document(file):
    candidate=Path(file).expanduser()
    if (candidate.suffix.lower()!=EXTENSION or not candidate.is_file() or
            candidate.is_symlink() or candidate.stat().st_size>MAX_DOCUMENT_SIZE):
        raise ValueError("No es un documento de proyecto StemMIDI válido")
    document=json.loads(candidate.read_text("utf8"))
    if document.get("format")!=FORMAT:
        raise ValueError("Versión de documento StemMIDI desconocida")
    name=document.get("manifest")
    if (not isinstance(name,str) or Path(name).name!=name or
            not name.endswith(".stemstudio.json") or
            "/" in name or "\\" in name):
        raise ValueError("Referencia al manifiesto no válida")
    path=candidate.parent/name
    path,data=_safe_manifest(path)
    if document.get("project_id")!=data["project_id"] or (
            document.get("project_name")!=data["project_name"]):
        raise ValueError("El archivo y su proyecto no corresponden")
    return path

def document_preview(document):
    path=Path(document)
    if path.is_symlink() or path.stat().st_size>MAX_DOCUMENT_SIZE:
        raise ValueError("Vista previa de documento inválida")
    obj=json.loads(path.read_text("utf8"))
    if obj.get("format")!=FORMAT:raise ValueError("Documento inválido")
    return base64.b64decode(obj.get("preview_png_base64",""),
                            validate=True)

def assign_finder_preview_icon(document,preview_bytes):
    """macOS: vista real del arreglo como icono personalizado de Finder.

    Finder muestra el PNG sobre el documento; un Quick Look grande
    requeriría extensión nativa QLPreviewProvider adicional.
    """
    if sys.platform!="darwin":return False
    executable=Path(sys.executable).resolve()
    folder=executable.parent.parent/"Resources"
    helper=folder/"stemmidi-set-document-icon"
    if not helper.is_file():
        local=Path(__file__).resolve().parent/"native"/"stemmidi-set-document-icon"
        helper=local if local.is_file() else None
    if helper is None:return False
    import subprocess
    fd,temp=tempfile.mkstemp(prefix="stemmidi_preview_",suffix=".png")
    try:
        with os.fdopen(fd,"wb") as file:file.write(preview_bytes)
        process=subprocess.run([str(helper),str(document),temp],
                       capture_output=True,text=True,timeout=6,check=False)
        return process.returncode==0
    finally:Path(temp).unlink(missing_ok=True)
