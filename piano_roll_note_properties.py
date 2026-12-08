"""Per-note properties for MIDI 1, with channel isolation where required.

MIDI 1 is channel-based for pitch bend, CC and expression. Rather than
pretending it supports per-note bends in chords, isolate any overlapping
selected note to a free MIDI channel, copying the track program/bank.
Polyphonic aftertouch (polytouch) remains note-specific on one channel.
"""
from __future__ import annotations

import copy
import math
import mido
from PySide6.QtCore import Qt,QSignalBlocker
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QGridLayout,QLabel,QCheckBox,
    QSpinBox,QDoubleSpinBox,QSlider,QHBoxLayout,QDialogButtonBox,QMessageBox,QFrame,
    QWidget,QSizePolicy)


def _intervals(tracks):
    return [n for tr in tracks for n in tr['notes']]


def _channel_conflicts(notes,selected,channel):
    return any((other is not selected
                and int(other['channel'])==channel
                and other['start']<selected['end']
                and selected['start']<other['end']) for other in notes)


def _unused_channel(tracks,start,end):
    globally_used={int(note['channel'])
         for tr in tracks for note in tr['notes']}
    globally_used.update(int(msg.channel)
         for tr in tracks for tick,msg in tr['other']
         if hasattr(msg,'channel'))
    # Prefer free channels across the whole song, but when editing long
    # compositions reuse a channel that is FREE DURING THIS NOTE.
    # A project must not run out of channels after 15 sequential notes.
    melodic=[c for c in range(16) if c!=9]
    candidates=[c for c in melodic if c not in globally_used]
    candidates+= [c for c in melodic if c in globally_used]
    for candidate in candidates:
        if any(n['channel']==candidate and
               n['start']<end and start<n['end']
               for tr in tracks for n in tr['notes']):
            continue
        # Avoid a channel with externally authored program/CCs that change
        # during the selected interval.
        if any(getattr(msg,'channel',None)==candidate
               and start<=tick<end
               and msg.type in ('program_change','pitchwheel')
               for tr in tracks for tick,msg in tr['other']):
            continue
        return candidate
    return None


def _isolate_note_channel(tracks,track,note):
    """Assign a free MIDI channel only when other notes would be altered."""
    ch=int(note['channel'])
    if not _channel_conflicts(_intervals(tracks),note,ch):
        return ch
    target=_unused_channel(tracks,int(note['start']),int(note['end']))
    if target is None:
        raise ValueError(
            'No quedan canales MIDI libres para afinar individualmente '
            'estas notas simultáneas. MIDI 1 solo dispone de 15 canales melódicos.')
    # Recreate the instrument on the new channel before its first note.
    original=int(track.get('program',0))
    original_bank0=0
    original_bank32=0
    for _tick,event in track['other']:
        if getattr(event,'channel',None)!=ch:continue
        if event.type=='program_change':original=int(event.program)
        if event.type=='control_change' and event.control==0:
            original_bank0=int(event.value)
        if event.type=='control_change' and event.control==32:
            original_bank32=int(event.value)
    note['channel']=target
    track.setdefault('channels',[]).append(target)
    track['channels']=sorted(set(track['channels']))
    for control,value in ((0,original_bank0),(32,original_bank32)):
        track['other'].append((int(note['start']),mido.Message('control_change',
                                channel=target,control=control,value=value,time=0)))
    track['other'].append((int(note['start']),mido.Message(
        'program_change',channel=target,program=original,time=0)))
    return target


def _msg(track,tick,typ,channel,**kwargs):
    track['other'].append((max(0,int(tick)),
                            mido.Message(typ,channel=int(channel),
                                         time=0,**kwargs)))


def edit_notes(editor,indices,changes):
    """Atomic, undoable multi-note edit. Returns count of notes changed.

    Supported options: velocity, semitones, cents, offset_ticks,
    duration_ticks, modulation, expression, pan, pressure,
    sustain, portamento, portamento_time, vibrato_rate, vibrato_depth.
    Options are applied to EACH selected note, never to all tracks.
    """
    if editor.midi is None or not editor.tracks:return 0
    indices=sorted(set(int(i) for i in indices))
    notes=editor.current_notes
    indices=[i for i in indices if 0<=i<len(notes)]
    opts={k:v for k,v in changes.items() if v is not None}
    if not indices or not opts:return 0
    # Validate all chosen values on a copy before committing a snapshot.
    proposed=copy.deepcopy(editor.tracks)
    active=proposed[editor.track_index]
    selected=[active['notes'][i] for i in indices]
    for note in selected:
        old_start=int(note['start'])
        if 'semitones' in opts:
            note['pitch']=max(0,min(127,int(note['pitch'])+
                                        int(opts['semitones'])))
        if 'offset_ticks' in opts:
            shift=int(opts['offset_ticks'])
            note['start']=max(0,old_start+shift)
            note['end']=max(note['start']+1,int(note['end'])+
                                      (note['start']-old_start))
        if 'duration_ticks' in opts:
            note['end']=int(note['start'])+max(1,int(opts['duration_ticks']))
        if 'velocity' in opts:
            note['velocity']=max(1,min(127,int(opts['velocity'])))
    # MIDI CCs, pitchwheel and sustain are CHANNEL events. Allocate a free
    # channel when any other active note overlaps, protecting polyphony.
    needs_isolation=any(name in opts for name in (
        'cents','vibrato_depth','modulation','expression','pan',
        'sustain','portamento','portamento_time'))
    if needs_isolation:
        for note in selected:
            _isolate_note_channel(proposed,active,note)
    tpb=max(1,editor.ticks_per_beat)
    bpm=max(20.,editor.current_bpm())
    for note in selected:
        start=int(note['start']);end=int(note['end'])
        ch=int(note['channel'])
        pitch=int(note['pitch'])
        # Applying a property twice REPLACES its earlier automation in
        # this note's time window instead of stacking contradictory bends.
        control_numbers={
          'modulation':1,'expression':11,'pan':10,'sustain':64,
          'portamento':65,'portamento_time':5}
        overwrite_cc={num for key,num in control_numbers.items()
                      if key in opts}
        overwrite_bend=('cents' in opts or 'vibrato_depth' in opts)
        overwrite_pressure=('pressure' in opts)
        if overwrite_cc or overwrite_bend or overwrite_pressure:
            active['other']=[(at,msg) for at,msg in active['other']
              if not (start<=at<=end
                   and getattr(msg,'channel',None)==ch
                   and (
                       (overwrite_bend and msg.type=='pitchwheel')
                       or (overwrite_pressure and msg.type=='polytouch'
                           and getattr(msg,'note',pitch)==pitch)
                       or (msg.type=='control_change'
                           and getattr(msg,'control',-1) in overwrite_cc)
                   ))]
        if 'pressure' in opts:
            pressure=max(0,min(127,int(opts['pressure'])))
            _msg(active,start,'polytouch',ch,note=pitch,value=pressure)
            _msg(active,end,'polytouch',ch,note=pitch,value=0)
        controls=(
            ('modulation',1,0),('expression',11,127),
            ('pan',10,64),('sustain',64,0),
            ('portamento',65,0),('portamento_time',5,0))
        for key,number,reset in controls:
            if key not in opts:continue
            value=int(opts[key])
            if key in ('sustain','portamento'):
                value=127 if bool(value) else 0
            value=max(0,min(127,value))
            _msg(active,start,'control_change',ch,control=number,value=value)
            # Restore channel to its standard neutral state on note end.
            _msg(active,end,'control_change',ch,control=number,value=reset)
        if 'cents' in opts or 'vibrato_depth' in opts:
            cents=max(-200.,min(200.,float(opts.get('cents',0))))
            depth=max(0.,min(200.,float(opts.get('vibrato_depth',0))))
            rate=max(.1,min(20.,float(opts.get('vibrato_rate',5.))))
            # Standard pitchbend range ±2 semitones. Send RPN pitch-bend
            # sensitivity to make GM/FluidSynth interpret it consistently.
            for cc,value in ((101,0),(100,0),(6,2),(38,0),(101,127),(100,127)):
                _msg(active,start,'control_change',ch,control=cc,value=value)
            step=max(1,round(tpb*bpm/60/40))
            ticks=range(start,end,step)
            for tick in ticks:
                seconds=(tick-start)*60/(tpb*bpm)
                offset=cents+depth*math.sin(2*math.pi*rate*seconds)
                pitchval=max(-8192,min(8191,round(offset*8192/200)))
                _msg(active,tick,'pitchwheel',ch,pitch=pitchval)
            _msg(active,end,'pitchwheel',ch,pitch=0)
    active['other'].sort(key=lambda item:item[0])
    editor.snapshot()
    editor.tracks=proposed
    editor.dirty=True
    editor.update_track_list()
    editor.selected_indices=set(indices)
    editor.selected_index=indices[0]
    editor.redraw()
    return len(indices)


class NotePropertiesDialog(QDialog):
    def __init__(self,editor,indices,parent=None):
        super().__init__(parent or editor)
        self.editor=editor
        self.indices=list(indices)
        self.setWindowTitle(
            'Propiedades de nota MIDI' if len(indices)==1 else
            f'Propiedades de {len(indices)} notas MIDI seleccionadas')
        # The two columns must display COMPLETE labels; a 550 px popup
        # clipped semitone/vibrato/portamento descriptions.
        self.resize(1020,660)
        self.setMinimumWidth(850)
        self.setMaximumHeight(850)
        self.setStyleSheet("""
            QDialog{background:#091f34;color:#d7f4ff;}
            QLabel,QCheckBox{color:#ddf2ff;}
            QSpinBox,QDoubleSpinBox{
                background:#0d3856;color:#effaff;
                border:1px solid #397eac;padding:4px;}
            QSlider::groove:horizontal{background:#164360;height:6px;border-radius:3px;}
            QSlider::sub-page:horizontal{background:#2cabb3;border-radius:3px;}
            QSlider::handle:horizontal{background:#dbf8ff;width:12px;
                  margin:-5px 0;border:1px solid #5a9fc5;border-radius:6px;}
            QPushButton{background:#145f89;color:white;padding:6px 12px;}
        """)
        lay=QVBoxLayout(self)
        lay.addWidget(QLabel(
          f"Editar {'la nota' if len(indices)==1 else str(len(indices))+' notas'}"
          " · Marca únicamente los parámetros que quieras modificar."))
        grid=QGridLayout()
        self.fields={}
        specs=(
          ('semitones','Transposición (semitonos)',-48,48,0),
          ('cents','Afinación fina (cents)',-100,100,0),
          ('velocity','Velocidad (1–127)',1,127,96),
          ('duration_ticks','Duración MIDI (ticks)',1,500000,480),
          ('offset_ticks','Desplazamiento inicio (ticks)',-250000,250000,0),
          ('pressure','Presión por nota (polytouch)',0,127,65),
          ('modulation','Modulación CC1',0,127,64),
          ('expression','Expresión CC11',0,127,100),
          ('pan','Panorama CC10',0,127,64),
          ('sustain','Sustain CC64',0,1,0),
          ('portamento','Portamento CC65',0,1,0),
          ('portamento_time','Tiempo portamento CC5',0,127,40),
          ('vibrato_depth','Profundidad vibrato (cents)',0,180,35),
          ('vibrato_rate','Frecuencia vibrato (Hz)',0.5,12.,5.))
        self.sliders={}
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(3)
        for idx,(key,label,minimum,maximum,default) in enumerate(specs):
            panel=QFrame(self)
            panel.setObjectName("noteProperty_"+key)
            panel.setStyleSheet("QFrame#noteProperty_"+key+
                 "{background:#0b2e4b;border:1px solid #214f70;"
                 "border-radius:5px;}")
            box=QVBoxLayout(panel)
            box.setContentsMargins(7,3,7,4)
            box.setSpacing(2)
            enable=QCheckBox(label,panel)
            enable.setToolTip(f"Activar este ajuste. Rango {minimum:g} a {maximum:g}. "
                               "Si mueves el deslizador, se activa automáticamente.")
            box.addWidget(enable)
            line=QHBoxLayout()
            line.setSpacing(5)
            is_float=key=="vibrato_rate"
            scale=10 if is_float else 1
            editor_type=QDoubleSpinBox if is_float else QSpinBox
            control=editor_type(panel)
            control.setRange(minimum,maximum)
            control.setValue(default)
            if is_float:
                control.setSingleStep(.1)
                control.setDecimals(1)
            control.setAlignment(Qt.AlignRight)
            control.setMinimumWidth(58)
            control.setMaximumWidth(82)
            control.setToolTip(f"Valor exacto. Mínimo {minimum:g} · máximo {maximum:g}")
            slider=QSlider(Qt.Horizontal,panel)
            slider.setObjectName("notePropertySlider_"+key)
            slider.setRange(round(minimum*scale),round(maximum*scale))
            slider.setValue(round(default*scale))
            slider.setMinimumWidth(72)
            slider.setToolTip(
                f"{label}: {minimum:g} a {maximum:g}. "
                "Arrastra para modificar una o varias notas seleccionadas.")
            left=QLabel(f"{minimum:g}",panel)
            right=QLabel(f"{maximum:g}",panel)
            for widget in (left,right):
                widget.setStyleSheet("color:#9cc0d5;border:none;font-size:9px;")
            line.addWidget(left,0)
            line.addWidget(slider,1)
            line.addWidget(right,0)
            line.addWidget(control,0)
            box.addLayout(line)
            def slide(value,spin=control,enabled=enable,factor=scale):
                if not enabled.isChecked():enabled.setChecked(True)
                spin.setValue(value/factor)
            def spin_change(value,bar=slider,factor=scale):
                wanted=round(value*factor)
                if bar.value()!=wanted:bar.setValue(wanted)
            slider.valueChanged.connect(slide)
            control.valueChanged.connect(spin_change)
            # A numeric edit also activates its property on completion;
            # initial default settings do not inadvertently check boxes.
            control.editingFinished.connect(
                lambda enabled=enable:enabled.setChecked(True))
            grid.addWidget(panel,idx//2,idx%2)
            self.fields[key]=(enable,control)
            self.sliders[key]=slider
        selected=[editor.current_notes[i] for i in self.indices
                  if 0<=i<len(editor.current_notes)]
        if selected:
            duration=max(1,int(selected[0]['end']-selected[0]['start']))
            # Show existing values WITHOUT marking these controls as
            # changed. Applying modulation must never rewrite velocity.
            for key,value in (
                 ('duration_ticks',duration),
                 ('velocity',int(selected[0]['velocity']))):
                flag,spin=self.fields[key]
                bar=self.sliders[key]
                with QSignalBlocker(spin),QSignalBlocker(bar):
                    spin.setValue(value)
                    bar.setValue(round(value))
                flag.setChecked(False)
        lay.addLayout(grid)
        note=QLabel(
          "MIDI 1: CC, afinación y vibrato usan canales. Para acordes "
          "se separan las notas en canales libres; no se altera otra nota. "
          "Presión utiliza poly-aftertouch auténtico.")
        note.setWordWrap(True)
        lay.addWidget(note)
        actions=QDialogButtonBox(
            QDialogButtonBox.Ok|QDialogButtonBox.Cancel,self)
        actions.button(QDialogButtonBox.Ok).setText('Aplicar a selección')
        actions.button(QDialogButtonBox.Cancel).setText('Cancelar')
        actions.accepted.connect(self.apply)
        actions.rejected.connect(self.reject)
        lay.addWidget(actions)

    def apply(self):
        changes={name:widget.value() for name,(flag,widget) in self.fields.items()
                 if flag.isChecked()}
        if not changes:
            self.accept()
            return
        # Vibrato rate and depth form ONE physical modulation.
        # Either slider alone must apply audible vibrato, never a no-op.
        if "vibrato_rate" in changes or "vibrato_depth" in changes:
            changes.setdefault("vibrato_rate",self.fields["vibrato_rate"][1].value())
            changes.setdefault("vibrato_depth",self.fields["vibrato_depth"][1].value())
        try:
            count=edit_notes(self.editor,self.indices,changes)
        except (ValueError,TypeError,RuntimeError) as exc:
            QMessageBox.warning(self,'Edición MIDI no aplicable',str(exc))
            return
        if not count:
            QMessageBox.information(self,'Sin cambios','No hay notas seleccionadas.')
            return
        self.accept()


def show_note_properties(editor,parent=None):
    valid=sorted(i for i in editor.selected_indices
          if 0<=i<len(editor.current_notes))
    if not valid:return False
    dialog=NotePropertiesDialog(editor,valid,parent)
    return bool(dialog.exec())
