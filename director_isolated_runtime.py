"""Director musical aislado: cálculo en proceso sin acceso al editor activo.

El hijo recibe una instantánea MIDI en un directorio temporal privado y
devuelve una propuesta. La GUI aplica un único checkpoint SOLO tras éxito.
El audio en tiempo real nunca ejecuta inferencia neuronal de este director.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import pickle
import sys
import time
import tempfile
import traceback
from pathlib import Path

import mido
from shiboken6 import isValid
from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Qt, Signal, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QProgressDialog, QSlider, QSpinBox,
)

_PREFIX = "STEMMIDI_DIRECTOR_IPC:"
_WIDGETS = ((QComboBox, "combo"), (QCheckBox, "check"),
            (QSpinBox, "number"), (QDoubleSpinBox, "number"),
            (QSlider, "number"))


def _controls(obj):
    result = {}
    for name, widget in vars(obj).items():
        for cls, kind in _WIDGETS:
            if isinstance(widget, cls):
                if not isValid(widget):
                    break
                if kind == "combo":
                    value = widget.currentIndex()
                elif kind == "check":
                    value = widget.isChecked()
                else:
                    value = widget.value()
                result[name] = (kind, value)
                break
    return result


def _restore_controls(obj, state):
    for name, (kind, value) in state.items():
        widget = getattr(obj, name, None)
        if widget is None or (isinstance(widget, tuple(
                cls for cls,_ in _WIDGETS)) and not isValid(widget)):
            continue
        try:
            if kind == "combo" and isinstance(widget, QComboBox):
                if 0 <= int(value) < widget.count():
                    widget.setCurrentIndex(int(value))
            elif kind == "check" and isinstance(widget, QCheckBox):
                widget.setChecked(bool(value))
            elif kind == "number" and isinstance(
                widget, (QSpinBox, QDoubleSpinBox, QSlider)
            ):
                widget.setValue(value)
        except (RuntimeError, ValueError, TypeError):
            continue


def _midi_bytes(midi):
    if midi is None:
        midi = mido.MidiFile(type=1, ticks_per_beat=480)
        midi.tracks.append(mido.MidiTrack([
            mido.MetaMessage("time_signature", numerator=4,
                             denominator=4, time=0),
            mido.MetaMessage("set_tempo", tempo=500000, time=0),
        ]))
    stream = io.BytesIO()
    midi.save(file=stream)
    return stream.getvalue()


def _emit_progress(done, total, title):
    print(_PREFIX + json.dumps({"progress": int(done), "total": int(total),
                                "title": str(title)}, ensure_ascii=False),
          flush=True)
    return True


class IsolatedDirector(QObject):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, tab, plan, options):
        super().__init__(tab.piano)
        if getattr(tab, "_isolated_director", None) is not None:
            raise RuntimeError("Ya hay otra generación en curso")
        self.tab = tab
        self.editor = tab.piano
        _init_begin = time.perf_counter()
        self._done = False
        self._cancelled = False
        self._abort_reason = ""
        self._started_at = time.monotonic()
        self._last_progress_at = self._started_at
        # Presupuesto de memoria del hijo: la GUI, el audio y otros motores
        # no deben morir si la inferencia entra en consumo descontrolado.
        self._max_worker_rss = 2 * 1024**3
        self._max_runtime_seconds = 3600
        self._temp = tempfile.TemporaryDirectory(prefix="stemmidi_director_")
        self._folder = Path(self._temp.name)
        self._request = self._folder / "request.pkl"
        self._response = self._folder / "response.pkl"
        # Serialización C de la instantánea: evita deepcopy recursivo de
        # cada nota MIDI durante el evento Play/Generar de Qt.
        # La instantánea inmutable también detecta ediciones in-place
        # aunque no aumenten la revisión del editor.
        self._original_tracks_bytes = pickle.dumps(
            self.editor.tracks, protocol=pickle.HIGHEST_PROTOCOL)
        self._original_midi = self.editor.midi
        self._original_revision = getattr(self.editor, "_edit_revision", 0)
        self._original_seek = getattr(self.editor, "_live_seek_tick", 0)
        self._original_path = self.editor.current_path
        self._midi_data = _midi_bytes(self.editor.midi)
        _init_snapshot = time.perf_counter()
        model_path = str(getattr(tab, "_neural_model_path", "") or "")
        model_digest = ""
        if options.get("engine") == "neural":
            if not model_path:
                from neural_music_registry import get_approved
                approved = get_approved()
                model_path = str(approved) if approved is not None else ""
            if not model_path or not Path(model_path).is_file():
                raise RuntimeError("No existe modelo neuronal autorizado")
            model_digest = hashlib.sha256(Path(model_path).read_bytes()).hexdigest()
        payload = {
            "version": 1,
            "midi": self._midi_data,
            "tracks": self.editor.tracks,
            "seek": self._original_seek,
            "track_index": self.editor.track_index,
            "controls_tab": _controls(tab),
            "drum_options": tab._snapshot_drum_options(),
            "controls_tools": _controls(tab.tools),
            "controls_editor": _controls(self.editor),
            "plan": tuple(plan),
            "options": options,
            "model_path": model_path,
            "model_sha256": model_digest,
        }
        with self._request.open("wb") as output:
            pickle.dump(payload, output, protocol=pickle.HIGHEST_PROTOCOL)
        os.chmod(self._request, 0o600)
        _init_payload = time.perf_counter()
        self.process = QProcess(self)
        self._text_buffer = ""
        self._stderr = ""
        self._monitor = QTimer(self)
        self._monitor.setInterval(500)
        self._monitor.timeout.connect(self._check_worker)
        self.progress = QProgressDialog(
            "Preparando el proceso aislado", "Cancelar", 0, max(1, len(plan)),
            tab.piano)
        self.progress.setWindowTitle("StemMIDI · Composición en proceso separado")
        # Nonmodal: permite controlar el transporte y la reproducción.
        self.progress.setWindowModality(Qt.NonModal)
        self.progress.setMinimumDuration(0)
        self.progress.setAutoClose(False)
        self.progress.setAutoReset(False)
        self.progress.canceled.connect(self.cancel)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.readyReadStandardError.connect(self._read_error)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        from PySide6.QtWidgets import QApplication
        application = QApplication.instance()
        if application is not None:
            application.aboutToQuit.connect(self.cancel)
        tab._isolated_director = self
        if os.environ.get("STEMMIDI_AUDIT_COMMIT") == "1":
            print("FASE1_JOB_INIT_PROFILE "+json.dumps({
                "snapshot_ms":round((_init_snapshot-_init_begin)*1000,2),
                "model_and_payload_ms":round((_init_payload-_init_snapshot)*1000,2),
                "qt_setup_ms":round((time.perf_counter()-_init_payload)*1000,2),
                "tracks":len(self.editor.tracks),
                "notes":sum(len(t.get("notes",())) for t in self.editor.tracks)
                }), file=sys.stderr,flush=True)

    def start(self):
        env = QProcessEnvironment.systemEnvironment()
        for key, value in {
            "QT_QPA_PLATFORM": "offscreen",
            "STEMMIDI_INTRO_PLAYED": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
            "VECLIB_MAXIMUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
        }.items():
            env.insert(key, value)
        self.process.setProcessEnvironment(env)
        executable = sys.executable
        args = []
        if not getattr(sys, "frozen", False):
            # Keep the isolated candidate first in sys.path, including in the worker.
            main=Path(os.environ["STEMMIDI_PORTABLE_RESOURCES"])/"studio_source"/"main.py"
            args.extend(["-c", "import runpy,sys; p=sys.argv.pop(1);runpy.run_path(p,run_name='__main__')",str(main)])
        args += ["--stemmidi-director-worker", str(self._request),
                 str(self._response)]
        self.progress.show()
        self._started_at = time.monotonic()
        self._monitor.start()
        # En macOS, reducir la prioridad *desde el exec del hijo*.
        # Cambiar nice dentro del worker era demasiado tarde: la carga
        # inicial de Qt/Python/modelos competía con el hilo GUI.
        # /usr/bin/nice realiza exec(), sin añadir proceso supervisor.
        if sys.platform == "darwin" and Path("/usr/bin/nice").is_file():
            self.process.start("/usr/bin/nice", ["-n", "10", executable, *args])
        else:
            self.process.start(executable, args)

    def _process_error(self, error):
        if error == QProcess.FailedToStart:
            self._fail("No se inició el proceso de generación aislada: "
                       + self.process.errorString())

    def _abort(self, reason):
        if self._done or self._cancelled:
            return
        self._cancelled = True
        self._abort_reason = str(reason)
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()
        else:
            self._fail(self._abort_reason)

    def cancel(self):
        self._abort("Generación cancelada; no se ha modificado el MIDI.")

    def _check_worker(self):
        if self._done or self._cancelled:
            return
        if time.monotonic()-self._started_at > self._max_runtime_seconds:
            self._abort("Tiempo máximo del cálculo superado; MIDI conservado")
            return
        pid = self.process.processId()
        if not pid:
            return
        try:
            import psutil
            rss = psutil.Process(int(pid)).memory_info().rss
        except Exception:
            # Si el hijo terminó mientras se consultaba RSS, finished se encargará.
            return
        if rss > self._max_worker_rss:
            self._abort("Memoria máxima de inferencia superada "
                        "({:.0f} MiB); MIDI conservado".format(rss/1024**2))

    def _read_output(self):
        self._text_buffer += bytes(self.process.readAllStandardOutput()).decode(
            "utf-8", errors="replace")
        # Cola de eventos IPC acotada: un hijo defectuoso no puede llenar RAM.
        if len(self._text_buffer) > 131072:
            self._text_buffer = self._text_buffer[-65536:]
            self._text_buffer = self._text_buffer.split("\n", 1)[-1]
        while "\n" in self._text_buffer:
            line, self._text_buffer = self._text_buffer.split("\n", 1)
            if not line.startswith(_PREFIX):
                continue
            try:
                message = json.loads(line[len(_PREFIX):])
                self._last_progress_at = time.monotonic()
                total = max(1, int(message["total"]))
                self.progress.setMaximum(total)
                self.progress.setValue(min(total, int(message["progress"])))
                self.progress.setLabelText(
                    "Sección {}/{}: {}".format(
                        message["progress"], total, message["title"]))
            except (ValueError, KeyError, TypeError):
                continue

    def _read_error(self):
        self._stderr = (self._stderr + bytes(
            self.process.readAllStandardError()).decode(
                "utf-8", errors="replace"))[-5000:]

    def _commit(self, data):
        editor = self.editor
        _audit_started = time.perf_counter()
        if (getattr(editor, "_edit_revision", 0) != self._original_revision
            or pickle.dumps(editor.tracks,
                    protocol=pickle.HIGHEST_PROTOCOL) != self._original_tracks_bytes
            or editor.midi is not self._original_midi
            or editor.current_path != self._original_path):
            raise RuntimeError(
                "El MIDI cambió durante el cálculo. Propuesta descartada "
                "para no sobrescribir tu edición.")
        new_tracks = data["tracks"]
        if not isinstance(new_tracks, list) or not new_tracks:
            raise RuntimeError("Propuesta vacía: no se aplican cambios")
        # Los datos nuevos se reciben en otra estructura desde el hijo.
        # Ninguna rama del commit modifica la lista anterior in situ:
        # conservar la referencia basta para restaurar sin copiar miles
        # de notas y TODAS las versiones del historial en cada generación.
        before = editor.tracks
        before_midi = editor.midi
        before_dirty = editor.dirty
        before_history = list(editor.history)
        before_future = list(editor.future)
        before_revision = getattr(editor, "_edit_revision", 0)
        before_track_index = editor.track_index
        try:
            # En el commit aislado, BEFORE ya es una estructura retirada
            # del editor que NO recibirá mutaciones: preservar la referencia
            # es un checkpoint real, sin deepcopy síncrono de miles de notas.
            # El Undo/Redo existente sigue copiando/restaurando al invocarlo.
            editor.history.append(before)
            editor.history=editor.history[-80:]
            editor.future.clear()
            editor._edit_revision += 1
            editor.dirty = True
            _audit_snapshot = time.perf_counter()
            if editor.midi is None:
                editor.midi = mido.MidiFile(file=io.BytesIO(self._midi_data))
            # La respuesta deserializada es privada y pertenece al commit.
            # Evita otra copia integral; el checkpoint conserva el estado previo.
            editor.tracks = new_tracks
            editor.dirty = True
            editor.update_track_list()
            editor.tempo_bpm.setValue(editor.current_bpm())
            _audit_list = time.perf_counter()
            # Construcción incremental de QGraphicsItems: nunca retener
            # Qt durante cientos de milisegundos al recibir 1000+ notas.
            editor.redraw(incremental=True)
            _audit_redraw = time.perf_counter()
            # Solo registrar la preescucha: evita un segundo redraw completo.
            self.tab.tools._publish_preview(redraw=False)
            if os.environ.get("STEMMIDI_AUDIT_COMMIT") == "1":
                _audit_end = time.perf_counter()
                print("FASE1_COMMIT_PROFILE "+json.dumps({
                    "snapshot_and_validation_ms":round((_audit_snapshot-_audit_started)*1000,2),
                    "assign_and_track_list_ms":round((_audit_list-_audit_snapshot)*1000,2),
                    "redraw_ms":round((_audit_redraw-_audit_list)*1000,2),
                    "publish_preview_ms":round((_audit_end-_audit_redraw)*1000,2),
                    "total_ms":round((_audit_end-_audit_started)*1000,2),
                    "tracks":len(editor.tracks),
                    "notes":sum(len(t.get("notes",())) for t in editor.tracks),
                    "history":len(editor.history)},ensure_ascii=False),
                    file=sys.stderr,flush=True)
        except BaseException:
            editor.tracks = before
            editor.midi = before_midi
            editor.dirty = before_dirty
            editor.history = before_history
            editor.future = before_future
            editor._edit_revision = before_revision
            editor.track_index = before_track_index
            editor.update_track_list()
            editor.redraw()
            raise

    def _finished(self, exit_code, exit_status):
        if self._done:
            return
        self._read_output()
        self._read_error()
        if self._cancelled:
            self._fail(self._abort_reason or
                       "Generación cancelada; no se ha modificado el MIDI.")
            return
        if exit_code != 0 or exit_status != QProcess.NormalExit:
            reason = "El proceso de generación terminó con error."
            if self._response.is_file():
                try:
                    with self._response.open("rb") as stream:
                        data = pickle.load(stream)
                    reason = str(data.get("error", reason))
                except (OSError, ValueError, pickle.PickleError):
                    pass
            else:
                reason += " " + self._stderr[-1500:]
            self._fail(reason)
            return
        try:
            with self._response.open("rb") as stream:
                data = pickle.load(stream)
            if not data.get("ok"):
                raise RuntimeError(data.get("error", "Sin composición"))
            self._commit(data)
        except Exception as error:
            self._fail(str(error))
            return
        self._close()
        self.completed.emit(data["result"])

    def _fail(self, message):
        if self._done:
            return
        self._close()
        self.failed.emit(str(message))

    def _close(self):
        self._done = True
        self._monitor.stop()
        self.progress.close()
        # El diálogo tiene como padre al Piano Roll, no al trabajo.
        # Destruirlo: de otro modo cada cálculo deja una ventana Qt oculta.
        self.progress.deleteLater()
        self._temp.cleanup()
        if getattr(self.tab, "_isolated_director", None) is self:
            self.tab._isolated_director = None
        self.deleteLater()


def start_isolated(tab, plan, *, on_success=None, on_failure=None, **options):
    job = IsolatedDirector(tab, plan, options)
    if on_success is not None:
        job.completed.connect(on_success)
    if on_failure is not None:
        job.failed.connect(on_failure)
    job.start()
    return job


def run_worker(request_path, response_path):
    """Child-only execution. Never open the user's project path."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["STEMMIDI_INTRO_PLAYED"] = "1"
    os.environ['STEMMIDI_DIRECTOR_HEADLESS']='1'
    os.environ['STEMMIDI_NO_STARTUP_DIALOG']='1'
    try:
        os.nice(10)
    except OSError:
        pass
    try:
        with open(request_path, "rb") as stream:
            payload = pickle.load(stream)
        if payload.get("version") != 1:
            raise RuntimeError("Protocolo de generación incompatible")
        model_path = payload.get("model_path") or ""
        expected = payload.get("model_sha256") or ""
        if expected and (not Path(model_path).is_file() or
                         hashlib.sha256(Path(model_path).read_bytes()).hexdigest()
                         != expected):
            raise RuntimeError("El modelo seleccionado ha cambiado: no generar")
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication(["stemmidi-director-worker"])
        app.setApplicationName("StemMIDI · Proceso de composición aislado")
        # In the subprocess, UI warnings cannot block the calculation.
        QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
        QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
        from main import MonitorWindow
        from composition_song_director_core import run_plan
        main = MonitorWindow()
        tab = main.piano_roll_pro_tab
        temp_midi = Path(request_path).with_name("snapshot.mid")
        temp_midi.write_bytes(payload["midi"])
        main.workbench.show_piano_roll(temp_midi)
        editor = tab.piano
        editor.tracks = copy.deepcopy(payload["tracks"])
        editor.track_index = payload["track_index"]
        editor._live_seek_tick = payload["seek"]
        editor.update_track_list()
        # Populate the real instrument lists before restoring user selections.
        tab._ensure_composer_soundfont()
        _restore_controls(tab, payload["controls_tab"])
        tab._drum_option_cache.update(payload.get("drum_options", {}))
        _restore_controls(tab.tools, payload["controls_tools"])
        _restore_controls(editor, payload["controls_editor"])
        # Some widgets emit edit signals during restoration. Their values
        # are parameters, not permission to change the immutable MIDI snapshot.
        editor.tracks=copy.deepcopy(payload["tracks"])
        editor.track_index=payload["track_index"]
        editor._live_seek_tick=payload["seek"]
        editor.update_track_list()
        editor.history.clear();editor.future.clear()
        tab._neural_model_path = model_path or None
        tab._neural_model_reviewed = bool(expected)
        if tab._direct_transport is not None:tab._direct_transport.piano_live.stop()
        options = dict(payload["options"])
        options["progress"] = _emit_progress
        result = run_plan(tab, payload["plan"], **options)
        output = {"ok": True, "tracks": copy.deepcopy(editor.tracks),
                  "result": result}
        with open(str(response_path) + ".part", "wb") as out:
            pickle.dump(output, out, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(str(response_path) + ".part", response_path)
        print(_PREFIX + json.dumps({"progress": len(payload["plan"]),
                "total": len(payload["plan"]), "title": "Completado"}),
              flush=True)
        return 0
    except BaseException as error:
        details = traceback.format_exc()
        try:
            with open(str(response_path) + ".part", "wb") as out:
                pickle.dump({"ok": False, "error": str(error),
                             "traceback": details}, out)
            os.replace(str(response_path) + ".part", response_path)
        except OSError:
            pass
        print(details, file=sys.stderr, flush=True)
        return 2
