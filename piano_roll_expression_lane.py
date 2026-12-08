"""Professional note expression lane for StemMIDI Studio.

One shared controller selection drives the graph inside EACH selected note
and in this enlarged editor. Draw and shape a preview; Apply commits genuine
MIDI messages. MIDI 1 channel safety is handled in piano_roll_note_curves.
"""
from __future__ import annotations
import math
from PySide6.QtCore import Qt, QPoint, QPointF, QRectF, QSignalBlocker
from PySide6.QtGui import QColor, QPen, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QWidget,QFrame,QHBoxLayout,QVBoxLayout,QLabel,QComboBox,QPushButton,
    QSlider,QCheckBox,QSizePolicy,QMessageBox,QMenu,QRubberBand,QButtonGroup)
from piano_roll_note_curves import (
    note_curve_points,apply_note_curve,delete_note_curves,MODE_INFO)

EDITOR_MODES=(
 ("Velocidad de la nota","velocity"),
 ("Modulación CC1","modulation"),
 ("Expresión CC11","expression"),
 ("Pitch bend / afinación","pitchbend"),
 ("Vibrato (Hz / centésimas)","vibrato"),
 ("Aftertouch por nota","pressure"),
 ("Sustain CC64","sustain"),
 ("Portamento CC65","portamento"),
 ("Tiempo portamento CC5","portatime"),
 ("Panorama CC10","pan"),
)
DEFAULTS={"velocity":96,"modulation":64,"expression":100,
          "pitchbend":64,"vibrato":64,"pressure":65,
          "sustain":0,"portamento":0,"portatime":40,"pan":64}
def actual_mode(mode):
    return "pitchbend" if mode=="vibrato" else mode

def note_indices(editor):
    return sorted(i for i in editor.selected_indices
                  if 0<=i<len(editor.current_notes))

class ControllerCanvas(QWidget):
    """Time-synchronized visual CC editor. Drags stage adjustable points."""
    def __init__(self,panel):
        super().__init__(panel)
        self.panel=panel
        self.setObjectName("pianoRollEventCanvas")
        self.setFixedHeight(75)
        self.setMouseTracking(True)
        self._drawing=False
        self._trace=[]
        self._track_trace=[]
        self._target=None
        self._press=None
        self._dragging_event=False
        self._marquee=None
        self._marquee_origin=None
        self._press_hit=None
        self._start_selected=set()
        self._drag_started_at=None
        self._preview_shift=(0,0)
        self._erasing=False
        self._erase_hits=set()
        self._erase_last=None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip(
          "Seleccionar: clic en un punto o arrastrar para marcar un tramo completo. "
          "Supr o Eliminar borran los eventos seleccionados, incluso tras volver "
          "a abrir el MIDI. Dibujar: crear/modificar una curva y Aplicar. "
          "Arrastra verticalmente para cambiar valores, en horizontal para "
          "seleccionar un tramo, Alt+arrastrar para mover eventos en el tiempo. "
          "Ctrl/Mayús: añadir a la selección.")

    def _origin(self):
        view=self.panel.editor.view.viewport()
        return self.mapFromGlobal(view.mapToGlobal(QPoint(0,0))).x()

    def _x(self,tick):
        editor=self.panel.editor
        return self._origin()+editor.view.mapFromScene(
            QPointF(editor.tick_x(tick),35)).x()

    def _y(self,value):
        return self.height()-9-max(0.,min(127.,value))/127*max(1.,self.height()-21)

    def _value(self,y):
        return round(max(0.,min(127.,(self.height()-9-y)
                       *127/max(1,self.height()-21))))

    def _tick(self,pixel_x):
        editor=self.panel.editor
        x0=self._x(0)
        return max(0,round((float(pixel_x)-x0)
                          *max(1,editor.ticks_per_beat)/max(.000001,editor.beat_px)))

    def _track_gesture(self,pixel):
        tick=self._tick(pixel.x())
        val=self._value(pixel.y())
        if not self._track_trace or self._track_trace[-1]!=(tick,val):
            self._track_trace.append((tick,val))
            self.panel.stage_track_points(self._track_trace)

    def _active(self):
        editor=self.panel.editor
        indices=note_indices(editor)
        if not indices:return None
        chosen=editor.selected_index if editor.selected_index in indices else indices[0]
        return editor.current_notes[chosen],chosen

    def _point(self,pixel):
        anchor=self._active()
        if anchor is None:return None
        note,_=anchor
        x0=self._x(note["start"])
        x1=self._x(note["end"])
        u=max(0.,min(1.,(pixel.x()-x0)/max(1.,x1-x0)))
        return (u,self._value(pixel.y()))

    @staticmethod
    def merge(base,gesture):
        if not gesture:return list(base)
        lo=min(x for x,_ in gesture)
        hi=max(x for x,_ in gesture)
        if hi-lo<.01:
            # A click can move one existing controller point, or add one.
            x,v=gesture[-1]
            near=[(abs(ax-x),i) for i,(ax,_) in enumerate(base)]
            if near and min(near)[0]<=.045:
                base=[p for i,p in enumerate(base) if i!=min(near)[1]]
            return sorted(base+[(x,v)])
        return sorted([(x,v) for x,v in base if not lo<=x<=hi]
                       +list(gesture))

    def paintEvent(self,event):
        e=self.panel.editor
        painter=QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing,True)
        painter.fillRect(self.rect(),QColor("#081b30"))
        start=self._origin()+106 # piano keyboard gutter
        painter.fillRect(QRectF(0,0,max(0,start),self.height()),QColor("#0a2942"))
        painter.setPen(QColor("#c0ddeb"))
        # Left gutter intentionally contains interactive edit controls.
        painter.setPen(QPen(QColor("#397da2"),1))
        painter.drawLine(QPointF(start,0),QPointF(start,self.height()))
        if not e.tracks or not e.midi:
            painter.end();return
        painter.setClipRect(QRectF(max(0,start),0,
                                    max(0,self.width()-start),self.height()))
        for level in (0,32,64,96,127):
            y=self._y(level)
            painter.setPen(QPen(QColor("#284158"),.8))
            painter.drawLine(QPointF(max(0,start),y),
                             QPointF(self.width(),y))
        # Vertical beat/bar grid matches the main piano roll.
        tpb=max(1,int(e.ticks_per_beat))
        from piano_roll import RULER
        x_left=e.view.mapToScene(QPoint(
            max(0,int(start-self._origin())),int(RULER+3))).x()
        x_right=e.view.mapToScene(QPoint(
            max(0,int(self.width()-self._origin())),int(RULER+3))).x()
        first=max(0,int(e.x_to_tick(x_left)//tpb)-1)
        last=min(first+500,max(first+1,int(e.x_to_tick(x_right)//tpb)+2))
        step=max(1,int(e.grid_beat_step(max(1,last-first),minimum_px=55)))
        for beat in range((first//step)*step,last+1,step):
            xx=self._x(beat*tpb)
            if xx<start or xx>self.width():continue
            painter.setPen(QPen(
                QColor("#355a75" if beat%4==0 else "#253e52"),
                1.1 if beat%4==0 else .6))
            painter.drawLine(QPointF(xx,0),QPointF(xx,self.height()))
        indices=note_indices(e)
        mode=actual_mode(self.panel.mode.currentData())
        if mode=="velocity":
            # Restore the real overview from R42: every note is visible as a
            # stem, selected notes highlighted, no selection prerequisite.
            selected=set(indices)
            notes=e.current_notes
            for index,n in enumerate(notes):
                x=self._x(n["start"])
                if x<start-6 or x>self.width()+6:
                    continue
                value=n["velocity"]
                if index in selected and self.panel.pending_points is not None:
                    value=round(self.panel.pending_points[-1][1])
                y=self._y(value)
                color=QColor("#ffe187" if index in selected else "#64dbc9")
                painter.setPen(QPen(color,3 if index in selected else 2.1))
                painter.drawLine(QPointF(x,self._y(0)),QPointF(x,y))
                painter.setPen(Qt.NoPen)
                painter.setBrush(color)
                painter.drawEllipse(QPointF(x,y),
                    4.0 if index in selected else 2.4,
                    4.0 if index in selected else 2.4)
            painter.end();return
        # Show saved controller events across the timeline even without a
        # selected note. Selection then overlays editable note-local curves.
        if e.tracks and 0<=e.track_index<len(e.tracks):
            cc={"modulation":1,"expression":11,"pan":10,
                "sustain":64,"portamento":65,"portatime":5}.get(mode)
            events=[]
            for tick,msg in e.tracks[e.track_index].get("other",()):
                if not self.panel.event_in_note_scope(tick,msg):
                    continue
                if mode=="pitchbend" and msg.type=="pitchwheel":
                    val=round((msg.pitch+8192)*127/16383)
                elif mode=="pressure" and msg.type in ("polytouch","aftertouch"):
                    val=msg.value
                elif cc is not None and msg.type=="control_change" and msg.control==cc:
                    val=msg.value
                else:continue
                events.append((tick,val,msg))
            events.sort(key=lambda pair:pair[0])
            prev=None
            painter.setPen(QPen(QColor("#579db3"),1.3))
            for tick,val,msg in events:
                x=self._x(tick)
                y=self._y(val)
                if self._event_key(tick,msg) in self.panel.selected_events:
                    shift_tick,shift_value=self._preview_shift
                    x=self._x(max(0,int(tick)+shift_tick))
                    y=self._y(max(0,min(127,val+shift_value)))
                if x<start-10:
                    prev=(start,y);continue
                if x>self.width()+10:break
                if prev is not None:
                    painter.drawLine(QPointF(prev[0],prev[1]),QPointF(x,y))
                key=self._event_key(tick,msg)
                chosen=key in self.panel.selected_events
                if chosen and self.panel.preview_value is not None:
                    y=self._y(self.panel.preview_value)
                if chosen:
                    painter.setPen(QPen(QColor("#ffd77b"),2.4))
                    painter.setBrush(QColor("#ffd77b"))
                    painter.drawEllipse(QPointF(x,y),4.5,4.5)
                    painter.setBrush(Qt.NoBrush)
                    painter.setPen(QPen(QColor("#579db3"),1.3))
                else:
                    painter.drawEllipse(QPointF(x,y),2.1,2.1)
                prev=(x,y)
        # A true independent MIDI automation lane: draft points draw even
        # when no note is selected. Apply commits raw CC/pitchwheel events.
        preview=self.panel.track_pending_points
        if preview:
            path=QPainterPath()
            for index,(tick,value) in enumerate(preview):
                x=self._x(tick)
                y=self._y(value)
                if index==0:path.moveTo(x,y)
                else:path.lineTo(x,y)
            painter.setPen(QPen(QColor("#ffdc7a"),2.2,Qt.SolidLine))
            painter.drawPath(path)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#ffdc7a"))
            for tick,value in preview[::max(1,len(preview)//100)]:
                painter.drawEllipse(QPointF(self._x(tick),self._y(value)),2.5,2.5)
        if not indices:
            painter.end();return
        # Render only visible selected notes, without flooding on massive MIDI.
        for index in indices[:128]:
            note=e.current_notes[index]
            x0=self._x(note["start"])
            x1=self._x(note["end"])
            if x1<start or x0>self.width():continue
            y0=7
            painter.fillRect(QRectF(max(x0,start),y0,
                           max(1,min(x1,self.width())-max(x0,start)),
                           self.height()-y0-6),QColor(16,71,87,35))
            if self.panel.pending_points is not None:
                points=self.panel.pending_points
            else:
                points=note_curve_points(e,index,mode)
            if not points:
                value=DEFAULTS.get(self.panel.mode.currentData(),64)
                points=[(0.,value),(1.,value)]
            path=QPainterPath()
            for k,(u,value) in enumerate(points):
                x=x0+max(0.,min(1.,u))*(x1-x0)
                y=self._y(value)
                if k==0:path.moveTo(x,y)
                else:path.lineTo(x,y)
            color=QColor("#ffcc79" if index==e.selected_index else "#5ce6d8")
            painter.setPen(QPen(color,2 if index==e.selected_index else 1.5))
            painter.drawPath(path)
            if index==e.selected_index:
                painter.setBrush(color)
                for u,value in points[::max(1,len(points)//64)]:
                    painter.drawEllipse(QPointF(x0+u*(x1-x0),self._y(value)),
                                        2.4,2.4)
        painter.end()

    def _gesture(self,pixel):
        point=self._point(pixel)
        if point is None:return
        if not self._trace or (abs(self._trace[-1][0]-point[0])>.002
                or abs(self._trace[-1][1]-point[1])>=1):
            self._trace.append(point)
            base=self.panel._gesture_base
            self.panel.show_pending(self.merge(base,self._trace))

    @staticmethod
    def _event_key(tick,msg):
        return (int(tick),str(msg.type),
                int(getattr(msg,"channel",-1)),
                int(getattr(msg,"control",-1)),
                int(getattr(msg,"note",-1)),
                int(getattr(msg,"value",getattr(msg,"pitch",0))))

    def _candidate_events(self):
        """Only events from the selected MIDI and active internal track."""
        e=self.panel.editor
        if not e.tracks:return []
        mode=actual_mode(self.panel.mode.currentData())
        cc={"modulation":1,"expression":11,"pan":10,
            "sustain":64,"portamento":65,"portatime":5}.get(mode)
        result=[]
        if mode=="velocity":
            for i,n in enumerate(e.current_notes):
                result.append(("note",i,
                    self._x(n["start"]),self._y(n["velocity"]),None))
            return result
        for tick,msg in e.tracks[e.track_index].get("other",()):
            if not self.panel.event_in_note_scope(tick,msg):
                continue
            if mode=="pitchbend" and msg.type=="pitchwheel":
                v=round((msg.pitch+8192)*127/16383)
            elif mode=="pressure" and msg.type in ("polytouch","aftertouch"):
                v=msg.value
            elif cc is not None and msg.type=="control_change" and msg.control==cc:
                v=msg.value
            else:continue
            result.append(("event",self._event_key(tick,msg),
                           self._x(tick),self._y(v),msg))
        return result

    def _hit(self,pos):
        """Mouse-friendly handles for dense or zoomed-out MIDI automation."""
        near=[]
        for kind,key,x,y,msg in self._candidate_events():
            dx=abs(float(pos.x())-x)
            dy=abs(float(pos.y())-y)
            if kind=="note":
                if dx<=11 and y-5<=pos.y()<=self._y(0)+5:
                    near.append((dx*1.4+dy*.14,kind,key))
            elif dx<=10 and dy<=11:
                near.append((dx+dy*.65,kind,key))
        return min(near)[1:] if near else None

    def _select_hit(self,kind,key,additive=False):
        e=self.panel.editor
        if kind=="note":
            e.select_note(int(key),additive=additive)
            self.panel.selected_events.clear()
        else:
            if not additive:self.panel.selected_events.clear()
            if key in self.panel.selected_events and additive:
                self.panel.selected_events.remove(key)
            else:self.panel.selected_events.add(key)
            # Keep the note(s) selected above. The event selection is
            # independent: editing the lane must NEVER deselect notes.
        self.update()

    def _rect_select(self,rect,additive):
        """Select every event in the time span, whatever its pitch-bend Y.

        Dense aftertouch/pitch-bend events can be dozens of samples per pixel.
        Selecting by X interval avoids pixel-perfect selection entirely.
        """
        e=self.panel.editor
        left,right=sorted((rect.left(),rect.right()))
        hits={(kind,key) for kind,key,x,y,msg in self._candidate_events()
              if left<=x<=right}
        mode=self.panel.mode.currentData()
        if mode=="velocity":
            selected={int(key) for kind,key in hits if kind=="note"}
            if additive:selected|=self._start_selected
            e.selected_indices=selected
            e.selected_index=min(selected) if selected else None
            e._paint_selection()
            e.update_selected()
            self.panel._selection_status(len(selected))
        else:
            picked={key for kind,key in hits if kind=="event"}
            self.panel.selected_events=(self._start_selected|picked
                               if additive else picked)
            self.panel._selection_status(len(self.panel.selected_events))
        self.update()

    def _start_span_selection(self,pt,hit,additive):
        self._press=pt
        self._press_hit=hit
        self._target=None
        self._drawing=False
        self._dragging_event=False
        self._marquee_origin=pt
        self._start_selected=(set(self.panel.editor.selected_indices)
            if self.panel.mode.currentData()=="velocity"
            else set(self.panel.selected_events))
        self._marquee=QRubberBand(QRubberBand.Rectangle,self)
        self._marquee.setGeometry(pt.x(),0,1,self.height())
        # Keep band hidden on simple click; a real time-range drag reveals it.

    def _erase_hover(self,pos,previous=None):
        if self.panel.mode.currentData()=="velocity":return
        p1=pos.x() if previous is None else previous.x()
        left,right=sorted((p1,pos.x()))
        hit=self._hit(pos)
        if hit and hit[0]=="event":self._erase_hits.add(hit[1])
        # A brush stroke covers the time span; it should not require
        # pixel-perfect alignment with every densely packed controller dot.
        if right-left>=3:
            self._erase_hits.update(key for kind,key,x,y,msg in
                self._candidate_events() if kind=="event" and left<=x<=right)
        self.update()

    def mousePressEvent(self,event):
        if event.button()!=Qt.LeftButton:
            return super().mousePressEvent(event)
        self.setFocus(Qt.MouseFocusReason)
        pos=event.position().toPoint()
        if pos.x()<self._origin()+106:
            event.accept();return
        additive=bool(event.modifiers()&(Qt.ControlModifier|Qt.ShiftModifier))
        self._press=pos
        self._dragging_event=False
        self._preview_shift=(0,0)
        self._drag_started_at=None
        if self.panel.canvas_tool=="erase":
            self._erasing=True
            self._erase_hits=set()
            self._erase_last=pos
            self._erase_hover(pos)
            event.accept();return
        if self.panel.canvas_tool=="select":
            hit=self._hit(pos)
            if hit is None:
                self._start_span_selection(pos,None,additive)
            else:
                kind,key=hit
                existing=(key in (self.panel.editor.selected_indices
                         if kind=="note" else self.panel.selected_events))
                # Group moves keep the current multiselection intact.
                if additive or not existing:
                    self._select_hit(kind,key,additive)
                self._press_hit=hit
                self._drag_started_at=pos
                self.panel._selection_status()
            event.accept();return
        if self.panel.mode.currentData()=="velocity":
            # Velocity belongs to note_on and can be dragged in Select mode;
            # it is never an independently removable MIDI controller.
            self.panel.status.setText(
                "Velocidad: usa Seleccionar para mover la barra de la nota.")
            event.accept();return
        self._target=None
        self._drawing=True
        self._track_trace=[]
        self._trace=[]
        if self.panel.canvas_scope=="note":
            if self._active() is None:
                self._drawing=False
                self.panel.status.setText(
                    "Selecciona una o varias notas arriba, o elige eventos de pista.")
            else:
                self.panel._gesture_base=self.panel.source_points()
                self._gesture(event.position())
        else:
            self._track_gesture(event.position())
        event.accept()

    def mouseMoveEvent(self,event):
        pt=event.position().toPoint()
        if not event.buttons()&Qt.LeftButton:
            return super().mouseMoveEvent(event)
        if self._erasing:
            self._erase_hover(pt,self._erase_last)
            self._erase_last=pt
            event.accept();return
        if self._drag_started_at is not None and self._press_hit is not None:
            dx_pixels=pt.x()-self._drag_started_at.x()
            dy_pixels=pt.y()-self._drag_started_at.y()
            # A horizontal sweep selects a WHOLE time range of dense MIDI
            # events, even when starting exactly on an existing point.
            # Vertical/diagonal drag edits a point; Alt+drag moves its time.
            if (not event.modifiers()&Qt.AltModifier
                    and abs(dx_pixels)>14
                    and abs(dx_pixels)>2.0*max(4,abs(dy_pixels))):
                origin=self._drag_started_at
                self._drag_started_at=None
                self._preview_shift=(0,0)
                self._start_span_selection(origin,None,bool(
                    event.modifiers()&(Qt.ControlModifier|Qt.ShiftModifier)))
                self._marquee.setGeometry(min(pt.x(),origin.x()),0,
                                          abs(pt.x()-origin.x()),self.height())
                self._marquee.show()
                event.accept();return
            dx_tick=self._tick(pt.x())-self._tick(self._drag_started_at.x())
            dv=self._value(pt.y())-self._value(self._drag_started_at.y())
            if abs(pt.x()-self._drag_started_at.x())>3 or abs(
                    pt.y()-self._drag_started_at.y())>3:
                self._dragging_event=True
                self._preview_shift=(dx_tick,dv)
                self.update()
            event.accept();return
        if self._marquee is not None and self._marquee_origin is not None:
            left=min(self._marquee_origin.x(),pt.x())
            width=abs(self._marquee_origin.x()-pt.x())
            if width>3:
                self._marquee.setGeometry(left,0,max(1,width),self.height())
                self._marquee.show()
            event.accept();return
        if self._drawing:
            if self.panel.canvas_scope=="note":self._gesture(event.position())
            else:self._track_gesture(event.position())
            event.accept();return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if event.button()!=Qt.LeftButton:
            return super().mouseReleaseEvent(event)
        pos=event.position().toPoint()
        if self._erasing:
            self._erase_hover(pos,self._erase_last)
            keys=set(self._erase_hits)
            self._erasing=False
            self._erase_hits.clear()
            self._erase_last=None
            if not self.panel.delete_event_keys(keys):
                self.panel.status.setText("Borrador: apunta a eventos de la curva")
            event.accept();return
        if self._drag_started_at is not None and self._press_hit is not None:
            kind,key=self._press_hit
            if self._dragging_event:
                dx_tick=self._tick(pos.x())-self._tick(self._drag_started_at.x())
                delta=self._value(pos.y())-self._value(self._drag_started_at.y())
                if kind=="event":
                    self.panel.move_selected_events(dx_tick,delta)
                else:
                    self.panel.move_selected_velocities(delta)
            self._drag_started_at=None
            self._press_hit=None
            self._press=None
            self._dragging_event=False
            self._preview_shift=(0,0)
            self.update()
            event.accept();return
        if self._marquee is not None:
            origin=self._marquee_origin
            self._marquee.hide()
            self._marquee.deleteLater()
            self._marquee=None
            self._marquee_origin=None
            self._press_hit=None
            self._press=None
            additive=bool(event.modifiers()&(Qt.ControlModifier|Qt.ShiftModifier))
            if abs(pos.x()-origin.x())>4:
                self._rect_select(QRectF(min(pos.x(),origin.x()),0,
                                  abs(pos.x()-origin.x()),self.height()),additive)
            elif not additive:
                self.panel.selected_events.clear()
                self.panel._selection_status(0)
            event.accept();return
        if self._drawing:
            if self.panel.canvas_scope=="note":self._gesture(event.position())
            else:self._track_gesture(event.position())
            self._drawing=False
            self._trace=[]
            self._track_trace=[]
            # A pencil gesture is a real edit, not a drawing disconnected
            # from the music. It persists instantly; Undo can revert it.
            if self.panel.apply_selected():
                self.panel._pen_committed=True
                self.panel.status.setText(
                    "Eventos aplicados · Deshacer disponible")
            event.accept();return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Delete,Qt.Key_Backspace):
            self.panel.delete_selected_events()
            event.accept();return
        if event.matches(__import__("PySide6.QtGui",
                      fromlist=["QKeySequence"]).QKeySequence.Undo):
            self.panel.editor.undo()
            event.accept();return
        super().keyPressEvent(event)

    def contextMenuEvent(self,event):
        menu=QMenu(self)
        menu.addAction("Seleccionar eventos en toda la pista",
                       self.panel.select_all_events)
        menu.addAction("Borrar puntos seleccionados",
                       self.panel.delete_selected_events)
        menu.addAction("Borrar toda la automatización del controlador…",
                       self.panel.clear_controller_track)
        menu.addAction("Deshacer",self.panel.editor.undo)
        menu.exec(self.mapToGlobal(event.pos()))

class ExpressionEditor(QFrame):
    def __init__(self,editor,parent=None):
        super().__init__(parent)
        self.editor=editor
        editor.professional_expression_editor=self
        self.pending_points=None
        self.track_pending_points=None
        self.preview_value=None
        self.selected_events=set()
        self.canvas_tool="select"
        self.canvas_scope="track"
        self._pen_committed=False
        self.drag_event_preview=None
        self._gesture_base=[]
        self._updating=False
        self._canvas_height=75
        self.setObjectName("pianoRollExpressionEditor")
        self.setStyleSheet("""
            QFrame#pianoRollExpressionEditor{
                background:#081d35;border:1px solid #276385;border-radius:4px;}
            QFrame#pianoRollExpressionEditor QLabel{
                color:#c4e2ed;font-size:10px;border:none;}
            QFrame#pianoRollExpressionEditor QPushButton{
                padding:1px 5px;min-height:21px;font-size:10px;}
            QFrame#pianoRollExpressionEditor QPushButton:checked{
                background:#31c5bc;color:#03243c;border:1px solid #b2f7ec;
                font-weight:bold;}
            QFrame#pianoRollExpressionEditor QComboBox{
                color:#edfaff;background:#0c3853;border:1px solid #307daa;
                min-height:22px;}
            QFrame#pianoRollExpressionEditor QSlider::groove:horizontal{
                background:#244e6d;height:5px;border-radius:3px;}
            QFrame#pianoRollExpressionEditor QSlider::sub-page:horizontal{
                background:#2cb6ad;border-radius:3px;}
            QFrame#pianoRollExpressionEditor QSlider::handle:horizontal{
                background:#c4ffff;width:11px;margin:-5px 0;
                border:1px solid #418eae;border-radius:6px;}
        """)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(5,3,5,3)
        layout.setSpacing(3)

        # ORIGINAL TOP ROW: Events, mode, Fantasmas, status and Properties.
        # Do not move these controls to the right or add separate rows.
        row=QHBoxLayout()
        row.setSpacing(5)
        title=QLabel("EVENTOS MIDI",self)
        title.setFixedWidth(67)
        row.addWidget(title,0)
        self.mode=QComboBox(self)
        self.mode.setObjectName("pianoRollControllerType")
        for label,key in EDITOR_MODES:
            self.mode.addItem(label,key)
        self.mode.setMinimumWidth(117)
        self.mode.setMaximumWidth(160)
        self.mode.setToolTip("Seleccionar controlador MIDI para edición independiente")
        self.mode.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        row.addWidget(self.mode,0)
        self.ghosts=QCheckBox("Fantasmas",self)
        self.ghosts.setObjectName("pianoRollGhostNotesToggle")
        self.ghosts.setChecked(False)
        editor.show_ghost_notes=False
        self.ghosts.setToolTip("Mostrar las otras pistas como notas fantasma")
        self.ghosts.toggled.connect(self._toggle_ghost_notes)
        row.addWidget(self.ghosts,0)
        self.tool_group=QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.select_events=QPushButton("Seleccionar",self)
        self.select_events.setObjectName("pianoRollEventsSelectTool")
        self.select_events.setCheckable(True)
        self.select_events.setChecked(True)
        self.select_events.setToolTip(
            "Clic: seleccionar eventos. Arrastra horizontalmente para "
            "seleccionar un tramo, verticalmente sobre un punto para "
            "modificarlo; Alt+arrastrar mueve eventos en el tiempo. "
            "Ctrl/Mayús permite selección múltiple.")
        self.draw_events=QPushButton("Dibujar",self)
        self.draw_events.setObjectName("pianoRollEventsDrawTool")
        self.draw_events.setCheckable(True)
        self.draw_events.setToolTip(
            "Dibujar una curva nueva en notas seleccionadas; pulsa Aplicar.")
        self.tool_group.addButton(self.select_events)
        self.tool_group.addButton(self.draw_events)
        self.draw_events.setToolTip(
            "Dibuja automatización directamente con el ratón. Al soltar "
            "se guardan los eventos MIDI (Deshacer disponible), nunca se "
            "borran notas. Seleccionando notas solo afecta a esas notas.")
        self.select_events.clicked.connect(lambda:self._change_canvas_tool("select"))
        self.draw_events.clicked.connect(lambda:self._change_canvas_tool("draw"))
        row.addWidget(self.select_events,0)
        row.addWidget(self.draw_events,0)
        self.delete_events_button=QPushButton("Eliminar",self)
        self.delete_events_button.setObjectName("pianoRollEventsDelete")
        self.delete_events_button.setToolTip(
            "Borrar los eventos seleccionados. Tras guardar y reabrir, "
            "puedes volver a seleccionarlos y eliminarlos.")
        self.delete_events_button.setCheckable(True)
        self.tool_group.addButton(self.delete_events_button)
        self.delete_events_button.setToolTip(
            "Si hay eventos seleccionados, los elimina. Si no, activa "
            "el borrador de ratón: clic o arrastra sobre la curva MIDI.")
        self.delete_events_button.clicked.connect(self._delete_or_erase)
        row.addWidget(self.delete_events_button,0)
        self.edit_events_button=QPushButton("Editar ▾",self)
        self.edit_events_button.setObjectName("pianoRollEventEditTools")
        edit_menu=QMenu(self.edit_events_button)
        self.edit_events_button.setMenu(edit_menu)
        edit_menu.addAction("Aplicar deslizante a puntos seleccionados",
                            lambda:self.apply_selected(force=True))
        scope_menu=edit_menu.addMenu("Destino del dibujo")
        scope_menu.addAction("Eventos de pista (independientes de notas)",
                             lambda:self._change_canvas_scope("track"))
        self.note_drawing_action=scope_menu.addAction(
            "Curva expresiva dentro de notas seleccionadas",
            lambda:self._change_canvas_scope("note"))
        edit_menu.addAction("Reducir amplitud al 75 %",
                            lambda:self.scale_curve(.75))
        edit_menu.addAction("Aumentar amplitud al 125 %",
                            lambda:self.scale_curve(1.25))
        edit_menu.addAction("Suavizar eventos seleccionados",self.smooth)
        edit_menu.addAction("Invertir valores",self.invert_selected_events)
        edit_menu.addAction("Subir 10 unidades",
                            lambda:self.offset_selected_events(10))
        edit_menu.addAction("Bajar 10 unidades",
                            lambda:self.offset_selected_events(-10))
        edit_menu.addSeparator()
        edit_menu.addAction("Seleccionar todos los eventos",
                            self.select_all_events)
        edit_menu.addAction("Eliminar eventos seleccionados",
                            self.delete_selected_events)
        row.addWidget(self.edit_events_button,0)
        self.status=QLabel("Selecciona notas para editar expresión",self)
        self.status.setMinimumWidth(60)
        self.status.setMaximumWidth(180)
        self.status.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
        self.status.setToolTip("Dibuja la curva y pulsa Aplicar para guardar")
        self.edit_selected=QPushButton("Propiedades de nota(s)…",self)
        self.edit_selected.setObjectName("pianoRollEditNoteProperties")
        self.edit_selected.setMaximumWidth(140)
        self.edit_selected.setToolTip("Propiedades de una o varias notas con deslizantes")
        from piano_roll_note_properties import show_note_properties
        self.edit_selected.clicked.connect(
            lambda:show_note_properties(editor,self))
        row.addStretch(1)
        self.status.setText("0 seleccionados")
        self.status.setMaximumWidth(105)
        self.status.show()
        layout.addLayout(row)

        # ORIGINAL SECOND ROW, in the same order as the old screen:
        # vibrato controls / parameter slider, Apply, Duration, curve menu.
        # Numeric boxes are replaced IN PLACE with compact sliders.
        secondary=QHBoxLayout()
        secondary.setContentsMargins(0,0,0,0)
        secondary.setSpacing(5)
        self.value_container=QFrame(self)
        value_row=QHBoxLayout(self.value_container)
        value_row.setContentsMargins(0,0,0,0)
        value_row.setSpacing(3)
        self.value_label=QLabel("Valor · 96/127",self)
        self.value_label.setMinimumWidth(76)
        self.value_label.setMaximumWidth(105)
        value_row.addWidget(self.value_label,0)
        self.value=QSlider(Qt.Horizontal,self)
        self.value.setObjectName("pianoRollExpressionValueSlider")
        self.value.setRange(0,127)
        self.value.setValue(96)
        self.value.setMinimumWidth(66)
        self.value.setMaximumWidth(152)
        self.value.setToolTip("Ajuste del parámetro elegido: 0 a 127. "
              "En pitch bend, 64 = afinación neutra.")
        self.value.valueChanged.connect(self._value_changed)
        value_row.addWidget(self.value,1)
        self.value_container.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        self.value_container.setMinimumWidth(146)
        self.value_container.setMaximumWidth(220)
        secondary.addWidget(self.value_container,0)

        self.vibrato_frame=QFrame(self)
        vib=QVBoxLayout(self.vibrato_frame)
        vib.setContentsMargins(0,0,0,0)
        vib.setSpacing(0)
        frequency_row=QHBoxLayout()
        frequency_row.setSpacing(2)
        depth_row=QHBoxLayout()
        depth_row.setSpacing(2)
        self.vibrato_label=QLabel("Hz",self)
        self.vibrato_label.setToolTip("Velocidad del vibrato: 0,5–12 Hz")
        frequency_row.addWidget(self.vibrato_label)
        self.rate=QSlider(Qt.Horizontal,self)
        self.rate.setObjectName("pianoRollVibratoRateHz")
        self.rate.setRange(5,120)
        self.rate.setValue(50)
        self.rate.setMinimumWidth(48)
        self.rate.setMaximumWidth(95)
        self.rate.valueChanged.connect(self._vibrato_changed)
        self.rate.setToolTip("Frecuencia de vibrato: 0,5 a 12 Hz")
        frequency_row.addWidget(self.rate,1)
        self.rate_readout=QLabel("5,0 Hz",self)
        self.rate_readout.setFixedWidth(45)
        frequency_row.addWidget(self.rate_readout)
        self.depth_label=QLabel("¢",self)
        self.depth_label.setToolTip("Profundidad en cents; 100 = 1 semitono")
        depth_row.addWidget(self.depth_label)
        self.depth=QSlider(Qt.Horizontal,self)
        self.depth.setObjectName("pianoRollVibratoCents")
        self.depth.setRange(0,180)
        self.depth.setValue(35)
        self.depth.setMinimumWidth(48)
        self.depth.setMaximumWidth(95)
        self.depth.valueChanged.connect(self._vibrato_changed)
        self.depth.setToolTip("Profundidad del vibrato: 0 a 180 cents")
        depth_row.addWidget(self.depth,1)
        self.depth_readout=QLabel("35¢",self)
        self.depth_readout.setFixedWidth(33)
        depth_row.addWidget(self.depth_readout)
        for lbl in (self.vibrato_label,self.rate_readout,
                    self.depth_label,self.depth_readout):
            lbl.setFixedHeight(13)
        self.rate.setFixedHeight(13)
        self.depth.setFixedHeight(13)
        vib.addLayout(frequency_row)
        vib.addLayout(depth_row)
        self.vibrato_frame.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        secondary.addWidget(self.vibrato_frame,0)

        self.vibrato=QPushButton("Aplicar",self)
        self.vibrato.setObjectName("pianoRollApplySelectedController")
        self.vibrato.setMaximumWidth(72)
        self.vibrato.setToolTip(
            "Aplicar a eventos seleccionados, notas seleccionadas o, "
            "si no hay selección, a toda la pista activa")
        self.vibrato.clicked.connect(self.apply_selected)
        secondary.addWidget(self.vibrato,0)
        self.apply=self.vibrato

        self.duration_label=QLabel("Duración",self)
        self.duration_label.setToolTip(
           "Duración de cada nota seleccionada; se mide en ticks MIDI, "
           "NO en BPM. 480 ticks es una negra si el MIDI usa 480 ticks/negra.")
        secondary.addWidget(self.duration_label,0)
        self.duration=QSlider(Qt.Horizontal,self)
        self.duration.setObjectName("pianoRollNoteLengthTicks")
        self.duration.setRange(1,2048)
        self.duration.setValue(4)
        self.duration.setMinimumWidth(64)
        self.duration.setMaximumWidth(99)
        self.duration.setToolTip("Arrastra para establecer la duración "
           "de la nota en ticks MIDI. La cifra aparece al lado.")
        self.duration.valueChanged.connect(self._duration_changed)
        secondary.addWidget(self.duration,0)
        self.duration_readout=QLabel("480 ticks",self)
        self.duration_readout.setMinimumWidth(60)
        self.duration_readout.setMaximumWidth(75)
        secondary.addWidget(self.duration_readout,0)
        secondary.addWidget(self.status,0)
        self.apply_duration=QPushButton("Duración",self)
        self.apply_duration.setObjectName("pianoRollApplyDuration")
        self.apply_duration.setToolTip(
            "Aplicar la duración en ticks a las notas seleccionadas")
        self.apply_duration.setMaximumWidth(73)
        self.apply_duration.clicked.connect(self.apply_length)
        # This button moves into the controller canvas left gutter.
        # Keep exactly the same handler, don't create a duplicate.
        

        # Same position between Duration and Properties, but only ONE menu.
        self.reduce_curve=QPushButton("− Curva",self)
        self.amplify_curve=QPushButton("+ Curva",self)
        self.smooth_curve=QPushButton("Suavizar",self)
        self.delete_curve=QPushButton("Borrar",self)
        self.zoom_out=QPushButton("− Zoom",self)
        self.zoom_in=QPushButton("+ Zoom",self)
        self.curve_menu=QPushButton("Curvas ▾",self)
        self.curve_menu.setObjectName("pianoRollCurveToolsMenu")
        menu=QMenu(self.curve_menu)
        self.curve_menu.setMenu(menu)
        for label,button,func in (
            ("Reducir amplitud",self.reduce_curve,lambda:self.scale_curve(.75)),
            ("Aumentar amplitud",self.amplify_curve,lambda:self.scale_curve(1.25)),
            ("Suavizar",self.smooth_curve,self.smooth),
            ("Borrar curva seleccionada",self.delete_curve,self.erase_curve),
            ("Ampliar gráfica",self.zoom_in,lambda:self.zoom_canvas(40)),
            ("Reducir gráfica",self.zoom_out,lambda:self.zoom_canvas(-40)),
        ):
            button.clicked.connect(func)
            button.hide()
            menu.addAction(label,button.click)
        menu.addSeparator()
        menu.addAction("Seleccionar todos los eventos de esta pista",
                       self.select_all_events)
        menu.addAction("Borrar toda la automatización elegida…",
                       self.clear_controller_track)
        self.curve_menu.setMaximumWidth(80)
        # Curves menu moves to the existing graph's unused left gutter.
        
        secondary.addStretch(1)
        layout.addLayout(secondary)

        # ORIGINAL CANVAS: full-width, aligned horizontally with the roll,
        # and showing velocities BEFORE any note is selected.
        self.canvas=ControllerCanvas(self)
        self.canvas.setFixedHeight(91)
        # The former empty "Curva MIDI" gutter becomes a compact
        # vertical stack, without extra rows or unrelated controls.
        self.canvas_controls=QFrame(self.canvas)
        self.canvas_controls.setObjectName("pianoRollCanvasLeftActions")
        self.canvas_controls.setStyleSheet(
            "QFrame#pianoRollCanvasLeftActions{background:#0a2942;border:0;}"
            "QPushButton{background:#14567b;color:#effaff;"
            "border:1px solid #4295ba;border-radius:3px;"
            "font-size:10px;min-height:21px;padding:0 2px;}")
        buttons=QVBoxLayout(self.canvas_controls)
        buttons.setContentsMargins(2,3,2,3)
        buttons.setSpacing(3)
        self.edit_selected.setText("Propiedades")
        self.apply_duration.setText("Duración")
        self.curve_menu.setText("Curvas ▾")
        for btn in (self.edit_selected,self.apply_duration,self.curve_menu):
            btn.setParent(self.canvas_controls)
            btn.setMinimumWidth(90)
            btn.setMaximumWidth(96)
            buttons.addWidget(btn)
        self.canvas_controls.setGeometry(0,0,101,89)
        self.canvas_controls.raise_()
        layout.addWidget(self.canvas)
        self._canvas_height=91
        self.setMinimumHeight(156)
        self.setMaximumHeight(203)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        editor.notesChanged.connect(self.refresh)
        editor.scene.selectionChanged.connect(self.sync_selection)
        editor.midiOpened.connect(self._midi_switched)
        editor.view.horizontalScrollBar().valueChanged.connect(self.canvas.update)
        editor.view.verticalScrollBar().valueChanged.connect(self.canvas.update)
        editor.zoom.valueChanged.connect(self.canvas.update)
        editor.zoom_vertical.valueChanged.connect(self.canvas.update)
        self._mode_changed()
        self.sync_selection()

    def _delete_or_erase(self,*_):
        if self.selected_events:
            result=self.delete_selected_events()
            self.select_events.setChecked(True)
            self._change_canvas_tool("select")
            return result
        self._change_canvas_tool("erase")
        self.delete_events_button.setChecked(True)
        self.status.setText("Borrador: clic o arrastra en los eventos MIDI")
        return True

    def delete_event_keys(self,keys):
        """Batch erase many controller events with a single Undo step."""
        keys=set(keys)
        track=self._selected_track()
        if not keys or track is None or self.mode.currentData()=="velocity":
            return False
        original=list(track["other"])
        remaining=[(t,msg) for t,msg in original
                   if self.canvas._event_key(t,msg) not in keys]
        if len(remaining)==len(original):return False
        self.editor.snapshot()
        track["other"]=remaining
        self.selected_events.clear()
        self.clear_pending()
        self.editor.redraw()
        self.status.setText(
            f"{len(original)-len(remaining)} eventos eliminados · notas intactas")
        return True

    def _change_canvas_tool(self,tool):
        self.canvas_tool=tool
        if tool=="select":
            self.clear_pending()
            self.canvas.setCursor(Qt.ArrowCursor)
        elif tool=="erase":
            self.canvas.setCursor(Qt.ForbiddenCursor)
        else:
            self.canvas.setCursor(Qt.CrossCursor)
        self.canvas.update()

    def _change_canvas_scope(self,scope):
        self.canvas_scope=scope
        self.draw_events.setChecked(True)
        self._change_canvas_tool("draw")
        self.status.setText(
            "Dibujo dentro de notas seleccionadas"
            if scope=="note" else "Dibujo libre de eventos MIDI de pista")

    def _selection_status(self,count=None):
        if count is None:
            count=(len(self.editor.selected_indices)
                   if self.mode.currentData()=="velocity"
                   else len(self.selected_events))
        label=("notas" if self.mode.currentData()=="velocity" else "eventos")
        self.status.setText(f"{count} {label}")
        self.canvas.update()

    def _selected(self):
        return note_indices(self.editor)

    def _anchor(self):
        indices=self._selected()
        if not indices:return None
        e=self.editor
        key=e.selected_index if e.selected_index in indices else indices[0]
        return key,e.current_notes[key]

    def _mode_changed(self,*_):
        mode=self.mode.currentData()
        self._pen_committed=False
        self.pending_points=None
        self.track_pending_points=None
        self.preview_value=None
        self.selected_events.clear()
        self.editor._draft_curve_points=None
        curve_mode=actual_mode(mode)
        self.editor._draft_curve_mode=curve_mode
        self.editor.note_curve_mode=curve_mode
        self.vibrato_frame.setVisible(mode=="vibrato")
        self.value_container.setVisible(mode!="vibrato")
        self.update_readouts()
        top=getattr(self.editor,"_professional_tempo_controller",None)
        if top is not None:
            i=top.curve_choice.findData(curve_mode)
            if i>=0 and top.curve_choice.currentIndex()!=i:
                with QSignalBlocker(top.curve_choice):
                    top.curve_choice.setCurrentIndex(i)
        self.canvas.update()
        self._selection_status(0)
        self.editor.view.viewport().update()

    def select_mode_from_top(self,mode):
        i=self.mode.findData(mode)
        if i>=0 and i!=self.mode.currentIndex():
            self.mode.setCurrentIndex(i)
        else:
            self.editor.note_curve_mode=actual_mode(mode)
            self.editor.view.viewport().update()

    def source_points(self):
        if self.pending_points is not None:
            return list(self.pending_points)
        anchor=self._anchor()
        mode=self.mode.currentData()
        if anchor is not None:
            points=note_curve_points(self.editor,anchor[0],actual_mode(mode))
            if points:return list(points)
        value=DEFAULTS.get(mode,64)
        return [(0.,value),(1.,value)]

    def show_pending(self,points):
        self.pending_points=sorted(
            (max(0.,min(1.,float(x))),max(0.,min(127.,float(y))))
            for x,y in points)
        self.editor._draft_curve_mode=actual_mode(self.mode.currentData())
        self.editor._draft_curve_points=list(self.pending_points)
        self.canvas.update()
        self.editor.view.viewport().update()

    def clear_pending(self,*,restore_values=False):
        self.pending_points=None
        self.track_pending_points=None
        self.preview_value=None
        self.editor._draft_curve_points=None
        self.canvas.update()
        self.editor.view.viewport().update()
        if restore_values:self.sync_selection()

    def undo_staged(self):
        if self.pending_points is None and self.track_pending_points is None:
            return False
        self.clear_pending(restore_values=True)
        self.status.setText("Cambio provisional cancelado")
        return True

    def _audition_selected_controller(self,value):
        """Real-time MIDI CC audition when Play is running, no note deletion."""
        live=self.editor._studio_live()
        if live is None or not live.running:return False
        notes=self._selected()
        if notes:
            targets={(self.editor.current_notes[i]["channel"],
                      self.editor.current_notes[i]["pitch"])
                     for i in notes}
        elif self.selected_events:
            targets={(key[2],None) for key in self.selected_events}
        else:
            track=self._selected_track()
            targets={(int(track["notes"][0]["channel"]),None)
                     } if track and track["notes"] else set()
        mode=actual_mode(self.mode.currentData())
        if mode=="velocity":return False
        for channel,pitch in targets:
            live.audition_controller(mode,value,[channel],
                note_pitch=pitch if mode=="pressure" else None)
        return bool(targets)

    def _value_changed(self,value):
        mode=self.mode.currentData()
        self.update_readouts()
        if self._updating or mode=="vibrato":return
        self._audition_selected_controller(value)
        self._pen_committed=False
        if self.selected_events:
            self.preview_value=value
            self.status.setText(
                f"{len(self.selected_events)} eventos · valor {value}/127 · Aplicar")
            self.canvas.update()
        elif self.track_pending_points is not None:
            self.track_pending_points=[(tick,value)
                                       for tick,_ in self.track_pending_points]
            self.status.setText("Curva ajustada · Aplicar guarda eventos MIDI")
            self.canvas.update()
        elif self._selected():
            self.show_pending([(0.,value),(1.,value)])
        else:
            self.status.setText("Pulsa Aplicar para toda la pista activa")

    def _vibrato_changed(self,*_):
        self.update_readouts()
        if self._updating or self.mode.currentData()!="vibrato":return
        self._pen_committed=False
        if self.track_pending_points is not None and self.track_pending_points:
            start,end=self.track_pending_points[0][0],self.track_pending_points[-1][0]
            self.track_pending_points=self.vibrato_wave(start,end)
            self.canvas.update()
            self.status.setText("Vibrato ajustado · Aplicar para guardar")
            return
        if self.selected_events:
            ticks=[key[0] for key in self.selected_events]
            self.track_pending_points=self.vibrato_wave(min(ticks),max(ticks))
            self.canvas.update()
            self.status.setText("Vibrato calculado sobre el tramo seleccionado")
            return
        anchor=self._anchor()
        if anchor is None:
            self.status.setText(
                "Vibrato: dibuja el intervalo o selecciona eventos; después Aplicar")
            return
        note=anchor[1]
        tpb=max(1,self.editor.ticks_per_beat)
        bpm=max(20.,self.editor.current_bpm())
        seconds=(note["end"]-note["start"])*60/(tpb*bpm)
        rate=self.rate.value()/10.
        cents=self.depth.value()
        samples=[]
        for i in range(129):
            u=i/128
            raw=64+(cents/200.)*63*math.sin(2*math.pi*rate*seconds*u)
            samples.append((u,max(0.,min(127.,raw))))
        self.show_pending(samples)

    def _duration_changed(self,*_):
        self.update_readouts()

    def ticks_for_duration(self):
        return max(1,self.duration.value()*max(1,self.editor.quant_ticks))

    def update_readouts(self):
        mode=self.mode.currentData()
        value=self.value.value()
        unit="velocidad" if mode=="velocity" else "centro 64" if mode in ("pitchbend","vibrato") else "0–127"
        self.value_label.setText(f"Valor · {value}/127")
        self.rate_readout.setText(
            f"{self.rate.value()/10:.1f} Hz".replace(".",","))
        self.depth_readout.setText(
            f"{self.depth.value()}¢")
        tpb=max(1,self.editor.ticks_per_beat)
        ticks=self.ticks_for_duration()
        self.duration_readout.setText(
            f"{ticks} ticks")
        self.duration_readout.setToolTip(
            f"El archivo MIDI usa {tpb} ticks por negra. "
            "Duración = tiempo que permanece pulsada cada nota; "
            "no es el tempo (BPM).")

    def sync_selection(self):
        anchor=self._anchor()
        if anchor is None:
            self._selection_status()
            self.canvas.update()
            return
        self._updating=True
        try:
            note=anchor[1]
            ticks=max(1,int(note["end"])-int(note["start"]))
            step=max(1,self.editor.quant_ticks)
            wanted=max(1,round(ticks/step))
            if wanted>self.duration.maximum():
                self.duration.setMaximum(min(500000,wanted+16))
            with QSignalBlocker(self.duration):
                self.duration.setValue(wanted)
            mode=self.mode.currentData()
            pts=note_curve_points(self.editor,anchor[0],actual_mode(mode))
            if mode=="velocity":
                v=int(note["velocity"])
            elif pts:v=round(pts[0][1])
            else:v=DEFAULTS.get(mode,64)
            with QSignalBlocker(self.value):
                self.value.setValue(v)
        finally:
            self._updating=False
        self.update_readouts()
        self.canvas.update()
        self.editor.view.viewport().update()

    def _midi_switched(self,*_):
        self._pen_committed=False
        # Selection/gesture pointers from a previous MIDI must never
        # apply to the newly opened file.
        self.selected_events.clear()
        self.clear_pending()
        self.canvas._target=None
        self.canvas._drawing=False
        if self.canvas._marquee is not None:
            self.canvas._marquee.hide()
            self.canvas._marquee.deleteLater()
            self.canvas._marquee=None
        self.canvas.update()
        self._selection_status(0)
        self.sync_selection()

    def refresh(self):
        # Undo/Redo rebuilds QGraphicsScene and restores MIDI event values.
        # A selection key contains the OLD value/time; rebind its identity to
        # the restored event, so Delete/Drag still work after Undo.
        if self.selected_events and self.editor.tracks:
            candidates=[key for kind,key,x,y,msg in
                        self.canvas._candidate_events() if kind=="event"]
            kept=set(self.selected_events)&set(candidates)
            unmatched=self.selected_events-kept
            used=set(kept)
            for old in unmatched:
                nearest=sorted((
                    (abs(key[0]-old[0])*0.01+
                     abs(key[5]-old[5])*0.1,key)
                    for key in candidates
                    if key not in used and key[1:5]==old[1:5]),
                    key=lambda e:e[0])
                if nearest:
                    new=nearest[0][1]
                    kept.add(new);used.add(new)
            self.selected_events=kept
        self.sync_selection()

    def _toggle_ghost_notes(self,show):
        self.editor.show_ghost_notes=bool(show)
        self.editor.view.viewport().update()

    def apply_selected(self,force=False):
        editor=self.editor
        mode=self.mode.currentData()
        if (not force and self._pen_committed
                and self.pending_points is None
                and self.track_pending_points is None
                and (self.selected_events or self._selected())):
            self.status.setText(
                "El dibujo ya está aplicado. Para retocarlo, arrastra los "
                "puntos o mueve el deslizador Valor y pulsa Aplicar.")
            return False
        if mode!="velocity" and self.track_pending_points is not None:
            return self.apply_track_points()
        if mode!="velocity" and self.selected_events:
            return self.change_selected_events(self.value.value())
        selected=self._selected()
        if not selected:
            return self.apply_to_whole_track()
        try:
            if mode=="vibrato":
                from piano_roll_note_properties import edit_notes
                changed=edit_notes(editor,selected,{
                    "vibrato_rate":self.rate.value()/10.,
                    "vibrato_depth":self.depth.value()})
                label=f"Vibrato {self.rate.value()/10:.1f} Hz"
            elif mode=="velocity":
                from piano_roll_note_properties import edit_notes
                value=round(self.pending_points[-1][1]) if self.pending_points else self.value.value()
                changed=edit_notes(editor,selected,{"velocity":max(1,int(value))})
                label=f"Velocidad {value}"
            else:
                points=self.pending_points if self.pending_points is not None else [
                    (0.,self.value.value()),(1.,self.value.value())]
                changed=apply_note_curve(editor,selected,actual_mode(mode),points)
                label=self.mode.currentText()
        except (ValueError,TypeError,RuntimeError) as exc:
            self.status.setText(str(exc))
            QMessageBox.warning(self,"Edición de controlador MIDI",str(exc))
            return False
        self.clear_pending()
        self.status.setText(f"{label}: aplicado a {changed} nota(s). "
                            "Deshacer disponible")
        return bool(changed)

    def apply_to_whole_track(self):
        """Apply the chosen MIDI parameter to the ACTIVE TRACK without
        requiring a note/event selection. Other tracks remain untouched.
        A single CC at the beginning is the correct way to set one
        persistent parameter; old CCs of the same kind are replaced.
        """
        import mido
        e=self.editor
        track=self._selected_track()
        mode=self.mode.currentData()
        if track is None or not track.get("notes"):
            self.status.setText("El rollo no contiene notas: graba o dibuja alguna")
            return False
        channels=sorted({int(n["channel"]) for n in track["notes"]})
        if mode=="velocity":
            value=max(1,int(self.value.value()))
            if all(n["velocity"]==value for n in track["notes"]):
                self.status.setText("La velocidad ya tiene ese valor")
                return False
            e.snapshot()
            for note in track["notes"]:note["velocity"]=value
            e.redraw()
            self.status.setText(f"Velocidad {value} aplicada a toda la pista")
            return True
        first=min(int(n["start"]) for n in track["notes"])
        last=max(int(n["end"]) for n in track["notes"])
        kind=actual_mode(mode)
        value=int(self.value.value())
        # Note on/note off messages live in track['notes'], never touched.
        removed=[(tick,msg) for tick,msg in track["other"]
                 if self._is_selected_mode_message(msg) and
                 getattr(msg,"channel",-1) in channels]
        pending=[]
        for ch in channels:
            if mode=="vibrato":
                for tick,level in self.vibrato_wave(first,last):
                    if tick>last:continue
                    pending.append((tick,self._new_value_message("pitchbend",ch,level)))
                pending.append((last+1,self._new_value_message("pitchbend",ch,64)))
            else:
                pending.append((first,self._new_value_message(kind,ch,value)))
                # Pedal and portamento should never remain stuck beyond a
                # recorded song. Restore release / pitch center at the end.
                if mode in ("sustain","portamento") and value>=64:
                    pending.append((last+1,self._new_value_message(kind,ch,0)))
                if kind=="pitchbend":
                    pending.append((last+1,self._new_value_message(kind,ch,64)))
        proposed=sorted(
            [(tick,msg) for tick,msg in track["other"]
             if (tick,msg) not in removed]+pending,
            key=lambda item:item[0])
        if proposed==track["other"]:
            self.status.setText("Ya está aplicado ese valor")
            return False
        e.snapshot()
        track["other"]=proposed
        self.selected_events.clear()
        self.clear_pending()
        self._pen_committed=False
        e.redraw()
        self.status.setText(
            f"{self.mode.currentText()}: aplicado a {len(channels)} canal(es) "
            "de la pista. Deshacer disponible")
        return True

    def apply_vibrato(self):
        i=self.mode.findData("vibrato")
        self.mode.setCurrentIndex(i)
        return self.apply_selected()

    def apply_length(self):
        editor=self.editor
        selected=self._selected()
        if not selected:
            self.status.setText("Selecciona notas para cambiar su duración")
            from PySide6.QtWidgets import QToolTip
            from PySide6.QtGui import QCursor
            QToolTip.showText(QCursor.pos(),
                "Selecciona primero una nota arriba o su barra de velocidad abajo.",
                self.apply_duration)
            return False
        ticks=self.ticks_for_duration()
        if all(editor.current_notes[i]["end"]-editor.current_notes[i]["start"]==ticks
               for i in selected):
            self.status.setText("Duración sin cambios")
            return False
        editor.snapshot()
        for i in selected:
            n=editor.current_notes[i]
            n["end"]=n["start"]+ticks
        editor.redraw()
        self.status.setText(f"Duración {ticks} ticks aplicada a "
                            f"{len(selected)} nota(s)")
        return True

    def erase_curve(self):
        if self.selected_events and self.mode.currentData()!="velocity":
            return self.delete_selected_events()
        selected=self._selected()
        if not selected:
            self.status.setText("Selecciona notas para borrar su curva")
            return False
        mode=self.mode.currentData()
        if mode=="velocity":
            self.status.setText("La velocidad forma parte de la nota: "
                                "usa Valor o Propiedades; no puede borrarse")
            return False
        try:
            removed=delete_note_curves(
                self.editor,selected,actual_mode(mode))
        except ValueError as exc:
            self.status.setText(str(exc))
            QMessageBox.warning(self,"No se puede borrar la curva",str(exc))
            return False
        self.clear_pending()
        self.status.setText(f"Borrados {removed} eventos MIDI de {mode}")
        return bool(removed)

    def scale_curve(self,factor):
        if self.selected_events:
            mode=actual_mode(self.mode.currentData())
            center=64 if mode in ("pitchbend","pan") else 127 if mode=="expression" else 0
            return self.transform_events(lambda value:
                center+(value-center)*factor)
        if not self._selected():
            self.status.setText("Selecciona una nota para cambiar la curva")
            return
        mode=self.mode.currentData()
        points=self.source_points()
        middle=64 if mode in ("pitchbend","vibrato","pan") else (
            127 if mode=="expression" else 0)
        adjusted=[(x,max(0.,min(127.,middle+(y-middle)*factor)))
                  for x,y in points]
        self.show_pending(adjusted)
        self.status.setText(
            f"Amplitud {round(factor*100)} % · pulsa Aplicar para guardar")

    def smooth(self):
        if self.selected_events:
            return self.smooth_selected_events()
        if not self._selected():
            self.status.setText("Selecciona una nota para suavizar su curva")
            return
        points=self.source_points()
        if len(points)<3:
            self.status.setText("La curva tiene menos de 3 puntos")
            return
        smooth=[points[0]]
        for i in range(1,len(points)-1):
            smooth.append((points[i][0],(
                points[i-1][1]+2*points[i][1]+points[i+1][1])/4.))
        smooth.append(points[-1])
        self.show_pending(smooth)
        self.status.setText("Curva suavizada · pulsa Aplicar")

    def zoom_canvas(self,delta):
        self._canvas_height=max(70,min(240,self._canvas_height+delta))
        self.canvas.setFixedHeight(self._canvas_height)
        self.setMaximumHeight(520)
        self.updateGeometry()
        self.status.setText(
            f"Zoom gráfico: altura {self._canvas_height} px. "
            "Los eventos MIDI no cambian.")


    def _selected_track(self):
        e=self.editor
        return e.tracks[e.track_index] if e.tracks else None

    def delete_selected_events(self):
        """Remove ONLY selected controller messages, never musical notes."""
        track=self._selected_track()
        if track is None:return False
        if self.mode.currentData()=="velocity":
            self.status.setText(
                "La velocidad pertenece a la nota. Modifícala con el ratón "
                "o el control Valor; Eliminar nunca borra notas.")
            return False
        keys=set(self.selected_events)
        if not keys:
            self.status.setText(
                "Selecciona uno o varios eventos abajo; después Eliminar.")
            return False
        original=track["other"]
        new=[(tick,msg) for tick,msg in original
             if self.canvas._event_key(tick,msg) not in keys]
        if len(new)==len(original):
            self.status.setText("Los eventos seleccionados ya no existen.")
            self.selected_events.clear()
            return False
        self.editor.snapshot()
        track["other"]=new
        self.selected_events.clear()
        self.clear_pending()
        self.editor.redraw()
        self.status.setText(
            f"{len(original)-len(new)} eventos eliminados · notas intactas")
        return True

    def change_selected_events(self,value):
        """Vertical drag of selected MIDI events; Undo restores all at once."""
        track=self._selected_track()
        if track is None or not self.selected_events:return False
        value=max(0,min(127,round(value)))
        eligible=[(tick,msg) for tick,msg in track["other"]
                  if self.canvas._event_key(tick,msg) in self.selected_events]
        if not eligible:return False
        self.editor.snapshot()
        rewritten=[]
        for tick,msg in track["other"]:
            if self.canvas._event_key(tick,msg) in self.selected_events:
                if msg.type=="pitchwheel":
                    new=msg.copy(pitch=max(-8192,min(8191,
                                     round(value*16383/127)-8192)))
                else:new=msg.copy(value=value)
                rewritten.append((tick,new))
            else:rewritten.append((tick,msg))
        track["other"]=rewritten
        signatures={(tick,msg.type,getattr(msg,"channel",-1),
                     getattr(msg,"control",-1),getattr(msg,"note",-1))
                    for tick,msg in eligible}
        self.selected_events={
            self.canvas._event_key(tick,msg)
            for tick,msg in rewritten
            if (tick,msg.type,getattr(msg,"channel",-1),
                getattr(msg,"control",-1),
                getattr(msg,"note",-1)) in signatures}
        self.clear_pending()
        self.editor.redraw()
        self.status.setText(f"Controladores ajustados a {value}/127 · Deshacer")
        return True

    def event_in_note_scope(self,tick,msg):
        """Unselected notes never constrain free controller inspection."""
        notes=self._selected()
        if not notes:return True
        for index in notes:
            n=self.editor.current_notes[index]
            if (int(n["start"])<=int(tick)<int(n["end"])
                    and int(n["channel"])==getattr(msg,"channel",-1)):
                if msg.type=="polytouch" and msg.note!=int(n["pitch"]):
                    continue
                return True
        return False

    def move_selected_events(self,delta_tick,delta_value):
        """Shift time and value with ONE mouse drag, undoable and note-safe."""
        track=self._selected_track()
        if track is None or not self.selected_events:return False
        if not delta_tick and not delta_value:return False
        selected=set(self.selected_events)
        changed=[]
        proposed=[]
        for tick,msg in track["other"]:
            if self.canvas._event_key(tick,msg) not in selected:
                proposed.append((tick,msg));continue
            new_tick=max(0,int(tick)+int(delta_tick))
            if self._selected():
                belonging=[self.editor.current_notes[i] for i in self._selected()
                    if (int(self.editor.current_notes[i]["start"])<=tick
                        <int(self.editor.current_notes[i]["end"])
                        and int(self.editor.current_notes[i]["channel"])==
                            getattr(msg,"channel",-1))]
                if belonging:
                    n=belonging[0]
                    new_tick=max(int(n["start"]),
                            min(new_tick,int(n["end"])-1))
            value=max(0,min(127,self._event_value(msg)+int(delta_value)))
            if msg.type=="pitchwheel":
                copy_msg=msg.copy(pitch=max(-8192,min(8191,
                                  round(value*16383/127)-8192)))
            elif msg.type=="control_change" and msg.control in (64,65):
                copy_msg=msg.copy(value=127 if value>=64 else 0)
            else:
                copy_msg=msg.copy(value=value)
            changed.append((new_tick,copy_msg))
            proposed.append((new_tick,copy_msg))
        if proposed==track["other"]:return False
        # Do not mutate note_on/note_off at all: the change affects only
        # existing controller messages (including their timestamps).
        self.editor.snapshot()
        track["other"]=sorted(proposed,key=lambda item:item[0])
        self.selected_events={self.canvas._event_key(t,m) for t,m in changed}
        self.clear_pending()
        self.editor.redraw()
        self._selection_status()
        return True

    def move_selected_velocities(self,delta):
        notes=self._selected()
        if not notes or not delta:return False
        updates={i:max(1,min(127,int(self.editor.current_notes[i]["velocity"])
                                      +int(delta))) for i in notes}
        if all(self.editor.current_notes[i]["velocity"]==v
               for i,v in updates.items()):return False
        self.editor.snapshot()
        for i,v in updates.items():self.editor.current_notes[i]["velocity"]=v
        self.editor.redraw()
        self.status.setText("Velocidad ajustada · notas conservadas")
        return True

    def select_all_events(self):
        track=self._selected_track()
        if track is None:return False
        e=self.editor
        if self.mode.currentData()=="velocity":
            e.selected_indices=set(range(len(e.current_notes)))
            e.selected_index=min(e.selected_indices) if e.selected_indices else None
            e._paint_selection()
            self._selection_status()
            return bool(e.selected_indices)
        self.selected_events={
            key for kind,key,x,y,msg in self.canvas._candidate_events()
            if kind=="event"}
        self._selection_status()
        return bool(self.selected_events)

    def _event_value(self,msg):
        if msg.type=="pitchwheel":
            return max(0,min(127,round((msg.pitch+8192)*127/16383)))
        return int(msg.value)

    def _new_value_message(self,mode,channel,value,note_pitch=None):
        import mido
        mode=actual_mode(mode)
        value=max(0,min(127,round(value)))
        if mode=="pitchbend":
            return mido.Message("pitchwheel",channel=channel,
                pitch=max(-8192,min(8191,round(value*16383/127)-8192)),time=0)
        if mode=="pressure":
            if note_pitch is not None:
                return mido.Message("polytouch",channel=channel,
                                    note=int(note_pitch),value=value,time=0)
            return mido.Message("aftertouch",channel=channel,value=value,time=0)
        control={"modulation":1,"expression":11,"pan":10,
                 "sustain":64,"portamento":65,"portatime":5}[mode]
        if mode in ("sustain","portamento"):
            value=127 if value>=64 else 0
        return mido.Message("control_change",channel=channel,
                            control=control,value=value,time=0)

    def _track_channel(self):
        e=self.editor
        selected=self._selected()
        if selected:return int(e.current_notes[selected[0]]["channel"])
        track=self._selected_track()
        if track is None:return 0
        if track.get("notes"):
            return int(track["notes"][0]["channel"])
        return int(next(iter(track.get("channels") or [0])))

    def _is_selected_mode_message(self,msg,channel=None):
        mode=actual_mode(self.mode.currentData())
        if channel is not None and getattr(msg,"channel",None)!=channel:
            return False
        if mode=="pitchbend":return msg.type=="pitchwheel"
        if mode=="pressure":return msg.type in ("aftertouch","polytouch")
        control={"modulation":1,"expression":11,"pan":10,"sustain":64,
                 "portamento":65,"portatime":5}.get(mode)
        return msg.type=="control_change" and msg.control==control

    def stage_track_points(self,points):
        if not points:return
        # Keep the last brush position at each tick; input belongs to
        # MIDI time, not to a note-local fraction of one MIDI note.
        by_tick={int(tick):max(0,min(127,float(value)))
                 for tick,value in points}
        self.track_pending_points=sorted(by_tick.items())
        self.pending_points=None
        self.editor._draft_curve_points=None
        self.canvas.update()

    def vibrato_wave(self,start,end):
        start=max(0,int(start));end=max(start+1,int(end))
        rate=self.rate.value()/10.
        depth=self.depth.value()
        tpb=max(1,self.editor.ticks_per_beat)
        bpm=max(20.,self.editor.current_bpm())
        span=end-start
        count=max(2,min(1024,math.ceil(span/max(1,tpb//24))))
        result=[]
        for i in range(count+1):
            tick=start+round(span*i/count)
            seconds=(tick-start)*60/(tpb*bpm)
            value=64+(depth/200.)*63*math.sin(2*math.pi*rate*seconds)
            result.append((tick,max(0,min(127,value))))
        return result

    def apply_track_points(self):
        """Commit events for selected note(s); MIDI notes are never changed."""
        pending=self.track_pending_points
        track=self._selected_track()
        mode=actual_mode(self.mode.currentData())
        if not pending or track is None or mode=="velocity":return False
        ordered=sorted({int(t):float(v) for t,v in pending}.items())
        if not ordered:return False
        if self.mode.currentData()=="vibrato" and len(ordered)>1:
            ordered=self.vibrato_wave(ordered[0][0],ordered[-1][0])
        lo,hi=ordered[0][0],ordered[-1][0]
        step=max(1,int(self.editor.ticks_per_beat)//32,
                 math.ceil(max(0,hi-lo)/8191))
        ticks=list(range(lo,hi+1,step))
        if not ticks or ticks[-1]!=hi:ticks.append(hi)
        ticks=sorted(set(ticks)|{t for t,v in ordered})
        xs=[t for t,v in ordered]
        def interpolated(tick):
            import bisect
            k=bisect.bisect_left(xs,tick)
            if k==0:return ordered[0][1]
            if k>=len(ordered):return ordered[-1][1]
            x0,y0=ordered[k-1];x1,y1=ordered[k]
            return y0+(y1-y0)*(tick-x0)/max(1,x1-x0)
        selected=[
            self.editor.current_notes[i] for i in self._selected()]
        base_channel=self._track_channel()
        def targets(tick):
            if not selected:
                return [(base_channel,None)]
            result=set()
            for note in selected:
                if int(note["start"])<=tick<int(note["end"]):
                    channel=int(note["channel"])
                    pitch=int(note["pitch"]) if mode=="pressure" else None
                    result.add((channel,pitch))
            return sorted(result)
        added=[]
        for tick in ticks:
            value=interpolated(tick)
            for channel,pitch in targets(tick):
                added.append((tick,self._new_value_message(
                    mode,channel,value,note_pitch=pitch)))
        if not added:
            self.status.setText(
                "No hay eventos dentro de las notas seleccionadas.")
            return False
        # Replace only matching CC/pitch-bend/polytouch in the selected notes
        # (or at the drawn times on the active track without note selection).
        def replaced(tick,msg):
            if not lo<=tick<=hi or not self._is_selected_mode_message(msg):
                return False
            if not selected:
                return getattr(msg,"channel",None)==base_channel
            for note in selected:
                if (int(note["start"])<=tick<int(note["end"])
                    and getattr(msg,"channel",None)==int(note["channel"])
                    and (msg.type!="polytouch"
                         or msg.note==int(note["pitch"]))):
                    return True
            return False
        original=list(track["other"])
        remaining=[(tick,msg) for tick,msg in original
                   if not replaced(tick,msg)]
        combined=sorted(remaining+added,key=lambda item:item[0])
        if combined==original:
            self.status.setText("Curva sin cambios")
            return False
        self.editor.snapshot()
        track["other"]=combined
        self.selected_events={self.canvas._event_key(tick,msg)
                              for tick,msg in added}
        self.clear_pending()
        self.editor.redraw()
        self._selection_status(len(self.selected_events))
        self.status.setText(
            f"{len(added)} eventos MIDI editados · notas intactas")
        return True

    def transform_events(self,transform):
        track=self._selected_track()
        if track is None or not self.selected_events:return False
        original=list(track["other"])
        proposed=[]
        changed=[]
        for tick,msg in original:
            if self.canvas._event_key(tick,msg) in self.selected_events:
                next_value=max(0,min(127,round(transform(self._event_value(msg)))))
                if msg.type=="pitchwheel":
                    change=msg.copy(pitch=max(-8192,min(8191,
                                      round(next_value*16383/127)-8192)))
                elif msg.type=="control_change" and msg.control in (64,65):
                    change=msg.copy(value=127 if next_value>=64 else 0)
                else:change=msg.copy(value=next_value)
                proposed.append((tick,change))
                changed.append((tick,change))
            else:
                proposed.append((tick,msg))
        if proposed==original:return False
        self.editor.snapshot()
        track["other"]=proposed
        self.selected_events={self.canvas._event_key(tick,msg)
                              for tick,msg in changed}
        self.clear_pending()
        self.editor.redraw()
        self._selection_status()
        return True

    def invert_selected_events(self):
        return self.transform_events(lambda val:127-val)

    def offset_selected_events(self,offset):
        return self.transform_events(lambda val:val+offset)

    def smooth_selected_events(self):
        track=self._selected_track()
        if track is None or not self.selected_events:return False
        selected=sorted(((t,msg) for t,msg in track["other"]
            if self.canvas._event_key(t,msg) in self.selected_events),
            key=lambda item:item[0])
        if len(selected)<3:return False
        values=[self._event_value(msg) for _,msg in selected]
        smoothing={self.canvas._event_key(t,msg):
                   (values[i-1]+2*values[i]+values[i+1])/4.
                   for i,(t,msg) in enumerate(selected)
                   if 0<i<len(selected)-1}
        return self.transform_events(lambda val:val) if not smoothing else (
            self._smooth_with_values(smoothing))

    def _smooth_with_values(self,mapping):
        track=self._selected_track()
        original=list(track["other"])
        revised=[];selected=[]
        for tick,msg in original:
            key=self.canvas._event_key(tick,msg)
            if key in mapping:
                value=max(0,min(127,round(mapping[key])))
                if msg.type=="pitchwheel":
                    replacement=msg.copy(pitch=max(-8192,min(8191,
                                      round(value*16383/127)-8192)))
                elif msg.type=="control_change" and msg.control in (64,65):
                    replacement=msg.copy(value=127 if value>=64 else 0)
                else:replacement=msg.copy(value=value)
                revised.append((tick,replacement))
                selected.append((tick,replacement))
            else:revised.append((tick,msg))
        if revised==original:return False
        self.editor.snapshot()
        track["other"]=revised
        self.selected_events={self.canvas._event_key(t,msg) for t,msg in selected}
        self.clear_pending()
        self.editor.redraw()
        self._selection_status()
        return True

    def clear_controller_track(self,*,confirm=True):
        """Remove every event for the selected controller IN CURRENT TRACK.

        This remains possible after reopening a saved MIDI, when the old
        edit history no longer exists. Never removes notes, other tracks,
        or unrelated controller messages.
        """
        mode=actual_mode(self.mode.currentData())
        track=self._selected_track()
        if track is None or mode=="velocity":
            self.status.setText("Elige pitch bend, vibrato, CC o aftertouch")
            return False
        from piano_roll_note_curves import _is_mode_message
        # For note-specific polytouch we also support channel pressure.
        cc={"modulation":1,"expression":11,"pan":10,"sustain":64,
            "portamento":65,"portatime":5}.get(mode)
        def matching(tick,msg):
            if not self.event_in_note_scope(tick,msg):return False
            if mode=="pitchbend":return msg.type=="pitchwheel"
            if mode=="pressure":return msg.type in ("polytouch","aftertouch")
            return msg.type=="control_change" and msg.control==cc
        total=sum(1 for tick,msg in track["other"] if matching(tick,msg))
        if not total:
            self.status.setText("No hay eventos de ese controlador")
            return False
        if confirm:
            response=QMessageBox.question(self,"Borrar automatización MIDI",
                f"¿Eliminar los {total} eventos de {self.mode.currentText()} "
                +("de las notas seleccionadas?\n" if self._selected()
                  else "de la pista MIDI seleccionada?\n")
                +"No se borrarán las notas ni los demás controladores. "
                "Este cambio se podrá deshacer hasta cerrar el proyecto.",
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
            if response!=QMessageBox.Yes:return False
        self.editor.snapshot()
        track["other"]=[(tick,msg) for tick,msg in track["other"]
                         if not matching(tick,msg)]
        self.selected_events.clear()
        self.clear_pending()
        self.editor.redraw()
        self._selection_status(0)
        self.status.setText(f"{total} eventos eliminados · Guarda el MIDI")
        return True
