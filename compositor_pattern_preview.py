"""Preescucha y exportación independientes del secuenciador MIDI 03."""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QThread,Signal

class PatternJob(QThread):
    done=Signal(str,str,bool)
    def __init__(self,model,target=None,preview_folder=None,parent=None):
        super().__init__(parent)
        self.model=dict(model)
        self.model["notes"]=list(model["notes"])
        self.model["matrix"]=[list(row) for row in model["matrix"]]
        self.target=Path(target) if target else None
        self.preview_folder=Path(preview_folder) if preview_folder else None
        self.preview=(target is None)
        self._process=None

    def cancel(self):
        self.requestInterruption()
        process=self._process
        if process is not None and process.poll() is None:
            process.terminate()

    def _invoke(self,command):
        if self.isInterruptionRequested():
            raise InterruptedError("Operación cancelada")
        process=subprocess.Popen(command,stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        self._process=process
        started=time.monotonic()
        try:
            while True:
                if self.isInterruptionRequested():
                    raise InterruptedError("Operación cancelada")
                if time.monotonic()-started>180:
                    raise TimeoutError("No responde el motor de audio")
                try:
                    _,error=process.communicate(timeout=.15)
                    return process.returncode,error
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.terminate()
                try:process.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill();process.communicate()
            self._process=None

    def run(self):
        from compositor_sequencer import make_midi
        from compositor_session import native_audio_tool
        from compositor_export import FORMATS
        from soundfont_catalog import system_soundfont
        try:
            with tempfile.TemporaryDirectory(prefix="StemMIDI_pattern_render_") as tmp:
                folder=Path(tmp)
                midi=folder/"pattern.mid"
                make_midi(midi,**self.model)
                if self.target and self.target.suffix.lower() in (".mid",".midi"):
                    self.target.parent.mkdir(parents=True,exist_ok=True)
                    make_midi(self.target,**self.model)
                    self.done.emit(str(self.target),"",False)
                    return
                soundfont=os.environ.get("STEMMIDI_COMPOSITOR_SF2","").strip()
                sf=Path(soundfont) if soundfont else system_soundfont()
                if sf is None or not Path(sf).is_file():
                    raise FileNotFoundError("No se encontró un banco SF2 para escuchar este MIDI")
                rendered=folder/"pattern.wav"
                cmd=[native_audio_tool("fluidsynth"),"-ni","-g","0.75",
                     "-F",str(rendered),"-r","48000",str(sf),str(midi)]
                returncode,error=self._invoke(cmd)
                if returncode or not rendered.is_file() or rendered.stat().st_size<=256:
                    raise RuntimeError(
                        "FluidSynth no pudo sintetizar el patrón: "+
                        error.decode("utf8","replace")[-500:])
                if self.preview:
                    import shutil
                    self.preview_folder.mkdir(parents=True,exist_ok=True)
                    final=self.preview_folder/"audicion_patron.wav"
                    staging=self.preview_folder/"audicion_patron.part.wav"
                    shutil.copyfile(rendered,staging)
                    os.replace(staging,final)
                    self.done.emit(str(final),"",True)
                    return
                target=self.target
                ext=target.suffix.lower()
                if ext not in FORMATS:
                    raise ValueError("Formato no admitido: "+ext)
                _label,codec,container,bitrate=FORMATS[ext]
                target.parent.mkdir(parents=True,exist_ok=True)
                staged=target.with_name("."+target.stem+".stemmidi.part"+ext)
                cmd=[native_audio_tool("ffmpeg"),"-hide_banner","-nostdin",
                    "-v","error","-y","-i",str(rendered),
                    "-map","0:a:0","-c:a",codec,"-ar","48000"]
                if bitrate:cmd+=["-b:a",bitrate]
                cmd+=["-f",container,str(staged)]
                try:
                    returncode,error=self._invoke(cmd)
                    if returncode or not staged.is_file() or staged.stat().st_size<=100:
                        raise RuntimeError(
                            "FFmpeg no pudo exportar el audio: "+
                            error.decode("utf8","replace")[-500:])
                    os.replace(staged,target)
                finally:
                    staged.unlink(missing_ok=True)
                self.done.emit(str(target),"",False)
        except Exception as exc:
            self.done.emit("",str(exc),self.preview)
