"""Fase 1: transporte FluidSynth en proceso independiente de Qt y de la IA.

Protocolo NDJSON bidireccional (stdin=órdenes FIFO, stdout=estados acotados).
Los cálculos MIDI/FluidSynth y CoreAudio residen exclusivamente en el hijo.
La interfaz nunca espera el arranque/cierre y solo consume el último estado.
El backend se activa con STEMMIDI_AUDIO_PROCESS=1 durante su validación.
"""
from __future__ import annotations

import bisect
from collections import deque
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

from PySide6.QtCore import QObject, QCoreApplication, QProcess, QProcessEnvironment, QTimer, Signal

def retire_private_process(proc):
    """Dispose a private worker without blocking the GUI or destroying it alive."""
    if proc.state()==QProcess.NotRunning:
        proc.deleteLater();return
    proc.setParent(QCoreApplication.instance())
    for signal in (proc.started,proc.bytesWritten,proc.readyReadStandardOutput,
                   proc.readyReadStandardError,proc.finished,proc.errorOccurred):
        try:signal.disconnect()
        except (RuntimeError,TypeError):pass
    proc.finished.connect(proc.deleteLater)
    proc.kill()
    if proc.state()==QProcess.NotRunning:proc.deleteLater()

_PREFIX = "STEMMIDI_AUDIO_IPC:"
_MAX_LINE = 65536
_CONFIG_KEYS = (
    "max_polyphony", "resampler", "reverb", "reverb_level", "chorus",
    "chorus_level", "midi_fx", "gain_percent", "transpose_semitones",
    "tempo_percent", "delay_ms", "comp_enabled", "comp_threshold",
    "comp_ratio", "comp_attack", "comp_release", "adsr_enabled",
    "adsr_attack", "adsr_decay", "adsr_sustain", "adsr_release",
    "eq_enabled", "eq_bass", "eq_mid", "eq_treble",
    "preset_bank", "program_override", "override_channel", "output_device",
    "output_pair", "hardware_midi_port", "channel_soundfonts", "soundfont",
)

def _snapshot(card):
    output = {}
    for key in _CONFIG_KEYS:
        value = getattr(card, key, None)
        if isinstance(value, Path):
            value = str(value)
        if key == "midi_fx":
            value = list(value or ())
        if key == "channel_soundfonts":
            value = {str(k): str(v) for k, v in (value or {}).items()}
        output[key] = value
    output["rate_index"] = int(card.rate.currentIndex())
    return output

def _card_from_dict(payload):
    values = dict(payload)
    rate_index = int(values.pop("rate_index", 0))
    values["rate"] = SimpleNamespace(currentIndex=lambda: rate_index)
    values["midi_fx"] = tuple(tuple(pair) for pair in values.get("midi_fx", ()))
    values["soundfont"] = (Path(values["soundfont"]) if values.get("soundfont") else None)
    return SimpleNamespace(**values)

class IsolatedMidiSynth(QObject):
    """Compatible with the public transport contract of LiveMidiSynth."""

    error = Signal(str)
    stateChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process = None
        self._pending = deque(maxlen=96)
        self._pending_updates = {}
        self._flushing = False
        self._queue_warned = False
        self._output = ""
        self._stderr = ""
        self._running = False
        self._starting = False
        self._paused = False
        self._duration_ms = 0
        self._position_ms = 0
        self._received_at = 0.0
        self._levels = (0., 0., 0., 0.)
        self._tempo = 1.0
        self._generation = 0
        self._epoch = 0
        self._closed = False
        self._error_reported = False
        self.diagnostics = {}
        self._stop_pending = None

    @property
    def running(self):
        return self._running or self._starting

    @property
    def paused(self):
        return self._paused

    @property
    def duration_ms(self):
        return self._duration_ms

    @property
    def position_ms(self):
        if not self._running or self._paused:
            return self._position_ms
        elapsed = max(0, min(150, (time.monotonic()-self._received_at)*1000))
        return max(0, int(self._position_ms+elapsed))

    @property
    def levels(self):
        return self._levels

    def _submit(self, command, **fields):
        message = json.dumps({"op": command, "epoch": self._epoch, **fields},
                             separators=(",", ":"), ensure_ascii=False) + "\n"
        payload = message.encode("utf8")
        if len(payload) > _MAX_LINE:
            raise ValueError("Orden de audio demasiado grande")
        proc = self._process
        running = proc is not None and proc.state() == QProcess.Running
        # El buffer interno de QProcess TAMBIÉN se limita: en caso de un
        # consumidor lento, conservar el último SEEK/SETTINGS y el FIFO
        # acotado de PLAY/PAUSE/STOP/MIDI, nunca crecer sin límite.
        if running and not self._pending and not self._pending_updates and (
                proc.bytesToWrite() < 65536):
            if proc.write(payload) >= 0:
                return True
        if command in ("seek", "settings"):
            self._pending_updates[command] = message
        elif len(self._pending) < self._pending.maxlen:
            self._pending.append(message)
        else:
            if not self._queue_warned:
                self.error.emit("Cola de audio saturada (96 órdenes); "
                                "operación descartada")
                self._queue_warned = True
            return False
        if running:
            self._flush()
        return True

    def _flush(self, *_):
        proc = self._process
        if (self._flushing or proc is None or
                proc.state() != QProcess.Running):
            return
        self._flushing = True
        try:
            while self._pending and proc.bytesToWrite() < 65536:
                message = self._pending.popleft()
                if proc.write(message.encode("utf8")) < 0:
                    self.error.emit("No se pudo enviar la orden de audio")
                    return
            if not self._pending:
                for command in ("settings", "seek"):
                    if command not in self._pending_updates:
                        continue
                    if proc.bytesToWrite() >= 65536:
                        break
                    message = self._pending_updates.pop(command)
                    if proc.write(message.encode("utf8")) < 0:
                        self.error.emit("No se pudo enviar el ajuste de audio")
                        return
            if not self._pending and not self._pending_updates:
                self._queue_warned = False
        finally:
            self._flushing = False

    def _started(self):
        self._flush()

    def warm(self):
        if self._closed:return False
        if self._process is not None and self._process.state()!=QProcess.NotRunning:return True
        try:
            proc = QProcess(self)
            self._process = proc
            self._output = ""
            self._stderr = ""
            self._error_reported = False
            self.diagnostics = {}
            self._generation += 1
            generation = self._generation
            proc.started.connect(self._started)
            proc.bytesWritten.connect(self._flush)
            proc.readyReadStandardOutput.connect(self._read)
            proc.readyReadStandardError.connect(self._read_error)
            proc.finished.connect(lambda code, status, p=proc, g=generation:
                self._finished(p, g, code, status))
            proc.errorOccurred.connect(lambda err, p=proc, g=generation:
                self._process_error(p, g, err))
            env = QProcessEnvironment.systemEnvironment()
            env.insert("STEMMIDI_INTRO_PLAYED", "1")
            env.insert("STEMMIDI_AUDIO_WORKER", "1")
            env.insert("OMP_NUM_THREADS", "1")
            env.insert("OPENBLAS_NUM_THREADS", "1")
            env.insert("VECLIB_MAXIMUM_THREADS", "1")
            env.insert("MKL_NUM_THREADS", "1")
            proc.setProcessEnvironment(env)
            args = []
            if not getattr(sys, "frozen", False):
                # Entrada ligera: no importar MonitorWindow ni el árbol GUI.
                args.append(str(Path(__file__).resolve()))
            args.append("--stemmidi-audio-worker")
            proc.start(sys.executable, args)
            return True
        except Exception as exc:
            self.error.emit("Audio aislado: "+str(exc));return False

    def start(self, midi_file, card, original=False):
        self.stop()
        try:
            cfg = _snapshot(card)
            self._card = card
            midi = Path(midi_file).resolve()
            if not midi.is_file():raise ValueError("MIDI no disponible")
            from preview_player import AudioRoute
            AudioRoute.claim_live(self)
            if not self.warm():raise RuntimeError("Motor de audio no disponible")
            self._epoch+=1
            self._stop_pending=None
            self._starting=True;self._paused=False;self._duration_ms=0;self._position_ms=0
            self._levels=(0.,)*4;self._tempo=1.0
            self._submit("play",path=str(midi),config=cfg,original=bool(original))
            self.stateChanged.emit(True)
            return True
        except Exception as exc:
            self.error.emit("Audio aislado: "+str(exc));self.stop();return False

    def _read_error(self):
        proc = self._process
        if proc is not None and __import__("shiboken6").isValid(proc):
            self._stderr = (self._stderr +
                bytes(proc.readAllStandardError()).decode("utf8", "replace"))[-2500:]

    def _read(self):
        proc = self._process
        if proc is None or not __import__("shiboken6").isValid(proc):
            return
        self._output += bytes(proc.readAllStandardOutput()).decode("utf8", "replace")
        if len(self._output) > _MAX_LINE * 2:
            self._output = ""
            self.error.emit("Mensaje de audio inválido o excesivo")
            self.stop()
            return
        while "\n" in self._output:
            line, self._output = self._output.split("\n", 1)
            if not line.startswith(_PREFIX):
                continue
            try:
                data = json.loads(line[len(_PREFIX):])
                kind = data.get("type")
                if kind in ("status","stopped","diagnostics","error") and int(data.get("epoch",-1))!=self._epoch:continue
                if kind == "status":
                    self._position_ms = int(data["position_ms"])
                    self._received_at = time.monotonic()
                    self._duration_ms = int(data["duration_ms"])
                    self._tempo = float(data.get("tempo", self._tempo))
                    self._levels = tuple(map(float, data["levels"]))
                    self._paused = bool(data["paused"])
                    alive = bool(data["running"])
                    was_starting = self._starting
                    self._starting = False
                    if alive != self._running or was_starting:
                        self._running = alive
                        self.stateChanged.emit(alive)
                elif kind == "error":
                    self._error_reported = True
                    self.error.emit("Audio aislado: " + str(data.get("message", "error")))
                elif kind == "diagnostics":
                    self.diagnostics = data
                elif kind == "stopped":
                    self._stop_pending=None
                    self._running = False
                    self._starting = False
            except (TypeError, ValueError, KeyError):
                continue

    def _finished(self, proc, generation, code, status):
        if not __import__("shiboken6").isValid(proc):return
        if generation != self._generation or proc is not self._process:
            proc.deleteLater()
            return
        self._read()
        self._read_error()
        unexpected = self.running
        self._running = False
        self._starting = False
        self._levels = (0.,)*4
        self._position_ms = 0
        self._process = None
        self._stop_pending=None
        self._pending.clear()
        self._pending_updates.clear()
        from preview_player import AudioRoute
        AudioRoute.release_live(self)
        proc.deleteLater()
        if unexpected and not self._error_reported:
            self.error.emit("El proceso de audio terminó inesperadamente. " + self._stderr[-350:])
        self.stateChanged.emit(False)

    def _process_error(self, proc, generation, error):
        if generation != self._generation or proc is not self._process:
            return
        if error == QProcess.FailedToStart:
            self._error_reported = True
            self.error.emit("No pudo arrancar el motor de audio: " + proc.errorString())
            self.stop()

    @staticmethod
    def _kill_stuck_worker(proc):
        try:
            if proc.state() != QProcess.NotRunning:
                proc.kill()
        except RuntimeError:
            # QProcess ya fue destruido por deleteLater después de cerrar.
            pass

    def _stop_timeout(self, proc, epoch):
        if self._stop_pending==epoch and self._epoch==epoch and not self.running and self._process is proc:
            self._stop_pending=None
            self._kill_stuck_worker(proc)

    def stop(self):
        from preview_player import AudioRoute
        AudioRoute.release_live(self)
        active=self.running
        proc=self._process
        self._pending.clear();self._pending_updates.clear()
        self._running=False;self._starting=False;self._paused=False;self._position_ms=0;self._levels=(0.,)*4
        if active and proc is not None and proc.state()!=QProcess.NotRunning:
            self._epoch+=1
            self._stop_pending=self._epoch
            self._submit("stop")
            QTimer.singleShot(1800, lambda p=proc,e=self._epoch: self._stop_timeout(p,e))
        self.stateChanged.emit(False)

    def pause(self):
        if self.running:
            self._submit("pause")

    def seek(self, position_ms):
        if not self.running:
            return False
        self._submit("seek", position_ms=int(position_ms))
        return True

    def update_settings(self, force=False):
        if self.running:
            # Configuration is retained in PianoRealtime; caller supplies it.
            card = getattr(self, "_card", None)
            if card is not None:
                self._submit("settings", config=_snapshot(card))

    def change_role_voices(self, channels, source, bank, program):
        if not self.running:
            return False
        self._submit("voices", channels=sorted(set(map(int, channels))),
                     source=str(source), bank=int(bank), program=int(program))
        return True

    def send_message(self, message):
        if self.running:
            return self._submit("midi", message=message.hex())
        return False

    def replace_timeline(self, path):
        if self.running:
            return self._submit("refresh", path=str(Path(path).resolve()))
        return False

    def shutdown(self, wait=True):
        self.stop();self._closed=True
        proc=self._process
        if proc is not None and __import__("shiboken6").isValid(proc):
            if not wait:
                retire_private_process(proc)
            elif proc.state()!=QProcess.NotRunning:
                self._submit("shutdown")
                if not proc.waitForFinished(1000):proc.kill();proc.waitForFinished(500)
        self._process=None


def run_audio_worker():
    """Worker owns CoreAudio and MIDI scheduling; no Qt GUI widgets."""
    from PySide6.QtCore import QCoreApplication, QSocketNotifier
    from midi_live_synth import LiveMidiSynth
    import mido
    import gc
    # Evitar colecciones cíclicas durante el render en tiempo real.
    # El proceso permanece preparado tras Stop; reactivar al finalizar.
    _gc_was_enabled = gc.isenabled()
    if _gc_was_enabled:
        gc.disable()
    app = QCoreApplication(["StemMIDI audio engine"])
    engine = LiveMidiSynth()
    buffer = bytearray()
    epoch=0
    # Solo en pruebas: DSP real en CoreAudio, salida silenciada y latencia medida.
    _audit = os.environ.get("STEMMIDI_AUDIT_SILENT") == "1"
    _durations = deque(maxlen=50000)
    _portaudio_errors = []
    if _audit:
        real_audio = engine._audio
        def test_audio(outdata, frames, info, status):
            started = time.perf_counter_ns()
            if status:
                _portaudio_errors.append(str(status))
            real_audio(outdata, frames, info, status)
            outdata.fill(0)
            _durations.append((time.perf_counter_ns()-started)/1e6)
        engine._audio = test_audio

    def emit(kind, **fields):
        print(_PREFIX + json.dumps({"type": kind, "epoch": epoch, **fields},
              ensure_ascii=False, separators=(",", ":")), flush=True)

    def error(text):
        emit("error", message=str(text))

    engine.error.connect(error)

    def status():
        emit("status", position_ms=engine.position_ms,
             duration_ms=engine.duration_ms, tempo=engine._tempo,
             levels=engine.levels, paused=engine.paused, running=engine.running)
        if not engine.running:timer.stop()

    timer = QTimer()
    timer.setInterval(70)
    timer.timeout.connect(status)

    def dispatch(data):
        nonlocal epoch
        op = data.get("op")
        if op in ("play","stop","shutdown"):epoch=int(data.get("epoch",epoch))
        if op == "shutdown":
            engine.stop();timer.stop();app.quit();return
        if op == "stop":
            engine.stop()
            if _audit and _durations:
                import numpy as np
                array = np.asarray(_durations)
                emit("diagnostics", callback_count=len(array),
                     callback_p99_ms=float(np.percentile(array, 99)),
                     callback_max_ms=float(np.max(array)),
                     underflows=len(_portaudio_errors),
                     statuses=_portaudio_errors[:10])
            timer.stop();emit("stopped")
        elif op == "play":
            _durations.clear();_portaudio_errors.clear()
            if engine.start(data["path"], _card_from_dict(data["config"]),
                            bool(data.get("original"))):
                timer.start();status()
            else:
                error("No se pudo iniciar la reproducción");status()
        elif op == "pause":
            engine.pause()
            status()
        elif op == "seek":
            engine.seek(int(data["position_ms"]))
            status()
        elif op == "settings":
            engine._card = _card_from_dict(data["config"])
            engine.update_settings()
        elif op == "voices":
            engine.change_role_voices(data["channels"], data["source"],
                                      data["bank"], data["program"])
        elif op == "midi":
            engine._dispatch(mido.Message.from_hex(data["message"]))
        elif op == "refresh":
            events, duration = engine._timeline(data["path"])
            current = bisect.bisect_right([at for at, _ in events],
                        engine.position_ms*engine._tempo/1000)
            engine._events = events
            engine._times = [at for at, _ in events]
            engine._index = current
            engine._duration_ms = max(1, int(duration*1000/max(.01, engine._tempo)))
            status()
        else:
            error("Orden desconocida: " + str(op))

    def ready():
        nonlocal buffer
        try:
            chunk = os.read(sys.stdin.fileno(), 65536)
            if not chunk:
                engine.stop()
                app.quit()
                return
            buffer.extend(chunk)
            if len(buffer) > _MAX_LINE*2:
                raise ValueError("Entrada del motor de audio demasiado grande")
            while b"\n" in buffer:
                raw, _, rest = buffer.partition(b"\n")
                buffer = bytearray(rest)
                if len(raw) > _MAX_LINE:
                    raise ValueError("Orden de audio fuera del límite")
                try:
                    dispatch(json.loads(raw.decode("utf8")))
                except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
                    error(str(exc))
        except (OSError, ValueError) as exc:
            error(str(exc))
            engine.stop()
            app.quit()

    notifier = QSocketNotifier(sys.stdin.fileno(), QSocketNotifier.Read)
    notifier.activated.connect(ready)
    # No anunciar "detenido" antes de leer PLAY: el padre está arrancando
    # y no debe oscilar de PLAY a STOP durante la carga de FluidSynth.
    code = app.exec()
    engine.stop()
    if _gc_was_enabled:
        gc.enable()
        gc.collect()
    return code


if __name__ == "__main__":
    if "--stemmidi-audio-worker" not in sys.argv:
        raise SystemExit("Only the internal audio worker may run this module")
    raise SystemExit(run_audio_worker())
