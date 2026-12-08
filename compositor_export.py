"""Exportación MIDI o audio multipista del Compositor.

Solo dentro de esta pestaña: nombre, destino y formato elegibles.
Codificación a través del FFmpeg integrado, MIDI SMF tipo 1 con tempo.
"""
from __future__ import annotations
from pathlib import Path
from copy import deepcopy
import math,os,tempfile,subprocess
from PySide6.QtCore import QThread,Signal

FORMATS={
    ".wav":("WAV PCM 24-bit","pcm_s24le","wav",None),
    ".flac":("FLAC sin pérdida","flac","flac",None),
    ".mp3":("MP3 320 kbps","libmp3lame","mp3","320k"),
    ".ogg":("OGG Vorbis","libvorbis","ogg","256k"),
    ".aiff":("AIFF PCM 24-bit","pcm_s24be","aiff",None),
    ".aif":("AIFF PCM 24-bit","pcm_s24be","aiff",None),
    ".m4a":("M4A AAC 256 kbps","aac","ipod","256k"),
}
FILTERS=[
    ("WAV sin pérdida","*.wav",".wav"),
    ("FLAC sin pérdida","*.flac",".flac"),
    ("MP3","*.mp3",".mp3"),
    ("OGG Vorbis","*.ogg",".ogg"),
    ("AIFF","*.aiff",".aiff"),
    ("M4A (AAC)","*.m4a",".m4a"),
    ("MIDI multipista (solo pistas MIDI)","*.mid",".mid"),
]
def file_filters():
    return ";;".join(f"{title} ({pattern})" for title,pattern,ext in FILTERS)
def extension_for_filter(selected):
    for title,pattern,extension in FILTERS:
        if selected==f"{title} ({pattern})":return extension
    return ".wav"
def resolve_target(name,selected):
    """El filtro seleccionado manda si no se ha escrito extensión válida."""
    p=Path(name).expanduser()
    extension=p.suffix.lower()
    if extension not in set(FORMATS)|{".mid",".midi"}:
        return p.with_suffix(extension_for_filter(selected))
    return p

def _midi_events(source,clip,bpm):
    """Crop a MIDI clip, carrying its active notes and channel state.
    No orphan note-offs, no lost program/bank, and no attacks beyond the trim.
    """
    import mido
    midi=mido.MidiFile(str(source))
    tempo=500000;seconds=0.;first=float(clip["offset"]);end=first+float(clip["duration"])
    origin=round(float(clip["beat"])*480)
    active={};state={};emitted=[];started=False
    def key(m):
        ch=getattr(m,"channel",None)
        if ch is None:return None
        if m.type=="control_change":return (ch,m.type,m.control)
        if m.type in ("program_change","pitchwheel","aftertouch"):return(ch,m.type,0)
        return None
    def begin():
        nonlocal started
        if started:return
        started=True
        for m in sorted(state.values(),key=lambda m:(m.channel,0 if m.type=="control_change" and m.control in (0,32) else 1 if m.type=="program_change" else 2)):
            emitted.append((origin,m.copy(time=0)))
        for m in active.values():emitted.append((origin,m.copy(time=0)))
    for m in mido.merge_tracks(midi.tracks):
        seconds+=mido.tick2second(m.time,midi.ticks_per_beat,tempo)
        if m.type=="set_tempo":tempo=m.tempo;continue
        if m.is_meta:continue
        if seconds>=end-1e-8:break
        before=seconds<first-1e-8
        if not before:begin()
        k=key(m)
        if k is not None:state[k]=m.copy(time=0)
        note_key=(getattr(m,"channel",0),getattr(m,"note",None))
        attack=m.type=="note_on" and m.velocity>0
        release=m.type=="note_off" or (m.type=="note_on" and m.velocity==0)
        if attack:
            if note_key in active and not before:
                at=origin+round(max(0.,seconds-first)*bpm/60*480)
                emitted.append((at,mido.Message("note_off",channel=note_key[0],note=note_key[1],velocity=0,time=0)))
            active[note_key]=m.copy(time=0)
        elif release:
            if note_key not in active:continue
            active.pop(note_key)
        if not before:
            at=origin+round(max(0.,seconds-first)*bpm/60*480)
            emitted.append((at,m.copy(time=0)))
    begin()
    stop=origin+round((end-first)*bpm/60*480)
    for channel,note in active:
        emitted.append((stop,mido.Message("note_off",channel=channel,note=note,velocity=0,time=0)))
    # Release sustain if a clip ends with the pedal held.
    for k,m in state.items():
        if m.type=="control_change" and m.control==64 and m.value>=64:
            emitted.append((stop,mido.Message("control_change",channel=m.channel,control=64,value=0,time=0)))
    return emitted

def export_midi(session,target,stop_check=lambda:False):
    import mido
    tracks=[t for t in session.audible() if t["type"]=="midi" and t["clips"]]
    if not tracks:raise ValueError("El proyecto no contiene pistas MIDI audibles")
    mid=mido.MidiFile(type=1,ticks_per_beat=480)
    meta=mido.MidiTrack()
    meta.append(mido.MetaMessage("track_name",name="StemMIDI Studio Compositor"))
    meta.append(mido.MetaMessage("set_tempo",tempo=mido.bpm2tempo(
                session.state["bpm"]),time=0))
    meta.append(mido.MetaMessage("time_signature",numerator=4,
                    denominator=4,time=0))
    meta.append(mido.MetaMessage("end_of_track",time=0))
    mid.tracks.append(meta)
    for track in tracks:
        if stop_check():raise InterruptedError("Exportación MIDI cancelada")
        output=mido.MidiTrack()
        output.append(mido.MetaMessage("track_name",
                      name=track["name"][:110],time=0))
        events=[]
        from compositor_clip_loop_sources import effective_source
        for clip in sorted(track["clips"],key=lambda c:(c["beat"],c["id"])):
            if stop_check():raise InterruptedError("Exportación MIDI cancelada")
            virtual,source=effective_source(session,track,clip)
            if not source.is_file():raise FileNotFoundError(source)
            events.extend(_midi_events(source,virtual,session.state["bpm"]))
        events.sort(key=lambda e:(e[0],0 if e[1].type=="note_off" or (e[1].type=="note_on" and e[1].velocity==0) else 1))
        previous=0
        for at,message in events:
            at=max(previous,at)
            output.append(message.copy(time=at-previous))
            previous=at
        output.append(mido.MetaMessage("end_of_track",time=0))
        mid.tracks.append(output)
    target=Path(target)
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent,suffix=".mid",
                                     prefix=".stemmidi_",delete=False) as handle:
        tmp=Path(handle.name)
    try:
        mid.save(str(tmp))
        if stop_check():raise InterruptedError("Exportación cancelada")
        os.replace(tmp,target)
    finally:
        tmp.unlink(missing_ok=True)
    return target

def export_audio(session,target,stop_check=lambda:False):
    from compositor_session import native_audio_tool
    from compositor_render import render,_run_cancelable
    target=Path(target)
    ext=target.suffix.lower()
    if ext not in FORMATS:raise ValueError("Formato de audio no disponible: "+ext)
    _,codec,container,bitrate=FORMATS[ext]
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="compositor_export_") as temp:
        master=Path(temp)/"master.wav"
        render(session,master,stop_check=stop_check)
        if stop_check():raise InterruptedError("Exportación cancelada")
        part=target.with_name("."+target.name+".part")
        try:
            cmd=[native_audio_tool("ffmpeg"),"-hide_banner","-nostdin",
                 "-v","error","-y","-i",str(master),"-map","0:a:0",
                 "-c:a",codec,"-ar","44100"]
            if bitrate:cmd.extend(("-b:a",bitrate))
            cmd.extend(("-f",container,str(part)))
            _run_cancelable(cmd,stop_check,1200)
            if not part.is_file() or part.stat().st_size<100:
                raise RuntimeError("El codificador no generó audio válido")
            os.replace(part,target)
        finally:
            part.unlink(missing_ok=True)
    return target

class FlexibleExportWorker(QThread):
    finished_export=Signal(str,str)
    def __init__(self,session,target,parent=None):
        super().__init__(parent)
        from compositor_session import CompositorSession
        self.snapshot=CompositorSession()
        self.snapshot.project=session.project
        self.snapshot.state=deepcopy(session.state)
        self.target=Path(target)
        self.cancel_requested=False
    def cancel(self):
        self.cancel_requested=True
    def run(self):
        try:
            if self.target.suffix.lower() in (".mid",".midi"):
                result=export_midi(self.snapshot,self.target,
                            lambda:self.cancel_requested)
            else:
                result=export_audio(self.snapshot,self.target,
                            lambda:self.cancel_requested)
            self.finished_export.emit(str(result),"")
        except Exception as exc:
            self.finished_export.emit("",str(exc))
