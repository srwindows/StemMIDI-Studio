"""Salida MIDI al hardware sintetizador MIDI externo por CoreMIDI (RtMidi).

Separada de la salida de audio USB del FANTOM: la primera reproduce las
voces internas del teclado; la segunda sirve para escuchar FluidSynth por
su interfaz de audio. La interfaz ofrece ambas rutas explícitamente.
"""
from __future__ import annotations

import bisect
import time

import mido
from PySide6.QtCore import QObject, QTimer, Qt, Signal


class FantomMidiTransport(QObject):
    error=Signal(str)
    stateChanged=Signal(bool)

    def __init__(self,parent=None):
        super().__init__(parent)
        self._timer=QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(5)
        self._timer.timeout.connect(self._tick)
        self._port=None
        self._port_name=None
        self._events=[]
        self._times=[]
        self._position_ms=0
        self._duration_ms=0
        self._tempo=1.0
        self._index=0
        self._anchor=0.
        self._paused=False
        self._channels=set()
        self._last_error=""
        self._card=None

    @staticmethod
    def ports():
        try:
            return list(mido.get_output_names())
        except (ImportError,OSError,RuntimeError):
            return []

    @property
    def running(self):
        return self._port is not None

    @property
    def paused(self):
        return self._paused

    @property
    def duration_ms(self):
        return self._duration_ms

    @property
    def position_ms(self):
        if self.running and not self.paused:
            # Do NOT clamp here. Natural end detection compares against
            # duration+150ms; a clamp made hardware transport run forever.
            return max(0,round((time.monotonic()-self._anchor)*1000))
        return self._position_ms

    @property
    def levels(self):
        # Hardware synth reports no PCM over CoreMIDI.
        return (0.,0.,0.,0.)

    @staticmethod
    def _timeline(source):
        midi=mido.MidiFile(str(source))
        elapsed=0.
        tempo=500000
        event_list=[]
        for msg in mido.merge_tracks(midi.tracks):
            elapsed+=mido.tick2second(msg.time,midi.ticks_per_beat,tempo)
            if msg.type=="set_tempo":
                tempo=msg.tempo
            elif not msg.is_meta and msg.type in (
                  "note_on","note_off","program_change",
                  "control_change","pitchwheel","aftertouch","polytouch",
                  "sysex"):
                event_list.append((elapsed,msg.copy(time=0)))
        return event_list,max(elapsed,
                max((sec for sec,_ in event_list),default=0.))

    def start(self,source,config,original=False):
        self.stop()
        self._card=config
        port_name=getattr(config,"hardware_midi_port",None)
        if not port_name:
            self.error.emit("No se ha seleccionado una salida MIDI hardware")
            return False
        try:
            self._port=mido.open_output(port_name)
            self._port_name=port_name
            self._events,duration=self._timeline(source)
            if not self._events:
                raise ValueError("El MIDI no tiene eventos reproducibles")
            self._times=[t for t,_ in self._events]
            self._channels={msg.channel for _,msg in self._events
                if hasattr(msg,"channel")}
            self._duration_ms=max(1,round(duration*1000))
            self._index=0
            self._position_ms=0
            self._anchor=time.monotonic()
            self._paused=False
            self._timer.start()
            self.stateChanged.emit(True)
            return True
        except (OSError,ValueError,RuntimeError,ImportError) as exc:
            self._last_error=str(exc)
            self.error.emit("FANTOM MIDI: "+str(exc))
            self.stop()
            return False

    def _send(self,message):
        if self._port is None:return
        try:self._port.send(message)
        except (OSError,RuntimeError) as exc:
            self._last_error=str(exc)
            self.error.emit("FANTOM MIDI desconectado: "+str(exc))
            self.stop()

    def _all_notes_off(self):
        if self._port is None:return
        # Never leave stuck FANTOM voices or a latched sustain pedal.
        for channel in self._channels:
            for cc,val in ((64,0),(123,0),(120,0)):
                self._send(mido.Message("control_change",
                          channel=channel,control=cc,value=val))
            self._send(mido.Message("pitchwheel",
                       channel=channel,pitch=0))

    def _tick(self):
        if not self.running or self.paused:return
        now=self.position_ms/1000
        while (self._port is not None and self._index<len(self._events)
               and self._times[self._index]<=now+.002):
            self._send(self._events[self._index][1])
            self._index+=1
        if self.running and self.position_ms>=self._duration_ms+150:
            self.stop()

    def pause(self):
        if not self.running:return
        if not self.paused:
            self._position_ms=self.position_ms
            self._paused=True
            self._all_notes_off()
        else:
            self.seek(self._position_ms)
            self._anchor=time.monotonic()-self._position_ms/1000
            self._paused=False

    def seek(self,position_ms):
        if not self.running:return False
        self._all_notes_off()
        target=max(0,min(self._duration_ms,int(position_ms)))
        self._index=bisect.bisect_left(self._times,target/1000)
        # Restore program, bank and controllers valid before the seek, so
        # FANTOM playback after relocation matches the MIDI instrument.
        for _sec,msg in self._events[:self._index]:
            if msg.type in ("program_change","control_change",
                            "pitchwheel","aftertouch"):
                self._send(msg)
        self._position_ms=target
        self._anchor=time.monotonic()-target/1000
        return True

    def update_settings(self,force=False):
        # Transport owns the MIDI file's program/CCs. No forced GM preset
        # override that would corrupt instrument choices per track.
        return

    def stop(self):
        self._timer.stop()
        if self._port is not None:
            self._all_notes_off()
            try:self._port.close()
            except (OSError,RuntimeError):pass
            self._port=None
        self._index=0
        self._position_ms=0
        self._paused=False
        self.stateChanged.emit(False)
