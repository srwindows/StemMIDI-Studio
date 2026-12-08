"""Planificador de aprendizaje local con Review, pausa y límites.

La cola de entrenamiento autónomo solo se activa por consentimiento y
fuentes revisadas. Nunca promociona modelos automáticamente.

Seguridad contractual: review, fuentes aceptadas/importadas/privadas con
control de autorización, solo si inactivo, nunca promoción automática.
"""
from __future__ import annotations
from dataclasses import dataclass,asdict
from pathlib import Path
import json
import math
import os
import shutil
import subprocess
import sys

MAX_MEM_GB=32
MODE="review"

def settings_path():
    from studio_paths import workspace_root
    return workspace_root(__file__)/"configuracion"/"aprendizaje_autonomo.json"

def system_snapshot(home=None):
    try:
        import psutil
        total_memory=psutil.virtual_memory().total/(1024**3)
        logical_cores=psutil.cpu_count(logical=True) or os.cpu_count() or 1
        physical_cores=psutil.cpu_count(logical=False) or max(1,logical_cores//2)
        cpu_busy=psutil.cpu_percent(interval=.08)
        free_mem=psutil.virtual_memory().available/(1024**3)
    except ImportError:
        total_memory=8
        free_mem=0
        logical_cores=os.cpu_count() or 1
        physical_cores=max(1,logical_cores//2)
        cpu_busy=None
    target=Path(home or Path.home()).expanduser()
    free_disk=shutil.disk_usage(target).free/(1024**3)
    return {
      "ram_total_gb":round(total_memory,2),
      "ram_available_gb":round(free_mem,2),
      "cpu_logical":logical_cores,
      "cpu_physical":physical_cores,
      "cpu_busy_percent":cpu_busy,
      "disk_free_gb":round(free_disk,2),
      "platform":sys.platform
    }

def recommended(snapshot=None):
    facts=snapshot or system_snapshot()
    memory=float(facts["ram_total_gb"])
    cpu=int(facts["cpu_physical"])
    disk=float(facts["disk_free_gb"])
    return {
        "mode":"review",
        "planning":"automatic",
        "sources":["accepted","private","imported"],
        "private_requires_consent":True,
        "imported_requires_review":True,
        "train_only_when_idle":True,
        "auto_promote":False,
        "idle_minutes":15 if cpu>=6 else 20,
        "max_cpu_busy_percent":25 if cpu>=6 else 20,
        "training_cpu_threads":min(4,max(1,cpu//3)),
        "training_memory_limit_gb":max(1,min(8,
                        math.floor(memory*.12))),
        "min_free_disk_gb":max(10,min(35,round(memory*.35))),
        "require_ac_power":sys.platform=="darwin",
        "pause_on_user_activity":True,
        "pause_during_audio":True,
        "keep_checkpoint":True,
        "user_overrides":{},
        "training_enabled":False,
        "message":("Entrenamiento opcional: solo con fuentes "
                   "autorizadas, inactividad y revisión de modelos.")
    }

def validate(settings):
    if not isinstance(settings,dict):raise ValueError("Plan de aprendizaje inválido")
    # Los cuatro requisitos son inmutables en la interfaz.
    if settings.get("mode")!="review":raise ValueError("Solo se permite modo review")
    if settings.get("train_only_when_idle") is not True:
        raise ValueError("Entrenar únicamente durante inactividad")
    if settings.get("auto_promote") is not False:
        raise ValueError("No se admite promoción automática")
    if set(settings.get("sources",[]))!={"accepted","private","imported"}:
        raise ValueError("El catálogo de fuentes no coincide")
    if not settings.get("private_requires_consent") or not settings.get("imported_requires_review"):
        raise ValueError("Los datos privados e importados exigen aprobación")
    for name,minimum,maximum in (
       ("idle_minutes",5,120),("max_cpu_busy_percent",10,60),
       ("training_cpu_threads",1,16),
       ("training_memory_limit_gb",1,MAX_MEM_GB),
       ("min_free_disk_gb",5,100)):
        val=settings.get(name)
        if isinstance(val,bool) or not isinstance(val,int) or not minimum<=val<=maximum:
            raise ValueError(f"Parámetro fuera de rango: {name}")
    if settings.get("planning") not in ("automatic","manual"):
        raise ValueError("Planificación desconocida")
    if not isinstance(settings.get("training_enabled"),bool):
        raise ValueError("El interruptor de entrenamiento debe ser booleano")
    return settings

def effective(settings=None,snapshot=None):
    facts=snapshot or system_snapshot()
    defaults=recommended(facts)
    if settings is None:return validate(defaults)
    combined={**defaults,**settings}
    if combined["planning"]=="automatic":
        # Los valores auto se RECALCULAN en cada inicio para este equipo;
        # solo los cambios explícitos del usuario permanecen bloqueados.
        for key in ("idle_minutes","max_cpu_busy_percent",
                    "training_cpu_threads","training_memory_limit_gb",
                    "min_free_disk_gb","require_ac_power"):
            combined[key]=defaults[key]
        overrides=combined.get("user_overrides") or {}
        allowed={"idle_minutes","max_cpu_busy_percent","training_cpu_threads",
                 "training_memory_limit_gb","min_free_disk_gb","require_ac_power"}
        if set(overrides)-allowed:
            raise ValueError("Parámetros personalizados desconocidos")
        combined.update({k:v for k,v in overrides.items()})
    # Nunca omitir restricciones de seguridad, ni siquiera por JSON editado.
    for key in ("mode","sources","train_only_when_idle","auto_promote",
                "private_requires_consent","imported_requires_review",
                "pause_on_user_activity","pause_during_audio",
                ):
        if combined.get(key)!=defaults[key]:
            raise ValueError("Configuración de seguridad no autorizada: "+key)
    return validate(combined)

def load():
    path=settings_path()
    if not path.is_file():return recommended()
    try:
        if path.stat().st_size>10000:raise ValueError("Preferencias demasiado grandes")
        source=json.loads(path.read_text("utf8"))
        return effective(source)
    except (OSError,ValueError,TypeError):
        # Si el archivo es inválido, iniciar únicamente en modo SEGURO
        # y no activar trabajos a partir de valores corruptos.
        return recommended()

def save(settings):
    plan=effective(settings)
    path=settings_path()
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.is_symlink():raise ValueError("Ajustes no pueden ser un enlace")
    import tempfile
    fd,temp=tempfile.mkstemp(prefix=".aprendizaje_",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as stream:
            json.dump(plan,stream,ensure_ascii=False,indent=2)
            stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
    finally:Path(temp).unlink(missing_ok=True)
    return path

def idle_seconds():
    """No conocer la inactividad => entrenar nunca."""
    if sys.platform=="darwin":
        try:
            out=subprocess.run(["ioreg","-c","IOHIDSystem"],capture_output=True,
                               text=True,timeout=3).stdout
            import re
            match=re.search(r'"HIDIdleTime"\s*=\s*(\d+)',out)
            return int(match.group(1))/1e9 if match else None
        except (OSError,subprocess.SubprocessError):return None
    return None

def on_ac_power():
    if sys.platform=="darwin":
        try:
            result=subprocess.run(["pmset","-g","batt"],capture_output=True,
                                  text=True,timeout=3)
            return "AC Power" in result.stdout
        except (OSError,subprocess.SubprocessError):return None
    return None

def can_train(settings=None,*,audio_active=False,snapshot=None,idle=None,
              ac_power=None):
    """Permiso de PLANIFICACIÓN, no ejecutor. Falla en modo seguro."""
    plan=effective(settings,snapshot)
    if not plan["training_enabled"]:
        return False,"El servicio de aprendizaje todavía no está habilitado"
    if audio_active and plan["pause_during_audio"]:
        return False,"Audio activo"
    facts=snapshot or system_snapshot()
    if facts["cpu_busy_percent"] is None or (
            facts["cpu_busy_percent"]>plan["max_cpu_busy_percent"]):
        return False,"CPU ocupada o uso desconocido"
    if facts["disk_free_gb"]<plan["min_free_disk_gb"]:
        return False,"Espacio disponible insuficiente"
    if facts["ram_available_gb"]<plan["training_memory_limit_gb"]+1:
        return False,"Memoria libre insuficiente"
    inactivity=idle_seconds() if idle is None else idle
    if inactivity is None or inactivity<plan["idle_minutes"]*60:
        return False,"Equipo activo o inactividad desconocida"
    if plan["require_ac_power"]:
        power=on_ac_power() if ac_power is None else ac_power
        if power is not True:return False,"Sin alimentación por corriente confirmada"
    return True,"Recursos e inactividad suficientes"
