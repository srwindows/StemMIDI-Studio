"""StemMIDI Fase 1: Mido exportador fuera del intérprete de la interfaz.

Proceso hijo local persistente QProcess; sin QtWidgets, ni CoreAudio; control
NDJSON desde GUI; archivos pickle solo en TemporaryDirectory privado generado
por la propia aplicación. Una exportación en vuelo como máximo; coalescencia
de revisiones en PianoRealtime. El motor de audio sigue en OTRO proceso.
"""
from __future__ import annotations
from pathlib import Path
import json
import os
import sys
import pickle
from PySide6.QtCore import QObject,QProcess,Signal

_PREFIX="STEMMIDI_MIDI_EXPORT_IPC:"
_MAX_OUTPUT=131072

def run_worker()->int:
    """Modo oculto --stemmidi-midi-export-worker, antes de iniciar la GUI."""
    import mido
    from piano_roll import export_file

    if len(sys.argv)<3:
        return 2
    private=Path(sys.argv[-1]).resolve(strict=True)
    if not private.is_dir():
        return 2

    def inform(message):
        try:
            os.write(1,(_PREFIX+json.dumps(message,separators=(",",":"),
                      ensure_ascii=False)+"\n").encode("utf8"))
        except OSError:
            return

    inform({"type":"ready"})
    try:
        incoming=os.fdopen(0,"rb",buffering=0)
    except OSError:
        return 3
    for raw in incoming:
        try:
            if len(raw)>65536:raise ValueError("IPC demasiado grande")
            command=json.loads(raw)
            operation=command.get("op")
            if operation=="quit":break
            if operation!="export":continue
            token=int(command["token"])
            source=Path(command["snapshot"]).resolve(strict=True)
            target=Path(command["destination"]).resolve(strict=False)
            if (source.parent!=private or target.parent!=private
                    or target.suffix.lower()!=".mid"):
                raise ValueError("Exportación fuera de directorio privado")
            with source.open("rb") as stream:
                tpb,tracks=pickle.load(stream)
            if not (1<=int(tpb)<=32767) or not isinstance(tracks,list):
                raise ValueError("Snapshot MIDI no válido")
            holder=mido.MidiFile(type=1,ticks_per_beat=int(tpb))
            export_file(holder,tracks,target)
            inform({"type":"finished","token":token,
                    "path":str(target),"error":""})
            source.unlink(missing_ok=True)
        except Exception as exc:
            inform({"type":"finished","token":int(command.get("token",-1))
                   if isinstance(locals().get("command"),dict) else -1,
                    "path":"","error":str(exc)[:280]})
    return 0


class MidiExportProcess(QObject):
    exported=Signal(int,str,str)
    def __init__(self,private_folder,parent=None):
        super().__init__(parent)
        self.private=Path(private_folder).resolve()
        self._process=QProcess(self)
        self._process.setProcessChannelMode(QProcess.SeparateChannels)
        self._process.started.connect(self._send_pending)
        self._process.readyReadStandardOutput.connect(self._read_output)
        self._process.readyReadStandardError.connect(self._read_stderr)
        self._process.finished.connect(self._finished)
        self._output=""
        self._stderr=""
        self._pending=None
        self._active=None
        self._closed=False

    def submit(self,token,payload,destination):
        if self._closed:return False
        token=int(token)
        path=Path(destination).resolve()
        snapshot=self.private/("snapshot_"+str(token)+".pickle")
        if path.parent!=self.private or snapshot.parent!=self.private:
            raise ValueError("Ruta MIDI fuera del espacio de ensayo")
        snapshot.write_bytes(payload)
        self._active=token
        self._pending={"op":"export","token":token,
                       "snapshot":str(snapshot),
                       "destination":str(path)}
        state=self._process.state()
        if state==QProcess.NotRunning:
            self._launch()
        elif state==QProcess.Running:
            self._send_pending()
        return True

    def _launch(self):
        binary=str(sys.executable)
        argv=["--stemmidi-midi-export-worker",str(self.private)]
        if not getattr(sys,"frozen",False):
            argv.insert(0,str(Path(__file__).with_name("main.py")))
        if sys.platform=="darwin" and Path("/usr/bin/nice").is_file():
            self._process.start("/usr/bin/nice",["-n","10",binary,*argv])
        else:
            self._process.start(binary,argv)

    def _send_pending(self):
        if self._pending is None or self._closed:return
        message=(json.dumps(self._pending,ensure_ascii=False,
                            separators=(",",":"))+"\n").encode()
        sent=self._process.write(message)
        if sent<0:
            self._fail_active("No pudo enviarse trabajo al exportador MIDI")
        else:
            self._pending=None

    def _read_output(self):
        data=bytes(self._process.readAllStandardOutput())
        self._output+=data.decode("utf8","replace")
        if len(self._output)>_MAX_OUTPUT:
            self._output=self._output[-_MAX_OUTPUT:]
        while "\n" in self._output:
            line,self._output=self._output.split("\n",1)
            if not line.startswith(_PREFIX):continue
            try:reply=json.loads(line[len(_PREFIX):])
            except ValueError:continue
            if reply.get("type")=="finished":
                token=int(reply.get("token",-1))
                if token==self._active:
                    self._active=None
                    self.exported.emit(token,str(reply.get("path","")),
                                       str(reply.get("error","")))

    def _read_stderr(self):
        self._stderr=(self._stderr+bytes(self._process
            .readAllStandardError()).decode("utf8","replace"))[-450:]

    def _fail_active(self,message):
        token=self._active
        self._active=None
        self._pending=None
        if token is not None and not self._closed:
            self.exported.emit(int(token),"",str(message)[:280])

    def _finished(self,*_):
        self._read_output()
        self._read_stderr()
        self._output=""
        if not self._closed:
            self._fail_active("El exportador MIDI terminó inesperadamente. "+
                              self._stderr[-160:])

    def close(self, wait=True):
        self._closed=True
        self._active=None
        self._pending=None
        proc=self._process
        if not wait:
            from isolated_audio_runtime import retire_private_process
            retire_private_process(proc)
        elif proc.state()!=QProcess.NotRunning:
            proc.kill()
            proc.waitForFinished(500)
