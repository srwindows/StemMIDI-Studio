"""R100: sesión de preferencias reversible al elegir Salir sin guardar.

No altera los medios ni manifiestos: estos siguen a cargo de project_transaction.
Sólo cubre las preferencias que los módulos pueden autoescribir en la sesión.
"""
from __future__ import annotations
from pathlib import Path
import os,tempfile

NAMES=("configuracion.json","preferencias_midi.json",
       "preferencias_separador.json","salida_audio_preview.json")

class PreferenceSessionGuard:
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.baseline={}
        self.confirm_saved()

    def confirm_saved(self):
        """Nuevo punto de recuperación después de Guardar explícitamente."""
        self.baseline={}
        for name in NAMES:
            p=self.root/name
            if p.is_symlink():
                continue
            try:
                self.baseline[name]=p.read_bytes() if p.is_file() else None
            except OSError:
                continue

    def rollback(self):
        """Reponer exactamente bytes anteriores, sin convertir a nuevos JSON."""
        restored=[]
        for name,baseline in self.baseline.items():
            p=self.root/name
            if p.is_symlink():
                raise OSError("Preferencias protegidas por enlace: "+str(p))
            try:
                current=p.read_bytes() if p.is_file() else None
            except OSError as exc:
                raise OSError("No se pudieron leer preferencias: "+str(p)) from exc
            if current==baseline:
                continue
            if baseline is None:
                p.unlink(missing_ok=True)
            else:
                if not p.parent.is_dir():
                    raise OSError("Carpeta de preferencias no disponible: "+str(p.parent))
                fd,temp=tempfile.mkstemp(prefix=".stemmidi_discard_",dir=p.parent)
                try:
                    with os.fdopen(fd,"wb") as f:
                        f.write(baseline)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(temp,p)
                finally:
                    Path(temp).unlink(missing_ok=True)
            restored.append(str(p))
        return restored

