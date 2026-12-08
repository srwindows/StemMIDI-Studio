"""Editable note-local MIDI 1 expression curves, including polyphonic channel safety.

Curve points are stored as real MIDI events inside track['other']; saving and
reopening MIDI retains the curve without any private metadata dependency.
"""
from __future__ import annotations
import copy
import math
import mido

MODE_INFO={
    "modulation":("CC1 modulación",0),
    "expression":("CC11 expresión",127),
    "pan":("CC10 panorama",64),
    "pitchbend":("Afinación/pitch bend (±2 semitonos)",64),
    "pressure":("Presión por nota",0),
    "sustain":("CC64 sustain",0),
    "portamento":("CC65 portamento",0),
    "portatime":("CC5 tiempo portamento",40),
}
CC_NUMBERS={"modulation":1,"expression":11,"pan":10,
            "sustain":64,"portamento":65,"portatime":5}
def _is_mode_message(message,mode,note):
    if mode in CC_NUMBERS:
        return message.type=="control_change" and message.control==CC_NUMBERS[mode]
    if mode=="pitchbend":
        return message.type=="pitchwheel"
    if mode=="pressure":
        return message.type=="polytouch" and message.note==int(note["pitch"])
    return False

def _level(msg,mode):
    if mode=="pitchbend":
        return max(0,min(127,int(round((msg.pitch+8192)*127/16383))))
    return int(msg.value)

def note_curve_points(editor,index,mode):
    """Return normalized x (0..1), y (0..127) of actual MIDI events."""
    if mode=="vibrato":
        mode="pitchbend"
    if not editor.tracks or mode not in MODE_INFO and mode!="velocity":
        return []
    notes=editor.current_notes
    if not 0<=index<len(notes):
        return []
    n=notes[index]
    if mode=="velocity":
        v=max(1,min(127,int(n["velocity"])))
        return [(0.,v),(1.,v)]
    start,end=int(n["start"]),int(n["end"])
    duration=max(1,end-start)
    track=editor.tracks[editor.track_index]
    data=[]
    prior=None
    for tick,msg in track.get("other",()):
        if getattr(msg,"channel",None)!=int(n["channel"]):
            continue
        if not _is_mode_message(msg,mode,n):
            continue
        if tick<start:
            prior=_level(msg,mode)
        if start<=tick<=end:
            data.append(((tick-start)/duration,_level(msg,mode)))
    if not data:
        return []
    if data[0][0]>0:
        data.insert(0,(0.,prior if prior is not None else data[0][1]))
    if data[-1][0]<1:
        data.append((1.,data[-1][1]))
    return data

def _interpolate(points,x):
    # Original drawn points may run backward; sort by note-local time.
    if x<=points[0][0]:return points[0][1]
    for a,b in zip(points,points[1:]):
        if x<=b[0]:
            fraction=(x-a[0])/max(.000001,b[0]-a[0])
            return a[1]+fraction*(b[1]-a[1])
    return points[-1][1]

def apply_note_curve(editor,indices,mode,points):
    """Undoable gesture for one note or an entire multiselection.

    MIDI 1 channel controllers and pitch bend must not affect overlapping
    notes: assign a free melodic channel when required. Pressure is true
    note-key polytouch and may remain on its original MIDI channel.
    """
    from piano_roll_note_properties import _isolate_note_channel, _msg
    if mode=="vibrato":
        mode="pitchbend"
    if mode=="velocity":
        from piano_roll_note_properties import edit_notes
        if not points:return 0
        return edit_notes(editor,indices,{"velocity":round(points[-1][1])})
    if not editor.tracks or mode not in MODE_INFO:
        return 0
    selected=sorted(set(int(i) for i in indices
                        if 0<=int(i)<len(editor.current_notes)))
    if not selected or not points:
        return 0
    fixed=sorted((max(0.,min(1.,float(x))),
                  max(0.,min(127.,float(y)))) for x,y in points)
    # Same-time points retain last brush value.
    ordered=[]
    for x,y in fixed:
        if ordered and abs(x-ordered[-1][0])<.000001:
            ordered[-1]=(x,y)
        else:
            ordered.append((x,y))
    if not ordered:return 0
    proposed=copy.deepcopy(editor.tracks)
    track=proposed[editor.track_index]
    for index in selected:
        note=track["notes"][index]
        start=int(note["start"])
        end=int(note["end"])
        duration=max(1,end-start)
        if mode!="pressure":
            _isolate_note_channel(proposed,track,note)
        channel=int(note["channel"])
        track["other"]=[
            (tick,msg) for tick,msg in track["other"]
            if not (start<=tick<=end
                and getattr(msg,"channel",None)==channel
                and _is_mode_message(msg,mode,note))]
        # A curve is a finite set of real MIDI events, not a UI decoration.
        # At most 128 intermediate samples, density scales to note length.
        tpb=max(1,int(editor.ticks_per_beat))
        step=max(1,tpb//16)
        count=max(1,min(128,math.ceil(duration/step)))
        ticks=sorted(set(start+round(duration*i/count)
                         for i in range(count+1)))
        if mode=="pitchbend":
            # Standard ±2 semitone pitch-bend sensitivity; no unsupported
            # MPE claim for ordinary MIDI 1 devices.
            for cc,val in ((101,0),(100,0),(6,2),(38,0),
                           (101,127),(100,127)):
                _msg(track,start,"control_change",channel,control=cc,value=val)
        previous=None
        for tick in ticks:
            if tick>=end:break
            fraction=(tick-start)/duration
            value=round(_interpolate(ordered,fraction))
            if mode=="pitchbend":
                value=max(-8192,min(8191,round(value*16383/127)-8192))
            elif mode in ("sustain","portamento"):
                value=127 if value>=64 else 0
            # No useless stream of 128 identical CCs for a flat line;
            # dense automation is retained only where it actually changes.
            if value==previous:
                continue
            previous=value
            if mode=="pitchbend":
                _msg(track,tick,"pitchwheel",channel,pitch=value)
            elif mode=="pressure":
                _msg(track,tick,"polytouch",channel,
                     note=int(note["pitch"]),value=value)
            else:
                _msg(track,tick,"control_change",channel,
                     control=CC_NUMBERS[mode],value=value)
        neutral=MODE_INFO[mode][1]
        if mode=="pitchbend":
            _msg(track,end,"pitchwheel",channel,pitch=0)
        elif mode=="pressure":
            _msg(track,end,"polytouch",channel,
                 note=int(note["pitch"]),value=0)
        else:
            _msg(track,end,"control_change",channel,
                 control=CC_NUMBERS[mode],value=neutral)
    track["other"].sort(key=lambda item:item[0])
    editor.snapshot()
    editor.tracks=proposed
    editor.dirty=True
    editor.update_track_list()
    editor.selected_indices=set(selected)
    editor.selected_index=selected[0]
    editor.redraw()
    return len(selected)


def delete_note_curves(editor,indices,mode):
    """Remove ONLY the selected controller events for selected notes.

    Reject unsafe clearing of a shared channel when unselected overlapping
    notes could hear an unintended change. One Undo restores the operation.
    """
    if mode=="vibrato":mode="pitchbend"
    if mode not in MODE_INFO:return 0
    keys=sorted(set(int(i) for i in indices
                    if 0<=int(i)<len(editor.current_notes)))
    if not keys:return 0
    proposed=copy.deepcopy(editor.tracks)
    track=proposed[editor.track_index]
    deleted=0
    for index in keys:
        note=track["notes"][index]
        start,end=int(note["start"]),int(note["end"])
        ch=int(note["channel"])
        if mode!="pressure":
            conflicts=[other for j,other in enumerate(track["notes"])
                       if j not in keys and int(other["channel"])==ch
                       and int(other["start"])<end and start<int(other["end"])]
            if conflicts:
                raise ValueError(
                    "No se puede borrar un controlador de canal compartido "
                    "sin alterar otras notas simultáneas. Selecciona todas "
                    "las notas afectadas o usa canales independientes.")
        before=len(track["other"])
        track["other"]=[(tick,msg) for tick,msg in track["other"]
                        if not (start<=tick<=end
                         and getattr(msg,"channel",None)==ch
                         and _is_mode_message(msg,mode,note))]
        deleted+=before-len(track["other"])
    if not deleted:return 0
    editor.snapshot()
    editor.tracks=proposed
    editor.dirty=True
    editor.update_track_list()
    editor.selected_indices=set(keys)
    editor.selected_index=keys[0]
    editor.redraw()
    return deleted
