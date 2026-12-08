"""Piano Roll: escucha FluidSynth en tiempo real, SF2 reales, posición y VU PCM."""
from pathlib import Path
from types import SimpleNamespace
import os
import math
import tempfile
import bisect
import pickle
import mido
from PySide6.QtCore import Qt, QTimer, Signal, QObject, Slot
from PySide6.QtGui import QColor, QPen, QPainter, QLinearGradient
from PySide6.QtWidgets import QWidget,QHBoxLayout,QVBoxLayout,QLabel,QComboBox,QPushButton,QFileDialog
from soundfont_catalog import presets,system_soundfont
from midi_live_synth import LiveMidiSynth
from midi_to_audio_expanded import GM_GROUPS

from studio_vu_unified import Ballistics,draw_mono_horizontal

class PianoMeter(QWidget):
    """Mantiene su orientación horizontal, escala y posición originales."""
    def __init__(self,channel,parent=None):
        super().__init__(parent)
        self.channel=channel
        self.rms=0.;self.peak=0.
        self._ballistics=Ballistics(1)
        self.setMinimumWidth(195)
        self.setFixedHeight(30)
        self.setToolTip("VU Monitor / Grabación: mismo patrón −60..0 dBFS")
    def set_levels(self,rms,peak):
        self.rms=max(0.,float(rms));self.peak=max(0.,float(peak))
        self._ballistics.feed((self.rms,),(self.peak,))
        self.update()
    def paintEvent(self,event):
        p=QPainter(self)
        draw_mono_horizontal(p,self.rect(),self._ballistics.shown[0],
                             self._ballistics.held[0],self.channel)
        p.end()

class PianoRealtime(QObject):
    error=Signal(str)
    def __init__(self,home,parent=None):
        super().__init__(parent)
        self.home=home
        # Fase 1: reproducción CoreAudio aislada por defecto en esta
        # copia de ensayo. Se puede volver temporalmente al motor antiguo
        # mediante STEMMIDI_AUDIO_PROCESS=0 (diagnóstico/regresión).
        # Ninguna instalación aprobada por el usuario es sustituida.
        if os.environ.get("STEMMIDI_AUDIO_PROCESS", "1") == "1":
            from isolated_audio_runtime import IsolatedMidiSynth
            self._audio_engine=IsolatedMidiSynth(self)
            self._audio_engine.warm()
        else:
            self._audio_engine=LiveMidiSynth(self)
        self._audio_engine.error.connect(self.error)
        from piano_fantom_midi import FantomMidiTransport
        self._hardware_engine=FantomMidiTransport(self)
        self._hardware_engine.error.connect(self.error)
        self.engine=self._audio_engine
        self._scratch=tempfile.TemporaryDirectory(prefix="stemmidi_piano_live_")
        self._midi=Path(self._scratch.name)/"live_notes.mid"
        # El exportador Mido no comparte ni el hilo Qt ni el intérprete:
        # en un ThreadPool, ordenar miles de eventos aún retenía el GIL
        # cientos de milisegundos. Persistente QProcess con un único trabajo
        # y cola coalescida; el callback de respuesta vuelve a Qt.
        self._export_process=None
        if hasattr(self._audio_engine,"replace_timeline"):
            from midi_export_isolated_runtime import MidiExportProcess
            self._export_process=MidiExportProcess(self._scratch.name,self)
            self._export_process.exported.connect(
                self._finish_async_midi_refresh,Qt.QueuedConnection)
        self._refresh_generation=0
        self._refresh_pending=None
        self._refresh_busy=False
        self._refresh_closed=False
        self._presets={}
        self._rate=SimpleNamespace(currentIndex=lambda:0)
        # Use the configuration of the already integrated synthesis engine
        # as a base, without modifying the settings of MIDI→Audio.
        base=home.midi_to_audio
        keys=("max_polyphony","resampler","reverb","reverb_level","chorus",
            "chorus_level","midi_fx","gain_percent","transpose_semitones",
            "tempo_percent","delay_ms","comp_enabled","comp_threshold","comp_ratio",
            "comp_attack","comp_release","adsr_enabled","adsr_attack","adsr_decay",
            "adsr_sustain","adsr_release","eq_enabled","eq_bass","eq_mid",
            "eq_treble")
        self.config=SimpleNamespace(**{k:getattr(base,k) for k in keys})
        # Evitar heredar un CC64/CC11 fijo desde MIDI→Audio que anule
        # el pedal y la expresión presentes en el MIDI del piano roll.
        self.config.midi_fx=()
        self.config.rate=self._rate
        self.config.soundfont=getattr(base,"soundfont",None)
        self.config.preset_bank=0
        self.config.program_override=None
        self.config.override_channel=None
        self.config.hardware_midi_port=None
        self.config.output_device=None
        self.config.output_pair=0
        self._time_map=[(0.,0)]
        self._ticks=[0]
        self.duration_ticks=0
        self._loaded_preview=None

    @property
    def running(self):
        return self.engine.running
    @property
    def position_ms(self):
        return self.engine.position_ms

    def soundfont(self):
        return self.config.soundfont or system_soundfont()

    def select_soundfont(self,source):
        path=Path(source).expanduser().resolve()
        if not path.is_file() or path.suffix.lower()!=".sf2":
            raise ValueError("Selecciona un archivo SF2 válido")
        entries=presets(path)
        if not entries:raise ValueError("El SoundFont no contiene presets reproducibles")
        self.config.soundfont=path
        self._presets={}
        for bank,program,name in entries:
            key=(128,"Drums") if bank==128 else (bank,program//8)
            self._presets.setdefault(key,[]).append((bank,program,name))
        # If running, change only the SF2/program; no forced new playback.
        if self.running and self.engine is self._audio_engine:
            self.engine.update_settings()
        return self._presets

    def catalog(self):
        path=self.soundfont()
        if path is None:return {}
        if not self._presets:
            self.select_soundfont(path)
        return self._presets

    def _active_track_channel(self):
        editor=self.home.workbench.piano
        if editor.midi is None or not editor.tracks:return None
        track=editor.tracks[editor.track_index]
        channels=sorted({n["channel"] for n in track["notes"]})
        if not channels:channels=track.get("channels",[])
        return next((c for c in channels if c!=9),
                    9 if self.config.preset_bank==128 else
                    (channels[0] if channels else None))

    def select_preset(self,bank,program):
        self.config.preset_bank=int(bank)
        self.config.program_override=int(program)
        # Nunca aplicar un programa a los 15 canales: los acompañamientos
        # con programa propio deben conservar su timbre.
        self.config.override_channel=self._active_track_channel()
        if self.running and self.engine is self._audio_engine:
            self.engine.update_settings()

    def apply_instrument_to_midi(self):
        """Escribir el programa REAL en el editor, con Deshacer disponible.
        El archivo original sigue intacto hasta Añadir MIDI a la lista.
        """
        e=self.home.workbench.piano
        if e.midi is None or not e.tracks:
            self.error.emit("Selecciona primero un MIDI")
            return False
        bank=self.config.preset_bank
        program=self.config.program_override
        if program is None:
            self.error.emit("Elige primero un instrumento del SoundFont")
            return False
        e.snapshot()
        import mido
        changed=False
        # Aplicar únicamente a la pista activa; las otras no deben
        # convertirse al mismo preset de manera silenciosa.
        for track in (e.tracks[e.track_index],):
            channels=sorted({n["channel"] for n in track["notes"]})
            if not channels:continue
            if bank==128:
                # Canal 10 para kits de batería, sin inventar notas.
                for note in track["notes"]:
                    note["channel"]=9
                targets=[9]
            else:
                targets=[ch for ch in channels if ch!=9]
            if not targets:continue
            # Retirar únicamente los cambios del mismo programa/canales:
            # evitar que un program_change posterior restaure otro instrumento.
            track["other"]=[
                (tick,msg) for tick,msg in track["other"]
                if not (msg.type=="program_change"
                        and getattr(msg,"channel",-1) in targets)
                and not (msg.type=="control_change"
                         and getattr(msg,"channel",-1) in targets
                         and msg.control in (0,32))]
            for channel in targets:
                if bank not in (0,128):
                    # SF2 bank numbering: MSB/LSB.
                    track["other"].append((0,mido.Message(
                         "control_change",channel=channel,control=0,
                         value=min(127,bank//128),time=0)))
                    track["other"].append((0,mido.Message(
                         "control_change",channel=channel,control=32,
                         value=bank%128,time=0)))
                track["other"].append((0,mido.Message("program_change",
                                    channel=channel,program=program,time=0)))
            track["program"]=program
            track["channels"]=sorted({n["channel"] for n in track["notes"]})
            changed=True
        if not changed:
            self.error.emit("El MIDI no contiene notas compatibles con el instrumento")
            return False
        e.dirty=True
        e.update_track_list()
        e.redraw()  # Emite notesChanged y actualiza la vista en Inicio
        return True

    def _make_playback_file(self):
        from piano_roll import export_file
        e=self.home.workbench.piano
        if e.midi is None or not e.tracks:return None
        if not any(t["notes"] for t in e.tracks):return None
        export_file(e.midi,e.tracks,self._midi)
        return self._midi

    def _build_time_map(self,source):
        """Mapa temporal O(eventos-meta), sin mezclar ni copiar todas las notas.

        El transporte siempre reproduce la exportación de este mismo editor.
        Solo set_tempo cambia la relación ticks/segundos; convertir todos
        los note_on/off mediante merge_tracks() DOS veces bloqueaba Qt cada
        vez que se generaba una nueva sección neuronal.
        """
        editor=self.home.workbench.piano
        if editor.midi is None:
            self._map=[(0.,0,500000)]
            self._seconds=[0.]
            self._ticks_per_beat=480
            self.duration_ticks=0
            return
        tpb=max(1,int(editor.midi.ticks_per_beat))
        changes=[]
        end_tick=0
        for index,track in enumerate(editor.tracks):
            for tick,msg in track.get("other",()):
                tick=max(0,int(tick))
                end_tick=max(end_tick,tick)
                if msg.type=="set_tempo":
                    changes.append((tick,index,max(1,int(msg.tempo))))
            for note in track.get("notes",()):
                end_tick=max(end_tick,int(note["end"]))
        # En empates conserva el orden de pista que implementa mido.merge_tracks.
        changes.sort()
        seconds=0.
        previous_tick=0
        tempo=500000
        points=[(0.,0,tempo)]
        for tick,_index,new_tempo in changes:
            if tick>previous_tick:
                seconds+=(tick-previous_tick)*tempo/(1_000_000*tpb)
            previous_tick=tick
            tempo=new_tempo
            if points[-1][1]==tick:
                points[-1]=(seconds,tick,tempo)
            else:
                points.append((seconds,tick,tempo))
        self._map=points
        self._seconds=[s for s,_,_ in points]
        self.duration_ticks=end_tick
        self._ticks_per_beat=tpb

    def position_tick(self):
        if not self.running:return 0
        seconds=self.engine.position_ms/1000*self.engine._tempo
        index=max(0,bisect.bisect_right(self._seconds,seconds)-1)
        sec,tick,tempo=self._map[index]
        return min(self.duration_ticks,max(0,
           int(tick+(seconds-sec)*1_000_000*self._ticks_per_beat/tempo)))

    def play(self):
        if self.running:
            if self.engine.paused:self.engine.pause()
            return True
        path=self._make_playback_file()
        if path is None:
            self.error.emit("Selecciona un MIDI que contenga notas")
            return False
        self._build_time_map(path)
        selected_engine=(self._hardware_engine
             if getattr(self.config,"hardware_midi_port",None)
             else self._audio_engine)
        if self.engine is not selected_engine:
            self.engine.stop()
            self.engine=selected_engine
        # Pistas de canción: cada canal conserva su SF2 independiente.
        editor=self.home.workbench.piano
        channel_fonts={}
        for track in editor.tracks:
            source=track.get("_role_soundfont")
            if not source:continue
            for channel in {int(n["channel"]) for n in track.get("notes",())}:
                previous=channel_fonts.get(channel)
                if previous and previous!=str(source):
                    self.error.emit("Canal MIDI compartido por dos SoundFonts: "+str(channel+1))
                    return False
                channel_fonts[channel]=str(source)
        self.config.channel_soundfonts=channel_fonts
        # Instrumento escogido solo sobre el canal de la pista activa.
        # Los demás canales se reproducen con el program_change del MIDI.
        self.config.override_channel=self._active_track_channel()
        # Stop generic output to prevent hearing a second accompaniment.
        self.home.player.stop()
        self.home._sep_listen.stop()
        return self.engine.start(path,self.config)

    def apply_role_soundfont_live(self,channels,path,bank,program):
        """Retimbrar canales en ejecución sin detener notas de otras pistas."""
        if not self.running:return True
        try:
            if self.engine is self._audio_engine:
                return self._audio_engine.change_role_voices(
                    channels,path,int(bank),int(program))
            if self.engine is self._hardware_engine:
                # Los SF2 son de software. La salida MIDI hardware recibe
                # exclusivamente cambio banco/programa de su canal.
                for ch in sorted(channels):
                    if int(bank)!=128:
                        self._hardware_engine._send(mido.Message(
                            'control_change',channel=int(ch),control=0,
                            value=int(bank)//128))
                        self._hardware_engine._send(mido.Message(
                            'control_change',channel=int(ch),control=32,
                            value=int(bank)%128))
                    self._hardware_engine._send(mido.Message(
                        'program_change',channel=int(ch),program=int(program)))
                return True
        except (OSError,ValueError,RuntimeError) as exc:
            self.error.emit('No se pudo cambiar instrumento en vivo: '+str(exc))
            return False
        return False

    def audition_controller(self,mode,value,channels,note_pitch=None):
        """Audition the chosen CC on the live Piano Roll route immediately.

        The preview changes the synthesizer only. Apply/save modifies actual
        MIDI events; changing sliders without Apply does not write the file.
        """
        if not self.running:return False
        value=max(0,min(127,round(value)))
        mode="pitchbend" if mode=="vibrato" else mode
        cc={"modulation":1,"pan":10,"expression":11,
            "sustain":64,"portamento":65,"portatime":5}
        messages=[]
        for ch in sorted({int(c) for c in channels if 0<=int(c)<=15}):
            if mode in cc:
                controller=cc[mode]
                val=127 if controller in (64,65) and value>=64 else (
                    0 if controller in (64,65) else value)
                messages.append(mido.Message("control_change",channel=ch,
                              control=controller,value=val,time=0))
            elif mode=="pitchbend":
                messages.append(mido.Message("pitchwheel",channel=ch,
                    pitch=max(-8192,min(8191,round(value*16383/127)-8192))))
            elif mode=="pressure":
                if note_pitch is None:
                    messages.append(mido.Message("aftertouch",channel=ch,
                                                 value=value))
                else:
                    messages.append(mido.Message("polytouch",channel=ch,
                              note=int(note_pitch),value=value))
        if not messages:return False
        if self.engine is self._audio_engine and hasattr(self.engine, "send_message"):
            for message in messages:self.engine.send_message(message)
        elif self.engine is self._audio_engine and self.engine._synth is not None:
            for message in messages:self.engine._dispatch(message)
        elif self.engine is self._hardware_engine:
            for message in messages:self._hardware_engine._send(message)
        else:return False
        return True

    def _kick_async_midi_refresh(self):
        if (self._refresh_busy or self._refresh_pending is None or
                self._refresh_closed or self._export_process is None):
            return
        token,snapshot=self._refresh_pending
        self._refresh_pending=None
        self._refresh_busy=True
        path=Path(self._scratch.name)/f"live_refresh_{token}.mid"
        try:
            if not self._export_process.submit(token,snapshot,path):
                raise RuntimeError("Exportador MIDI no disponible")
        except (OSError,RuntimeError,ValueError) as error:
            self._refresh_busy=False
            self.error.emit("No se pudo exportar MIDI: "+str(error))
            self._kick_async_midi_refresh()

    @Slot(int,str,str)
    def _finish_async_midi_refresh(self,token,path,error):
        if self._refresh_closed:return
        self._refresh_busy=False
        if token==self._refresh_generation and self.running and (
                self.engine is self._audio_engine):
            if error:
                self.error.emit("No se pudo actualizar MIDI: "+error)
            else:
                # El archivo ya está completamente escrito por otro hilo.
                # La IA y CoreAudio siguen en procesos independientes.
                self._audio_engine.replace_timeline(path)
        # Si se produjeron diez ediciones mientras exportábamos, ejecutar
        # únicamente la última instantánea; los intermedios se descartan.
        self._kick_async_midi_refresh()

    def refresh_edited_midi(self):
        """Live-update the Piano Roll timeline and sounding controller values.

        Only this PianoRealtime instance is changed; no shared MIDI/audio
        engine class, other tabs or files are modified. In-place update does
        not restart the FluidSynth stream or interrupt its sounding notes.
        """
        if not self.running:return False
        engine=self.engine
        if hasattr(engine,"replace_timeline"):
            editor=self.home.workbench.piano
            if editor.midi is None or not editor.tracks:return False
            try:
                # Qt captura el estado por pickle en milisegundos;
                # la exportación completa de Mido se hace en otro proceso.
                snapshot=pickle.dumps(
                    (int(editor.midi.ticks_per_beat),editor.tracks),
                    protocol=pickle.HIGHEST_PROTOCOL)
                self._build_time_map(None)
                self._refresh_generation+=1
                self._refresh_pending=(self._refresh_generation,snapshot)
                self._kick_async_midi_refresh()
                return True
            except (OSError,ValueError,TypeError,pickle.PickleError) as exc:
                self.error.emit("Error preparando MIDI actualizado: "+str(exc))
                return False
        # Backend original y teclado MIDI hardware: conserva comportamiento.
        source=self._make_playback_file()
        if source is None:return False
        self._build_time_map(source)
        position_sec=(engine.position_ms/1000)*max(.01,engine._tempo)
        events,duration=LiveMidiSynth._timeline(source)
        new_times=[at for at,_ in events]
        current=bisect.bisect_right(new_times,position_sec)
        old_events=engine._events
        old_times=engine._times
        old_current=bisect.bisect_right(old_times,position_sec)
        def controller_state(subset):
            result={}
            for at,msg in subset:
                ch=getattr(msg,"channel",None)
                if ch is None:continue
                if msg.type=="control_change":
                    if msg.control in (0,32):continue
                    key=(ch,"cc",msg.control)
                elif msg.type=="pitchwheel":key=(ch,"bend",0)
                elif msg.type=="polytouch":key=(ch,"poly",msg.note)
                elif msg.type=="aftertouch":key=(ch,"pressure",0)
                else:continue
                result[key]=msg
            return result
        old_state=controller_state(old_events[:old_current])
        new_state=controller_state(events[:current])
        engine._events=events
        engine._times=new_times
        engine._index=current
        engine._duration_ms=max(1,int(duration*1000/max(.01,engine._tempo)))
        if engine is self._audio_engine and engine._synth is not None:
            # Real-time parameter audition for existing sustained voices.
            # Explicit CC64 off releases the pedal. Reset only controller
            # types that were removed, retaining all unaffected channels.
            defaults={1:0,5:40,10:64,11:127,64:0,65:0}
            for key in old_state.keys()|new_state.keys():
                previous=old_state.get(key)
                updated=new_state.get(key)
                if updated==previous:continue
                ch,kind,number=key
                if updated is None:
                    if kind=="cc":
                        updated=mido.Message("control_change",
                            channel=ch,control=number,
                            value=defaults.get(number,0))
                    elif kind=="bend":
                        updated=mido.Message("pitchwheel",channel=ch,pitch=0)
                    elif kind=="poly":
                        updated=mido.Message("polytouch",
                                              channel=ch,note=number,value=0)
                    elif kind=="pressure":
                        updated=mido.Message("aftertouch",channel=ch,value=0)
                if updated is not None:engine._dispatch(updated)
        elif engine is self._hardware_engine:
            # The external MIDI synth receives updated controllers as well;
            # scheduling continues with the new MIDI time line on next play.
            pass
        return True

    def pause(self):
        if self.running:self.engine.pause()
    def stop(self):
        # Las exportaciones en vuelo no deben modificar un Play posterior.
        self._refresh_generation+=1
        self._refresh_pending=None
        self.engine.stop()
    def seek(self,fraction):
        if self.running:self.engine.seek(int(self.engine.duration_ms*max(0.,min(1.,fraction))))

    def seek_tick(self,tick):
        """Cambiar de posición sin interrumpir la síntesis SF2 activa."""
        e=self.home.workbench.piano
        if e.midi is None:return
        if self.running:
            seconds=e.tick_to_seconds(max(0,int(tick)))
            speed=max(.01,float(self.engine._tempo))
            self.engine.seek(round(seconds*1000/speed))
    def close(self, wait=True):
        self.stop()
        self._refresh_closed=True
        self._refresh_pending=None
        if hasattr(self._audio_engine,"shutdown"):self._audio_engine.shutdown(wait=wait)
        else:self._audio_engine.stop()
        self._hardware_engine.stop()
        # Detener proceso externo antes de borrar snapshots privados.
        if self._export_process is not None:
            self._export_process.close(wait=wait)
        self._scratch.cleanup()
