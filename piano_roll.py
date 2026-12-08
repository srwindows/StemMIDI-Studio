#!/usr/bin/env python3
"""Editor MIDI en piano roll no destructivo, con edición por pistas.

El archivo original permanece intacto. Conserva eventos MIDI no musicales
(tempo, controles, cambios de programa, letras, etc.) al guardar un derivado.
"""
from __future__ import annotations
import file_dialogs

import copy
import math
import bisect
import time
from datetime import datetime
from pathlib import Path

import mido
from PySide6.QtCore import Qt, QRectF, QPointF, Signal, QTimer, QSignalBlocker
from PySide6.QtGui import QColor, QBrush, QPen, QPainter, QPainterPath, QKeySequence, QShortcut, QLinearGradient, QTransform
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGraphicsItem,
    QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView,
    QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QScrollArea,
    QSlider, QSpinBox, QDoubleSpinBox, QMenu, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)
from preview_player import PreviewPlayer
from ux_controls import SliderNumber, PresetStrip, PRESET_DIR
import json


LOW, HIGH = 21, 108
KEY_WIDTH = 108
RULER = 36
ROW_HEIGHT = 23
BEAT_WIDTH = 96
GRID_COLORS = ("#12212f", "#1a2b39")
NOTE_COLOR = QColor("#39b9b4")
SELECT_COLOR = QColor("#eeb857")


def note_name(pitch):
    notes = ("Do", "Do♯", "Re", "Re♯", "Mi", "Fa",
             "Fa♯", "Sol", "Sol♯", "La", "La♯", "Si")
    return f"{notes[pitch%12]}{pitch//12-1}"


def _recover_legacy_generated_roles(tracks):
    """Solo MIDI antiguos del compositor: una pista mono y otra polifónica.

    Se infiere el papel de modo CONSERVADOR si hay dos pistas, se conservó
    «Composición» pero se perdió el nombre de la otra. En caso ambiguo no
    se inventan funciones ni se altera el MIDI original en disco.
    """
    if (len(tracks)!=2 or tracks[0]["name"]!="Composición"
            or tracks[1]["name"]!="Pista 2"
            or not all(tr["notes"] for tr in tracks)):
        return
    def overlap(notes):
        points=[]
        for n in notes:
            points.extend(((n["start"],1),(n["end"],-1)))
        active=maximum=0
        for _,delta in sorted(points,key=lambda e:(e[0],e[1])):
            active+=delta
            maximum=max(maximum,active)
        return maximum
    counts=[overlap(tr["notes"]) for tr in tracks]
    if (counts[0]==1 and counts[1]>=2):
        roles=("melody","harmony")
    elif (counts[1]==1 and counts[0]>=2):
        roles=("harmony","melody")
    else:
        return
    for track,role in zip(tracks,roles):
        track["_composition_role"]=role
        track["_composition_role_inferred"]=True
        track["name"]=("Melodía" if role=="melody"
                       else "Acordes")+" · recuperados del MIDI antiguo"


def parse_file(path):
    midi = mido.MidiFile(str(path))
    if midi.type not in (0, 1):
        raise ValueError("El editor admite MIDI de tipo 0 y 1. No admite MIDI tipo 2.")
    tracks = []
    for index, source in enumerate(midi.tracks):
        abs_tick = 0
        pending = {}
        notes = []
        other = []
        channels = set()
        program = 0
        for msg in source:
            abs_tick += msg.time
            if msg.type == "note_on" and msg.velocity > 0:
                channels.add(msg.channel)
                pending.setdefault((msg.channel, msg.note), []).append(
                    (abs_tick, msg.velocity))
            elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
                channels.add(msg.channel)
                stack = pending.get((msg.channel, msg.note), [])
                if stack:
                    start, velocity = stack.pop(0)
                    notes.append({"start":start, "end":max(abs_tick,start+1),
                                  "pitch":msg.note, "velocity":velocity,
                                  "channel":msg.channel})
                else:
                    other.append((abs_tick, msg.copy(time=0)))
            elif msg.type == "end_of_track":
                continue
            else:
                if hasattr(msg,"channel"):
                    channels.add(msg.channel)
                if msg.type=="program_change":
                    program=msg.program
                other.append((abs_tick,msg.copy(time=0)))
        for (channel,pitch), stack in pending.items():
            for start,velocity in stack:
                notes.append({"start":start,"end":start+midi.ticks_per_beat,
                              "pitch":pitch,"velocity":velocity,"channel":channel})
        notes.sort(key=lambda n:(n["start"],n["pitch"],n["end"]))
        name = source.name or f"Pista {index+1}"
        tracks.append({"name":name,"notes":notes,"other":other,
                       "channels":sorted(channels),"program":program})
    _recover_legacy_generated_roles(tracks)
    return midi,tracks


def export_file(midi,tracks,destination):
    """Escribe una copia MIDI tipo 1 sin perder los eventos ajenos a notas."""
    out=mido.MidiFile(type=1, ticks_per_beat=midi.ticks_per_beat)
    for index,tr in enumerate(tracks):
        # El nombre de pista forma parte del MIDI exportado. Antes solo
        # existía en el modelo del editor; al guardar se perdía el rol
        # de «Melodía»/«Acordes» y «Adaptarse» podía leerlo mal después.
        events=[(0,-1,mido.MetaMessage(
            "track_name",name=str(tr.get("name") or f"Pista {index+1}"),time=0))]
        for tick,msg in tr["other"]:
            if msg.type=="track_name":continue  # Reemplazar, no duplicar.
            # Se copian y ordenan, no se modifica el MIDI en memoria original.
            events.append((max(0,int(tick)), 1, msg.copy(time=0)))
        for n in tr["notes"]:
            ch=max(0,min(15,int(n["channel"])))
            pitch=max(0,min(127,int(n["pitch"])))
            vel=max(1,min(127,int(n["velocity"])))
            begin=max(0,round(n["start"]))
            end=max(begin+1,round(n["end"]))
            events.append((begin,2,mido.Message("note_on",channel=ch,note=pitch,velocity=vel,time=0)))
            events.append((end,0,mido.Message("note_off",channel=ch,note=pitch,velocity=0,time=0)))
        events.sort(key=lambda e:(e[0],e[1]))
        result=mido.MidiTrack()
        prev=0
        for tick,priority,msg in events:
            result.append(msg.copy(time=max(0,tick-prev)))
            prev=tick
        result.append(mido.MetaMessage("end_of_track", time=0))
        out.tracks.append(result)
    out.save(str(destination))
    return destination


class TimelineSlider(QSlider):
    """Permite situar el cursor con clic o arrastre, no solo con el tirador."""
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton and self.width()>1:
            ratio=max(0.,min(1.,event.position().x()/self.width()))
            self.setValue(round(self.minimum()+ratio*(self.maximum()-self.minimum())))
            self.sliderPressed.emit()
            self.sliderMoved.emit(self.value())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if event.buttons() & Qt.LeftButton and self.width()>1:
            ratio=max(0.,min(1.,event.position().x()/self.width()))
            self.setValue(round(self.minimum()+ratio*(self.maximum()-self.minimum())))
            self.sliderMoved.emit(self.value())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class NoteBox(QGraphicsRectItem):
    """Nota del piano roll: arrastrar mueve, borde derecho ajusta duración."""
    def __init__(self,editor,index,rect,color):
        super().__init__(rect)
        self.editor=editor
        self.index=index
        self.setBrush(QBrush(color))
        self.setPen(QPen(QColor("#193843"),.45 if rect.width()<4 else 1))
        self.setZValue(10)
        self.setFlag(QGraphicsItem.ItemIsSelectable,True)
        self.setAcceptHoverEvents(True)
        self._action=None
        self._point=None
        self._start=None
        self._original=None
        self._changed=False
        self._curve_active=False
        self._curve_points=[]
        self._curve_preview=None
        self._curve_cache={}

    # R41 PROFESSIONAL PIANO ROLL: polished MIDI notes, no matrix cells.
    def paint(self,painter,option,widget=None):
        rect=self.rect()
        if rect.width()<=0 or rect.height()<=0:return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing,True)
        active=self.index in self.editor.selected_indices
        base=QColor("#f0b657" if active else "#31bdb0")
        highlight=base.lighter(138)
        low=base.darker(125)
        shape=QRectF(rect.x()+.4,rect.y()+.4,
                     max(.6,rect.width()-.8),max(.4,rect.height()-.8))
        radius=max(.4,min(3.5,shape.height()*.25,shape.width()*.24))
        gradient=QLinearGradient(shape.topLeft(),shape.bottomLeft())
        gradient.setColorAt(0.,highlight)
        gradient.setColorAt(.24,base)
        gradient.setColorAt(1.,low)
        painter.setBrush(QBrush(gradient))
        painter.setPen(QPen(QColor("#cceef0" if active else "#194b59"),.8))
        painter.drawRoundedRect(shape,radius,radius)
        # Bisel de lectura para que se distingan duración y contorno.
        if shape.height()>=5.5 and shape.width()>=9:
            painter.setPen(QPen(QColor(255,255,255,74),.8))
            painter.drawLine(QPointF(shape.left()+2,shape.top()+1.4),
                             QPointF(shape.right()-2,shape.top()+1.4))
            painter.setPen(QPen(QColor(0,0,0,65),1))
            painter.drawLine(QPointF(shape.left()+2,shape.bottom()-1),
                             QPointF(shape.right()-2,shape.bottom()-1))
        if shape.width()>=52 and shape.height()>=14:
            painter.setPen(QColor("#062831" if not active else "#4a2a0a"))
            font=painter.font()
            font.setPixelSize(max(8,min(11,int(shape.height()*.61))))
            font.setBold(True)
            painter.setFont(font)
            note=self.editor.current_notes[self.index]
            painter.drawText(shape.adjusted(6,0,-4,0),
                             Qt.AlignLeft|Qt.AlignVCenter,note_name(note["pitch"]))
        if shape.width()>=24 and shape.height()>=12:
            painter.setPen(QPen(QColor(255,255,255,105),1))
            x=shape.right()-4
            painter.drawLine(QPointF(x,shape.center().y()-3),
                             QPointF(x,shape.center().y()+3))
        # The expression curve lives INSIDE the note, on the exact MIDI
        # timeline: editable for solo notes or an entire selection.
        if (active and shape.width()>=10 and shape.height()>=5 and
                len(self.editor.selected_indices)<=96):
            from piano_roll_note_curves import note_curve_points,MODE_INFO
            mode=getattr(self.editor,"note_curve_mode","modulation")
            if mode not in self._curve_cache:
                self._curve_cache[mode]=note_curve_points(
                    self.editor,self.index,mode)
            draft=(getattr(self.editor,"_draft_curve_points",None)
                   if getattr(self.editor,"_draft_curve_mode",None)==mode
                   else None)
            samples=(self._curve_preview if self._curve_preview is not None
                     else draft if draft is not None
                     else self._curve_cache[mode])
            if not samples and self.editor.tool_mode in ("curve","pointer"):
                neutral=MODE_INFO.get(mode,("",64))[1]
                samples=[(0.,neutral),(1.,neutral)]
            if samples:
                curve=QPainterPath()
                for i,(u,value) in enumerate(samples):
                    x=shape.left()+1+max(0.,min(1.,u))*max(1.,shape.width()-2)
                    y=shape.bottom()-1-max(0.,min(127.,value))/127*max(1.,shape.height()-2)
                    if i==0:curve.moveTo(x,y)
                    else:curve.lineTo(x,y)
                painter.setClipRect(shape)
                painter.setPen(QPen(QColor("#fff3a0"),1.6))
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(curve)
        painter.restore()

    def contextMenuEvent(self,event):
        """Delegate context menu to the real Piano Roll view.

        Qt routes a right-click on a QGraphicsItem to the ITEM first.
        If the item does not explicitly delegate, the view's context
        menu is never shown. Never delete a MIDI note on right-click.
        """
        self.editor.view.open_note_context_menu(
            self.editor.view.mapFromScene(event.scenePos()),
            event.screenPos())
        event.accept()

    def hoverMoveEvent(self,event):
        if self.editor.tool_mode=="curve":
            self.setCursor(Qt.CrossCursor)
            event.accept()
            return
        near_right=(self.rect().width()>=18 and
                    event.pos().x()>self.rect().right()-min(12,self.rect().width()*.24))
        self.setCursor(Qt.SizeHorCursor if near_right else Qt.OpenHandCursor)
        super().hoverMoveEvent(event)

    def _append_curve_point(self,scene_pos):
        r=self.rect()
        fraction=max(0.,min(1.,(scene_pos.x()-r.left())/max(.0001,r.width())))
        level=max(0.,min(127.,127*(r.bottom()-scene_pos.y())/max(1.,r.height())))
        if not self._curve_points or (abs(fraction-self._curve_points[-1][0])>.003
               or abs(level-self._curve_points[-1][1])>1):
            self._curve_points.append((fraction,level))
            self._curve_preview=sorted(self._curve_points)
            self.update()

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton and self.editor.tool_mode=="curve":
            additive=bool(event.modifiers() & (Qt.ControlModifier|Qt.ShiftModifier))
            if additive:
                # Ctrl/Shift-click changes selection ONLY. No accidental
                # CC/pitch event when composing a multi-note selection.
                self.editor.select_note(self.index,additive=True)
                event.accept()
                return
            elif self.index not in self.editor.selected_indices:
                self.editor.select_note(self.index)
            if self.index not in self.editor.selected_indices:
                event.accept()
                return
            self._curve_active=True
            self._curve_points=[]
            self._curve_preview=[]
            self._append_curve_point(event.scenePos())
            event.accept()
            return
        if event.button()==Qt.LeftButton:
            additive=bool(event.modifiers() & (Qt.ControlModifier|Qt.ShiftModifier))
            # Arrastrar una nota ya incluida en un grupo conserva TODA
            # la selección. Antes un clic normal deseleccionaba las demás.
            if additive:
                self.editor.select_note(self.index,additive=True)
            elif self.index not in self.editor.selected_indices:
                self.editor.select_note(self.index)
            if additive:
                event.accept()
                return
            self._action=("resize" if self.rect().width()>=18 and
                          event.pos().x()>self.rect().right()-
                              min(12,self.rect().width()*.24) else "move")
            self._point=event.scenePos()
            self._original=copy.deepcopy(self.editor.current_notes[self.index])
            self._base={
                i:copy.deepcopy(self.editor.current_notes[i])
                for i in self.editor.selected_indices
            }
            self._changed=False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self._curve_active:
            self._append_curve_point(event.scenePos())
            event.accept()
            return
        if not self._point or not self._action:
            super().mouseMoveEvent(event)
            return
        delta=event.scenePos()-self._point
        ticks=self.editor.delta_to_ticks(delta.x())
        if self._action=="resize":
            new_end=max(self._original["start"]+1,
                  self.editor.snap_tick(self._original["end"]+ticks))
            self.setRect(QRectF(self.editor.tick_x(self._original["start"]),
                self.rect().y(),max(1,self.editor.delta_x(new_end-self._original["start"])),
                self.editor.note_height()))
        else:
            shift_tick=self.editor.snap_tick(self._original["start"]+ticks)-self._original["start"]
            shift_pitch=-round(delta.y()/self.editor.row_px)
            baselines=list(self._base.values())
            shift_tick=max(-min(n["start"] for n in baselines),shift_tick)
            shift_pitch=max(LOW-min(n["pitch"] for n in baselines),
                            min(HIGH-max(n["pitch"] for n in baselines),shift_pitch))
            for item in self.editor.scene.items():
                if isinstance(item,NoteBox) and item.index in self._base:
                    note=self._base[item.index]
                    item.setRect(QRectF(
                        self.editor.tick_x(note["start"]+shift_tick),
                        self.editor.pitch_y(note["pitch"]+shift_pitch)+self.editor.note_offset(),
                        max(2.5,self.editor.delta_x(note["end"]-note["start"])),
                        self.editor.note_height()))
        self._changed=True
        event.accept()

    def mouseReleaseEvent(self,event):
        if self._curve_active and event.button()==Qt.LeftButton:
            self._append_curve_point(event.scenePos())
            points=list(self._curve_points)
            self._curve_active=False
            self._curve_preview=None
            self._curve_points=[]
            from piano_roll_note_curves import apply_note_curve
            try:
                apply_note_curve(self.editor,
                    self.editor.selected_indices,
                    self.editor.note_curve_mode,points)
            except ValueError as exc:
                QMessageBox.warning(self.editor,
                    "No se puede aislar esta curva MIDI",str(exc))
                self.update()
            event.accept()
            return
        if self._action and self._original and self._changed:
            if self._action=="resize":
                note=copy.deepcopy(self._original)
                note["end"]=max(note["start"]+1,
                            self.editor.snap_tick(self.editor.x_to_tick(self.rect().right())))
                if note!=self._original:
                    self.editor.modify_note(self.index,note)
                else:self.editor.redraw()
            else:
                delta=event.scenePos()-self._point
                ticks=self.editor.delta_to_ticks(delta.x())
                shift_tick=self.editor.snap_tick(self._original["start"]+ticks)-self._original["start"]
                shift_pitch=-round(delta.y()/self.editor.row_px)
                self.editor.move_notes(self._base,shift_tick,shift_pitch)
        self._action=None
        self._original=None
        self._point=None
        self._base={}
        event.accept()


from selection_edge_scroll import SelectionEdgeScroll


class RollView(QGraphicsView):
    def __init__(self,editor):
        super().__init__()
        self.editor=editor
        self._selection_edges=SelectionEdgeScroll(self, KEY_WIDTH, RULER)
        self.setRenderHint(QPainter.Antialiasing,True)
        self.setBackgroundBrush(QColor("#0c1420"))
        self.setDragMode(QGraphicsView.NoDrag)
        self.setViewportUpdateMode(QGraphicsView.BoundingRectViewportUpdate)
        self.setMouseTracking(True)
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self._pan_start=None
        self._scrub_active=False
        self._cycle_drag=None
        self._cycle_anchor_tick=0
        self._cycle_before=None
        self._cycle_moved=False
        self._painting=False
        self._paint_origin=None
        self._paint_preview=None
        self._paint_note=None
        self._paint_last_position=None
        self._edge_paint_timer=QTimer(self)
        self._edge_paint_timer.setInterval(25)
        self._edge_paint_timer.timeout.connect(self._paint_edge_scroll)
        self.setDragMode(QGraphicsView.NoDrag)

    def drawBackground(self,painter,rect):
        """R41 PROFESSIONAL PIANO ROLL: subdued DAW lanes and beats.

        Horizontal semitones use dark, low-contrast rows; octave separators
        and measures are visible. Scale-aware lines avoid a matrix effect
        and repeated QGraphicsItems during zoom.
        """
        painter.save()
        painter.setClipRect(rect)
        painter.fillRect(rect,QColor("#0c1420"))
        e=self.editor
        if e.row_px<=0 or e.beat_px<=0:
            painter.restore()
            return
        left=max(float(KEY_WIDTH),rect.left())
        right=rect.right()
        top=max(float(RULER),rect.top())
        bottom=rect.bottom()
        if right<=left or bottom<=top:
            painter.restore()
            return
        # White/black-key lanes, with a discreet C row and octave boundary.
        high=min(e._display_high,e.y_to_pitch(top)+1)
        low=max(e._display_low,e.y_to_pitch(bottom)-1)
        for pitch in range(high,low-1,-1):
            y=e.pitch_y(pitch)
            if y+e.row_px<top or y>bottom:continue
            is_black=pitch%12 in (1,3,6,8,10)
            is_c=(pitch%12==0)
            color=("#1b2b3a" if is_c else
                   "#111b28" if is_black else "#172331")
            painter.fillRect(QRectF(left,y,right-left,e.row_px),QColor(color))
            if is_c:
                painter.setPen(QPen(QColor("#365775"),1.2))
                painter.drawLine(QPointF(left,y),QPointF(right,y))
            elif e.row_px>=11 and pitch%12==5:
                painter.setPen(QPen(QColor("#293d52"),.7))
                painter.drawLine(QPointF(left,y),QPointF(right,y))
            elif e.row_px>=17:
                painter.setPen(QPen(QColor("#203042"),.45))
                painter.drawLine(QPointF(left,y),QPointF(right,y))
        # Vertical separators use four visual weights: bar / beat /
        # subdivisions, without filled grid cells.
        tpb=max(1,e.ticks_per_beat)
        first=max(0,int(e.x_to_tick(left)//tpb)-1)
        end=max(first+1,int(e.x_to_tick(right)//tpb)+2)
        # Evitar postes cada pocos píxeles: el zoom general debe
        # seguir pareciendo una línea temporal, no una matriz.
        step=max(1,e.grid_beat_step(end-first,minimum_px=48))
        start=(first//step)*step
        bar_ticks=e.measure_ticks()
        for beat in range(start,end+1,step):
            x=e.tick_x(beat*tpb)
            if x<left-2 or x>right+2:continue
            is_bar=(beat*tpb)%bar_ticks==0
            pen=QPen(QColor("#446486" if is_bar else "#2a4157"),
                     1.35 if is_bar else .8)
            painter.setPen(pen)
            painter.drawLine(QPointF(x,top),QPointF(x,bottom))
        # Real meter boundaries may fall BETWEEN quarter-note grid lines:
        # 7/8 is 3.5 quarters, not a hard-coded four-quarter bar.
        first_bar=max(0,int(e.x_to_tick(left)//bar_ticks)-1)
        last_bar=min(first_bar+1200,
                     int(e.x_to_tick(right)//bar_ticks)+2)
        painter.setPen(QPen(QColor("#5a91b4"),1.3))
        for bar in range(first_bar,last_bar+1):
            x=e.tick_x(bar*bar_ticks)
            if left-2<=x<=right+2:
                painter.drawLine(QPointF(x,top),QPointF(x,bottom))
        if e.beat_px>=45 and e.quant_ticks:
            div=max(1,tpb//e.quant_ticks)
            if div>1 and e.beat_px/div>=12:
                painter.setPen(QPen(QColor("#233446"),.55))
                for beat in range(first,end+1):
                    for sub in range(1,min(17,div)):
                        x=e.tick_x(beat*tpb+sub*e.quant_ticks)
                        if left<=x<=right:
                            painter.drawLine(QPointF(x,top),QPointF(x,bottom))
        # Ghost-note index is built ONCE on edit/redraw, not reconstructed
        # on each 60 Hz video frame. Binary search to the visible measures.
        if (getattr(e,"show_ghost_notes",False)
              or getattr(e,"_fit_entire_midi",False)):
            # Fit shows the notes of EVERY track in this MIDI file.
            # Ordinary editing still honors the Fantasmas toggle.
            minimum=e.x_to_tick(left)
            maximum=e.x_to_tick(right)
            painter.setPen(QPen(QColor(192,218,239,75),.5))
            painter.setBrush(QBrush(QColor(170,204,230,66)))
            rendered=0
            # In complete-song fit render every other-track note too.
            # The normal editor retains its frame limit for large projects.
            limit=(float("inf") if e._fit_entire_midi else 850)
            for _track_id,starts,events,max_len in e._ghost_cache:
                index=bisect.bisect_left(starts,max(0,minimum-max_len))
                for note in events[index:]:
                    if note["start"]>maximum:break
                    if note["end"]<minimum:continue
                    x=e.tick_x(note["start"])
                    w=max(2.,e.delta_x(note["end"]-note["start"]))
                    y=e.pitch_y(note["pitch"])+e.note_offset()
                    painter.drawRoundedRect(
                        QRectF(x,y,w,e.note_height()),1.8,1.8)
                    rendered+=1
                    if rendered>=limit:break
                if rendered>=limit:break
        painter.restore()

    def contextMenuEvent(self,event):
        self.open_note_context_menu(event.pos(),event.globalPos())
        event.accept()

    def open_note_context_menu(self,view_pos,global_pos):
        """Show the menu; actions connect to commands independently of exec."""
        menu=self.build_note_context_menu(view_pos)
        if menu is not None:
            menu.exec(global_pos)

    def build_note_context_menu(self,view_pos):
        """Build testable, connected right-click actions for selected notes."""
        from piano_roll_note_properties import show_note_properties
        editor=self.editor
        if not editor.midi:return None
        hit=self.itemAt(view_pos)
        while hit is not None and not isinstance(hit,NoteBox):
            hit=hit.parentItem()
        if isinstance(hit,NoteBox) and hit.index not in editor.selected_indices:
            editor.select_note(hit.index)
        keys=editor.context_note_keys()
        point=self.mapToScene(view_pos)
        paste_tick=editor.snap_tick(editor.x_to_tick(point.x()))
        menu=QMenu(self)
        active=bool(keys)
        edit=menu.addAction(
            "Propiedades de nota…" if len(keys)<=1
            else f"Editar {len(keys)} notas seleccionadas…")
        edit.setEnabled(active)
        edit.triggered.connect(lambda _=False:show_note_properties(editor,self))
        menu.addSeparator()
        undo=menu.addAction("Deshacer	⌘Z")
        undo.setEnabled(bool(editor.history))
        undo.triggered.connect(editor.undo)
        redo=menu.addAction("Rehacer	⇧⌘Z")
        redo.setEnabled(bool(editor.future))
        redo.triggered.connect(editor.redo)
        menu.addSeparator()
        copy_action=menu.addAction("Copiar notas")
        cut_action=menu.addAction("Cortar notas")
        paste_action=menu.addAction("Pegar aquí, desde el cursor")
        duplicate_action=menu.addAction("Duplicar selección aquí")
        delete_action=menu.addAction("Eliminar selección")
        menu.addSeparator()
        measure_action=menu.addAction("Ajustar al inicio del compás")
        select_all=menu.addAction("Seleccionar todas las notas")
        for action in (copy_action,cut_action,duplicate_action,
                       delete_action,measure_action):
            action.setEnabled(active)
        paste_action.setEnabled(bool(getattr(editor,"_context_clipboard",None)))
        copy_action.triggered.connect(
            lambda _=False:editor.context_copy_notes(keys))
        def cut():
            if editor.context_copy_notes(keys):
                editor.context_delete_notes(keys)
        cut_action.triggered.connect(cut)
        paste_action.triggered.connect(
            lambda _=False:editor.context_paste_notes(paste_tick))
        def duplicate():
            if editor.context_copy_notes(keys):
                editor.context_paste_notes(paste_tick)
        duplicate_action.triggered.connect(duplicate)
        delete_action.triggered.connect(
            lambda _=False:editor.context_delete_notes(keys))
        measure_action.triggered.connect(
            lambda _=False:editor.context_align_to_measure(keys))
        select_all.triggered.connect(editor.select_all_notes)
        return menu

    def wheelEvent(self,event):
        """Editor completo: scroll bidimensional real de trackpad Qt6.

        La vista principal y el editor flotante deben coincidir: horizontal
        mueve la canción, vertical recorre las teclas, sin mezclar ejes.
        """
        self.editor.pause_follow_for_navigation()
        pixel=event.pixelDelta()
        angle=event.angleDelta()
        dx=(float(pixel.x()) if pixel.x() else
            float(angle.x())*.8)
        dy=(float(pixel.y()) if pixel.y() else
            float(angle.y())*.8)
        mods=event.modifiers()
        if mods & Qt.AltModifier:
            direction=dy if dy else dx
            if direction:
                step=22 if direction>0 else -22
                control=self.editor.zoom_vertical
                control.setValue(max(control.minimum(),min(
                    control.maximum(),control.value()+step)))
            event.accept()
            return
        if mods & Qt.ControlModifier:
            direction=dy if dy else dx
            if direction:
                step=22 if direction>0 else -22
                control=self.editor.zoom
                control.setValue(max(control.minimum(),min(
                    control.maximum(),control.value()+step)))
            event.accept()
            return
        if mods & Qt.ShiftModifier and dy and not dx:
            dx=dy
            dy=0
        if dx:
            bar=self.horizontalScrollBar()
            bar.setValue(bar.value()-round(dx))
        if dy:
            bar=self.verticalScrollBar()
            bar.setValue(bar.value()-round(dy))
        event.accept()

    def _paint_edge_scroll(self):
        if not self._painting or self._paint_last_position is None:
            self._edge_paint_timer.stop()
            return
        x=self._paint_last_position.x()
        width=self.viewport().width()
        scrollbar=self.horizontalScrollBar()
        step=max(1,round(self.editor.beat_px*.32))
        if x>=width-25:
            scrollbar.setValue(min(scrollbar.maximum(),scrollbar.value()+step))
        elif x<25:
            scrollbar.setValue(max(scrollbar.minimum(),scrollbar.value()-step))
        else:
            return
        self._update_painted_note(self._paint_last_position)

    def _update_painted_note(self,position):
        if not self._painting or self._paint_note is None:
            return
        e=self.editor
        self._paint_last_position=position
        origin=int(self._paint_origin)
        x=self.mapToScene(position).x()
        snap=e.snap_tick(e.x_to_tick(x))
        step=max(1,e.quant_ticks or e.ticks_per_beat)
        if snap>=origin:
            start,end=origin,max(origin+step,snap)
        else:
            start,end=max(0,snap),max(origin+step,origin)
        self._paint_note["start"]=start
        self._paint_note["end"]=end
        if self._paint_preview is not None:
            self._paint_preview.setRect(QRectF(
                e.tick_x(start),e.pitch_y(self._paint_note["pitch"])+e.note_offset(),
                max(2.5,e.delta_x(end-start)),e.note_height()))

    def _finish_painting(self,position):
        if not self._painting:
            return
        self._update_painted_note(position)
        result=dict(self._paint_note) if self._paint_note else None
        if self._paint_preview is not None:
            self.scene().removeItem(self._paint_preview)
            self._paint_preview=None
        self._paint_note=None
        self._paint_origin=None
        self._painting=False
        self._paint_last_position=None
        self._edge_paint_timer.stop()
        if result is not None:
            self.editor.add_note(result)

    def mouseMoveEvent(self,event):
        if self._cycle_drag is not None:
            self._move_cycle_drag(event.pos())
            event.accept()
            return
        if self._painting:
            self._update_painted_note(event.pos())
            event.accept()
            return
        if self._scrub_active:
            self.editor.seek_tick(self.editor.x_to_tick(self.mapToScene(event.pos()).x()))
            event.accept()
            return
        if self._pan_start is not None:
            diff=event.pos()-self._pan_start
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-diff.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()-diff.y())
            self._pan_start=event.pos()
            event.accept()
            return
        super().mouseMoveEvent(event)
        self._selection_edges.move(event)

    def mouseReleaseEvent(self,event):
        self._selection_edges.end()
        if self._cycle_drag is not None and event.button()==Qt.LeftButton:
            self._end_cycle_drag(event.pos())
            event.accept()
            return
        if self._painting and event.button()==Qt.LeftButton:
            self._finish_painting(event.pos())
            event.accept()
            return
        if event.button()==Qt.LeftButton and self._scrub_active:
            self._scrub_active=False
            self.editor.seek_tick(self.editor.x_to_tick(self.mapToScene(event.pos()).x()))
            event.accept()
            return
        if event.button()==Qt.MiddleButton and self._pan_start is not None:
            self._pan_start=None
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def drawForeground(self,painter,rect):
        """Teclado y regla fijos respecto al área visible con scroll."""
        super().drawForeground(painter,rect)
        editor=self.editor
        bounds=self.mapToScene(self.viewport().rect()).boundingRect()
        left=bounds.left()
        top=bounds.top()
        painter.save()
        # Render nativo vectorial, con bisel, profundidad y reflejos.
        # Se adapta a cualquier alto de semitono sin pixmaps ni Blender.
        for pitch in range(editor._display_low,editor._display_high+1):
            y=editor.pitch_y(pitch)
            h=editor.row_px
            if y+h<bounds.top() or y>bounds.bottom():continue
            black=pitch%12 in (1,3,6,8,10)
            keyw=KEY_WIDTH-(27 if black else 2)
            # Fondo y sombra: la tecla llega hasta la rejilla, sin margen.
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#05111e"))
            painter.drawRect(QRectF(left,y,KEY_WIDTH,h))
            base=QRectF(left+1,y+.35,max(1.,keyw-1),max(.4,h-.7))
            grad=QLinearGradient(base.left(),base.top(),base.left(),base.bottom())
            if black:
                stops=((0.,"#667786"),(.13,"#344957"),(.44,"#142432"),
                       (.83,"#0b131d"),(1.,"#040b12"))
            else:
                stops=((0.,"#ffffff"),(.18,"#eef5f8"),(.68,"#d1e1e9"),
                       (.90,"#a9bdc8"),(1.,"#7c929e"))
            for at,color in stops:grad.setColorAt(at,QColor(color))
            painter.setBrush(grad)
            painter.setPen(QPen(QColor("#071827" if black else "#708998"),.7))
            painter.drawRoundedRect(base,min(2.5,h*.18),min(2.5,h*.18))
            if h>=4:
                painter.setPen(QPen(QColor("#a3c3d5" if black else "#ffffff"),.8))
                painter.drawLine(QPointF(left+3,y+1.5),
                                 QPointF(left+keyw-4,y+1.5))
                painter.setPen(QPen(QColor("#04101a" if black else "#637f90"),.9))
                painter.drawLine(QPointF(left+keyw-1,y+2),
                                 QPointF(left+keyw-1,y+h-1))
            if black:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(0,0,0,105))
                painter.drawRect(QRectF(left+keyw,y+1,5,max(.5,h-2)))
            if h>=14 and pitch%12 in (0,5,9):
                painter.setPen(QColor("#183240"))
                painter.drawText(QRectF(left+8,y+1,keyw-14,h-2),
                                 Qt.AlignRight|Qt.AlignVCenter,note_name(pitch))
        painter.setPen(QPen(QColor("#50aee0"),1))
        painter.drawLine(QPointF(left+KEY_WIDTH-1,bounds.top()),
                         QPointF(left+KEY_WIDTH-1,bounds.bottom()))
        ruler_y=max(0,top)
        painter.setPen(QPen(QColor("#465e72"),1))
        painter.setBrush(QBrush(QColor("#263b4a")))
        painter.drawRect(QRectF(left+KEY_WIDTH-1,ruler_y,
                                bounds.width()-KEY_WIDTH,RULER))
        # R95 · Banda de ciclo profesional (como la barra naranja de Logic).
        # Se pinta sobre la MISMA regla, pero en los primeros 15 píxeles;
        # la escala de compases permanece visible debajo.
        cycle_y=ruler_y+2
        clip_left=left+KEY_WIDTH
        clip_right=bounds.right()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#0a1d31"))
        painter.drawRect(QRectF(clip_left,cycle_y,
                                max(0.,clip_right-clip_left),14))
        cycle_start=editor.tick_x(editor.loop_start_tick)
        cycle_end=editor.tick_x(editor.loop_end_tick)
        region_left=max(clip_left,cycle_start)
        region_right=min(clip_right,cycle_end)
        if region_right>region_left:
            active=editor.loop_toggle.isChecked()
            fill=QColor("#fbbf39" if active else "#aa7139")
            painter.setPen(QPen(QColor("#ffe4a1" if active else "#b7966c"),.9))
            painter.setBrush(fill)
            painter.drawRoundedRect(QRectF(
                region_left,cycle_y+1,region_right-region_left,12),2,2)
            # Agarraderas independientes para estirar inicio y final.
            for edge in (cycle_start,cycle_end):
                if clip_left<=edge<=clip_right:
                    painter.setPen(QPen(QColor("#fff6d7"),2.2))
                    painter.drawLine(QPointF(edge,cycle_y+1),
                                     QPointF(edge,cycle_y+12))
            if region_right-region_left>=90:
                painter.setPen(QColor("#28211c"))
                bar_size=editor.measure_ticks()
                title=("↻  %d — %d"%(
                    editor.loop_start_tick//bar_size+1,
                    editor.loop_end_tick//bar_size+1))
                painter.drawText(QRectF(region_left+8,cycle_y,
                              region_right-region_left-16,14),
                              Qt.AlignCenter,title)
        bar_ticks=editor.measure_ticks()
        start_bar=max(0,int(editor.x_to_tick(left+KEY_WIDTH)//bar_ticks))
        end_bar=int(editor.x_to_tick(bounds.right())//bar_ticks)+2
        label_step=1
        while editor.delta_x(bar_ticks*label_step)<56:
            label_step*=2
        for number in range((start_bar//label_step)*label_step,
                            end_bar,label_step):
            x=editor.tick_x(number*bar_ticks)
            if x<left+KEY_WIDTH-1 or x>bounds.right()+2:continue
            painter.setPen(QPen(QColor("#8ea8b8"),1))
            painter.drawLine(x,ruler_y+RULER-7,x,ruler_y+RULER)
            painter.setPen(QColor("#ebf4f7"))
            painter.drawText(QRectF(x+3,ruler_y+18,45,15),str(number+1))
        if editor._playhead:
            cursorx=editor._playhead.line().x1()
            painter.setPen(QPen(QColor("#ffc95a"),2))
            painter.drawLine(cursorx,ruler_y,cursorx,ruler_y+RULER)
        painter.restore()

    def _cycle_zone(self,view_pos):
        """Zona superior naranja fija al viewport; scroll horizontal permitido."""
        return (view_pos.x()>=KEY_WIDTH and 2<=view_pos.y()<=19)

    def _cycle_snap(self,scene_x):
        bar=self.editor.measure_ticks()
        tick=self.editor.x_to_tick(scene_x)
        return max(0,round(tick/bar)*bar)

    def _begin_cycle_drag(self,view_pos):
        editor=self.editor
        editor.pause_follow_for_navigation()
        scene_x=self.mapToScene(view_pos).x()
        tick=self._cycle_snap(scene_x)
        start,end=editor.loop_start_tick,editor.loop_end_tick
        px_start=editor.tick_x(start)
        px_end=editor.tick_x(end)
        near_start=abs(scene_x-px_start)<=11
        near_end=abs(scene_x-px_end)<=11
        self._cycle_anchor_tick=tick
        self._cycle_before=(start,end)
        self._cycle_moved=False
        if near_start:
            self._cycle_drag='start'
        elif near_end:
            self._cycle_drag='end'
        elif start<tick<end:
            self._cycle_drag='move'
        else:
            self._cycle_drag='create'
            editor.set_loop_range(tick,tick+editor.measure_ticks(),activate=True)
        self.setCursor(Qt.SizeHorCursor)
        self.viewport().update()

    def _move_cycle_drag(self,view_pos):
        if self._cycle_drag is None:return
        editor=self.editor
        tick=self._cycle_snap(self.mapToScene(view_pos).x())
        bar=editor.measure_ticks()
        initial_start,initial_end=self._cycle_before
        if tick!=self._cycle_anchor_tick:
            self._cycle_moved=True
        mode=self._cycle_drag
        if mode=='start':
            editor.set_loop_range(min(tick,initial_end-bar),initial_end)
        elif mode=='end':
            editor.set_loop_range(initial_start,max(initial_start+bar,tick))
        elif mode=='move':
            difference=tick-self._cycle_anchor_tick
            difference=max(-initial_start,difference)
            editor.set_loop_range(initial_start+difference,initial_end+difference)
        else:
            editor.set_loop_range(min(self._cycle_anchor_tick,tick),
                                  max(self._cycle_anchor_tick,tick)+bar)
        self.viewport().update()

    def _end_cycle_drag(self,view_pos):
        if self._cycle_drag is None:return
        self._move_cycle_drag(view_pos)
        self._cycle_drag=None
        self.unsetCursor()
        self.viewport().update()

    def mouseDoubleClickEvent(self,event):
        pos=self.mapToScene(event.pos())
        if event.button()==Qt.LeftButton and pos.x()>=KEY_WIDTH and pos.y()>=RULER:
            hit=self.itemAt(event.pos())
            if isinstance(hit,NoteBox):
                # A professional roll opens the note inspector on a double
                # click; it must NOT overlay a duplicate MIDI note.
                self.editor.select_note(hit.index)
                from piano_roll_note_properties import show_note_properties
                show_note_properties(self.editor,self)
            elif self.editor.tool_mode=="pencil":
                note=self.editor.note_from_point(pos)
                self.editor.add_note(note)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton and self._cycle_zone(event.pos()):
            self._begin_cycle_drag(event.pos())
            event.accept()
            return
        if event.button()==Qt.MiddleButton:
            self.editor.pause_follow_for_navigation()
            self._pan_start=event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        pos=self.mapToScene(event.pos())
        visible=self.mapToScene(self.viewport().rect()).boundingRect()
        if (event.button()==Qt.LeftButton
                and pos.y()<max(0,visible.top())+RULER
                and pos.x()>=visible.left()+KEY_WIDTH):
            self.editor.pause_follow_for_navigation()
            self._scrub_active=True
            self.editor.seek_tick(self.editor.x_to_tick(pos.x()))
            event.accept()
            return
        if (event.button()==Qt.LeftButton
                and self.editor.tool_mode in ("pointer","select","curve")
                and pos.x()>=KEY_WIDTH and pos.y()>=RULER):
            item=self.scene().itemAt(pos,self.transform())
            # A regular note item always wins. Clicking a background ghost
            # switches to that track and selects its real editable NoteBox.
            if not isinstance(item,NoteBox):
                if self.editor.select_other_track_note_at(pos):
                    event.accept()
                    return
        if (event.button()==Qt.LeftButton and self.editor.tool_mode=="pencil"
            and pos.x()>=KEY_WIDTH and pos.y()>=RULER):
            hit=self.scene().itemAt(pos,self.transform())
            if not isinstance(hit,NoteBox):
                self.editor.pause_follow_for_navigation()
                self._paint_origin=self.editor.snap_tick(
                    self.editor.x_to_tick(pos.x()))
                self._paint_note=self.editor.note_from_point(pos)
                self._paint_note["start"]=self._paint_origin
                self._paint_note["end"]=self._paint_origin+max(
                    1,self.editor.quant_ticks or self.editor.ticks_per_beat)
                r=QRectF(self.editor.tick_x(self._paint_origin),
                    self.editor.pitch_y(self._paint_note["pitch"])+self.editor.note_offset(),
                    max(2.5,self.editor.delta_x(
                        self._paint_note["end"]-self._paint_origin)),
                    self.editor.note_height())
                self._paint_preview=self.scene().addRect(
                    r,QPen(QColor("#fff0ac"),1.6),QBrush(QColor(83,222,200,180)))
                self._paint_preview.setZValue(35)
                self._painting=True
                self._paint_last_position=event.pos()
                self._edge_paint_timer.start()
                event.accept()
                return
        # Right button always opens the context menu. Erasing requires
        # the active eraser tool and a LEFT click, never a right click.
        if event.button()==Qt.LeftButton and self.editor.tool_mode=="erase":
            pos=self.mapToScene(event.pos())
            hit=self.scene().itemAt(pos,self.transform())
            if isinstance(hit,NoteBox):
                self.editor.delete_note(hit.index)
                event.accept()
                return
        super().mousePressEvent(event)
        self._selection_edges.begin(event)
        if self._selection_edges.active:
            self.editor.pause_follow_for_navigation()


class PianoRollDialog(QDialog):
    midiOpened=Signal(str)
    notesChanged=Signal()

    def __init__(self,file_path=None,parent=None):
        super().__init__(parent)
        self.setWindowTitle("Editor MIDI · Piano Roll")
        self.resize(1510,940)
        self.setMinimumSize(990,650)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.midi=None
        self.tracks=[]
        self.current_path=None
        self.track_index=0
        self.selected_index=None
        self.selected_indices=set()
        self.tool_mode="pointer"
        self.note_curve_mode="modulation"
        self._syncing_selection=False
        self._scrubbing_time=False
        self._manual_stop=False
        # R95: sección de ciclo independiente del scroll y del zoom.
        # Se expresa siempre en ticks MIDI absolutos, no en píxeles.
        self.loop_start_tick=0
        self.loop_end_tick=4*480*4
        self._loop_last_restart=0.0
        self.history=[]
        self.future=[]
        self._edit_revision=0
        self.dirty=False
        self.beat_px=float(BEAT_WIDTH)
        self.row_px=float(ROW_HEIGHT)
        self.quant_ticks=120
        self._scroll_restore=None
        self._playhead=None
        self._pending_seek_ms=None
        self._cursor_timer=QTimer(self)
        # MIDI transport visible at about 40 FPS instead of stuttering at 12 FPS.
        self._cursor_timer.setTimerType(Qt.PreciseTimer)
        # Display refresh at ~60 Hz; synthesis and MIDI scheduling use
        # their independent clocks. Never derive musical ticks from frames.
        self._cursor_timer.setInterval(16)
        self._last_transport_ui_ms=0.0
        self._last_transport_playing=None
        self._ghost_cache=()
        self._cursor_timer.timeout.connect(self.update_playhead)
        self._auto_follow_scrolling=False
        # Manual navigation may interrupt tracking for the CURRENT playback
        # only. It must never overwrite the user's stored follow preference.
        self._follow_suspended=False
        # Manual scrolling is temporary, not a permanent stop to playback
        # tracking. A drag or wheel event postpones reattachment only while
        # the user is navigating.
        self._follow_resume_at=0.0
        self._follow_rejoining=False
        # Preserve the user's horizontal navigation offset while playback
        # continues to move the timeline. The marker may remain offscreen.
        self._follow_manual_offset=0.0
        self._fit_view_locked=False
        self._fit_entire_midi=False
        self._display_low=LOW
        self._display_high=HIGH
        self.create_ui()
        # QGraphicsView rounds scrollbars to whole pixels. At a wide zoom
        # this makes a 120 BPM roll jump only 20 times per second.
        self.view.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.follow_cursor.toggled.connect(self._on_follow_setting_changed)
        # A manual scrollbar movement must NEVER be overridden by the
        # playback follow loop, even while the MIDI keeps sounding.
        for scrollbar in (self.view.horizontalScrollBar(),
                          self.view.verticalScrollBar()):
            # Qt also changes scrollbar values internally during zoom,
            # scene resize and focus restoration. valueChanged is NOT a
            # reliable indication of user intent. actionTriggered and
            # sliderPressed correspond to actual UI navigation.
            scrollbar.sliderPressed.connect(self.pause_follow_for_navigation)
            scrollbar.sliderReleased.connect(self._release_follow_navigation)
            scrollbar.actionTriggered.connect(
                lambda _action:self.pause_follow_for_navigation())
        self._cursor_timer.start()
        self.load_view_settings()
        if file_path:
            self.open_midi(file_path)

    def current_meter(self):
        """Time signature in MIDI meta track: the same meter used by REC."""
        for track in self.tracks:
            for tick,msg in track.get("other",()):
                if tick==0 and msg.type=="time_signature":
                    return (int(msg.numerator),int(msg.denominator))
        return (4,4)

    def measure_ticks(self):
        num,den=self.current_meter()
        return max(1,int(round(self.ticks_per_beat*4*num/den)))

    def _loop_enabled_changed(self,enabled):
        """Ciclo naranja sin alterar el MIDI original ni los eventos."""
        if enabled and (self.loop_end_tick<=self.loop_start_tick):
            self.loop_end_tick=self.loop_start_tick+self.measure_ticks()
        self.loop_toggle.setToolTip(
            "Bucle %s · compases %d a %d. Arrastra sobre la banda naranja "
            "o mueve sus extremos; el desplazamiento horizontal no modifica "
            "los límites musicales."%(
                "activo" if enabled else "inactivo",
                1+self.loop_start_tick//self.measure_ticks(),
                1+self.loop_end_tick//self.measure_ticks()))
        self.view.viewport().update()

    def set_loop_range(self,start_tick,end_tick,activate=True):
        """Límites [inicio,fin) en ticks MIDI, con al menos un compás."""
        bar=self.measure_ticks()
        start=max(0,int(start_tick))
        end=max(start+bar,int(end_tick))
        changed=(start!=self.loop_start_tick or end!=self.loop_end_tick)
        self.loop_start_tick=start
        self.loop_end_tick=end
        if activate and not self.loop_toggle.isChecked():
            self.loop_toggle.setChecked(True)
        self._loop_enabled_changed(self.loop_toggle.isChecked())
        if changed:
            # La barra se repinta de inmediato sin reconstruir notas/escena.
            self.view.viewport().update()

    def _maybe_repeat_loop(self,tick,playing):
        """Rebote del transporte en el límite EXACTO del rango elegido."""
        if (not playing or not self.midi or self._manual_stop or
                not self.loop_toggle.isChecked()):
            return False
        if tick<self.loop_end_tick:
            return False
        now=time.monotonic()
        if now-self._loop_last_restart<.10:
            return False
        self._loop_last_restart=now
        self.seek_tick(self.loop_start_tick)
        return True

    @property
    def current_notes(self):
        return self.tracks[self.track_index]["notes"] if self.tracks else []

    @property
    def ticks_per_beat(self):
        return self.midi.ticks_per_beat if self.midi else 480

    def tick_x(self,tick):
        return KEY_WIDTH+tick*self.beat_px/self.ticks_per_beat

    def delta_x(self,ticks):
        return ticks*self.beat_px/self.ticks_per_beat

    def x_to_tick(self,x):
        return max(0,round((x-KEY_WIDTH)*self.ticks_per_beat/self.beat_px))

    def delta_to_ticks(self,x):
        return round(x*self.ticks_per_beat/self.beat_px)

    def pitch_y(self,pitch):
        return RULER+(self._display_high-pitch)*self.row_px

    def y_to_pitch(self,y):
        return max(self._display_low,min(self._display_high,
                   self._display_high-math.floor((y-RULER)/self.row_px)))

    @staticmethod
    def _to_slider(value,low,high,steps=1200):
        # Escala logarítmica: de grandes partituras a edición por nota.
        value=max(low,min(high,float(value)))
        return round(steps*math.log(value/low)/math.log(high/low))

    @staticmethod
    def _from_slider(value,low,high,steps=1200):
        return low*(high/low)**(int(value)/steps)

    def note_height(self):
        return max(.35,self.row_px-min(2.,self.row_px*.22))

    def note_offset(self):
        return min(1.,self.row_px*.11)

    def grid_beat_step(self,beats,minimum_px=16):
        # Impedir cientos de miles de QGraphicsItems en MIDI muy largos.
        step=1
        while (step*self.beat_px<minimum_px or beats/step>550):
            step*=2
        return step

    def snap_tick(self,tick):
        return max(0,round(round(tick/self.quant_ticks)*self.quant_ticks)) if self.quant_ticks else max(0,round(tick))

    def note_from_point(self,pos):
        pitch=self.y_to_pitch(pos.y())
        start=self.snap_tick(self.x_to_tick(pos.x()))
        return {"pitch":pitch,"start":start,"end":start+(self.quant_ticks or self.ticks_per_beat),
                "velocity":self.velocity.value(),"channel":self.default_channel()}

    def default_channel(self):
        if not self.tracks:
            return 0
        tr=self.tracks[self.track_index]
        return tr["channels"][0] if tr["channels"] else (9 if "drum" in tr["name"].lower() else 0)

    def create_ui(self):
        from PySide6.QtWidgets import QLayout
        shell=QVBoxLayout(self)
        shell.setContentsMargins(0,0,0,0)
        self.page_scroll=QScrollArea(self)
        self.page_scroll.setObjectName("pianoRollPageScroll")
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setFrameShape(QFrame.NoFrame)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.page_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.content_page=QWidget(self.page_scroll)
        root=QVBoxLayout(self.content_page)
        self.content_layout=root
        root.setSizeConstraint(QLayout.SetMinimumSize)
        root.setContentsMargins(10,7,10,7)
        root.setSpacing(5)
        self.page_scroll.setWidget(self.content_page)
        shell.addWidget(self.page_scroll)
        heading=QHBoxLayout()
        title=QLabel("PIANO ROLL · EDITOR MIDI")
        title.setObjectName("title")
        heading.addWidget(title)
        heading.addStretch()
        self.file_label=QLabel("Sin archivo MIDI")
        self.file_label.setObjectName("muted")
        source_row=QHBoxLayout()
        source_row.addWidget(QLabel("MIDI"))
        self.midi_choice=QComboBox(self)
        self.midi_choice.setMinimumWidth(220)
        self.midi_choice.setToolTip("Elige una toma MIDI temporal o un MIDI guardado de la biblioteca.")
        self.midi_choice.activated.connect(self.select_midi_choice)
        self.midi_choice.setMinimumWidth(0)
        source_row.addWidget(self.midi_choice)
        self.reload_midis=QPushButton("Actualizar lista")
        self.reload_midis.clicked.connect(self.refresh_midi_list)
        source_row.addWidget(self.reload_midis)
        source_row.addSpacing(10)
        source_row.addWidget(self.file_label)
        source_row.addStretch(1)
        heading.addLayout(source_row)
        root.addLayout(heading)
        transport=QHBoxLayout()
        transport.setSpacing(5)
        def tbutton(label,tip,func,primary=False):
            btn=QPushButton(label)
            btn.setToolTip(tip)
            if primary:btn.setObjectName("primary")
            btn.clicked.connect(func)
            btn.setMinimumWidth(43)
            btn.setStyleSheet(
                "QPushButton{font-size:14px;min-height:27px;padding:3px 9px;}"
                "QPushButton:hover{border:1px solid #70e6ff;}")
            transport.addWidget(btn)
            return btn
        self.to_start=tbutton("|◀","Ir al principio (Inicio)",
                              lambda:self.seek_tick(0))
        self.rewind=tbutton("◀◀","Retroceder una negra",
                           lambda:self.step_transport(-1))
        self.play_roll=tbutton("▶ Reproducir","Reproducir o reanudar (Espacio)",
                               self.preview_play,True)
        self.pause_roll=tbutton("Ⅱ","Pausar / continuar",self.pause_toggle)
        self.stop_roll=tbutton("■","Detener y volver a cero",self.preview_stop)
        self.forward=tbutton("▶▶","Avanzar una negra",
                            lambda:self.step_transport(1))
        self.to_end=tbutton("▶|","Ir al final",
                           lambda:self.seek_tick(self.last_tick()))
        self.loop_toggle=QCheckBox("↻ Bucle")
        self.loop_toggle.setToolTip(
            "Repetir exclusivamente la zona naranja de la regla de compases. "
            "Arrastra en la franja naranja para marcar el bucle; "
            "tira de los extremos para cambiar sus límites.")
        self.loop_toggle.toggled.connect(self._loop_enabled_changed)
        transport.addWidget(self.loop_toggle)
        self.follow_cursor=QCheckBox("Seguir cursor")
        self.follow_cursor.setChecked(True)
        transport.addWidget(self.follow_cursor)
        transport.addStretch()
        self.position_label=QLabel("00:00 / 00:00")
        self.position_label.setObjectName("status")
        transport.addWidget(self.position_label)
        from ui_responsive import horizontal_controls
        root.addWidget(horizontal_controls(transport,self))
        timeline=QHBoxLayout()
        timeline.addWidget(QLabel("POSICIÓN"))
        self.timeline=TimelineSlider(Qt.Horizontal)
        self.timeline.setRange(0,10000)
        self.timeline.setToolTip("Clic o arrastra para situar el cursor de reproducción.")
        self.timeline.sliderMoved.connect(self.scrub_timeline)
        self.timeline.sliderPressed.connect(self.begin_scrub)
        self.timeline.sliderReleased.connect(self.finish_scrub)
        timeline.addWidget(self.timeline,1)
        self.bar_position=QLabel("1 : 1")
        self.bar_position.setMinimumWidth(66)
        timeline.addWidget(self.bar_position)
        root.addLayout(timeline)
        self.fit_roll=QPushButton("⤢ Encajar vista completa")
        self.fit_roll.setToolTip("Mostrar todas las pistas, todas las notas y todos los compases del archivo MIDI")
        self.fit_roll.clicked.connect(self.fit_notes)

        controls=QHBoxLayout()
        open_btn=QPushButton("Abrir MIDI…")
        open_btn.clicked.connect(self.choose_file)
        controls.addWidget(open_btn)
        self.save_button=QPushButton("Guardar MIDI")
        self.save_button.setObjectName("primary")
        self.save_button.setToolTip(
            "Guardar las notas sobre el MIDI abierto del proyecto, "
            "sin generar archivos con sufijos _2, _3 o _piano_nuevo.")
        self.save_button.clicked.connect(self.save_current)
        controls.addWidget(self.save_button)
        self.save_as_button=QPushButton("Guardar como…")
        self.save_as_button.setToolTip("Crear otra copia solo si lo eliges expresamente.")
        self.save_as_button.clicked.connect(self.save_as)
        controls.addWidget(self.save_as_button)
        self.undo_btn=QPushButton("Deshacer")
        self.undo_btn.clicked.connect(self.undo)
        controls.addWidget(self.undo_btn)
        self.redo_btn=QPushButton("Rehacer")
        self.redo_btn.clicked.connect(self.redo)
        controls.addWidget(self.redo_btn)
        controls.addStretch()
        controls.addWidget(QLabel("Cuantización"))
        self.grid=QComboBox()
        for label,div in (("Sin ajuste",0),("1/4",1),("1/8",2),("1/16",4),
                          ("1/32",8),("1/64",16)):
            self.grid.addItem(label,div)
        self.grid.setCurrentIndex(3)
        self.grid.currentIndexChanged.connect(self.on_grid_changed)
        controls.addWidget(self.grid)
        controls.addSpacing(10)
        controls.addWidget(QLabel("Herramienta"))
        self.tool=QComboBox()
        self.tool.addItem("↖ Puntero / mover y estirar","pointer")
        self.tool.addItem("▧ Seleccionar con marco","select")
        self.tool.addItem("✎ Pintar nota · arrastrar duración","pencil")
        self.tool.addItem("⌫ Borrar nota","erase")
        self.tool.addItem("〰 Curvas dentro de la nota","curve")
        self.tool.setToolTip(
           "Puntero: mover, seleccionar y cambiar duración desde el borde. "
           "Pintar: clic para una nota corta; arrastra hasta el compás deseado. "
           "Curva: dibujar modulación, afinación y expresión dentro de las notas.")
        self.tool.currentIndexChanged.connect(self.change_tool)
        controls.addWidget(self.tool)
        self.select_all_btn=QPushButton("Seleccionar todo")
        self.select_all_btn.clicked.connect(self.select_all_notes)
        controls.addWidget(self.select_all_btn)
        zoom_row=QHBoxLayout()
        zoom_row.setSpacing(7)
        zoom_row.addWidget(QLabel("Zoom horizontal"))
        self.zoom=QSlider(Qt.Horizontal)
        self.zoom.setRange(0,1200)
        self.zoom.setMaximumWidth(110)
        self.zoom.setToolTip("Zoom horizontal · Ctrl+rueda. Rango desde "
                             "0,000001 hasta 300 píxeles por negra.")
        self.zoom.setValue(self._to_slider(BEAT_WIDTH, .000001,300.))
        self.zoom.valueChanged.connect(self.on_zoom)
        zoom_row.addWidget(self.zoom)
        self.zoom_digit=QDoubleSpinBox(self)
        self.zoom_digit.setRange(.000001,300.)
        self.zoom_digit.setDecimals(6)
        self.zoom_digit.setSingleStep(2)
        self.zoom_digit.setSuffix(" px")
        self.zoom_digit.setMinimumWidth(125)
        self.zoom_digit.setMaximumWidth(136)
        self.zoom_digit.setValue(BEAT_WIDTH)
        self.zoom_digit.setToolTip("Píxeles por negra. Se admiten valores "
                "muy pequeños para visualizar pistas largas enteras.")
        self.zoom_digit.valueChanged.connect(self.set_beat_zoom)
        zoom_row.addWidget(self.zoom_digit)
        zoom_row.addSpacing(10)
        zoom_row.addWidget(QLabel("Zoom vertical"))
        self.zoom_vertical=QSlider(Qt.Horizontal)
        self.zoom_vertical.setRange(0,1000)
        self.zoom_vertical.setMaximumWidth(110)
        self.zoom_vertical.setToolTip("Zoom vertical · Alt+rueda: altura de cada semitono.")
        self.zoom_vertical.setValue(self._to_slider(ROW_HEIGHT,.5,48.,1000))
        self.zoom_vertical.valueChanged.connect(self.on_vertical_zoom)
        zoom_row.addWidget(self.zoom_vertical)
        self.zoom_vertical_digit=QDoubleSpinBox(self)
        self.zoom_vertical_digit.setRange(.5,48.)
        self.zoom_vertical_digit.setDecimals(2)
        self.zoom_vertical_digit.setSingleStep(1)
        self.zoom_vertical_digit.setSuffix(" px")
        self.zoom_vertical_digit.setMinimumWidth(88)
        self.zoom_vertical_digit.setMaximumWidth(102)
        self.zoom_vertical_digit.setValue(ROW_HEIGHT)
        self.zoom_vertical_digit.valueChanged.connect(self.set_row_zoom)
        zoom_row.addWidget(self.zoom_vertical_digit)
        zoom_row.addSpacing(10)
        transport.removeWidget(self.fit_roll)
        zoom_row.addWidget(self.fit_roll)
        zoom_row.addStretch(1)
        root.addWidget(horizontal_controls(controls,self))
        root.addWidget(horizontal_controls(zoom_row,self))
        self.roll_presets=PresetStrip("piano_roll_vista",{
            "Edición detallada":{"zoom":180,"zoom_vertical":29,"quant":8,"tempo_mode":"change_speed"},
            "Edición clásica":{"zoom":96,"zoom_vertical":23,"quant":4,"tempo_mode":"change_speed"},
            "Vista general":{"zoom":50,"zoom_vertical":10,"quant":2,"tempo_mode":"change_speed"},
            "Edición libre":{"zoom":115,"zoom_vertical":18,"quant":0,"tempo_mode":"change_speed"},
        },self.view_snapshot,self.apply_view_preset,self)
        self.roll_presets.setVisible(False)
        self.roll_presets.setMaximumHeight(45)
        self.view_presets_toggle=QPushButton("Presets de vista ▾")
        self.view_presets_toggle.clicked.connect(self.toggle_view_presets)
        transport.addWidget(self.view_presets_toggle)
        root.addWidget(self.roll_presets)

        tempo_bar=QHBoxLayout()
        tempo_bar.addWidget(QLabel("TEMPO MIDI"))
        self.tempo_bpm=SliderNumber(35,300,120,.1,2," BPM")
        self.tempo_bpm.setValue(120)
        tempo_bar.addWidget(self.tempo_bpm)
        # No transformar notas para mantener el tiempo absoluto: eso
        # cambia blancas/negras/corcheas y contradice el BPM musical.
        self.tempo_mode=QComboBox(self)
        self.tempo_mode.addItem("Conservar compases y figuras", "change_speed")
        tempo_bar.addWidget(QLabel("Las figuras MIDI no se modifican"))
        self.tempo_apply=QPushButton("Aplicar BPM")
        self.tempo_apply.clicked.connect(self.apply_tempo_change)
        tempo_bar.addWidget(self.tempo_apply)
        tempo_bar.addStretch()
        root.addWidget(horizontal_controls(tempo_bar,self))

        split=QSplitter(Qt.Horizontal)
        track_panel=QFrame()
        track_panel.setObjectName("panel")
        tlay=QVBoxLayout(track_panel)
        tlay.addWidget(QLabel("PISTAS MIDI"))
        self.tracks_list=QTreeWidget()
        self.tracks_list.setHeaderLabels(["Pista / Canal","Notas"])
        self.tracks_list.header().setSectionResizeMode(0,QHeaderView.Stretch)
        self.tracks_list.setRootIsDecorated(False)
        self.tracks_list.currentItemChanged.connect(self.change_track)
        tlay.addWidget(self.tracks_list,1)
        tlay.addWidget(QLabel("Nota seleccionada"))
        self.selected_label=QLabel("—")
        self.selected_label.setObjectName("status")
        tlay.addWidget(self.selected_label)
        note_editor=QFrame()
        note_editor.setObjectName("inner")
        fields=QVBoxLayout(note_editor)
        fields.setContentsMargins(5,6,5,6)
        fields.setSpacing(4)
        def field(title,lower,upper):
            row=QHBoxLayout()
            row.setContentsMargins(0,0,0,0)
            label=QLabel(title)
            label.setMinimumWidth(63)
            row.addWidget(label)
            edit=QSpinBox()
            edit.setRange(lower,upper)
            edit.setMinimumWidth(75)
            edit.setToolTip("Introduce un valor MIDI numérico y pulsa Aplicar")
            row.addWidget(edit,1)
            fields.addLayout(row)
            return edit
        self.note_pitch=field("Altura",LOW,HIGH)
        self.note_start=field("Inicio",0,100000000)
        self.note_duration=field("Duración",1,100000000)
        self.note_apply=QPushButton("Aplicar valores a selección")
        self.note_apply.setToolTip(
            "Edita numéricamente notas MIDI seleccionadas. Con varias notas "
            "aplica desplazamientos de altura/inicio y duración comunes.")
        self.note_apply.clicked.connect(self.apply_note_values)
        fields.addWidget(self.note_apply)
        tlay.addWidget(note_editor)
        velrow=QHBoxLayout()
        velrow.addWidget(QLabel("Velocidad"))
        self.velocity=SliderNumber(1,127,90,1)
        self.velocity.valueChanged.connect(self.edit_velocity)
        velrow.addWidget(self.velocity)
        tlay.addLayout(velrow)
        apply_quant=QPushButton("Cuantizar pista seleccionada")
        apply_quant.clicked.connect(self.quantize_track)
        tlay.addWidget(apply_quant)
        split.addWidget(track_panel)

        center=QWidget()
        c_layout=QVBoxLayout(center)
        c_layout.setContentsMargins(0,0,0,0)
        self.scene=QGraphicsScene(self)
        self.view=RollView(self)
        self.view.setScene(self.scene)
        self.scene.selectionChanged.connect(self.sync_scene_selection)
        c_layout.addWidget(self.view,1)
        split.addWidget(center)
        split.setStretchFactor(0,0)
        split.setStretchFactor(1,1)
        split.setSizes([205,1230])
        split.setChildrenCollapsible(False)
        track_panel.setMinimumWidth(160)
        track_panel.setMaximumWidth(280)
        # Altura suficiente para 3 controles de nota y su botón:
        # anteriormente Qt reducía este panel a 13px en ventana 1200x760.
        split.setMinimumHeight(400)
        root.addWidget(split,1)

        actions=QHBoxLayout()
        self.delete_button=QPushButton("Eliminar nota")
        self.delete_button.clicked.connect(self.delete_selection_in_context)
        actions.addWidget(self.delete_button)
        self.copy_button=QPushButton("Copiar nota")
        self.copy_button.clicked.connect(self.copy_note)
        actions.addWidget(self.copy_button)
        self.paste_button=QPushButton("Pegar nota")
        self.paste_button.clicked.connect(self.paste_note)
        actions.addWidget(self.paste_button)
        actions.addStretch()
        self.stats=QLabel("Abre una conversión MIDI para editarla")
        self.stats.setObjectName("muted")
        actions.addWidget(self.stats)
        root.addLayout(actions)

        self.preview=PreviewPlayer("ESCUCHAR MIDI · ÚLTIMA VERSIÓN GUARDADA",self)
        self.preview.playStateChanged.connect(self.on_play_state_changed)
        self.preview.setVisible(False)
        self.preview.setMaximumHeight(170)
        self.listen_toggle=QPushButton("▶ Abrir panel de escucha")
        self.listen_toggle.clicked.connect(self.toggle_listen_panel)
        actions.insertWidget(3,self.listen_toggle)
        root.addWidget(self.preview)
        self.redraw()
        QTimer.singleShot(100,self.center_empty_keyboard)
        QShortcut(QKeySequence.Undo,self,activated=self.undo)
        QShortcut(QKeySequence.Redo,self,activated=self.redo)
        QShortcut(QKeySequence("Ctrl+Y"),self,activated=self.redo)
        QShortcut(QKeySequence("Delete"),self,
                  activated=self.delete_selection_in_context)
        QShortcut(QKeySequence("Ctrl+A"),self,
                  activated=self.select_all_in_context)
        QShortcut(QKeySequence("P"),self,activated=lambda:self.set_tool_mode("pencil"))
        QShortcut(QKeySequence("V"),self,activated=lambda:self.set_tool_mode("pointer"))
        QShortcut(QKeySequence("S"),self,activated=lambda:self.set_tool_mode("select"))
        QShortcut(QKeySequence("E"),self,activated=lambda:self.set_tool_mode("erase"))
        QShortcut(QKeySequence("C"),self,activated=lambda:self.set_tool_mode("curve"))
        QShortcut(QKeySequence.Copy,self,activated=self.copy_note)
        QShortcut(QKeySequence.Paste,self,activated=self.paste_note)
        self.clipboard=None
        QShortcut(QKeySequence("Space"),self,activated=self.transport_toggle)
        QShortcut(QKeySequence("Home"),self,activated=lambda:self.seek_tick(0))
        self.zoom.valueChanged.connect(self.save_view_settings)
        self.zoom_vertical.valueChanged.connect(self.save_view_settings)
        self.zoom_digit.valueChanged.connect(self.save_view_settings)
        self.zoom_vertical_digit.valueChanged.connect(self.save_view_settings)
        self.grid.currentIndexChanged.connect(self.save_view_settings)
        self.tempo_mode.currentIndexChanged.connect(self.save_view_settings)
        self.follow_cursor.toggled.connect(self.save_view_settings)
        self.on_grid_changed()
        # BPM de reproducción visible junto al Piano Roll. El tempo
        # de Componer sigue siendo independiente.
        from piano_roll_professional_tempo import install_professional_tempo
        install_professional_tempo(self)

    def choose_file(self):
        path,_=file_dialogs.get_open_file_name(self,"Abrir MIDI",str(Path.home()),
             "MIDI (*.mid *.midi *.kar)")
        if path:
            if getattr(self,"in_workspace",False) and getattr(self,"workspace",None):
                self.workspace.show_piano_roll(path)
            else:
                self.open_midi(path)

    def open_midi(self,path):
        if not self.check_discard():
            return False
        try:
            midi,tracks=parse_file(path)
        except (OSError,EOFError,ValueError,TypeError) as exc:
            QMessageBox.warning(self,"MIDI no válido",str(exc))
            return False
        # Baseline inmutable en memoria para Reset de edición. No leer ni
        # modificar el MIDI físico cuando el usuario pulsa Reset.
        self._initial_tracks=copy.deepcopy(tracks)
        self.midi,self.tracks=midi,tracks
        # Al abrir otro MIDI, ciclo inicial de cuatro compases reales
        # según su numerador/denominador (sin asumir siempre 4/4).
        self.loop_start_tick=0
        self.loop_end_tick=4*self.measure_ticks()
        self._loop_last_restart=0.
        self._fit_entire_midi=False
        self._fit_view_locked=False
        self._display_low=min(LOW,min((n["pitch"] for tr in tracks for n in tr["notes"]),default=LOW))
        self._display_high=max(HIGH,max((n["pitch"] for tr in tracks for n in tr["notes"]),default=HIGH))
        self._follow_suspended=False
        self._follow_manual_offset=0.0
        self.current_path=Path(path).resolve()
        self._pending_seek_ms=None
        self.track_index=0
        self.selected_indices.clear()
        self.selected_index=None
        self.history.clear();self.future.clear();self.dirty=False
        self._edit_revision+=1
        self.file_label.setText(self.current_path.name)
        self.tracks_list.blockSignals(True)
        self.tracks_list.clear()
        for idx,tr in enumerate(tracks):
            ch=','.join(str(i+1) for i in tr["channels"]) or "—"
            item=QTreeWidgetItem([f"{idx+1:02} · {tr['name']} · CH {ch}",str(len(tr["notes"]))])
            self.tracks_list.addTopLevelItem(item)
        self.tracks_list.blockSignals(False)
        target=next((i for i,tr in enumerate(tracks) if tr["notes"]),0)
        self.tracks_list.setCurrentItem(self.tracks_list.topLevelItem(target))
        self.change_track(self.tracks_list.currentItem(),None)
        self.preview.load(self.current_path)
        self.tempo_bpm.setValue(self.current_bpm())
        self.refresh_midi_list()
        self.stats.setText(f"{len(tracks)} pistas · {sum(len(t['notes']) for t in tracks)} notas · "
                           f"{self.ticks_per_beat} ticks/negra")
        # Encajar automáticamente al ABRIR, con el tamaño definitivo
        # del viewport, sin perder la posibilidad de hacer zoom manual.
        QTimer.singleShot(0,self.present_midi_edit_view)
        self._live_seek_tick=0
        self.midiOpened.emit(str(self.current_path))
        return True

    def present_midi_edit_view(self):
        """Vista profesional de EDICIÓN al abrir, no 'ver 40 compases'.

        No modifica ticks ni duración; muestra 4–8 compases con notas
        legibles. El botón Encajar vista completa sigue realizando
        explícitamente el encuadre de toda la canción.
        """
        if not self.midi or not self.tracks:return
        notes=[n for track in self.tracks for n in track["notes"]]
        if not notes:return
        first=min(n["start"] for n in notes)
        pitches=sorted(n["pitch"] for n in notes)
        median=pitches[len(pitches)//2]
        usable=max(250,self.view.viewport().width()-KEY_WIDTH-18)
        # 20 negras = cinco compases en 4/4; no reducir a 3 px
        # una nota cuando se abre una pieza de decenas de compases.
        target_px=max(28.,min(88.,usable/20.))
        self.set_beat_zoom(target_px,redraw=False)
        self.set_row_zoom(19.,redraw=False)
        self.redraw()
        # QGraphicsView debe sincronizar el rango de desplazamiento
        # antes de centrar las notas; sceneRect() solo no basta en Qt6.
        self.view.setSceneRect(self.scene.sceneRect())
        self.view.centerOn(
            self.tick_x(first+max(0,2*self.ticks_per_beat)),
            self.pitch_y(median))
        # Dejar un compás de contexto y el teclado siempre cerca.
        self.view.horizontalScrollBar().setValue(
            max(0,round(self.tick_x(first)-KEY_WIDTH-
                        min(self.beat_px*2,75))))
        self.view.viewport().update()

    def check_discard(self):
        if not self.dirty:
            return True
        result=QMessageBox.question(self,"Cambios sin guardar",
                 "Hay modificaciones sin guardar. ¿Descartarlas y continuar?",
                 QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
        return result==QMessageBox.Yes

    def change_track(self,current,previous):
        if not self.tracks or current is None:
            return
        idx=self.tracks_list.indexOfTopLevelItem(current)
        if idx<0:return
        self.track_index=idx
        self.selected_index=None
        self.selected_indices.clear()
        self.update_selected()
        self.redraw()
        if not getattr(self,"_preserve_view_on_track_change",False):
            self.focus_notes()

    def focus_notes(self):
        """Al cambiar de pista muestra sus notas, no octavas vacías."""
        if self.current_notes:
            pitches=sorted(n["pitch"] for n in self.current_notes)
            pitch=pitches[len(pitches)//2]
            first=min(n["start"] for n in self.current_notes)
        else:
            pitch=60
            first=0
        # Centrar altura; mantener compás 1 si las notas comienzan pronto.
        self.view.centerOn(self.tick_x(first), self.pitch_y(pitch))
        if first <= self.ticks_per_beat*5:
            self.view.horizontalScrollBar().setValue(0)

    def on_grid_changed(self):
        div=self.grid.currentData()
        self.quant_ticks=max(1,self.ticks_per_beat//div) if div else 0
        if self.midi:self.redraw()

    def toggle_view_presets(self):
        visible=not self.roll_presets.isVisible()
        self.roll_presets.setVisible(visible)
        self.view_presets_toggle.setText("Presets de vista ▴" if visible else "Presets de vista ▾")

    def toggle_listen_panel(self):
        visible=not self.preview.isVisible()
        self.preview.setVisible(visible)
        self.listen_toggle.setText("▴ Ocultar escucha" if visible else "▶ Abrir panel de escucha")
        if not visible:self.preview.stop()

    def center_empty_keyboard(self):
        if not self.midi:
            self.view.verticalScrollBar().setValue(
                max(0,int(self.pitch_y(60)-self.view.viewport().height()*.55)))

    def set_beat_zoom(self,value,redraw=True):
        value=max(.000001,min(300.,float(value)))
        # Preserve current musical viewport center when manually zooming.
        center=self.view.mapToScene(self.view.viewport().rect().center())
        tick=self.x_to_tick(center.x())
        pitch=self.y_to_pitch(center.y())
        vertical=self.view.verticalScrollBar().value()
        if redraw:
            self.pause_follow_for_navigation()
            self.view.setTransform(QTransform())
        self.beat_px=value
        self.zoom.blockSignals(True)
        self.zoom.setValue(self._to_slider(value,.000001,300.))
        self.zoom.blockSignals(False)
        self.zoom_digit.blockSignals(True)
        self.zoom_digit.setValue(value)
        self.zoom_digit.blockSignals(False)
        if redraw:
            self._fit_entire_midi=False
            self._fit_view_locked=True
            try:
                self.redraw()
                self.view.centerOn(self.tick_x(tick),self.pitch_y(pitch)+self.row_px*.5)
            finally:
                self._fit_view_locked=False
            self._release_follow_navigation()
            self.view.verticalScrollBar().setValue(vertical)

    def set_row_zoom(self,value,redraw=True):
        value=max(.5,min(48.,float(value)))
        center=self.view.mapToScene(self.view.viewport().rect().center())
        pitch=self.y_to_pitch(center.y())
        tick=self.x_to_tick(center.x())
        horizontal=self.view.horizontalScrollBar().value()
        if redraw:
            self.pause_follow_for_navigation()
            self.view.setTransform(QTransform())
            # Manual vertical navigation restores every MIDI pitch, including
            # pitches outside the previous fitted selection.
            self._display_low=0
            self._display_high=127
        self.row_px=value
        self.zoom_vertical.blockSignals(True)
        self.zoom_vertical.setValue(self._to_slider(value,.5,48.,1000))
        self.zoom_vertical.blockSignals(False)
        self.zoom_vertical_digit.blockSignals(True)
        self.zoom_vertical_digit.setValue(value)
        self.zoom_vertical_digit.blockSignals(False)
        if redraw:
            self._fit_entire_midi=False
            self._fit_view_locked=True
            try:
                self.redraw()
                self.view.centerOn(self.tick_x(tick),self.pitch_y(pitch)+self.row_px*.5)
            finally:
                self._fit_view_locked=False
            self._release_follow_navigation()
            self.view.horizontalScrollBar().setValue(horizontal)

    def on_zoom(self,value):
        self.set_beat_zoom(self._from_slider(value,.000001,300.))

    def on_vertical_zoom(self,value):
        self.set_row_zoom(self._from_slider(value,.5,48.,1000))

    def redraw(self, incremental=False):
        # Cada redraw invalida los lotes anteriores; no dejar widgets
        # obsoletos si cambia la pista, el zoom o se cierra el proyecto.
        self._bulk_redraw_token=getattr(self,"_bulk_redraw_token",0)+1
        _redraw_token=self._bulk_redraw_token
        if not self.view.updatesEnabled():
            self.view.setUpdatesEnabled(True)
        # Cache ghost-track note boundaries only when content is edited;
        # playback scrolling must NOT traverse 20,000 MIDI notes/frame.
        if self.tracks:
            cache=[]
            for idx,track in enumerate(self.tracks):
                if idx==self.track_index:continue
                events=sorted(track["notes"],key=lambda n:n["start"])
                if not events:continue
                starts=tuple(int(note["start"]) for note in events)
                max_len=max(int(n["end"]-n["start"]) for n in events)
                cache.append((idx,starts,events,max_len))
            self._ghost_cache=tuple(cache)
        else:
            self._ghost_cache=()
        # scene.clear() emits selectionChanged; rebuilding must not erase
        # the model selection during every edit, zoom or rerender.
        previous=self.scene.blockSignals(True)
        self.scene.clear()
        self._playhead=None
        if not self.tracks or not self.midi:
            width=max(800,self.view.viewport().width()+2)
            height=RULER+(self._display_high-self._display_low+1)*self.row_px
            self.scene.setSceneRect(0,0,width,height)
            self.stats.setText("Sin archivo MIDI · teclado y rejilla preparados para edición")
            self._playhead=None
            self.view.setSceneRect(self.scene.sceneRect())
            self.view.viewport().update()
            self.scene.blockSignals(previous)
            return
        # Keep an editable timeline past the current end. This is essential
        # for drawing and composing the next 4/8/12/20 bars at the marker.
        max_tick=max([self.ticks_per_beat*4,getattr(self,"_live_seek_tick",0),
                     self.last_tick()]
                     +[n["end"] for n in self.current_notes])
        if self._fit_entire_midi:
            # A fitted overview cannot keep the edit-mode 12-bar tail:
            # those invisible extra bars were creating horizontal scroll.
            all_notes=[n for tr in self.tracks for n in tr.get("notes",())]
            ends=[n["end"] for n in all_notes]
            ends.extend(t for tr in self.tracks for t,_ in tr.get("other",()))
            ends.extend(sum(msg.time for msg in midi_track)
                        for midi_track in self.midi.tracks)
            max_tick=self._overview_end_tick()
            width=max(KEY_WIDTH+4,self.tick_x(max_tick)+3)
        else:
            max_tick+=self.ticks_per_beat*4*12
            first_tick=min((n["start"] for n in self.current_notes),default=0)
            width=max(KEY_WIDTH+100,self.view.viewport().width(),
                      self.tick_x(max_tick+self.ticks_per_beat*.1)+5,
                      self.tick_x(first_tick)+self.view.viewport().width()+12)
        height=RULER+(self._display_high-self._display_low+1)*self.row_px
        if self._fit_entire_midi:
            # Exact viewport-sized canvas avoids inert scrollbars even when
            # QGraphicsView reserves rounding/antialias padding.
            width=max(width,self.view.viewport().width()-4)
            height=max(height,self.view.viewport().height()-4)
        self.scene.setSceneRect(0,0,width,height)
        # R41: pitches / bars / subdivisions are painted once in
        # RollView.drawBackground and RollView.drawForeground.
        def _add_note(i,n):
            x=self.tick_x(n["start"])
            w=max(2.5,self.delta_x(n["end"]-n["start"]))
            item=NoteBox(self,i,QRectF(x,self.pitch_y(n["pitch"])+self.note_offset(),
                         w,self.note_height()),
                         SELECT_COLOR if i in self.selected_indices else NOTE_COLOR)
            self.scene.addItem(item)
            if i in self.selected_indices:
                self._syncing_selection=True
                item.setSelected(True)
                self._syncing_selection=False

        def _complete():
            if self._bulk_redraw_token!=_redraw_token:return
            blocked=self.scene.blockSignals(True)
            try:
                self._playhead=self.scene.addLine(
                    self.tick_x(0),0,self.tick_x(0),height,
                    QPen(QColor("#ffc95a"),2))
                self._playhead.setZValue(80)
                self.update_playhead()
                self.update_selected()
                self.stats.setText(
                    f"Pista: {self.tracks[self.track_index]['name']} · "
                    f"{len(self.current_notes)} notas · "
                    f"{sum(len(t['notes']) for t in self.tracks)} notas en total")
                # QGraphicsView debe actualizar los scrollbars tras el nuevo rect.
                self.view.setSceneRect(self.scene.sceneRect())
            finally:
                self.scene.blockSignals(blocked)
            # La miniatura de Inicio se alimenta del modelo MIDI en memoria.
            self.notesChanged.emit()

        # Las composiciones completas pueden insertar miles de notas.
        # En el commit neuronal, construir objetos Qt en lotes de hasta 10 ms
        # evita congelar audio/transporte y permite procesar otros eventos.
        if incremental and (
                len(self.current_notes)>200 or
                sum(len(t["notes"]) for t in self.tracks)>400):
            notes=tuple(enumerate(self.current_notes))
            self.scene.blockSignals(previous)
            self.view.setUpdatesEnabled(False)
            self.stats.setText(
                f"Actualizando vista del Piano Roll · {len(notes)} notas")
            def _batch(offset):
                if self._bulk_redraw_token!=_redraw_token:return
                blocked=self.scene.blockSignals(True)
                try:
                    limit=time.perf_counter()+0.010
                    start=offset
                    while offset<len(notes):
                        i,n=notes[offset]
                        _add_note(i,n)
                        offset+=1
                        if offset>start and time.perf_counter()>=limit:break
                except RuntimeError:
                    # El usuario pudo cerrar esta vista antes del siguiente lote.
                    return
                finally:
                    try:self.scene.blockSignals(blocked)
                    except RuntimeError:pass
                if offset<len(notes):
                    QTimer.singleShot(1,lambda:_batch(offset))
                else:
                    try:_complete()
                    finally:
                        self.view.setUpdatesEnabled(True)
                        self.view.viewport().update()
            QTimer.singleShot(1,lambda:_batch(0))
            return

        for i,n in enumerate(self.current_notes):
            _add_note(i,n)
        try:_complete()
        finally:self.scene.blockSignals(previous)

    def set_tool_mode(self,mode):
        index=self.tool.findData(mode)
        if index>=0:
            self.tool.setCurrentIndex(index)
            self.change_tool(index)

    def change_tool(self,index):
        self.tool_mode=self.tool.currentData() or "pointer"
        self.view.setDragMode(
            QGraphicsView.RubberBandDrag if self.tool_mode=="select"
            else QGraphicsView.NoDrag)
        self.view.setCursor(Qt.CrossCursor
                if self.tool_mode in ("pencil","curve") else
                Qt.PointingHandCursor if self.tool_mode=="erase" else
                Qt.ArrowCursor)
        self.view.viewport().update()

    def sync_scene_selection(self):
        if self._syncing_selection:return
        self.selected_indices={item.index for item in self.scene.selectedItems()
                               if isinstance(item,NoteBox)}
        self.selected_index=(min(self.selected_indices) if self.selected_indices else None)
        self.update_selected()

    def _paint_selection(self):
        self._syncing_selection=True
        try:
            for item in self.scene.items():
                if isinstance(item,NoteBox):
                    active=item.index in self.selected_indices
                    item.setSelected(active)
                    item.setBrush(QBrush(SELECT_COLOR if active else NOTE_COLOR))
        finally:
            self._syncing_selection=False

    def select_other_track_note_at(self,scene_pos):
        """Make audible ghost notes reachable without merging MIDI tracks.

        Ghosts are rendered in a cached background for performance, so
        QGraphicsScene.itemAt() cannot select them. Resolve a click against
        the cached exact MIDI note rectangles and activate that track.
        """
        if not self.midi or not self.tracks:return False
        if not (self.show_ghost_notes or self._fit_entire_midi):return False
        x=float(scene_pos.x());y=float(scene_pos.y())
        if x<KEY_WIDTH or y<RULER:return False
        tick=self.x_to_tick(x)
        tolerance=max(2.0,min(6.,self.row_px*.42))
        best=None
        for track_id,starts,events,max_len in self._ghost_cache:
            first=bisect.bisect_left(starts,max(0,tick-max_len))
            last=bisect.bisect_right(starts,tick+max(1,self.delta_to_ticks(4)))
            for note_index in range(first,last):
                n=events[note_index]
                x0=self.tick_x(n["start"])
                x1=x0+max(2.,self.delta_x(n["end"]-n["start"]))
                yy=self.pitch_y(n["pitch"])+self.note_offset()
                if not (x0-3<=x<=x1+3 and
                        yy-tolerance<=y<=yy+self.note_height()+tolerance):
                    continue
                # The cached events are sorted; find their index in the
                # actual notes list only for the clicked candidate.
                original_index=next((i for i,item in
                    enumerate(self.tracks[track_id]["notes"]) if item is n),-1)
                if original_index<0:continue
                score=(abs(y-(yy+self.note_height()/2)),
                       abs(x-x0),track_id,original_index)
                if best is None or score<best[0]:
                    best=(score,track_id,original_index)
        if best is None:return False
        _,track_id,index=best
        item=self.tracks_list.topLevelItem(track_id)
        if item is None:return False
        # Preserve the exact time/pitch position the user clicked.
        # change_track() otherwise jumps to the first note on every
        # ghost click, giving the impression that selection did not work.
        self._preserve_view_on_track_change=True
        try:
            if self.track_index!=track_id:
                self.tracks_list.setCurrentItem(item)
            self.select_note(index)
        finally:
            self._preserve_view_on_track_change=False
        return True

    def select_note(self,index,additive=False):
        if not 0<=index<len(self.current_notes):return
        if not additive:
            self.selected_indices={index}
        elif index in self.selected_indices:
            self.selected_indices.remove(index)
        else:self.selected_indices.add(index)
        self.selected_index=(index if index in self.selected_indices
                              else min(self.selected_indices) if self.selected_indices else None)
        self._paint_selection()
        self.update_selected()

    def _event_editor_has_focus(self):
        from PySide6.QtWidgets import QApplication
        lane=getattr(self,"professional_expression_editor",None)
        if lane is None:return False
        focus=QApplication.focusWidget()
        while focus is not None:
            if focus is lane or focus is lane.canvas:return True
            focus=focus.parentWidget()
        return False

    def delete_selection_in_context(self):
        """Delete explicitly selected piano notes, not stale CC events.

        The MIDI lane can retain selected controller handles after the
        user switches to editing chords. Only prefer the event editor
        while it genuinely owns focus and no MIDI notes are selected.
        """
        if any(0<=i<len(self.current_notes)
               for i in self.selected_indices):
            return self.delete_selected()
        lane=getattr(self,"professional_expression_editor",None)
        if lane is not None and (lane.selected_events
                                  or self._event_editor_has_focus()):
            return lane.delete_selected_events()
        return self.delete_selected()

    def select_all_in_context(self):
        lane=getattr(self,"professional_expression_editor",None)
        if lane is not None and self._event_editor_has_focus():
            return lane.select_all_events()
        return self.select_all_notes()

    def select_all_notes(self):
        self.selected_indices=set(range(len(self.current_notes)))
        self.selected_index=min(self.selected_indices) if self.selected_indices else None
        self._paint_selection()
        self.update_selected()

    def update_selected(self):
        n=(self.current_notes[self.selected_index]
           if self.selected_index is not None and self.selected_index<len(self.current_notes)
           else None)
        if len(self.selected_indices)>1:
            self.selected_label.setText(f"{len(self.selected_indices)} notas seleccionadas")
        elif n:
            self.selected_label.setText(
                f"{note_name(n['pitch'])} · inicio {n['start']} · "
                f"duración {n['end']-n['start']}")
        else:self.selected_label.setText("Sin selección")
        self.velocity.blockSignals(True)
        self.velocity.setValue(n["velocity"] if n else 90)
        self.velocity.blockSignals(False)
        for control,value in (
            (self.note_pitch,n["pitch"] if n else 60),
            (self.note_start,n["start"] if n else 0),
            (self.note_duration,n["end"]-n["start"] if n else self.ticks_per_beat)):
            control.blockSignals(True)
            control.setValue(value)
            control.blockSignals(False)
        self.note_apply.setEnabled(n is not None)

    def apply_note_values(self):
        """Edición escrita, una sola transacción para una o varias notas."""
        indexes=sorted(i for i in self.selected_indices if 0<=i<len(self.current_notes))
        if not indexes:return
        anchor=self.current_notes[self.selected_index or indexes[0]]
        delta_pitch=self.note_pitch.value()-anchor["pitch"]
        delta_start=self.note_start.value()-anchor["start"]
        duration=self.note_duration.value()
        originals={i:copy.deepcopy(self.current_notes[i]) for i in indexes}
        delta_pitch=max(LOW-min(n["pitch"] for n in originals.values()),
                        min(HIGH-max(n["pitch"] for n in originals.values()),delta_pitch))
        delta_start=max(-min(n["start"] for n in originals.values()),delta_start)
        if all((n["pitch"]+delta_pitch,n["start"]+delta_start,duration)==
               (n["pitch"],n["start"],n["end"]-n["start"]) for n in originals.values()):
            return
        self.snapshot()
        for i,n in originals.items():
            current=self.current_notes[i]
            current["pitch"]=n["pitch"]+delta_pitch
            current["start"]=n["start"]+delta_start
            current["end"]=current["start"]+duration
        self.redraw()

    def move_notes(self,originals,delta_tick,delta_pitch):
        """Una transacción de deshacer para el arrastre de todo el grupo."""
        if not originals:return
        tick=max(-min(n["start"] for n in originals.values()),int(delta_tick))
        pitch=max(LOW-min(n["pitch"] for n in originals.values()),
                  min(HIGH-max(n["pitch"] for n in originals.values()),int(delta_pitch)))
        if tick==0 and pitch==0:
            self.redraw();return
        self.snapshot()
        for i,n in originals.items():
            self.current_notes[i]["start"]=n["start"]+tick
            self.current_notes[i]["end"]=n["end"]+tick
            self.current_notes[i]["pitch"]=n["pitch"]+pitch
        self.selected_indices=set(originals)
        self.selected_index=min(originals)
        self.redraw()

    def snapshot(self):
        if not self.tracks:return
        # Guardar también eventos meta (tempo) para deshacer/rehacer
        # cambios de BPM además de la edición de notas.
        self.history.append(copy.deepcopy(self.tracks))
        self.history=self.history[-80:]
        self.future.clear()
        self._edit_revision+=1
        self.dirty=True

    def restore(self,data):
        # Restore the musical state without losing the selected notes;
        # otherwise Undo appears ineffective in the event editor.
        previous={i for i in self.selected_indices}
        active=self.selected_index
        self.tracks=copy.deepcopy(data)
        # Deshacer una generación multipista puede reducir el número de
        # pistas: la activa ya no existe hasta reasignar su índice.
        self.track_index=max(0,min(self.track_index,len(self.tracks)-1))
        self._edit_revision+=1
        count=len(self.current_notes)
        self.selected_indices={i for i in previous if 0<=i<count}
        self.selected_index=(active if active in self.selected_indices
                             else min(self.selected_indices)
                             if self.selected_indices else None)
        self.update_track_list()
        self.tempo_bpm.setValue(self.current_bpm())
        lane=getattr(self,"professional_expression_editor",None)
        if lane is not None:
            lane.clear_pending()
        self.redraw()

    def update_track_list(self):
        # Generación multipista / Deshacer / Reset pueden aumentar y reducir
        # el número de pistas. La versión anterior asumía un árbol estático
        # y se cerraba al llamar setText() sobre un item inexistente.
        self.track_index=max(0,min(self.track_index,len(self.tracks)-1))
        tree=self.tracks_list
        old=tree.blockSignals(True)
        if tree.topLevelItemCount()!=len(self.tracks):
            tree.clear()
            for idx,tr in enumerate(self.tracks):
                channels=",".join(str(ch+1) for ch in tr["channels"]) or "—"
                tree.addTopLevelItem(QTreeWidgetItem([
                    f"{idx+1:02} · {tr['name']} · CH {channels}",
                    str(len(tr["notes"]))]))
        else:
            for idx,tr in enumerate(self.tracks):
                item=tree.topLevelItem(idx)
                channels=",".join(str(ch+1) for ch in tr["channels"]) or "—"
                item.setText(0,f"{idx+1:02} · {tr['name']} · CH {channels}")
                item.setText(1,str(len(tr["notes"])))
        if self.tracks:
            tree.setCurrentItem(tree.topLevelItem(self.track_index))
        tree.blockSignals(old)

    def undo(self):
        lane=getattr(self,"professional_expression_editor",None)
        # A drawn but not yet applied CC curve is itself an undoable gesture.
        if lane is not None and lane.undo_staged():
            return
        if not self.history:return
        self.future.append(copy.deepcopy(self.tracks))
        self.restore(self.history.pop())
        self.dirty=True

    def redo(self):
        if not self.future:return
        self.history.append(copy.deepcopy(self.tracks))
        self.restore(self.future.pop())
        self.dirty=True

    def add_note(self,note):
        if not self.tracks:return
        self.snapshot()
        self.current_notes.append(note)
        self.selected_index=len(self.current_notes)-1
        self.selected_indices={self.selected_index}
        self.update_track_list();self.redraw()

    def modify_note(self,index,note):
        if index>=len(self.current_notes):return
        self.snapshot()
        self.current_notes[index]=note
        self.selected_index=index
        self.selected_indices={index}
        self.redraw()

    def delete_note(self,index):
        if not 0<=index<len(self.current_notes):return
        self.snapshot()
        del self.current_notes[index]
        self.selected_index=None
        self.selected_indices.clear()
        self.update_track_list();self.redraw()

    def context_note_keys(self):
        """Selección del editor completo: índices de la pista activa."""
        return {(self.track_index,i) for i in self.selected_indices
                if 0<=i<len(self.current_notes)}

    def context_valid_keys(self,keys):
        return {(t,i) for t,i in keys
                if 0<=t<len(self.tracks)
                and 0<=i<len(self.tracks[t]["notes"])}

    def context_copy_notes(self,keys):
        """Portapapeles MIDI del editor: conserva pista, altura y duraciones."""
        keys=self.context_valid_keys(keys)
        if not keys:return False
        content=[(t,copy.deepcopy(self.tracks[t]["notes"][i]))
                 for t,i in keys]
        content.sort(key=lambda pair:(pair[1]["start"],pair[0],
                                      pair[1]["pitch"],pair[1]["end"]))
        self._context_clipboard=content
        self._context_clipboard_first=min(n["start"] for _,n in content)
        self.stats.setText(f"Copiadas {len(content)} notas MIDI para pegar")
        return True

    def context_paste_notes(self,tick):
        """Pegar en el compás/posición elegida con clic derecho.

        Pegar no altera ni desplaza las originales. Conserva los intervalos
        temporales del grupo y la pista de origen en el mismo MIDI.
        """
        content=getattr(self,"_context_clipboard",None)
        if not self.tracks or not content:return set()
        first=getattr(self,"_context_clipboard_first",0)
        delta=max(0,int(tick))-first
        # Copia de múltiples pistas: conservar los canales y el timbre.
        self.snapshot()
        keys=set()
        for track,note in content:
            track=track if 0<=track<len(self.tracks) else self.track_index
            cloned=copy.deepcopy(note)
            duration=max(1,int(note["end"])-int(note["start"]))
            cloned["start"]=max(0,int(note["start"])+delta)
            cloned["end"]=cloned["start"]+duration
            index=len(self.tracks[track]["notes"])
            self.tracks[track]["notes"].append(cloned)
            keys.add((track,index))
        self.selected_indices={i for t,i in keys if t==self.track_index}
        self.selected_index=(min(self.selected_indices)
                             if self.selected_indices else None)
        self.update_track_list()
        self.redraw()
        self.notesChanged.emit()
        return keys

    def context_delete_notes(self,keys):
        keys=self.context_valid_keys(keys)
        if not keys:return False
        from collections import defaultdict
        grouped=defaultdict(list)
        for t,i in keys:grouped[t].append(i)
        self.snapshot()
        for track,indices in grouped.items():
            for i in sorted(indices,reverse=True):
                del self.tracks[track]["notes"][i]
        self.selected_indices.clear()
        self.selected_index=None
        self.update_track_list()
        self.redraw()
        self.notesChanged.emit()
        return True

    def context_measure_start(self,tick):
        """Inicio de compás más próximo, respetando el indicador MIDI.

        4/4 por defecto, pero también admite 3/4, 6/8 y cambios de
        compás almacenados en eventos meta time_signature.
        """
        tpb=self.ticks_per_beat
        signatures=[(0,4,4)]
        for track in self.tracks:
            for at,msg in track.get("other",()):
                if getattr(msg,"type",None)=="time_signature":
                    signatures.append((max(0,int(at)),
                                       max(1,int(msg.numerator)),
                                       max(1,int(msg.denominator))))
        signatures.sort(key=lambda x:x[0])
        # En cambios de compás, el evento inicia la nueva sección.
        active=signatures[0]
        for signature in signatures[1:]:
            if signature[0]>tick:break
            active=signature
        start,num,den=active
        bar=max(1,round(tpb*4*num/den))
        distance=max(0,tick-start)
        return max(0,start+round(distance/bar)*bar)

    def context_align_to_measure(self,keys):
        """Alinear la primera nota al inicio del compás más próximo.

        Si hay múltiples notas, desplazarlas JUNTAS manteniendo todos
        los intervalos, duraciones, alturas, canales y dinámica.
        """
        keys=self.context_valid_keys(keys)
        if not keys:return False
        earliest=min(self.tracks[t]["notes"][i]["start"] for t,i in keys)
        destination=self.context_measure_start(earliest)
        delta=destination-earliest
        if not delta:return False
        self.snapshot()
        for track,index in keys:
            note=self.tracks[track]["notes"][index]
            note["start"]+=delta
            note["end"]+=delta
        self.update_track_list()
        self.redraw()
        self.notesChanged.emit()
        return True

    def delete_selected(self):
        indexes=sorted((i for i in self.selected_indices
                        if 0<=i<len(self.current_notes)),reverse=True)
        if not indexes:
            self.stats.setText(
                "Eliminar: selecciona primero las notas de la pista actual. "
                "Para todos los acordes: Editar pista → Acordes → "
                "Seleccionar todas las notas → Eliminar.")
            return False
        removed=len(indexes)
        self.snapshot()
        for index in indexes:del self.current_notes[index]
        self.selected_index=None
        self.selected_indices.clear()
        self.update_track_list();self.redraw()
        self.stats.setText(
            f"Eliminadas {removed} notas de {self.tracks[self.track_index]['name']}"
            " · Deshacer disponible · guarda el MIDI para conservar el cambio.")
        return True

    def edit_velocity(self,value):
        indexes=[i for i in self.selected_indices if 0<=i<len(self.current_notes)]
        if indexes and any(self.current_notes[i]["velocity"]!=value for i in indexes):
            self.snapshot()
            for i in indexes:self.current_notes[i]["velocity"]=value
            self.notesChanged.emit()

    def copy_note(self):
        indexes=sorted(i for i in self.selected_indices if 0<=i<len(self.current_notes))
        if indexes:
            self.clipboard=[copy.deepcopy(self.current_notes[i]) for i in indexes]
            self.stats.setText(f"Copiadas {len(indexes)} notas; Pegar desplaza una negra")

    def paste_note(self):
        if not self.clipboard or not self.tracks:return
        notes=self.clipboard if isinstance(self.clipboard,list) else [self.clipboard]
        self.snapshot()
        first=len(self.current_notes)
        for original in notes:
            n=copy.deepcopy(original)
            n["start"]+=self.ticks_per_beat
            n["end"]+=self.ticks_per_beat
            n["channel"]=self.default_channel()
            self.current_notes.append(n)
        self.selected_indices=set(range(first,len(self.current_notes)))
        self.selected_index=first
        self.update_track_list();self.redraw()

    def quantize_track(self):
        if not self.current_notes:
            return
        if not self.quant_ticks:
            QMessageBox.information(self,"Cuantización","Elige una rejilla antes de cuantizar.")
            return
        self.snapshot()
        for n in self.current_notes:
            a=self.snap_tick(n["start"])
            b=self.snap_tick(n["end"])
            n["start"]=a
            n["end"]=max(a+self.quant_ticks,b)
        self.redraw()

    def current_bpm(self):
        from midi_tempo_utils import first_bpm
        return first_bpm(self.tracks)

    def apply_tempo_change(self):
        if not self.midi or not self.tracks:return
        from midi_tempo_utils import set_bpm_preserve_figures
        target=float(self.tempo_bpm.value())
        previous=self.current_bpm()
        if abs(target-previous)<.005:return
        self.snapshot()
        if not set_bpm_preserve_figures(self.tracks,target):
            self.history.pop()
            return
        self.tempo_bpm.setValue(self.current_bpm())
        self.redraw()
        self.stats.setText(
            f"BPM: {previous:.2f} → {self.current_bpm():.2f} · "
            "todas las notas, duraciones, compases y ticks MIDI intactos.")
        self.dirty=True

    def view_snapshot(self):
        return {"zoom":round(self.beat_px,6),
                "zoom_vertical":round(self.row_px,2),"quant":self.grid.currentData(),
                "tempo_mode":self.tempo_mode.currentData(),
                "follow_cursor":self.follow_cursor.isChecked()}

    def apply_view_preset(self,data):
        if "zoom" in data:self.set_beat_zoom(float(data["zoom"]))
        if "zoom_vertical" in data:self.set_row_zoom(float(data["zoom_vertical"]))
        if "quant" in data:
            idx=self.grid.findData(data["quant"])
            if idx>=0:self.grid.setCurrentIndex(idx)
        if "tempo_mode" in data:
            idx=self.tempo_mode.findData(data["tempo_mode"])
            if idx>=0:self.tempo_mode.setCurrentIndex(idx)
        if "follow_cursor" in data:self.follow_cursor.setChecked(bool(data["follow_cursor"]))

    def save_view_settings(self,*args):
        if not hasattr(self,"roll_presets"):return
        PRESET_DIR.mkdir(exist_ok=True)
        path=PRESET_DIR/"ultima_vista_piano.json"
        tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.view_snapshot(),ensure_ascii=False),encoding="utf-8")
        tmp.replace(path)

    def load_view_settings(self):
        try:
            data=json.loads((PRESET_DIR/"ultima_vista_piano.json").read_text(encoding="utf-8"))
            self.apply_view_preset(data)
        except (OSError,ValueError,TypeError):pass

    def refresh_midi_list(self):
        from bibliotecas import scan_jobs
        sources=[]
        workspace=getattr(self,"workspace",None)
        if workspace is not None:
            sources.extend(
                (f"Temporal · {i+1:02d} · {v['composite'].name}",v["composite"])
                for i,v in enumerate(workspace.midi_storage.versions)
                if v["composite"].is_file())
            for i,v in enumerate(workspace.midi_storage.versions):
                sources.extend(
                    (f"Toma {i+1:02d} · {p.name}",p)
                    for p in v["items"] if p.is_file())
        if workspace is not None:
            # Proyecto activo: no mezclar MIDI guardados en otros proyectos
            # ni el índice global de la biblioteca histórica.
            project=getattr(workspace.main,"project_dir",None)
            if project:
                from project_layout import module_dir
                for module in ("midi","piano_roll"):
                    base=module_dir(project,module)
                    if base.is_dir():
                        sources.extend((f"Guardado · {p.name}",p)
                            for p in base.rglob("*")
                            if p.is_file() and p.suffix.lower() in (".mid",".midi",".kar")
                            and base.resolve() in p.resolve().parents)
        else:
            for group,items in scan_jobs("midi")[:30]:
                sources.extend((f"Guardado · {p.name}",p) for p in items[:75])
        if self.current_path and self.current_path.is_file():
            sources.insert(0,("MIDI abierto · "+self.current_path.name,self.current_path))
        seen=set()
        blocked=self.midi_choice.blockSignals(True)
        self.midi_choice.clear()
        for label,p in sources:
            path=str(p.resolve())
            if path not in seen:
                seen.add(path)
                self.midi_choice.addItem(label,path)
        if self.current_path:
            index=self.midi_choice.findData(str(self.current_path))
            if index>=0:self.midi_choice.setCurrentIndex(index)
        self.midi_choice.blockSignals(blocked)

    def select_midi_choice(self,index):
        path=self.midi_choice.itemData(index)
        if not path:return
        if self.current_path and Path(path).resolve()==self.current_path:
            return  # selecting the current file is not a new edit session
        workspace=getattr(self,"workspace",None)
        if workspace is not None:
            workspace.show_piano_roll(path)
        else:
            self.open_midi(path)
        # A cancelled/failed file change must not leave the selector
        # displaying a document different from the one actually loaded.
        self.refresh_midi_list()

    def _studio_live(self,prepare=False):
        tab=getattr(self,'_studio_tab',None)
        if tab is None or tab._floating:return None
        if prepare:tab._ensure_composer_soundfont()
        transport=tab._direct_transport
        return transport.piano_live if transport is not None else None

    def preview_play(self):
        if not self.midi:return
        # La pestaña usa el sintetizador SF2 en tiempo real y las notas
        # editadas en memoria. No reproduce el MIDI antiguo guardado.
        live=self._studio_live(prepare=True)
        if live is not None:
            if live.running and not live.engine.paused:return
            # Cada pista reproduce su propio program_change MIDI. No dejar
            # una voz de la interfaz sobreescribir los sonidos tras Deshacer.
            live.config.program_override=None
            live.config.override_channel=None
            self._resume_follow_on_play()
            resuming=bool(live.running)
            seek=getattr(self,'_live_seek_tick',0)
            if self.loop_toggle.isChecked() and not resuming:
                if seek<self.loop_start_tick or seek>=self.loop_end_tick:
                    seek=self.loop_start_tick
            if live.play():
                self._manual_stop=False
                if not resuming and seek:
                    live.seek_tick(seek)
                self.play_roll.setText("▶ Reproducir")
            return
        # Play no actúa como pausa; solo inicia o reanuda.
        if ((self.preview._play_process is not None or self.preview._qt_active)
             and not self.preview._paused):
            return
        self._manual_stop=False
        self._resume_follow_on_play()
        if self.loop_toggle.isChecked() and not self.preview._paused:
            current=self.seconds_to_tick(self.preview._position()/1000)
            if current<self.loop_start_tick or current>=self.loop_end_tick:
                self.seek_tick(self.loop_start_tick)
        self.preview.play_pause()
        self.play_roll.setText("▶ Reproducir")

    def pause_toggle(self):
        if not self.midi:return
        live=self._studio_live()
        if live is not None:
            if live.running:
                live.pause()
                self.play_roll.setText("▶ Reproducir")
            return
        if self.preview._play_process is None and not self.preview._qt_active:
            return
        self.preview.play_pause()
        self.play_roll.setText("▶ Reproducir")

    def transport_toggle(self):
        live=self._studio_live()
        if live is not None:
            if live.running and not live.engine.paused:self.pause_toggle()
            else:self.preview_play()
            return
        if ((self.preview._play_process is not None or self.preview._qt_active)
             and not self.preview._paused):
            self.pause_toggle()
        else:self.preview_play()

    def on_play_state_changed(self,playing):
        if playing or self._manual_stop or not self.loop_toggle.isChecked() or not self.midi:
            return
        # Solo bucle al FINAL de una reproducción natural; no cuando
        # se pausa o el usuario busca un nuevo punto.
        duration=self.preview._duration_ms
        if duration>0 and self.preview._current_ms>=duration-160:
            QTimer.singleShot(0,self.restart_loop)

    def restart_loop(self):
        if not self.midi or not self.loop_toggle.isChecked() or self._manual_stop:
            return
        self.seek_tick(self.loop_start_tick)
        self.preview_play()

    def preview_stop(self):
        self._manual_stop=True
        self._resume_follow_on_play()
        live=self._studio_live()
        if live is not None:live.stop()
        self._live_seek_tick=0
        self.preview.stop()
        self._pending_seek_ms=None
        self.play_roll.setText("▶ Reproducir")
        self.timeline.setValue(0)
        # Rebobinar también el viewport de la pestaña completa; Stop no
        # debe dejar al usuario en el último compás visitado.
        self.view.horizontalScrollBar().setValue(0)
        self.update_playhead()

    def last_tick(self):
        return max((n["end"] for tr in self.tracks for n in tr["notes"]),default=0)

    def step_transport(self,direction):
        live=self._studio_live()
        position=(live.position_tick() if live is not None and live.running
                  else getattr(self,'_live_seek_tick',0) if live is not None
                  else self.seconds_to_tick(self.preview._position()/1000))
        self.seek_tick(max(0,position+int(direction)*self.ticks_per_beat))

    def pause_follow_for_navigation(self):
        """Manual navigation freezes this screen until the playhead catches up."""
        self._fit_view_locked=False
        if not self.follow_cursor.isChecked():
            return
        live=self._studio_live()
        active=(live.running if live is not None
                else self.preview._play_process is not None or self.preview._qt_active)
        if active and not self._auto_follow_scrolling:
            self._follow_suspended=True
            self._follow_resume_at=time.monotonic()+.20
            self._follow_manual_offset=0.0
            self.follow_cursor.setText("Seguir cursor · esperando marcador")

    def _release_follow_navigation(self):
        if self._follow_suspended:
            self._follow_resume_at=max(
                self._follow_resume_at,time.monotonic()+.12)

    def _follow_anchor_px(self):
        """One measure before the right edge; leave piano-key space."""
        width=max(1,self.view.viewport().width())
        available=max(20.,width-KEY_WIDTH-12.)
        _,_,num,den=self.meter_position(getattr(self,"_live_seek_tick",0))
        bar_pixels=(4*num/den)*float(self.beat_px)
        return max(KEY_WIDTH+12.,width-max(12.,min(bar_pixels,available*.70)))

    def _follow_ready_after_navigation(self,scene_x):
        if self._fit_view_locked:
            return False
        if not self._follow_suspended:
            return True
        view=self.view
        if (view.horizontalScrollBar().isSliderDown()
                or view.verticalScrollBar().isSliderDown()
                or getattr(view,"_pan_start",None) is not None
                or getattr(view,"_scrub_active",False)
                or self._scrubbing_time or time.monotonic()<self._follow_resume_at):
            return False

        pixel=view.mapFromScene(QPointF(float(scene_x),RULER+10)).x()
        anchor=self._follow_anchor_px()
        # The user scrolled FORWARD. The marker is on the left (possibly
        # hidden), so the VIEW MUST STOP. Keep audio and marker moving until
        # it naturally reaches the penultimate visible measure.
        if pixel<anchor-1:
            return False
        # The user scrolled BACK, leaving the marker far to the right.
        # Keep the right-hidden offset moving with playback, as before.
        if pixel>view.viewport().width():
            current=view.horizontalScrollBar().value()
            self._follow_manual_offset=current-(float(scene_x)-anchor)
        else:
            self._follow_manual_offset=0.0
        self._follow_suspended=False
        self.follow_cursor.setText("Seguir cursor")
        return True

    def _on_follow_setting_changed(self,enabled):
        self._follow_suspended=False
        self._fit_view_locked=False
        self._follow_resume_at=0.0
        self._follow_manual_offset=0.0
        self.follow_cursor.setText("Seguir cursor")

    def _resume_follow_on_play(self):
        if abs(self.view.transform().dx())>.001:
            self.view.setTransform(QTransform())
        self._follow_suspended=False
        self._fit_view_locked=False
        self._follow_resume_at=0.0
        self._follow_manual_offset=0.0
        self.follow_cursor.setText("Seguir cursor")

    def begin_scrub(self):
        self.pause_follow_for_navigation()
        self._scrubbing_time=True

    def scrub_timeline(self,value):
        if not self.midi:return
        # Progress is elapsed time, not proportional ticks: tempo maps
        # can make equal tick intervals last different amounts of time.
        fraction=max(0,min(10000,int(value)))/10000
        seconds=self.tick_to_seconds(self.last_tick())*fraction
        self.seek_tick(min(self.last_tick(),self.seconds_to_tick(seconds)))

    def finish_scrub(self):
        self._scrubbing_time=False
        if self.midi:self.scrub_timeline(self.timeline.value())

    def _overview_end_tick(self):
        # Use the actual meter map, including a change of time signature.
        beat=max(1,int(self.ticks_per_beat))
        signatures={0:(4,4)}
        ends=[]
        for tr in self.tracks:
            ends.extend(int(n["end"]) for n in tr.get("notes",()))
            for tick,msg in tr.get("other",()):
                ends.append(int(tick))
                if msg.type=="time_signature":
                    signatures[max(0,int(tick))]=(msg.numerator,msg.denominator)
        if self.midi:
            ends.extend(sum(int(m.time) for m in tr) for tr in self.midi.tracks)
        last=max([1]+ends)
        origin=max(t for t in signatures if t<last)
        n,d=signatures[origin]
        bar=max(1,round(beat*4*n/d))
        final=origin+max(1,(last-origin+bar-1)//bar)*bar
        # A meter change begins a new measure, even if the previous one
        # was incomplete.
        later=[t for t in signatures if origin<t]
        return min(final,min(later)) if later else final

    def fit_notes(self):
        """Fit all MIDI notes and complete measures, in both dimensions.

        The view is a musical overview. Used pitches determine the vertical
        range, not the default 88 keyboard rows. No 12-bar editing tail is
        appended in overview mode. Leaving overview restores editor scroll.
        """
        if not self.midi or not self.tracks:return
        notes=[n for tr in self.tracks for n in tr.get("notes",())]
        beat=max(1,int(self.ticks_per_beat))
        final_tick=self._overview_end_tick()
        low=min((int(n["pitch"]) for n in notes),default=LOW)
        high=max((int(n["pitch"]) for n in notes),default=HIGH)
        # One semitone margin accommodates note labels; everything else is
        # used to show real notes, not empty octaves outside the composition.
        self._display_low=max(0,low-1)
        self._display_high=min(127,high+1)
        viewport=self.view.viewport()
        self.pause_follow_for_navigation()
        self.view.setTransform(QTransform())
        available_w=max(32,viewport.width()-KEY_WIDTH-12)
        available_h=max(24,viewport.height()-RULER-11)
        width_beats=final_tick/beat
        rows=self._display_high-self._display_low+1
        target_beat=max(.000001,min(300.,available_w/max(1,width_beats)))
        target_row=max(.5,min(48.,available_h/max(1,rows)))
        self._fit_entire_midi=True
        self.set_beat_zoom(target_beat,redraw=False)
        self.set_row_zoom(target_row,redraw=False)
        self.redraw()
        self.view.setSceneRect(self.scene.sceneRect())
        self.view.horizontalScrollBar().setValue(0)
        self.view.verticalScrollBar().setValue(0)
        self._fit_view_locked=True
        self._follow_suspended=False
        self._follow_manual_offset=0.
        self.follow_cursor.setText("Seguir cursor")
        viewport.update()
        self.save_view_settings()

    def _tempo_events(self):
        result=[]
        for tr in self.tracks:
            result.extend((int(t),msg.tempo) for t,msg in tr["other"]
                          if msg.type=="set_tempo")
        return sorted(result) or [(0,500000)]

    def seconds_to_tick(self,seconds):
        if not self.midi:return 0
        last_tick=0
        tempo=500000
        remain=max(0,float(seconds))
        for t,micro in self._tempo_events():
            dt=max(0,t-last_tick)
            interval=mido.tick2second(dt,self.ticks_per_beat,tempo)
            if remain<interval:
                return last_tick+round(mido.second2tick(remain,self.ticks_per_beat,tempo))
            remain-=interval
            last_tick=t
            tempo=micro
        return last_tick+round(mido.second2tick(remain,self.ticks_per_beat,tempo))

    def tick_to_seconds(self,tick):
        last_tick=0
        tempo=500000
        seconds=0.
        for t,micro in self._tempo_events():
            t=min(t,tick)
            seconds+=mido.tick2second(max(0,t-last_tick),self.ticks_per_beat,tempo)
            last_tick=t
            tempo=micro
            if t>=tick:return seconds
        return seconds+mido.tick2second(max(0,tick-last_tick),self.ticks_per_beat,tempo)

    def seek_tick(self,tick):
        if not self.midi:return
        live=self._studio_live()
        if live is not None:
            self._live_seek_tick=max(0,round(tick))
            if live.running:live.seek_tick(min(self.last_tick(),self._live_seek_tick))
            # For a future bar, extend the scene without losing the cursor.
            if (self._live_seek_tick>self.last_tick() and self._playhead is not None
                    and self.tick_x(self._live_seek_tick)+self.view.viewport().width()/3
                         >self.scene.sceneRect().right()):
                self.redraw()
            self.update_playhead()
            return
        self._live_seek_tick=max(0,round(tick))
        elapsed_ms=round(self.tick_to_seconds(self._live_seek_tick)*1000)
        self.preview._set_clock(elapsed_ms)
        if self.preview._native_qt and self.preview._qt_active:
            self.preview.player.setPosition(elapsed_ms)
        if self.preview._prepared is None:
            # Con MIDI se renderiza primero con TiMidity; recordar la
            # posición solicitada para reproducir desde ahí tras render.
            self._pending_seek_ms=elapsed_ms
        elif self.preview._play_process is not None:
            self.preview._start_audio(elapsed_ms)
        self.update_playhead()

    def meter_position(self,tick):
        """Actual bar/beat coordinates; a signature change begins a new bar."""
        signatures={0:(4,4)}
        for track in self.tracks:
            for at,msg in track.get("other",()):
                if msg.type=="time_signature":
                    signatures[max(0,int(at))]=(max(1,msg.numerator),max(1,msg.denominator))
        target=max(0,int(tick));origin=0;number=1;num,den=signatures[0]
        for at,(n,d) in sorted(signatures.items()):
            if at==0:continue
            if at>target:break
            bar=max(1,round(self.ticks_per_beat*4*num/den))
            number+=(at-origin+bar-1)//bar
            origin=at;num,den=n,d
        bar=max(1,round(self.ticks_per_beat*4*num/den))
        unit=max(1,round(self.ticks_per_beat*4/den))
        offset=target-origin
        return number+offset//bar,1+(offset%bar)//unit,num,den

    def _update_transport_status(self,ms,duration,tick,playing):
        """Update labels/progress at ~12 Hz, not on each video refresh."""
        now=time.monotonic()
        if (playing==self._last_transport_playing and
                now-self._last_transport_ui_ms<.085):
            return
        self._last_transport_playing=playing
        self._last_transport_ui_ms=now
        self.position_label.setText(
            f"{int(ms//60000):02d}:{int(ms//1000%60):02d} / "
            f"{int(duration//60000):02d}:{int(duration//1000%60):02d}")
        if not self._scrubbing_time:
            with QSignalBlocker(self.timeline):
                self.timeline.setValue(round(max(0,min(
                    1,ms/max(1,duration)))*10000))
        bar,beat,_,_=self.meter_position(tick)
        self.bar_position.setText(f"{bar} : {beat}")
        # Play y Pausa son botones separados; Play nunca cambia a Pausa.
        if self.play_roll.text()!="▶ Reproducir":
            self.play_roll.setText("▶ Reproducir")
        self.pause_roll.setToolTip(
            "Pausar" if playing else "Reanudar si hay una pausa")

    def _set_visible_playhead(self,tick):
        """Move only a viewport-height graphics item, avoiding full-scene
        repaint invalidation on every position update."""
        if self._playhead is None:return None
        x=self.tick_x(tick)
        visible=self.view.mapToScene(
            self.view.viewport().rect()).boundingRect()
        self._playhead.setLine(
            x,max(0.,visible.top()-2.),
            x,min(self.scene.sceneRect().bottom(),visible.bottom()+2.))
        return x

    def update_playhead(self):
        if not self.midi or self._playhead is None:return
        studio=getattr(self,"_studio_tab",None)
        recorder=getattr(studio,"recorder",None) if studio else None
        if recorder is not None and recorder.phase=="record":
            tick=recorder._event_tick(time.monotonic())
            self._live_seek_tick=tick
            x=self._set_visible_playhead(tick)
            ms=round(max(0.,time.monotonic()-recorder._record_clock)*1000)
            self._update_transport_status(ms,max(ms,round(self.tick_to_seconds(
                self.last_tick())*1000)),tick,False)
            if x is not None:
                self._follow_playhead_smoothly(x)
            return
        live=self._studio_live()
        if live is not None:
            active=live.running
            # Natural end: leave the playhead at the final note, but do
            # NOT force the viewport to snap back. Stop is a separate,
            # explicit rewind command.
            if (not active and self._last_transport_playing
                    and not self._manual_stop):
                if self.loop_toggle.isChecked():
                    QTimer.singleShot(0,self.restart_loop)
                    self._last_transport_playing=False
                    return
                self._live_seek_tick=self.last_tick()
            tick=(live.position_tick() if active
                  else getattr(self,'_live_seek_tick',0))
            ms=(live.position_ms if active
                else round(self.tick_to_seconds(tick)*1000))
            duration=(live.engine.duration_ms if active
                      else round(self.tick_to_seconds(self.last_tick())*1000))
            x=self._set_visible_playhead(tick)
            playing=active and not live.engine.paused
            self._update_transport_status(ms,duration,tick,playing)
            if self._maybe_repeat_loop(tick,playing):
                return
            if (playing and self.follow_cursor.isChecked()
                    and self._follow_ready_after_navigation(x)):
                self._follow_playhead_smoothly(x)
            return
        if (self._pending_seek_ms is not None
                and self.preview._prepared is not None
                and self.preview._play_process is not None):
            target=self._pending_seek_ms
            self._pending_seek_ms=None
            self.preview._start_audio(target)
        ms=self.preview._position()
        tick=self.seconds_to_tick(ms/1000)
        x=self._set_visible_playhead(tick)
        duration=max(self.preview._duration_ms,
                     round(self.tick_to_seconds(self.last_tick())*1000))
        active=(self.preview._play_process is not None
                or self.preview._qt_active)
        playing=active and not self.preview._paused
        self._update_transport_status(ms,duration,tick,playing)
        if self._maybe_repeat_loop(tick,playing):
            return
        if (playing and self.follow_cursor.isChecked()
                and self._follow_ready_after_navigation(x)):
            self._follow_playhead_smoothly(x)

    def _follow_playhead_smoothly(self,scene_x):
        """Subpixel 60Hz scrolling while keeping the MIDI clock authoritative.

        Integer Qt scrollbars cannot represent the distance travelled in
        16 milliseconds at wide zoom. Paint the fractional remainder via
        QTransform so each frame progresses, not just every 2-3 frames.
        """
        view=self.view
        scrollbar=view.horizontalScrollBar()
        current=scrollbar.value()-view.transform().dx()
        anchor=self._follow_anchor_px()
        desired=float(scene_x)-anchor+self._follow_manual_offset
        desired=max(float(scrollbar.minimum()),min(
            float(scrollbar.maximum()),desired))
        pixel=view.mapFromScene(QPointF(float(scene_x),RULER+10)).x()
        if desired<=current and not (
                pixel<KEY_WIDTH+8 and desired<current):
            return
        integer=int(math.floor(desired))
        fraction=desired-integer
        self._auto_follow_scrolling=True
        try:
            if scrollbar.value()!=integer:
                scrollbar.setValue(integer)
            if abs(view.transform().dx()+fraction)>.001:
                view.setTransform(QTransform.fromTranslate(-fraction,0))
        finally:
            self._auto_follow_scrolling=False

    def save_current(self):
        if not self.midi or not self.current_path:return
        workspace=getattr(self,"workspace",None)
        project=getattr(workspace.main,"project_dir",None) if workspace else None
        if project is None:
            return self.save_as()
        try:
            from project_transaction import commit_edited_midi
            final=commit_edited_midi(self,project)
            self.file_label.setText(final.name)
            self.stats.setText("MIDI guardado: "+str(final))
            self.refresh_midi_list()
            if workspace.main.studio_home:
                workspace.main.studio_home.refresh(force=True)
            return final
        except (OSError,ValueError,TypeError) as error:
            QMessageBox.warning(self,"No se pudo guardar MIDI",str(error))
            return None

    def save_as(self):
        if not self.midi or not self.current_path:return
        from export_dialog import export_files
        workspace=getattr(self,"workspace",None)
        project=getattr(workspace.main,"project_dir",None) if workspace else None
        from task_staging import unique_dest
        # El editor guarda la exportación en temporales antes de permitir
        # elegir la ruta y el nombre final. No pisa el MIDI original.
        base=(Path(project)/"temporales"/"midi" if project
              else self.current_path.parent)
        base.mkdir(parents=True,exist_ok=True)
        intermediate=unique_dest(base,"piano_roll_exportado.mid")
        try:
            from piano_roll import export_file
            export_file(self.midi,self.tracks,intermediate)
            mido.MidiFile(str(intermediate))
            saved=export_files(self,[intermediate],project,"Guardar MIDI editado",
                               kind="piano_roll")
            if saved:
                if project:
                    # Conservar la edición exportada como MIDI de trabajo:
                    # el MIDI importado del usuario permanece intacto.
                    internal=base/"piano_roll_sesion.mid"
                    if intermediate.resolve()!=internal.resolve():
                        intermediate.replace(internal)
                    self.current_path=internal
                    self.preview.load(internal)
                self.dirty=False
                self.history.clear()
                self.future.clear()
        except (OSError,ValueError) as exc:
            QMessageBox.warning(self,"No se pudo guardar MIDI",str(exc))
        finally:
            intermediate.unlink(missing_ok=True)

    def save_file(self,path):
        if not self.midi:raise ValueError("No hay MIDI cargado")
        path=Path(path)
        workspace=getattr(self,"workspace",None)
        project=getattr(workspace.main,"project_dir",None) if workspace else None
        if project:
            from task_staging import inside
            if not (inside(path,Path(project)/"temporales"/"midi")
                    or inside(path,__import__("project_layout").module_dir(project,"midi"))
                    or inside(path,__import__("project_layout").module_dir(project,"piano_roll"))):
                raise ValueError("El MIDI editado debe guardarse dentro del proyecto activo")
        if self.current_path and path.resolve()==self.current_path:
            raise ValueError("No se permite sobrescribir el MIDI de origen")
        if path.exists():
            raise FileExistsError(path)
        path.parent.mkdir(parents=True,exist_ok=True)
        try:
            export_file(self.midi,self.tracks,path)
            # Comprobar que el resultado se puede volver a leer.
            mido.MidiFile(str(path))
        except Exception:
            path.unlink(missing_ok=True)
            raise
        self.dirty=False
        self.history.clear();self.future.clear()
        self.notesChanged.emit()
        from bibliotecas import register_result
        from task_staging import TEMP_ROOT
        from task_staging import inside
        if (TEMP_ROOT.resolve() not in path.resolve().parents and
                not (project and inside(path,Path(project)/"temporales"))):
            register_result("midi",path)
        self.preview.load(path)
        self.stats.setText(f"Guardado: {path.name} · edición no destructiva")
        return path

    def closeEvent(self,event):
        if not self.check_discard():
            event.ignore();return
        self.preview.cleanup()
        event.accept()
