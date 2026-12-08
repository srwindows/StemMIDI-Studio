"""Pestaña Compositor · mini-DAW multipista MIDI/audio ligado al proyecto.

Lista de Resultados, clips arrastrables, edición no destructiva,
transporte con síntesis/mix real, exportación y persistencia por proyecto.
"""
from __future__ import annotations
from pathlib import Path
import math
import uuid
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import Qt,QTimer,QSignalBlocker,QRectF,QPointF
from PySide6.QtGui import QBrush,QColor,QPen,QFont,QPainterPath,QPainter,QPixmap
from PySide6.QtWidgets import (
 QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QPushButton,QLineEdit,QDialog,
 QComboBox,QSpinBox,QDoubleSpinBox,QSlider,QCheckBox,QListWidget,QListWidgetItem,
 QTableWidget,QTableWidgetItem,QAbstractItemView,QGraphicsView,QGraphicsScene,
 QGraphicsRectItem,QGraphicsItem,QSplitter,QMessageBox,QFileDialog,QFrame,
 QHeaderView,QProgressBar,QSizePolicy,QInputDialog,QMenu,QColorDialog)
from compositor_session import CompositorSession,AUDIO,MIDI
from compositor_render import MixWorker
from preview_player import PreviewPlayer

LEFT=16
ROW=58  # full-resolution waveform and readable track faders
TOP=0  # La regla y el bucle se dibujan en widget fijo exterior al scroll


class ComposerFileList(QListWidget):
    """El explorador de Resultados expone URLs reales para drag-and-drop."""
    def __init__(self,owner):
        super().__init__(owner)
        self.setDragEnabled(True)
        self.setDefaultDropAction(Qt.CopyAction)

    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Space and self.currentItem() is not None:
            self.parent().preview_catalog_file(
                Path(self.currentItem().data(Qt.UserRole)))
            event.accept()
            return
        super().keyPressEvent(event)

    def mimeData(self,items):
        from PySide6.QtCore import QMimeData,QUrl
        data=QMimeData()
        paths=[]
        for item in items:
            path=item.data(Qt.UserRole)
            if path:paths.append(QUrl.fromLocalFile(str(path)))
        data.setUrls(paths)
        return data


class ClipTile(QGraphicsRectItem):
    def __init__(self,owner,track,clip,row,pixels):
        width=max(1.,clip["duration"]*owner.session.state["bpm"]/60.*pixels)
        super().__init__(0,0,width,owner.row_height-6)
        self.owner=owner
        self.track=track
        self.clip=clip
        self._shape_key=owner.request_preview_shape(track,clip)
        self._wave_cache_key=None
        self._wave_cache=None
        self._loop_dragging=False
        self._dragged_loop_duration=None
        self.setPos(LEFT+clip["beat"]*pixels,TOP+row*owner.row_height+3)
        self.setFlag(QGraphicsItem.ItemIsMovable)
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges)
        self.setToolTip(
            f"{track['name']} · {clip['label']}\n"
            f"Compás {clip['beat']/4.+1:.2f} · "
            f"{clip['duration']:.2f} s\n"
            "Arrastra para mover; con Loop activo estira el borde DERECHO "
            "libremente por tiempo (segundos). Doble clic MIDI: Piano Roll.")
        self.sync_track_color()
        self.setPen(QPen(QColor("#ffdc85" if self.isSelected()
                                 else "#70edff"),2.2 if self.isSelected() else 1.2))
        self.setZValue(2)
        text=owner.scene.addText(clip["label"][:26])
        text.setParentItem(self)
        text.setDefaultTextColor(QColor("#f1fbff"))
        text.setPos(4,-2)
        font=QFont();font.setPointSize(7);font.setBold(True)
        text.setFont(font)
        text.setAcceptedMouseButtons(Qt.NoButton)
        self._title_item=text
        self.setFlag(QGraphicsItem.ItemClipsChildrenToShape)
        self._update_title()

    def sync_track_color(self):
        color=QColor(self.track.get("color") or
            ("#1787be" if self.track["type"]=="audio" else "#8952bf"))
        if self.track["mute"]:color=color.darker(230)
        self.setBrush(QBrush(color))

    def _update_title(self):
        self._title_item.setVisible(self.rect().height()>=16 and self.rect().width()>=24)

    def resize_for_zoom(self,row,pixels,height,bpm):
        self.setRect(0,0,max(1.,self.clip["duration"]*bpm/60.*pixels),max(2,height-6))
        self.setPos(LEFT+self.clip["beat"]*pixels,TOP+row*height+3)
        self._update_title()

    def paint(self,painter,option,widget=None):
        selected=self.isSelected()
        super().paint(painter,option,widget)
        if selected:
            painter.save()
            painter.setPen(QPen(QColor("#ffcf7e"),3))
            painter.drawRoundedRect(self.rect().adjusted(1,1,-1,-1),3,3)
            painter.restore()
        if self.clip.get("loop_enabled",False) and self.rect().width()>=14 and self.rect().height()>=12:
            painter.save()
            rect=self.rect()
            painter.setPen(QPen(QColor("#ffca88"),1))
            painter.setBrush(QBrush(QColor(255,167,89,190)))
            painter.drawRect(QRectF(rect.right()-8,3,7,max(5,rect.height()-6)))
            painter.setFont(QFont("Menlo",8,QFont.Bold))
            painter.drawText(QRectF(rect.left()+5,rect.top()+2,
                rect.width()-18,15),Qt.AlignLeft|Qt.AlignVCenter,
                "⟲ LOOP  ·  "+f"{self.clip['duration']:.2f} s")
            # Separadores de ciclo; no son compases ni se cuantizan.
            period=float(self.clip.get("loop_period",0))
            duration=float(self.clip["duration"])
            if period>.001 and duration>period:
                n=min(150,int(duration/period))
                painter.setPen(QPen(QColor(255,207,149,95),1,Qt.DashLine))
                for i in range(1,n+1):
                    x=rect.width()*(period*i/duration)
                    if 0<x<rect.width()-1:
                        painter.drawLine(QPointF(x,rect.top()+18),
                                         QPointF(x,rect.bottom()-3))
            painter.restore()
        box=self.rect().adjusted(3,17,-3,-3)
        if box.width()<5 or box.height()<5:return
        content=self.owner.preview_shape(self._shape_key)
        if not content:
            if self.track["type"] in ("audio","midi"):
                painter.save()
                painter.setPen(QColor("#d9f4ff"))
                painter.drawText(box,Qt.AlignCenter,
                    "Sintetizando onda MIDI…" if self.track["type"]=="midi"
                    else "Analizando forma de onda…")
                painter.restore()
            return
        # One-time waveform rasterization. On every subsequent 80ms
        # transport repaint Qt blits the bitmap (no 10,000+ Python
        # path/peak operations on the GUI thread).
        cache_width=max(128,min(4096,len(content)))
        cache_height=128
        cache_key=(id(content),self.clip["offset"],self.clip["duration"],
                   self.clip.get("loop_enabled"),self.clip.get("loop_period"))
        if cache_key==self._wave_cache_key and self._wave_cache is not None:
            painter.drawPixmap(box.toRect(),self._wave_cache)
            return
        surface=QPixmap(cache_width,cache_height)
        surface.fill(Qt.transparent)
        draw=QPainter(surface)
        draw.scale(cache_width/box.width(),cache_height/box.height())
        draw.translate(-box.left(),-box.top())
        draw.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        draw.setClipRect(box)
        if self.track["type"] in ("audio","midi"):
            # Full-width, two-channel L/R waveform reconstructed from real
            # signed PCM extrema, not decorative horizontal streaks or MIDI.
            source_duration=max(.01,float(self.clip.get(
                "source_duration",
                self.clip["offset"]+self.clip["duration"])))
            start=max(0.,float(self.clip["offset"]))
            duration=max(.01,float(self.clip["duration"]))
            bins=len(content)
            count=cache_width
            # Visual auto-gain DOES NOT modify the recorded audio.
            largest=max((max(abs(v) for v in row) for row in content),
                        default=1.)
            visual_boost=min(5.,max(1.,.89/max(.04,largest)))
            channel_height=box.height()/2.
            draw.setPen(QPen(QColor("#39768f"),.7))
            for channel in range(2):
                center=box.top()+channel_height*(channel+.5)
                draw.drawLine(QPointF(box.left(),center),
                                 QPointF(box.right(),center))
                upper=QPainterPath()
                lower=[]
                half=channel_height*.43
                for i in range(count):
                    fraction=i/max(1,count-1)
                    elapsed=fraction*duration
                    source_pos=(start+(elapsed%float(self.clip["loop_period"]))
                        if self.clip.get("loop_enabled") and
                           self.clip.get("loop_period",0)>.001
                        else start+elapsed)
                    index=min(bins-1,max(0,round(
                        source_pos/source_duration*(bins-1))))
                    minimum,maximum=content[index][channel*2:channel*2+2]
                    x=box.left()+fraction*box.width()
                    up=center-max(-1.,min(1.,maximum*visual_boost))*half
                    down=center-max(-1.,min(1.,minimum*visual_boost))*half
                    if i==0:upper.moveTo(x,up)
                    else:upper.lineTo(x,up)
                    lower.append((x,down))
                for x,y in reversed(lower):
                    upper.lineTo(x,y)
                upper.closeSubpath()
                draw.setBrush(QBrush(QColor("#5ee9e0" if channel==0
                                                else "#59cfff")))
                draw.setPen(QPen(QColor("#adffff" if channel==0
                                           else "#afeaff"),.65))
                draw.drawPath(upper)
            # Thin divider between genuine stereo channels.
            draw.setPen(QPen(QColor("#0c3747"),1))
            draw.drawLine(QPointF(box.left(),box.center().y()),
                             QPointF(box.right(),box.center().y()))
        else:
            # Reserved fallback for future types; MIDI and audio now both
            # use genuine decoded/synthesized stereo waveform extrema.
            draw.setPen(QPen(QColor("#c8b3f7"),1.0))
            draw.setBrush(QBrush(QColor("#e2b6ff")))
            start=self.clip["offset"]
            end=start+self.clip["duration"]
            shown=[(t,d,p) for t,d,p in content
                   if t<end and t+d>start]
            if shown:
                low=min(n[2] for n in shown)
                high=max(n[2] for n in shown)
                span=max(10,high-low)
                for t,d,p in shown[:1500]:
                    left=max(t,start)-start
                    right=min(t+d,end)-start
                    if right<=left:continue
                    x=box.left()+box.width()*left/self.clip["duration"]
                    w=max(1.5,box.width()*(right-left)/self.clip["duration"])
                    y=box.bottom()-box.height()*(p-low+.5)/(span+1)
                    draw.drawRect(QRectF(x,y,w,max(2,box.height()/21)))
        draw.end()
        self._wave_cache_key=cache_key
        self._wave_cache=surface
        painter.drawPixmap(box.toRect(),surface)

    def mousePressEvent(self,event):
        # Solo cuando LOOP está activado el borde derecho es un tirador.
        # El desplazamiento se calcula en píxeles/segundo, no por compases.
        if (event.button()==Qt.LeftButton and
            self.clip.get("loop_enabled",False) and
            event.pos().x()>=self.rect().right()-13):
            self._loop_dragging=True
            self._loop_drag_start=event.scenePos().x()
            self._loop_drag_original=float(self.clip["duration"])
            self._dragged_loop_duration=self._loop_drag_original
            self.setSelected(True)
            event.accept()
            return
        # Qt gestiona Ctrl/Majús + la selección múltiple y el marco.
        # No sustituir aquí una selección previa por una única nota.
        if event.button()==Qt.RightButton and not self.isSelected():
            self.owner.select_clip(self.clip["id"])
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self,event):
        if self.track["type"]=="midi":
            self.owner.select_clip(self.clip["id"])
            self.owner.open_clip_midi()
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self,event):
        if self._loop_dragging:
            dt=(event.scenePos().x()-self._loop_drag_start) * (
                60./(self.owner.session.state["bpm"]*
                     self.owner.pixels_per_beat))
            period=float(self.clip["loop_period"])
            duration=max(period,min(1200.,self._loop_drag_original+dt))
            self._dragged_loop_duration=round(duration,6)
            width=max(1.,duration*self.owner.session.state["bpm"]/60.*
                      self.owner.pixels_per_beat)
            self.setRect(0,0,width,self.owner.row_height-6)
            self.setToolTip(
                f"Loop {duration:.3f} segundos · "
                f"ciclo original {period:.3f} segundos · "
                "suelta para aplicar")
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if self._loop_dragging:
            self._loop_dragging=False
            length=self._dragged_loop_duration
            event.accept()
            try:
                if self.owner.session.set_clip_loop_duration(
                        self.clip["id"],length):
                    self.owner.on_arrangement_edited([self.clip["id"]])
                    self.owner.status.setText(
                        f"Loop de {self.track['type'].upper()} estirado "
                        f"linealmente a {length:.3f} s; sin ajuste a compases.")
                else:
                    self.owner.refresh_timeline(self.clip["id"])
            except (ValueError,OSError,KeyError) as e:
                self.owner.status.setText("Loop: "+str(e))
                self.owner.refresh_timeline(self.clip["id"])
            return
        # El movimiento de un grupo se confirma una sola vez desde la
        # vista, para que Deshacer recupere TODOS los clips en una transacción.
        super().mouseReleaseEvent(event)


from selection_edge_scroll import SelectionEdgeScroll


class ComposerGrid(QGraphicsRectItem):
    def __init__(self,owner):
        super().__init__()
        self.owner=owner
        self.setZValue(0)
        self.setAcceptedMouseButtons(Qt.NoButton)
        self.setFlag(QGraphicsItem.ItemUsesExtendedStyleOption)

    def paint(self,painter,option,widget=None):
        r=option.exposedRect.intersected(self.rect())
        pixels=self.owner.pixels_per_beat
        step=4
        while step*pixels<30:step*=2
        first=max(0,math.floor((r.left()-LEFT)/pixels/step)*step)
        last=math.ceil((r.right()-LEFT)/pixels/step)*step
        painter.setPen(QPen(QColor("#286aa0"),1))
        for beat in range(first,last+1,step):
            x=LEFT+beat*pixels
            painter.drawLine(QPointF(x,r.top()),QPointF(x,r.bottom()))


class ComposerTimeline(QGraphicsView):
    def dragEnterEvent(self,event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:super().dragEnterEvent(event)

    def dragMoveEvent(self,event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:super().dragMoveEvent(event)

    def dropEvent(self,event):
        urls=event.mimeData().urls()
        if not urls:
            return super().dropEvent(event)
        pos=self.mapToScene(event.position().toPoint())
        beat=self.owner.snap_beat(max(0.,(pos.x()-LEFT)/
                                       self.owner.pixels_per_beat))
        row=int((pos.y()-TOP)/self.owner.row_height)
        tracks=self.owner.session.state["tracks"]
        target=tracks[row] if 0<=row<len(tracks) else None
        errors=[]
        count=0
        for url in urls:
            path=Path(url.toLocalFile())
            try:
                from compositor_session import MIDI
                kind="midi" if path.suffix.lower() in MIDI else "audio"
                track_id=(target["id"] if target and
                          target["type"]==kind else None)
                self.owner.session.add(path,track_id=track_id,
                                       at_beat=beat)
                count+=1
            except (ValueError,OSError) as error:
                errors.append(str(error))
        self.owner.refresh_timeline()
        self.owner.status.setText(
            f"{count} clip(s) colocados en compás {beat/4+1:.2f}"
            +(" · "+errors[0] if errors else ""))
        event.acceptProposedAction()

    def keyPressEvent(self,event):
        ctrl=bool(event.modifiers()&Qt.ControlModifier)
        if event.key() in (Qt.Key_Delete,Qt.Key_Backspace):
            self.owner.delete_selected()
        elif ctrl and event.key()==Qt.Key_A:
            self.owner.select_all_clips()
        elif ctrl and event.key()==Qt.Key_C:
            self.owner.copy_selected()
        elif ctrl and event.key()==Qt.Key_X:
            self.owner.cut_selected()
        elif ctrl and event.key()==Qt.Key_V:
            self.owner.paste_clip()
        else:
            return super().keyPressEvent(event)
        event.accept()

    def mousePressEvent(self,event):
        # Los dos controles de tiempo viven en ComposerPinnedBars, no
        # en el lienzo que se desplaza verticalmente.
        super().mousePressEvent(event)
        self._selection_edges.begin(event)

    def mouseMoveEvent(self,event):
        super().mouseMoveEvent(event)
        self._selection_edges.move(event)

    def mouseReleaseEvent(self,event):
        self._selection_edges.end()
        super().mouseReleaseEvent(event)
        updates={}
        for tile in self.scene().selectedItems():
            if not isinstance(tile,ClipTile):continue
            beat=self.owner.snap_beat(max(
                0.,(tile.pos().x()-LEFT)/self.owner.pixels_per_beat))
            tracks=self.owner.session.state["tracks"]
            row=max(0,min(len(tracks)-1,
                          int(round((tile.pos().y()-TOP-3)/self.owner.row_height))))
            if not tracks:continue
            destination=tracks[row]
            if (abs(beat-tile.clip["beat"])>.001 or
                    destination["id"]!=tile.track["id"]):
                updates[tile.clip["id"]]=(beat,destination["id"])
        if updates:
            try:
                self.owner.session.move_clips(updates)
                self.owner.refresh_timeline()
            except (ValueError,KeyError) as error:
                self.owner.status.setText("Arrastre: "+str(error))
                self.owner.refresh_timeline()

    def contextMenuEvent(self,event):
        pos=self.mapToScene(event.pos())
        tile=self.itemAt(event.pos())
        while tile is not None and not isinstance(tile,ClipTile):
            tile=tile.parentItem()
        if tile is not None and not tile.isSelected():
            self.owner.select_clip(tile.clip["id"])
        menu=self.owner.build_timeline_menu(pos)
        menu.exec(event.globalPos())
        event.accept()

    def __init__(self,owner):
        super().__init__(owner)
        self.setObjectName("composerTimeline")
        self.owner=owner
        self.setScene(owner.scene)
        self.setRenderHints(self.renderHints())
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self._selection_edges=SelectionEdgeScroll(self)
        self.setBackgroundBrush(QBrush(QColor("#041a37")))
        # The compositor needs vertical room for six 3D dials and the dual
        # analog VUs. The timeline remains scrollable and resizable: 165px
        # minimum is enough for several visible tracks instead of blocking
        # the EQ panel by its previous hard 290px minimum.
        self.setMinimumHeight(165)
        self.setAlignment(Qt.AlignLeft|Qt.AlignTop)
        self.setAcceptDrops(True)
        self.setViewportUpdateMode(QGraphicsView.BoundingRectViewportUpdate)


class ComposerTab(QWidget):
    def __init__(self,main):
        super().__init__(main)
        self.main=main
        self.setObjectName("compositorMainTab")
        self.session=CompositorSession()
        self.project_key=None
        self.selected_clip_id=None
        self.selected_clip_ids=set()
        self._rebuilding_scene=False
        self.playhead_beat=0.
        self._loop_drag_kind=None
        self._loop_drag_anchor=None
        self._loop_drag_base=None
        self.pixels_per_beat=24
        self.row_height=ROW
        self.worker=None
        self._catalog_signature=None
        self._loading_refresh=False
        self._copied_clip=None
        self._copied_clips=[]
        self.track_meters={}
        self.meter_data={}
        self._render_ready_signature=None
        self._render_requested_signature=None
        self._preview_pool=ThreadPoolExecutor(max_workers=2,
                                              thread_name_prefix="composer-preview")
        self._preview_futures={}
        self._preview_cache={}
        self._catalog_preview_path=None
        self._catalog_preview_active=False
        self._module_dialogs={}
        self.scene=QGraphicsScene(self)
        self.scene.selectionChanged.connect(self._selection_changed)
        self._build()
        from compositor_realtime import RealtimeCompositor
        self._live_audio=RealtimeCompositor(self)
        self._live_audio.started.connect(self._live_started)
        self._live_audio.finished.connect(self._live_finished)
        self._live_audio.error.connect(self._live_failed)
        self.preview.playStateChanged.connect(self._catalog_preview_state)
        # El editor de pasos forma parte de la pestaña Compositor:
        # no abre un piano roll independiente ni un segundo mezclador.
        from compositor_sequencer import StepSequencer
        self.step_sequencer=StepSequencer(self)
        self.sequencer_layout.addWidget(self.step_sequencer,1)
        self._ticker=QTimer(self)
        self._ticker.setInterval(3000)
        self._ticker.timeout.connect(self.refresh_catalog)
        self._ticker.start()
        self._preview_timer=QTimer(self)
        self._preview_timer.setInterval(360)
        self._preview_timer.timeout.connect(self._poll_preview_shapes)
        self._preview_timer.start()
        self._transport_timer=QTimer(self)
        # 30 Hz: fluid meters/cursor. Audio callback is 21.3 ms and the
        # rasterized waveform costs no per-frame signal-analysis work.
        self._transport_timer.setInterval(33)
        self._transport_timer.timeout.connect(self._follow_playback)
        self._transport_timer.start()
        self.sync_project()

    def _button(self,text,callback,tooltip=None):
        button=QPushButton(text,self)
        button.clicked.connect(callback)
        if tooltip:button.setToolTip(tooltip)
        return button

    def _build(self):
        from compositor_professional_layout import build
        build(self)

    def open_midi_editor(self):
        from compositor_midi_editor import MidiSequencer
        dlg=getattr(self,"_midi_sequence_dialog",None)
        if dlg is None:
            dlg=MidiSequencer(self)
            self._midi_sequence_dialog=dlg
            dlg.destroyed.connect(lambda *_:setattr(self,"_midi_sequence_dialog",None) if getattr(self,"_midi_sequence_dialog",None) is dlg else None)
            dlg.recover_project_sequence()
        dlg.show();dlg.raise_();dlg.activateWindow()
        return dlg

    def open_composer_module(self,number):
        """Abrir 01–04 como ventanas flotantes NO modales, con widgets reales.

        Abrir/cerrar no destruye un solo ajuste: los cuatro editores
        permanecen asociados a la sesión y se sincronizan con la selección.
        """
        mapping={
            "01":("Editor de clip",self.clip_module,(690,365)),
            "02":("Dinámica / fundidos",self.dynamics_module,(690,380)),
            "03":("Secuenciador MIDI",self.sequencer_container,(860,600)),
            "04":("EQ / Vúmetros analógicos 3D",self.eq_container,(1040,880)),
        }
        if number not in mapping:raise ValueError("Módulo inexistente: "+str(number))
        if number in ("01","02") and not self.selected_clip_id:
            # The earlier empty modules had perfectly valid controls but no
            # active clip. Selecting a track now makes its first clip editable.
            track=self.selected_track()
            clip=(track["clips"][0] if track is not None and track["clips"]
                  else next((c for t in self.session.state["tracks"]
                             for c in t["clips"]),None))
            if clip is not None:self.select_clip(clip["id"])
            else:self.status.setText(
                "Módulo "+number+": añade o selecciona primero un clip")
        if number=="03" and hasattr(self,"step_sequencer"):
            self.step_sequencer.load_selected(silent=True)
        if number not in self._module_dialogs:
            title,frame,size=mapping[number]
            dlg=QDialog(self.window(),Qt.Window)
            dlg.setObjectName("composerFloatingModule"+number)
            dlg.setWindowTitle("StemMIDI Studio · "+number+" · "+title)
            dlg.setWindowModality(Qt.NonModal)
            # Floating windows do not inherit the Composer theme when
            # reparented away from its main widget; apply it explicitly.
            dlg.setStyleSheet(self.styleSheet()+"""
                QDialog {background:#0d1827;color:#d4edf8;}
                QFrame#composerSubModule {
                    background:#101f31;border:1px solid #255273;
                    border-radius:5px;}
                QLabel {color:#cfedfc;}
                QLabel#composerModuleTitle {
                    background:#103b59;color:#79efff;
                    font-size:12px;font-weight:800;padding:6px;}
                QSlider::groove:horizontal {
                    border:0;height:6px;background:#244866;
                    border-radius:3px;}
                QSlider::sub-page:horizontal {
                    background:#13a9d2;border-radius:3px;}
                QSlider::handle:horizontal {
                    background:#81edff;border:1px solid #d7fbff;
                    width:16px;height:17px;margin:-6px 0;border-radius:8px;}
                QDoubleSpinBox {
                    color:#d2fbff;background:#071d31;
                    border:1px solid #2d91b1;border-radius:4px;
                    font-size:13px;font-weight:600;min-height:24px;}
                QPushButton {background:#16476a;color:#ecfbff;
                    border:1px solid #3c95c5;border-radius:4px;
                    min-height:26px;font-weight:700;}
                QPushButton:hover {background:#1e7093;}
                """)
            dlg.resize(*size)
            if number=="04":
                dlg.setMinimumSize(845,745)
            box=QVBoxLayout(dlg);box.setContentsMargins(8,8,8,8)
            frame.setParent(dlg)
            box.addWidget(frame)
            frame.show()
            self._module_dialogs[number]=dlg
        dlg=self._module_dialogs[number]
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _catalog_preview_state(self,playing):
        self._catalog_preview_active=bool(
            playing and self._catalog_preview_path and
            self.preview.current_file==self._catalog_preview_path)
        if hasattr(self,"files"):self.files.viewport().update()

    def preview_catalog_file(self,file):
        """Escucha individual audio o MIDI sin importar ni alterar proyectos."""
        source=Path(file).expanduser()
        if not source.is_file():
            self.status.setText("Archivo no encontrado: "+source.name)
            return False
        if source.suffix.lower() not in (AUDIO|MIDI):
            self.status.setText("Preescucha no disponible para "+source.suffix)
            return False
        path=str(source.resolve())
        # Same file: pressing its inline ▶ pauses or resumes it.
        if self._catalog_preview_path==path and self.preview.current_file==path:
            self.preview.play_pause()
            self.files.viewport().update()
            return True
        # Stop any previous render or playback; the main project stays untouched.
        self.preview.stop()
        self._catalog_preview_path=path
        self._catalog_preview_active=False
        try:
            ok=self.preview.load(path,autoplay=True)
        except (OSError,ValueError,RuntimeError) as ex:
            self.status.setText("Preescucha: "+str(ex))
            return False
        if ok:
            self.status.setText("Preescucha individual: "+source.name)
        else:
            self.status.setText("No se pudo reproducir "+source.name)
        self.files.viewport().update()
        return bool(ok)

    def _preview_key(self,clip):
        try:
            p=self.session.file_for(clip)
            s=p.stat()
            return (str(p),s.st_size,s.st_mtime_ns)
        except (ValueError,OSError,TypeError):
            return None

    def request_preview_shape(self,track,clip):
        key=self._preview_key(clip)
        if key is None:return None
        if key not in self._preview_cache and key not in self._preview_futures:
            from compositor_preview_shapes import data_for
            self._preview_futures[key]=self._preview_pool.submit(
                data_for,key[0],track["type"])
        return key

    def preview_shape(self,key):
        return self._preview_cache.get(key,())

    def _poll_preview_shapes(self):
        ready=[]
        for key,future in list(self._preview_futures.items()):
            if not future.done():continue
            ready.append(key)
            try:
                data=future.result()
            except Exception:
                # Límite de hilo: ningún fichero corrupto puede cerrar Qt.
                data=()
            self._preview_cache[key]=data
            del self._preview_futures[key]
        if ready:
            # Solo repintar el contenido de la escena. No reconstruir
            # las pistas: conservar selección, scroll y arrastre.
            self.scene.update()
        if len(self._preview_cache)>256:
            for key in list(self._preview_cache)[:128]:
                self._preview_cache.pop(key,None)

    def _selection_changed(self):
        if self._rebuilding_scene:return
        ids={item.clip["id"] for item in self.scene.selectedItems()
             if isinstance(item,ClipTile)}
        self.selected_clip_ids=ids
        if not ids:
            self.selected_clip_id=None
        elif self.selected_clip_id not in ids:
            self.selected_clip_id=next(iter(ids))
        self._read_clip_to_inspector()
        self._sync_clip_loop_button()
        if hasattr(self,"selection_label"):
            self.selection_label.setText(
                f"{len(ids)} clip(s)" if ids else "Sin selección")

    def toggle_selected_clip_loop(self,checked=None):
        ids=self.selected_ids()
        if not ids:
            if hasattr(self,"clip_loop_btn"):
                with QSignalBlocker(self.clip_loop_btn):
                    self.clip_loop_btn.setChecked(False)
            self.status.setText("Selecciona un clip MIDI o audio para activar loop")
            return
        if not isinstance(checked,bool):
            checked=not all(self.session.clip(cid)[1].get(
                "loop_enabled",False) for cid in ids)
        errors=[]
        for clip_id in ids:
            try:self.session.set_clip_loop(clip_id,bool(checked))
            except (KeyError,ValueError,OSError) as error:
                errors.append(str(error))
        self.on_arrangement_edited(ids)
        self.status.setText(
            ("Modo LOOP activado: arrastra el borde naranja derecho "
             "para estirar libremente en segundos, sin cuantización."
             if checked else "Modo LOOP desactivado; duración original recuperada.")
            +(f" · {errors[0]}" if errors else ""))

    def _sync_clip_loop_button(self):
        if not hasattr(self,"clip_loop_btn"):return
        ids=self.selected_ids()
        active=bool(ids) and all(self.session.clip(cid)[1].get(
            "loop_enabled",False) for cid in ids)
        with QSignalBlocker(self.clip_loop_btn):
            self.clip_loop_btn.setEnabled(bool(ids))
            self.clip_loop_btn.setChecked(active)
        self.clip_loop_btn.setText("⟲ Loop clip: ON" if active else "⟲ Loop clip")

    def selected_ids(self):
        if self.selected_clip_ids:return list(self.selected_clip_ids)
        if self.selected_clip_id:return [self.selected_clip_id]
        return []

    def _refresh_track_highlights(self):
        """Selección fuerte y persistente en tabla Y línea temporal."""
        if not hasattr(self,"track_table"):return
        ids=set(self.selected_track_ids())
        tracks=self.session.state["tracks"]
        for i,track in enumerate(tracks):
            selected=track["id"] in ids
            name=self.track_table.item(i,0)
            if name is not None:
                color=track.get("color") or (
                    "#2497d0" if track["type"]=="audio" else "#aa7ddb")
                name.setText(("▶ " if selected else "● ")+track["name"])
                name.setForeground(QColor("#fff6df" if selected else "#e4f6fd"))
                swatch=QPixmap(12,12)
                swatch.fill(QColor(color))
                from PySide6.QtGui import QIcon
                name.setIcon(QIcon(swatch))
                base=QColor(color).darker(350)
                name.setBackground(QBrush(
                    QColor("#99642f") if selected else base))
                name.setToolTip(track["name"]+
                    "\nPista seleccionada" if selected else track["name"]+
                    "\nClic derecho: cambiar color")
                # Indicador de color visible en toda pista, sin depender del tipo.
                name.setData(Qt.UserRole+1,color)
            if i<len(getattr(self,"_row_backgrounds",[])):
                item=self._row_backgrounds[i]
                if selected:
                    item.setBrush(QBrush(QColor(126,89,44,125)))
                    item.setPen(QPen(QColor("#ffd28a"),2.4))
                    item.setZValue(1)
                else:
                    item.setBrush(QBrush(QColor(
                        "#092447" if i%2==0 else "#0a1b39")))
                    item.setPen(QPen(QColor("#124578"),1.))
                    item.setZValue(-1)
        self.track_table.viewport().update()
        if hasattr(self,"timeline"):self.timeline.viewport().update()

    def change_track_color(self,track_id):
        track=self.session.track(track_id)
        default=track.get("color") or (
            "#1787be" if track["type"]=="audio" else "#8952bf")
        chosen=QColorDialog.getColor(QColor(default),self,
                     "Color individual · "+track["name"])
        if not chosen.isValid():return
        self.update_track(track_id,color=chosen.name())
        self.status.setText("Color individual guardado: "+track["name"])

    def selected_track_ids(self):
        rows={index.row() for index in self.track_table.selectedIndexes()}
        tracks=self.session.state["tracks"]
        if not rows and 0<=self.track_table.currentRow()<len(tracks):
            rows={self.track_table.currentRow()}
        return [tracks[i]["id"] for i in sorted(rows) if 0<=i<len(tracks)]

    def select_all_clips(self,track_id=None):
        self._rebuilding_scene=True
        for item in self.scene.items():
            if isinstance(item,ClipTile):
                item.setSelected(track_id is None or
                                 item.track["id"]==track_id)
        self._rebuilding_scene=False
        self._selection_changed()

    def _add_at_position(self,beat,track_id=None):
        paths=self.selected_files()
        if not paths:
            self.status.setText(
                "Selecciona primero uno o varios archivos de Resultados.")
            return
        added=[];errors=[]
        from compositor_session import MIDI
        selected_track=(self.session.track(track_id) if track_id else None)
        for path in paths:
            kind="midi" if path.suffix.lower() in MIDI else "audio"
            target=(track_id if selected_track is not None and
                    selected_track["type"]==kind else None)
            try:
                _,clip_id=self.session.add(path,track_id=target,at_beat=beat)
                added.append(clip_id)
            except (ValueError,OSError,RuntimeError) as error:
                errors.append(str(error))
        self._set_after_edit(added)
        self.status.setText(
            f"{len(added)} clips insertados en compás {beat/4+1:.2f}."
            +(" "+errors[0] if errors else ""))

    def build_timeline_menu(self,position):
        """Menú contextual real en clips, filas vacías y regla de tiempo."""
        menu=QMenu(self.timeline)
        menu.setObjectName("composerTimelineContextMenu")
        beat=self.snap_beat(max(
            0.,(position.x()-LEFT)/self.pixels_per_beat))
        row=int((position.y()-TOP)/self.row_height)
        tracks=self.session.state["tracks"]
        target=tracks[row] if 0<=row<len(tracks) else None
        count=len(self.selected_ids())
        menu.addAction(
            f"Situar guía en compás {beat/4+1:.2f}",
            lambda:self.set_playhead(beat))
        if count:
            menu.addAction(
                f"Dividir {count} clip(s) en la guía",self.split_selected)
            menu.addAction(f"Cortar {count} clip(s)  Ctrl+X",self.cut_selected)
            menu.addAction(f"Copiar {count} clip(s)  Ctrl+C",self.copy_selected)
            menu.addAction(
                f"Duplicar {count} clip(s)",self.duplicate_selected)
            enabled=all(self.session.clip(cid)[1].get("loop_enabled",False)
                        for cid in self.selected_ids())
            menu.addAction(
                "Desactivar modo LOOP en clip(s)" if enabled
                else "Activar modo LOOP en clip(s) · estirar borde derecho",
                lambda:self.toggle_selected_clip_loop(not enabled))
            menu.addAction("Repetir como loop sin huecos…",
                           self.repeat_selected_as_loop)
            menu.addAction("Marcar bucle A–B con estos clips",
                           self.mark_selected_as_loop)
            menu.addAction(
                f"Eliminar {count} clip(s)  Supr",self.delete_selected)
        else:
            menu.addAction("Dividir pista en la guía",self.split_selected)
        if self._copied_clips:
            menu.addAction("Pegar clips aquí  Ctrl+V",
                           lambda:(self.set_playhead(beat),self.paste_clip()))
        menu.addSeparator()
        if target is not None:
            menu.addAction("Cambiar color de pista…",
                lambda tid=target["id"]:self.change_track_color(tid))
            menu.addAction(
                f"Seleccionar clips de «{target['name']}»",
                lambda id=target["id"]:self.select_all_clips(id))
        menu.addAction("Seleccionar todos los clips  Ctrl+A",
                       self.select_all_clips)
        menu.addSeparator()
        menu.addAction(
            "Añadir archivos seleccionados de Resultados aquí",
            lambda:self._add_at_position(
                beat,target["id"] if target else None))
        menu.addAction("Importar MIDI o audio…",self.import_media)
        menu.addAction("Nueva pista de audio",lambda:self.create_empty_track("audio"))
        menu.addAction("Nueva pista MIDI",lambda:self.create_empty_track("midi"))
        return menu

    def _track_context_menu(self,pos):
        index=self.track_table.indexAt(pos)
        if index.isValid() and index.row()>=0:
            if index.row() not in {x.row() for x in
                                  self.track_table.selectedIndexes()}:
                self.track_table.selectRow(index.row())
        menu=QMenu(self.track_table)
        menu.setObjectName("composerTrackContextMenu")
        ids=self.selected_track_ids()
        menu.addAction("Nueva pista audio",lambda:self.create_empty_track("audio"))
        menu.addAction("Nueva pista MIDI",lambda:self.create_empty_track("midi"))
        if ids:
            menu.addSeparator()
            menu.addAction("Seleccionar clips de pista(s)",
                           lambda:self._select_clips_of_tracks(ids))
            menu.addAction(
                "Dividir pista(s) en la guía",self.split_track_at_guide)
            menu.addAction(
                f"Eliminar {len(ids)} pista(s)",self.delete_track)
            if len(ids)==1:
                t=self.session.track(ids[0])
                colors=menu.addMenu("Color de pista")
                from compositor_session import TRACK_COLORS
                from PySide6.QtGui import QIcon
                for i,color in enumerate(TRACK_COLORS):
                    swatch=QPixmap(16,16);swatch.fill(QColor(color))
                    action=colors.addAction(QIcon(swatch),f"Color {i+1:02}")
                    action.triggered.connect(lambda checked=False,tid=t["id"],v=color:self.update_track(tid,color=v))
                colors.addSeparator()
                colors.addAction("Personalizado…",lambda tid=t["id"]:self.change_track_color(tid))
                menu.addAction(
                    "Silenciar pista" if not t["mute"] else "Quitar silencio",
                    lambda:self.update_track(t["id"],mute=not t["mute"]))
                menu.addAction(
                    "Solo pista" if not t["solo"] else "Desactivar Solo",
                    lambda:self.update_track(t["id"],solo=not t["solo"]))
        menu.addSeparator()
        menu.addAction("Importar archivo a proyecto",self.import_media)
        menu.exec(self.track_table.viewport().mapToGlobal(pos))

    def _select_clips_of_tracks(self,ids):
        selected=set(ids)
        self._rebuilding_scene=True
        for item in self.scene.items():
            if isinstance(item,ClipTile):
                item.setSelected(item.track["id"] in selected)
        self._rebuilding_scene=False
        self._selection_changed()

    def split_track_at_guide(self):
        ids=set(self.selected_track_ids())
        if not ids:return
        affected=[clip["id"] for track in self.session.state["tracks"]
                  if track["id"] in ids for clip in track["clips"]]
        new=self.session.split_clips(affected,self.playhead_beat)
        self._set_after_edit(new)
        self.status.setText(
            f"{len(new)} clips divididos en pista(s) seleccionadas. "
            "Deshacer disponible." if new else
            "Ningún clip de esas pistas cruza la guía.")

    def create_empty_track(self,kind):
        if not self.project_key:
            self.status.setText("No hay proyecto activo.")
            return
        id=self.session.create_track(kind)
        self.refresh_timeline()
        row=next(i for i,t in enumerate(self.session.state["tracks"])
                 if t["id"]==id)
        self.track_table.selectRow(row)
        if hasattr(self,"step_sequencer"):
            self.step_sequencer.refresh_destinations(prefer_selected=True)
        self.status.setText(f"Pista {kind.upper()} creada. Deshacer disponible.")

    def copy_selected(self):
        ids=self.selected_ids()
        if not ids:return
        from copy import deepcopy
        self._copied_clips=[]
        for track in self.session.state["tracks"]:
            for clip in track["clips"]:
                if clip["id"] in ids:
                    self._copied_clips.append((
                        track["id"],track["type"],deepcopy(clip)))
        if self._copied_clips:
            self._copied_clip=(
                self._copied_clips[0][1],self._copied_clips[0][2])
        self.status.setText(
            f"{len(self._copied_clips)} clip(s) copiados. Pega en la guía.")

    def paste_clip(self):
        if not self._copied_clips or not self.project_key:return
        try:
            new=self.session.paste_many(
                self._copied_clips,self.playhead_beat)
        except (ValueError,KeyError,OSError) as error:
            self.status.setText("Pegar clips: "+str(error))
            return
        self._set_after_edit(new)
        self.status.setText(
            f"{len(new)} clips pegados en compás {self.playhead_beat/4+1:.2f}."
            " Deshacer disponible.")

    def cut_selected(self):
        ids=self.selected_ids()
        if not ids:return
        self.copy_selected()
        self.session.delete_clips(ids)
        self._set_after_edit([])
        self.status.setText(
            f"{len(ids)} clips cortados; Ctrl+V para pegarlos."
            " Deshacer disponible.")

    def mark_selected_as_loop(self):
        """Delimita A–B a partir de clips reales sin alterar su audio."""
        ids=set(self.selected_ids())
        chosen=[c for t in self.session.state["tracks"]
                for c in t["clips"] if c["id"] in ids]
        if not chosen:
            self.status.setText("Selecciona uno o más clips para marcar el bucle")
            return
        bpm=float(self.session.state["bpm"])
        start=min(float(c["beat"]) for c in chosen)
        end=max(float(c["beat"])+float(c["duration"])*bpm/60. for c in chosen)
        self.set_loop_range(start,end)
        self.toggle_loop(True)
        self.status.setText(
            f"Bucle A–B creado con {len(chosen)} clip(s); "
            f"compases {start/4+1:.2f}–{end/4+1:.2f}")

    def repeat_selected_as_loop(self):
        ids=self.selected_ids()
        if not ids:
            self.status.setText("Selecciona los clips que quieras repetir")
            return
        repeats,accepted=QInputDialog.getInt(
            self,"Crear loop de clips",
            "Copias consecutivas (sin huecos):",4,1,64)
        if not accepted:return
        try:
            clones=self.session.repeat_as_loop(ids,repeats)
        except (ValueError,OSError,KeyError) as error:
            self.status.setText("No se pudo crear el loop: "+str(error))
            return
        self._set_after_edit(clones)
        self.status.setText(
            f"Loop creado: {repeats} repetición(es) sin espacios; "
            "Deshacer disponible.")

    def duplicate_selected(self):
        ids=self.selected_ids()
        if not ids:return
        try:
            result=self.session.clone_clips(ids)
        except (ValueError,KeyError,OSError) as error:
            self.status.setText("Duplicar: "+str(error))
            return
        self._set_after_edit(result)

    def on_arrangement_edited(self,clip_ids=None):
        """Synchronize active mixer after new or edited clips, incl. MIDI."""
        if hasattr(self,"_live_audio") and self._live_audio.active:
            now=self._live_audio.position()
            self._live_audio.start(self.session,now)
        self._render_ready_signature=None
        if hasattr(self,"_live_audio"):
            self._live_audio.prewarm_midi(self.session)
        if clip_ids:
            self.selected_clip_id=clip_ids[0]
            self.selected_clip_ids=set(clip_ids)
        self.refresh_timeline(self.selected_clip_id)

    def _set_after_edit(self,clip_ids):
        if hasattr(self,"_live_audio") and self._live_audio.active:
            seconds=self._live_audio.position()
            self._live_audio.start(self.session,seconds)
        self._render_ready_signature=None
        self.selected_clip_ids=set(clip_ids)
        self.selected_clip_id=clip_ids[0] if clip_ids else None
        self.refresh_timeline()

    def toggle_library(self):
        self.browser.setVisible(not self.browser.isVisible())

    def toggle_inspector(self):
        self.inspector.setVisible(not self.inspector.isVisible())

    def update_selected_track(self,**changes):
        track=self.selected_track()
        if track is None:return
        self.update_track(track["id"],**changes)

    def _refresh_mixer_selection(self):
        track=self.selected_track()
        # Module 04 is bound exclusively to the master output.
        # Selecting a track must never reconfigure that EQ.
        if track is None:
            self.mixer_track_label.setText("Selecciona una pista para mezclar")
            for control in (self.mixer_mute,self.mixer_solo,
                            self.mixer_volume,self.mixer_pan):
                control.setEnabled(False)
            return
        self.mixer_track_label.setText(track["name"]+"  ·  "+
                                       track["type"].upper())
        for control in (self.mixer_mute,self.mixer_solo,
                        self.mixer_volume,self.mixer_pan):
            control.setEnabled(True)
        for control,value in ((self.mixer_mute,track["mute"]),
                              (self.mixer_solo,track["solo"]),
                              (self.mixer_volume,round(track["volume"]*100)),
                              (self.mixer_pan,round(track["pan"]*100))):
            with QSignalBlocker(control):
                (control.setChecked(value) if isinstance(control,QCheckBox)
                 else control.setValue(value))

    def _value(self,minimum,maximum,decimals):
        spin=QDoubleSpinBox()
        spin.setDecimals(decimals)
        spin.setRange(minimum,maximum)
        spin.setSingleStep(.25 if minimum==0 else .1)
        spin.setMaximumWidth(110)
        return spin

    def sync_project(self):
        """Vincular al proyecto ACTIVO; no mostrar medios de otro proyecto."""
        root=getattr(self.main,"project_dir",None)
        target=str(Path(root).resolve()) if root else None
        if self.project_key!=target:
            if self.worker is not None and self.worker.isRunning():
                self.status.setText("Termina o cancela el render antes de cambiar proyecto.")
                return
            if hasattr(self,"_live_audio"):self._live_audio.stop()
            self.preview.stop()
            try:self.session.open_project(root)
            except (ValueError,OSError) as ex:
                self.status.setText("Compositor: "+str(ex))
                return
            self.project_key=target
            if target and hasattr(self,"_live_audio"):
                self._live_audio.prewarm_midi(self.session)
            self.selected_clip_id=None
            self.selected_clip_ids.clear()
            self.meter_data={}
            if hasattr(self,"master_meter"):
                self.master_meter.reset_peaks()
            if hasattr(self,"eq_panel"):
                self.eq_panel.load_master(
                    self.session.state.get("master_eq"),bool(target))
            # No pegar por error una pista de la canción anterior.
            self._copied_clip=None
            self._copied_clips=[]
            self._render_ready_signature=None
            self._render_requested_signature=None
            self.playhead_beat=0.
            self._loop_drag_kind=None
            self.project_title.setText(
                "Proyecto: "+Path(target).name if target else
                "Sin proyecto activo")
            with QSignalBlocker(self.tempo):
                self.tempo.setValue(self.session.state["bpm"])
            self._catalog_signature=None
            if hasattr(self,"loop_btn"):
                with QSignalBlocker(self.loop_btn):
                    self.loop_btn.setChecked(self.loop_state()["enabled"])
            if hasattr(self,"step_sequencer"):
                self.step_sequencer.new_pattern()
                self.step_sequencer.bpm_label.setText(
                    f"{self.session.state['bpm']} BPM · cuadrícula 1/16")
            self.refresh_timeline()
        self.refresh_catalog()

    def refresh_catalog(self,force=False):
        root=getattr(self.main,"project_dir",None)
        if root and str(Path(root).resolve())!=self.project_key:
            self.sync_project()
            return
        if self.project_key is None:
            self.files.clear()
            return
        try:
            home=self.main.studio_home
            paths=[Path(p) for p in home._gather_files()
                   if Path(p).suffix.lower() in AUDIO|MIDI
                   and Path(p).is_file() and not Path(p).is_symlink()]
        except (RuntimeError,OSError):
            paths=[]
        filter_text=self.filter.text().strip().casefold()
        matches=sorted(set(paths),key=lambda p:(p.suffix.lower() in MIDI,
                        p.name.casefold(),str(p)))
        matches=[p for p in matches if filter_text in p.name.casefold()]
        key=(str(self.project_key),filter_text,
             tuple((str(p),p.stat().st_size,p.stat().st_mtime_ns)
                   for p in matches))
        if key==self._catalog_signature and not force:return
        selected={self.files.item(i).data(Qt.UserRole)
                  for i in range(self.files.count())
                  if self.files.item(i).isSelected()}
        self._catalog_signature=key
        self.files.clear()
        for path in matches:
            item=QListWidgetItem(path.name)
            item.setData(Qt.UserRole,str(path))
            item.setToolTip(str(path))
            self.files.addItem(item)
            if str(path) in selected:item.setSelected(True)
        self.status.setText(
            f"{len(matches)} archivos del proyecto disponibles · "
            f"{len(self.session.state['tracks'])} pistas en arreglo.")

    def selected_files(self):
        return [Path(item.data(Qt.UserRole))
                for item in self.files.selectedItems()]

    def selected_track(self):
        tracks=self.session.state["tracks"]
        row=self.track_table.currentRow()
        # Al reconstruir las filas Qt puede preservar la selección pero
        # perder currentIndex(). La EQ debe seguir ligada a la pista elegida.
        if row<0:
            indexes=self.track_table.selectedIndexes()
            if indexes:row=indexes[0].row()
        return tracks[row] if 0<=row<len(tracks) else None

    def _add(self,paths,to_existing=False):
        if not self.project_key:
            self.status.setText("Crea o abre primero un proyecto.")
            return
        chosen=self.selected_track() if to_existing else None
        errors=[]
        added=0
        for file in paths:
            try:
                match=chosen["id"] if chosen is not None else None
                t,c=self.session.add(file,track_id=match)
                added+=1
            except (ValueError,RuntimeError,OSError) as error:
                errors.append(f"{file.name}: {error}")
        self.refresh_timeline()
        self.refresh_catalog(True)
        self.status.setText(
            f"{added} archivo(s) añadidos al arreglo"
            +(f" · {errors[0]}" if errors else ""))

    def add_from_results(self):
        self._add(self.selected_files())

    def add_to_selected_track(self):
        self._add(self.selected_files(),to_existing=True)

    def import_media(self):
        if not self.project_key:return
        files,_=QFileDialog.getOpenFileNames(
            self,"Importar pistas de audio y MIDI",
            str(self.session.project),
            "Audio y MIDI (*.wav *.flac *.mp3 *.ogg *.m4a *.aif *.aiff"
            " *.opus *.mid *.midi *.kar)")
        self._add(files)

    def change_bpm(self,bpm):
        if not self.project_key:return
        if self.session.set_bpm(bpm):
            self.step_sequencer.bpm_label.setText(
                f"{self.session.state['bpm']} BPM · cuadrícula 1/16")
            self.refresh_timeline(self.selected_clip_id)

    def _keep_selected_clip_visible(self):
        if not self.selected_clip_id:return
        tile=next((item for item in self.scene.items()
                   if isinstance(item,ClipTile) and
                   item.clip["id"]==self.selected_clip_id),None)
        if tile is None:return
        from PySide6.QtCore import QPointF
        width=self.timeline.viewport().width()
        height=self.timeline.viewport().height()
        x=tile.pos().x()+min(tile.rect().width()/3.,width*.28)
        y=tile.pos().y()+min(tile.rect().height()/2.,height*.35)
        self.timeline.centerOn(QPointF(x,y))

    ZOOM_H=(.0625,1024.)
    ZOOM_V=(10.,600.)

    @staticmethod
    def _zoom_value(position,bounds):
        lo,hi=bounds
        return lo*(hi/lo)**(position/1000.)

    @staticmethod
    def _zoom_position(value,bounds):
        lo,hi=bounds
        return round(1000*math.log(max(lo,min(hi,value))/lo)/math.log(hi/lo))

    def change_zoom(self,position):
        self._apply_view_zoom(pixels=self._zoom_value(position,self.ZOOM_H))

    def change_vertical_zoom(self,position):
        self._apply_view_zoom(height=round(self._zoom_value(position,self.ZOOM_V)))

    def _arrangement_extent(self):
        beats=max(4.,self.session.end_seconds()*self.session.state["bpm"]/60.)
        return beats

    def _scene_dimensions(self):
        view=self.timeline.viewport()
        beats=self._arrangement_extent()
        if not getattr(self,"_fit_view",False):
            beats=max(64.,beats+16.)
        width=max(view.width(),LEFT+beats*self.pixels_per_beat+12)
        height=max(view.height(),len(self.session.state["tracks"])*self.row_height)
        return width,height

    def _apply_view_zoom(self,pixels=None,height=None,fit=False):
        if not hasattr(self,"_grid_item"):return
        view=self.timeline
        self._fit_view=fit
        old_h,old_v=self.pixels_per_beat,self.row_height
        hb,vb=view.horizontalScrollBar(),view.verticalScrollBar()
        # Anclar la posición visible; no recentrar selección ni mover cabezal.
        beat=max(0.,(hb.value()-LEFT)/old_h)
        row=vb.value()/old_v
        self.pixels_per_beat=old_h if pixels is None else float(pixels)
        self.row_height=old_v if height is None else int(height)
        if not fit and (old_h,old_v)==(self.pixels_per_beat,self.row_height):return
        vertical_changed=old_v!=self.row_height
        view.setUpdatesEnabled(False)
        if vertical_changed:self.track_table.setUpdatesEnabled(False)
        try:
            if vertical_changed:self._resize_track_rows()
            width,total_height=self._scene_dimensions()
            self.scene.setSceneRect(0,0,width,total_height)
            self._grid_item.setRect(0,0,width,total_height)
            for i,bg in enumerate(self._row_backgrounds):
                bg.setRect(0,TOP+i*self.row_height,width,self.row_height-1)
            bpm=self.session.state["bpm"]
            for i,tiles in enumerate(self._tiles_by_row):
                for tile in tiles:tile.resize_for_zoom(i,self.pixels_per_beat,self.row_height,bpm)
            x=LEFT+self.playhead_beat*self.pixels_per_beat
            self._guide_item.setLine(x,0,x,total_height)
            hb.setValue(0 if fit else round(beat*self.pixels_per_beat+(LEFT if beat else 0)))
            vb.setValue(0 if fit else round(row*self.row_height))
            self.track_table.verticalScrollBar().setValue(vb.value())
        finally:
            if vertical_changed:self.track_table.setUpdatesEnabled(True)
            view.setUpdatesEnabled(True)
        self.pinned_bars.update()
        view.viewport().update()

    def _resize_track_rows(self):
        header=self.track_table.verticalHeader()
        header.setDefaultSectionSize(self.row_height)
        for i in range(self.track_table.rowCount()):
            if self.track_table.rowHeight(i)!=self.row_height:self.track_table.setRowHeight(i,self.row_height)
            for col in (1,2,5):
                w=self.track_table.cellWidget(i,col)
                if w is not None:
                    target=min(24,max(7,self.row_height-2))
                    if w.minimumHeight()!=target or w.maximumHeight()!=target:w.setFixedHeight(target)

    def fit_arrangement(self):
        view=self.timeline.viewport()
        n=max(1,len(self.session.state["tracks"]))
        h=max(self.ZOOM_H[0],min(self.ZOOM_H[1],(view.width()-LEFT-20)/self._arrangement_extent()))
        v=max(int(self.ZOOM_V[0]),min(int(self.ZOOM_V[1]),min(view.height(),self.track_table.viewport().height())//n))
        with QSignalBlocker(self.zoom),QSignalBlocker(self.zoom_vertical):
            self.zoom.setValue(self._zoom_position(h,self.ZOOM_H))
            self.zoom_vertical.setValue(self._zoom_position(v,self.ZOOM_V))
        self._apply_view_zoom(h,v,fit=True)
        self.status.setText("Vista encajada: canción completa y pistas")

    def snap_beat(self,beat):
        step=self.grid.currentData()
        if not step:return round(max(0.,float(beat)),4)
        return max(0.,round(float(beat)/step)*step)

    def loop_state(self):
        return self.session.state.setdefault(
            "loop",{"start":4.,"end":32.,"enabled":False})

    def set_loop_range(self,start,end,commit=True):
        """Mover manejadores sin alterar clips ni re-renderizar sonido."""
        start=self.snap_beat(max(0.,float(start)))
        end=self.snap_beat(max(0.,float(end)))
        start=max(0.,start)
        end=max(start+.25,end)
        loop=self.loop_state()
        loop["start"],loop["end"]=start,end
        self._paint_loop()
        if commit:self.commit_loop()

    def commit_loop(self):
        if self.project_key:
            self.session._save()
        self.status.setText(
            f"Bucle: compases {self.loop_state()['start']/4+1:.2f}–"
            f"{self.loop_state()['end']/4+1:.2f} · "
            +("activado" if self.loop_state()["enabled"] else "desactivado"))

    def toggle_loop(self,checked=None):
        loop=self.loop_state()
        loop["enabled"]=(bool(checked) if isinstance(checked,bool)
                         else not loop["enabled"])
        if hasattr(self,"loop_btn"):
            with QSignalBlocker(self.loop_btn):
                self.loop_btn.setChecked(loop["enabled"])
        self._paint_loop()
        self.commit_loop()

    def _paint_loop(self):
        # El bucle no existe como QGraphicsItem: nunca puede desplazarse
        # con el scroll vertical del arreglo.
        if hasattr(self,"pinned_bars"):
            self.pinned_bars.update()

    def _follow_guide_in_view(self):
        if self.zoom.isSliderDown() or self.zoom_vertical.isSliderDown():return
        """Scroll *the timeline*, never stop the playhead at right edge.

        Keep the yellow guide in the rightmost ~25% of the editor during
        playback. On horizontal manual scrolling when paused no auto-scroll
        is applied, preserving independent editing navigation.
        """
        if not getattr(self,"timeline",None):return
        from PySide6.QtCore import QPointF
        scene_x=LEFT+self.playhead_beat*self.pixels_per_beat
        view_x=self.timeline.mapFromScene(QPointF(scene_x,TOP)).x()
        viewport_width=self.timeline.viewport().width()
        if viewport_width<100:return
        limit=int(viewport_width*.76)
        if view_x>limit:
            scroll=self.timeline.horizontalScrollBar()
            new_value=scroll.value()+(view_x-limit)
            scroll.setValue(min(scroll.maximum(),new_value))

    def _update_position(self,beat):
        """Compás.Tiempo.Tick y tres contadores siguen el mismo reloj real."""
        self.playhead_beat=max(0.,float(beat))
        bar=int(self.playhead_beat//4)+1
        local=self.playhead_beat%4
        beat_num=int(local)+1
        tick=max(0,min(479,round((local%1)*480)))
        if hasattr(self,"position_label"):
            self.position_label.setText(f"{bar:03}.{beat_num:02}.{tick:03}")
        for key,value in (("bar",f"{bar:03}"),
                          ("beat",f"{beat_num:02}"),
                          ("tick",f"{tick:03}")):
            if hasattr(self,"counter_labels") and key in self.counter_labels:
                self.counter_labels[key].setText(value)
        if hasattr(self,"_guide_item") and self._guide_item.scene():
            x=LEFT+self.playhead_beat*self.pixels_per_beat
            self._guide_item.setLine(x,0,x,self.scene.sceneRect().height())
        if hasattr(self,"pinned_bars"):
            self.pinned_bars.update()

    def _seek_preview_to_beat(self,beat):
        self._update_position(beat)
        if self._live_audio.active:
            self._live_audio.seek(
                self.session,self.playhead_beat*60./self.session.state["bpm"])
            return
        if (getattr(self.preview,"current_file",None) and
                self._render_ready_signature==self._session_signature()):
            ms=round(self.playhead_beat*60_000/self.session.state["bpm"])
            slider=self.preview.slider
            slider.setValue(max(slider.minimum(),min(slider.maximum(),ms)))
            self.preview.drag_finish()

    def _scroll_to_start(self):
        bar=self.timeline.horizontalScrollBar()
        bar.setValue(bar.minimum())
        if hasattr(self,"pinned_bars"):self.pinned_bars.update()

    def go_to_start(self):
        self.set_playhead(0.)
        self._scroll_to_start()

    def set_playhead(self,beat):
        """Colocar el cabezal con búsqueda efectiva en la mezcla."""
        self._seek_preview_to_beat(self.snap_beat(beat))
        self.status.setText(
            f"Guía del Compositor: compás {self.playhead_beat/4+1:.2f}"
            " · Cortar en guía divide el clip seleccionado.")

    def rename_track(self,row,col):
        tracks=self.session.state["tracks"]
        if col!=0 or row<0 or row>=len(tracks):return
        track=tracks[row]
        name,accepted=QInputDialog.getText(
            self,"Renombrar pista", "Nombre de la pista:",text=track["name"])
        if accepted and name.strip():
            self.session.update_track(track["id"],name=name)
            self.refresh_timeline()

    def refresh_timeline(self,focus_id=None):
        self._sync_master_volume()
        if focus_id is not None:self.selected_clip_id=focus_id
        if self.selected_clip_id:
            try:self.session.clip(self.selected_clip_id)
            except KeyError:self.selected_clip_id=None
        tracks=self.session.state["tracks"]
        saved_track_ids=set(self.selected_track_ids())
        saved_ids=set(self.selected_clip_ids)
        if self.selected_clip_id:saved_ids.add(self.selected_clip_id)
        self.track_meters={}
        with QSignalBlocker(self.track_table):
            self.track_table.clearContents()
            self.track_table.setRowCount(len(tracks))
            for row,track in enumerate(tracks):
                label=QTableWidgetItem(track["name"])
                label.setToolTip(
                    "Doble clic: nombre editable en inspector de la pista")
                label.setData(Qt.UserRole,track["id"])
                label.setFlags(label.flags()&~Qt.ItemIsEditable)
                self.track_table.setItem(row,0,label)
                for col,key in ((1,"mute"),(2,"solo")):
                    box=QPushButton("M" if key=="mute" else "S")
                    box.setObjectName("composer"+key.title()+track["id"])
                    box.setCheckable(True)
                    box.setChecked(track[key])
                    box.setFixedSize(23,23)
                    box.setStyleSheet(
                        "QPushButton{padding:0;background:#192d40;"
                        "border:1px solid #587188;color:#dceaf4;}"
                        "QPushButton:hover{background:#255173;}"
                        "QPushButton:checked{background:"+
                        ("#9b522c" if key=="mute" else "#208363")+
                        ";color:white;border:1px solid #a4efed;}")
                    box.setToolTip(
                        ("Silenciar" if key=="mute" else "Reproducir solo")
                        +" esta pista")
                    box.toggled.connect(
                        lambda flag,k=key,id=track["id"]:
                        self.update_track(id,**{k:flag}))
                    self.track_table.setCellWidget(row,col,box)
                from compositor_meters import LevelMeter
                meter=LevelMeter(self.track_table)
                self.track_meters[track["id"]]=meter
                self.track_table.setCellWidget(row,5,meter)
                from sequencer_arrangement import NeonPan
                for col,key,top in ((3,"volume",200),(4,"pan",100)):
                    if key=="pan":
                        control=NeonPan(self.track_table)
                        control.setWrapping(False)
                        control.setNotchesVisible(False)
                        control.setStyleSheet("QDial {background:transparent;}")
                    else:
                        control=QSlider(Qt.Horizontal,self.track_table)
                    control.setObjectName("composerTrack"+key.title()+track["id"])
                    control.setRange(-100 if key=="pan" else 0,top)
                    control.setTracking(True)
                    control.setValue(round(track[key]*100))
                    control.setAccessibleName(("Panorama" if key=="pan" else "Volumen")+" "+track["name"])
                    control.setToolTip(
                        "Volumen 0–200 %" if key=="volume" else
                        "Panorama -100 izquierda a +100 derecha")
                    control.valueChanged.connect(
                        lambda value,w=control,k=key,id=track["id"]:
                        self._track_mix_changed(id,k,value,w))
                    control.sliderReleased.connect(
                        lambda w=control,k=key,id=track["id"]:
                        self._commit_track_mix(id,k,w))
                    self.track_table.setCellWidget(row,col,control)
            # Conservar la selección (también múltiple) entre refrescos
            # y al mover la guía; no cambiarla al reconstruir la tabla.
            from PySide6.QtCore import QItemSelectionModel
            selection=self.track_table.selectionModel()
            selection.clearSelection()
            for row,track in enumerate(tracks):
                if track["id"] in saved_track_ids:
                    selection.select(self.track_table.model().index(row,0),
                       QItemSelectionModel.Select|QItemSelectionModel.Rows)
            if not saved_track_ids and self.selected_clip_id:
                target=next((i for i,t in enumerate(tracks)
                    if any(c["id"]==self.selected_clip_id
                           for c in t["clips"])),-1)
                if target>=0:self.track_table.selectRow(target)
        self._rebuilding_scene=True
        self.scene.clear()
        self._row_backgrounds=[]
        self._resize_track_rows()
        width,height=self._scene_dimensions()
        self.scene.setSceneRect(0,0,width,height)
        self._grid_item=ComposerGrid(self)
        self._grid_item.setRect(0,0,width,height)
        self.scene.addItem(self._grid_item)
        self._tiles_by_row=[]
        for row in range(len(tracks)):
            track=tracks[row] if row<len(tracks) else None
            y=TOP+row*self.row_height
            background=self.scene.addRect(0,y,width,self.row_height-1,
                QPen(QColor("#124578")),
                QBrush(QColor("#092447" if row%2==0 else "#0a1b39")))
            background.setZValue(-1)
            self._row_backgrounds.append(background)
            if track is None:continue
            self._tiles_by_row.append([])
            for clip in track["clips"]:
                tile=ClipTile(self,track,clip,row,self.pixels_per_beat)
                self.scene.addItem(tile)
                self._tiles_by_row[-1].append(tile)
                if clip["id"] in saved_ids:
                    tile.setSelected(True)
        # Línea de guía amarilla de reproducción/corte (compás relativo).
        x=LEFT+self.playhead_beat*self.pixels_per_beat
        self._guide_item=self.scene.addLine(
            x,0,x,height,QPen(QColor("#ffe77c"),2))
        self._guide_item.setZValue(5)
        # Las barras están ancladas fuera de la escena en ComposerPinnedBars.
        # Al rehacer clips, el tiempo y el bucle siguen visibles y editables.
        self._paint_loop()
        self._rebuilding_scene=False
        self._selection_changed()
        self._read_clip_to_inspector()
        self._refresh_mixer_selection()
        self._sync_clip_loop_button()
        self._refresh_history_controls()
        self._sync_track_mix_controls()
        self._update_position(self.playhead_beat)
        self._refresh_track_highlights()
        self.track_table.viewport().update()

    def select_clip(self,clip_id):
        self.selected_clip_id=clip_id
        self.selected_clip_ids={clip_id}
        self._rebuilding_scene=True
        for tile in self.scene.items():
            if isinstance(tile,ClipTile):
                tile.setSelected(tile.clip["id"]==clip_id)
        self._rebuilding_scene=False
        self._read_clip_to_inspector()
        try:
            track,_=self.session.clip(clip_id)
            row=self.session.state["tracks"].index(track)
            with QSignalBlocker(self.track_table):
                self.track_table.selectRow(row)
        except KeyError:pass
        self._refresh_mixer_selection()
        self._sync_clip_loop_button()

    def _read_clip_to_inspector(self):
        try:track,clip=self.session.clip(self.selected_clip_id)
        except (KeyError,TypeError):
            self.clip_name.setText("Sin clip seleccionado")
            self.apply_clip.setEnabled(False)
            for linked in (*self.clip_slider_rows.values(),
                           *self.dynamics_slider_rows.values()):
                linked.set_edit_enabled(False)
            return
        self.apply_clip.setEnabled(True)
        for linked in (*self.clip_slider_rows.values(),
                       *self.dynamics_slider_rows.values()):
            linked.set_edit_enabled(True)
        self.clip_name.setText(clip["label"][:40])
        for w,value in ((self.clip_beat,clip["beat"]/4+1),
                        (self.clip_offset,clip["offset"]),
                        (self.clip_duration,clip["duration"]),
                        (self.clip_gain,clip.get("gain",1.)),
                        (self.clip_fade_in,clip.get("fade_in",0.)),
                        (self.clip_fade_out,clip.get("fade_out",0.))):
            with QSignalBlocker(w):w.setValue(value)
        for linked in (*self.clip_slider_rows.values(),
                       *self.dynamics_slider_rows.values()):
            linked.sync_from_spin()

    def apply_clip_edit(self):
        if not self.selected_clip_id:return
        try:
            self.session.edit_clip(
                self.selected_clip_id,
                beat=(self.clip_beat.value()-1)*4,
                offset=self.clip_offset.value(),
                duration=self.clip_duration.value(),
                gain=self.clip_gain.value(),
                fade_in=self.clip_fade_in.value(),
                fade_out=self.clip_fade_out.value())
        except (KeyError,ValueError,OSError) as err:
            self.status.setText("Edición: "+str(err))
            return
        # The clip data / fades affect the stream as well as saved project.
        if self._live_audio.active:
            seconds=self._live_audio.position()
            self._live_audio.start(self.session,seconds)
            self.status.setText(
                "Clip editado · mezcla actualizada en reproducción")
        else:
            self.status.setText(
                "Clip editado y guardado · Deshacer disponible")
        self._render_ready_signature=None
        self.refresh_timeline(self.selected_clip_id)

    def split_selected(self):
        # Si hay selección múltiple, dividir sus clips simultáneamente.
        # Si solo hay pistas seleccionadas, dividir los clips que cruzan
        # la guía en TODAS esas pistas. Un único paso de Deshacer.
        ids=self.selected_ids()
        if not ids:
            tracks=set(self.selected_track_ids())
            ids=[clip["id"] for track in self.session.state["tracks"]
                 if track["id"] in tracks for clip in track["clips"]]
        if not ids:
            self.status.setText(
                "Selecciona clips o pistas para dividir en la guía.")
            return
        point=self.playhead_beat
        try:
            new=self.session.split_clips(ids,point)
        except (ValueError,KeyError) as error:
            self.status.setText("División: "+str(error))
            return
        if not new:
            self.status.setText(
                "La guía debe encontrarse dentro del clip, no al inicio o final.")
            return
        self._set_after_edit(new)
        self.status.setText(
            f"{len(new)} clip(s) divididos en compás {point/4+1:.2f}."
            " Deshacer disponible.")

    def delete_selected(self):
        ids=self.selected_ids()
        if not ids:return
        self.session.delete_clips(ids)
        self._set_after_edit([])
        self.status.setText(
            f"{len(ids)} clip(s) eliminados del arreglo; fuentes intactas."
            " Deshacer disponible.")

    def delete_track(self):
        ids=self.selected_track_ids()
        if not ids:return
        self.session.delete_tracks(ids)
        self._set_after_edit([])
        self.status.setText(
            f"{len(ids)} pistas eliminadas del arreglo. Deshacer disponible.")

    def move_track(self,delta):
        t=self.selected_track()
        if t is None:return
        self.session.move_track(t["id"],delta)
        self.refresh_timeline(self.selected_clip_id)

    def _sync_master_volume(self):
        if not hasattr(self,"master_volume"):return
        value=round(self.session.state.get("master_volume",1.)*100)
        with QSignalBlocker(self.master_volume):
            self.master_volume.setValue(value)
        self.master_volume_value.setText(f"{value}%")
        self.master_volume.setEnabled(bool(self.project_key))
        if hasattr(self,"_live_audio"):
            self._live_audio.set_master_volume(value/100.)

    def master_volume_changed(self,value):
        self.master_volume_value.setText(f"{value}%")
        if not self.project_key:return
        self._live_audio.set_master_volume(value/100.)
        if not self.master_volume.isSliderDown():
            self.commit_master_volume()

    def commit_master_volume(self):
        if not self.project_key:return
        try:
            if self.session.update_master_volume(self.master_volume.value()/100.):
                self._render_ready_signature=None
                self._refresh_history_controls()
        except (ValueError,OSError) as error:
            self._sync_master_volume()
            self.status.setText("Volumen máster: "+str(error))

    def _track_mix_changed(self,id,key,value,control):
        if not self.project_key:return
        self._live_audio.set_track_mix(id,key,value/100.)
        if key=="pan":
            control.setToolTip("Panorama: "+("Centro" if value==0 else f"{abs(value)} % "+("izquierda" if value<0 else "derecha")))
        if not control.isSliderDown():
            self._commit_track_mix(id,key,control)

    def _commit_track_mix(self,id,key,control):
        if not self.project_key:return
        # One history entry and atomic project save per gesture, not per sample.
        try:
            self.update_track(id,**{key:control.value()/100.})
            self._refresh_history_controls()
        except (ValueError,OSError) as error:
            value=self.session.track(id)[key]
            self._live_audio.set_track_mix(id,key,value)
            with QSignalBlocker(control):control.setValue(round(value*100))
            self.status.setText("Ajuste de pista: "+str(error))

    def _sync_track_mix_controls(self):
        tracks=self.session.state["tracks"]
        for row,track in enumerate(tracks):
            for col,key in ((1,"mute"),(2,"solo")):
                box=self.track_table.cellWidget(row,col)
                if box is not None:
                    with QSignalBlocker(box):box.setChecked(track[key])
        header=self.track_table.horizontalHeader()
        if hasattr(header,"set_mix_state"):
            header.set_mix_state(tracks)
        for row in getattr(self,"_tiles_by_row",[]):
            for tile in row:tile.sync_track_color()
        self._refresh_mixer_selection()
        self._refresh_history_controls()
        self.track_table.viewport().update()

    def toggle_all_track_mix(self,column):
        key={1:"mute",2:"solo"}.get(column)
        tracks=self.session.state["tracks"]
        if not key or not tracks or not self.project_key:return
        enabled=not all(t[key] for t in tracks)
        try:
            changed=self.session.set_all_track_mix(key,enabled)
            if changed:
                self._live_audio.update_settings(self.session)
                self._render_ready_signature=None
            self._sync_track_mix_controls()
        except (ValueError,OSError) as error:
            self._sync_track_mix_controls()
            self.status.setText("Mute/Solo: "+str(error))

    def update_track(self,id,**changes):
        try:
            modified=self.session.update_track(id,**changes)
        except (ValueError,OSError) as error:
            if not any(k in changes for k in ("mute","solo","color")):raise
            self.refresh_timeline(self.selected_clip_id)
            self.status.setText("Ajuste de pista: "+str(error))
            return
        if not modified:return
        self._live_audio.update_settings(self.session)
        self._render_ready_signature=None
        if any(k in changes for k in ("mute","solo","color")):
            self._sync_track_mix_controls()
        if "color" in changes:self._refresh_track_highlights()
        self.track_table.viewport().update()

    def _invalidate_preview(self):
        if not hasattr(self,"preview"):return
        if hasattr(self,"_live_audio") and self._live_audio.active:
            self._live_audio.stop()
            self.listen_btn.setText("▶")
            self._update_live_meters({})
            self.status.setText("Arreglo modificado: pulsa Reproducir para continuar")
        if (self.preview._qt_active or self.preview._play_process is not None):
            self.preview.stop()
            self._update_meters(None)
            self.status.setText(
                "Mezcla modificada. Pulsa Escuchar para aplicar los cambios.")
        self._render_ready_signature=None

    def _select_row_related_clip(self):
        self._refresh_track_highlights()
        selected=self.selected_track()
        if selected is None:return
        if hasattr(self,"step_sequencer"):
            self.step_sequencer.refresh_destinations(prefer_selected=True)
        # Seleccionar una PISTA no equivale a seleccionar su primer clip.
        # Así, «Dividir pista» trabaja con todos los clips que atraviesan
        # la guía, sin limitarse automáticamente al primero.
        if (self.selected_clip_id is not None and not any(
                c["id"]==self.selected_clip_id
                for c in selected["clips"])):
            self._rebuilding_scene=True
            for tile in self.scene.items():
                if isinstance(tile,ClipTile):tile.setSelected(False)
            self._rebuilding_scene=False
            self.selected_clip_ids.clear()
            self.selected_clip_id=None
            self._read_clip_to_inspector()
        self._refresh_mixer_selection()
        if self.selected_clip_id is None and any(
                self._module_dialogs.get(n) is not None and
                self._module_dialogs[n].isVisible() for n in ("01","02")):
            if selected is not None and selected["clips"]:
                self.select_clip(selected["clips"][0]["id"])

    def open_step_sequencer(self):
        """Mostrar el módulo 03 en su ventana flotante profesional."""
        if not self.project_key:
            self.status.setText("Abre un proyecto antes de crear patrones MIDI")
            return
        self.open_composer_module("03")
        self.step_sequencer.refresh_destinations(prefer_selected=True)
        self.step_sequencer.load_selected(silent=True)
        self.step_sequencer.setFocus(Qt.OtherFocusReason)

    def open_clip_midi(self):
        if not self.selected_clip_id:return
        track,clip=self.session.clip(self.selected_clip_id)
        if track["type"]!="midi":
            self.status.setText("Este clip es audio; edítalo en Vista de audio.")
            return
        self.main.workbench.show_piano_roll(self.session.file_for(clip))
        self.status.setText(
            "MIDI abierto en Piano Roll. Exporta una nueva versión desde "
            "allí y añádela al Compositor cuando esté lista.")

    def _refresh_history_controls(self):
        if hasattr(self,"undo_btn"):
            self.undo_btn.setEnabled(bool(self.session.undo_stack))
        if hasattr(self,"redo_btn"):
            self.redo_btn.setEnabled(bool(self.session.redo_stack))

    def undo(self):
        if self.session.undo():
            self._live_audio.update_settings(self.session)
            self.refresh_timeline(self.selected_clip_id)
        else:
            self.status.setText("No hay más ediciones que deshacer")
        self._refresh_history_controls()

    def redo(self):
        if self.session.redo():
            self._live_audio.update_settings(self.session)
            self.refresh_timeline(self.selected_clip_id)
        else:
            self.status.setText("No hay más ediciones que rehacer")
        self._refresh_history_controls()

    def save(self):
        if self.project_key:
            self.session._save()
            self.status.setText("Arreglo guardado en compositor/arreglo.json")

    def _session_signature(self):
        # El bucle es un parámetro de transporte, no cambia el audio renderizado.
        mix_state={k:v for k,v in self.session.state.items() if k!="loop"}
        return hashlib.sha256(json.dumps(
            mix_state,sort_keys=True,
            ensure_ascii=False).encode("utf8")).hexdigest()

    def _update_meters(self,position):
        """RMS, peak real de ambas salidas; memoria de picos persistente."""
        from compositor_meters import levels_at
        if position is None:
            zero=(0.,0.,0.,0.)
            if hasattr(self,"master_meter"):
                self.master_meter.set_levels(*zero)
            for widget in self.track_meters.values():
                widget.setLevels(zero)
            if hasattr(self,"eq_panel"):
                self.eq_panel.set_audio_levels(zero)
            return
        if hasattr(self,"master_meter"):
            self.master_meter.set_levels(
                *levels_at(self.meter_data.get("__master__",()),position))
        for track_id,widget in self.track_meters.items():
            widget.setLevels(
                levels_at(self.meter_data.get(track_id,()),position))
        if hasattr(self,"eq_panel"):
            self.eq_panel.set_audio_levels(
                levels_at(self.meter_data.get("__master__",()),position))

    def _live_started(self):
        if self._live_audio.active:
            self.listen_btn.setText("Ⅱ")
            self.status.setText("Reproducción multipista directa · búfer bajo")
            self.progress.setRange(0,1)

    def _live_finished(self):
        self.listen_btn.setText("▶")
        self.status.setText("Reproducción finalizada")
        self._update_live_meters({})

    def _live_failed(self,message):
        self.listen_btn.setText("▶")
        self.status.setText("Motor de baja latencia: "+str(message)[:180])
        self._live_audio.stop()
        self._update_live_meters({})

    def toggle_playback(self):
        """Audio/MIDI con lectura directa y CoreAudio, sin render previo.

        El transporte, cabezal y vúmetros comparten el MISMO reloj/bloque
        PCM. Exportaciones permanecen en su motor separado FFmpeg.
        """
        if not self.project_key:return
        if self.worker is not None and self.worker.isRunning():return
        if self._live_audio.active:
            if self._live_audio.pause_resume():
                self.listen_btn.setText(
                    "▶" if self._live_audio.paused else "Ⅱ")
                self.status.setText("En pausa" if self._live_audio.paused
                                    else "Reproduciendo mezcla multipista")
                if self._live_audio.paused:self._update_live_meters({})
            return
        if not any(t["clips"] for t in self.session.audible()):
            self.status.setText("No hay pistas audibles")
            return
        self.preview.stop()  # single output ownership
        loop=self.loop_state()
        if loop["enabled"] and not loop["start"]<=self.playhead_beat<loop["end"]:
            self._update_position(loop["start"])
        seconds=self.playhead_beat*60./self.session.state["bpm"]
        if self._live_audio.start(self.session,seconds):
            self.status.setText("Preparando búfer de audio en directo…")
            self.listen_btn.setText("Ⅱ")

    def pause_playback(self):
        if self._live_audio.active:
            if not self._live_audio.paused:
                self._live_audio.pause_resume()
                self.listen_btn.setText("▶")
                self.status.setText("En pausa")
            self._update_live_meters({})
            return
        if self.preview._qt_active or self.preview._play_process is not None:
            if not self.preview._paused:self.preview.play_pause()
        self._update_live_meters({})

    def _update_live_meters(self,meters):
        """All channels reflect the same exact PCM block the device plays."""
        zero=(0.,0.,0.,0.)
        if hasattr(self,"master_meter"):
            self.master_meter.set_levels(*meters.get("__master__",zero))
            if not meters:self.master_meter.reset_peaks()
        for track_id,widget in self.track_meters.items():
            widget.setLevels(meters.get(track_id,zero))
        if hasattr(self,"eq_panel"):
            self.eq_panel.set_audio_levels(meters.get("__master__",zero))
            if not meters:
                for meter in self.eq_panel.analog:meter.clear_peak()

    def open_midi_recorder(self):
        """El botón rojo abre el grabador MIDI real, sin simular grabaciones."""
        if not self.project_key:
            self.status.setText("Abre un proyecto antes de grabar MIDI")
            return
        tab=getattr(self.main,"piano_roll_pro_tab",None)
        recorder=getattr(tab,"recorder",None) if tab is not None else None
        if recorder is None:
            self.status.setText("Grabación MIDI disponible en Piano Roll")
            return
        self.main.tabs.setCurrentWidget(tab)
        recorder.toggle_record()

    def _follow_playback(self):
        """80ms GUI refresh with device-clock position and block-synced VU."""
        if not self.project_key:return
        if self._live_audio.active:
            if self._live_audio.paused or self._live_audio._waiting:
                self._update_live_meters({})
                return
            seconds=self._live_audio.position()
            beat=seconds*self.session.state["bpm"]/60.
            loop=self.loop_state()
            if loop["enabled"] and beat>=loop["end"]-.015:
                self._seek_preview_to_beat(loop["start"])
                return
            self._update_live_meters(self._live_audio.levels())
            if abs(beat-self.playhead_beat)>.012:
                self._update_position(beat)
            self._follow_guide_in_view()
            return
        # Individual file-preview buttons must not move project playhead.
        # The offline preview is retained only for catalog playback.
        return

    def stop_play(self):
        self._live_audio.stop()
        self.preview.stop()
        self._update_live_meters({})
        self._update_position(0.)
        self._scroll_to_start()
        self.listen_btn.setText("▶")
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.status.setText("Cancelación solicitada.")

    def export_dialog(self):
        """Elegir formato, nombre y carpeta sin cambiar los proyectos ajenos."""
        if not self.project_key:
            self.status.setText("Abre un proyecto antes de exportar")
            return
        if self.worker is not None and self.worker.isRunning():
            self.status.setText("Finaliza la tarea actual antes de exportar")
            return
        if not any(t["clips"] for t in self.session.audible()):
            self.status.setText("No hay clips audibles para exportar")
            return
        from compositor_export import (file_filters,extension_for_filter,
                                       resolve_target,FlexibleExportWorker)
        from datetime import datetime
        default="Compositor_"+datetime.now().strftime("%Y%m%d_%H%M%S")+".wav"
        destination=self.session.project/"resultados"/default
        name,selected=QFileDialog.getSaveFileName(
            self,"Exportar mezcla o pistas MIDI",str(destination),file_filters())
        if not name:return
        target=resolve_target(name,selected)
        ext=target.suffix.lower()
        if ext in (".mid",".midi"):
            midi_count=sum(bool(t["clips"]) and t["type"]=="midi"
                           for t in self.session.audible())
            if not midi_count:
                QMessageBox.warning(self,"Exportación MIDI",
                    "El arreglo no contiene pistas MIDI audibles. "
                    "No es posible convertir pistas de audio a MIDI mediante exportación.")
                return
            if any(t["type"]=="audio" and t["clips"]
                   for t in self.session.audible()):
                decision=QMessageBox.question(
                    self,"Exportación de MIDI",
                    "El archivo MIDI contendrá únicamente las pistas MIDI "
                    "audibles. Las pistas de audio no se pueden incrustar "
                    "en un archivo MIDI. ¿Continuar?")
                if decision!=QMessageBox.Yes:return
        try:
            target.parent.mkdir(parents=True,exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self,"Carpeta de exportación",str(exc))
            return
        self.worker=FlexibleExportWorker(self.session,target,self)
        self.worker.finished_export.connect(self._export_finished)
        self.progress.setRange(0,0)
        self.status.setText("Exportando "+ext+" a "+str(target)+" …")
        self.worker.start()

    def _export_finished(self,path,error):
        self.progress.setRange(0,1)
        self.progress.setValue(0 if error else 1)
        if error:
            self.status.setText("Error al exportar: "+error[:160])
            return
        self.refresh_catalog(True)
        try:self.main.studio_home.refresh(force=True)
        except (RuntimeError,AttributeError):pass
        self.status.setText("Exportación completada: "+str(path))

    def start_render(self,preview):
        if not self.project_key:return
        if self.worker is not None and self.worker.isRunning():
            self.status.setText("Ya se está renderizando un arreglo.")
            return
        if not any(t["clips"] for t in self.session.audible()):
            self.status.setText("No hay clips audibles.")
            return
        self.preview.stop()
        self._update_meters(None)
        if preview:
            out=self.session.folder/"cache"/"preescucha_compositor.wav"
        else:
            from datetime import datetime
            name=("Compositor_"+
                  datetime.now().strftime("%Y%m%d_%H%M%S_%f")+".wav")
            root=self.session.project/"resultados"
            from task_staging import unique_dest
            out=unique_dest(root,name)
        self._render_requested_signature=self._session_signature()
        meter_file=(
            self.session.folder/"cache"/"vumetros_compositor.json"
            if preview else None)
        self.worker=MixWorker(
            self.session,out,preview,parent=self,meter_file=meter_file)
        self.worker.finished_mix.connect(self._render_done)
        self.progress.setRange(0,0)
        self.status.setText("Renderizando pistas y MIDI con FluidSynth / FFmpeg…")
        self.worker.start()

    def _render_done(self,path,preview,error):
        self.progress.setRange(0,1)
        self.progress.setValue(0 if error else 1)
        if error:
            self.status.setText("Render: "+error[:180])
            return
        self.status.setText("Mezcla "+("preparada para escucha." if preview
                            else "exportada a Resultados: "+Path(path).name))
        if preview:
            # Bus de audio real por pista y salida master pos-limitador.
            meter_file=self.session.folder/"cache"/"vumetros_compositor.json"
            try:
                data=json.loads(meter_file.read_text(encoding="utf8"))
                self.meter_data=(
                    data["tracks"] if data.get("version")==1 else {})
            except (OSError,ValueError,KeyError,TypeError):
                self.meter_data={}
            self._render_ready_signature=self._render_requested_signature
            if self.preview.load(path,autoplay=True):
                # El render se genera desde cero, pero la reproducción
                # inicia desde el rango solicitado una vez cargada la mezcla.
                begin=self.loop_state()["start"] if self.loop_state()["enabled"] else self.playhead_beat
                if begin>0:
                    QTimer.singleShot(120,
                       lambda:self._seek_preview_to_beat(begin)
                       if self.preview.current_file and self.project_key else None)
        else:
            self.main.studio_home.refresh(force=True)
            self.refresh_catalog(True)

    def _fit_new_transport_controls(self):
        """One-row responsive header: buttons 01–04 NEVER overlap the VU.

        Preserve the approved full-size display at 1920px; compact only the
        decorative spacing and control widths when the app is narrower.
        This changes the Compositor tab, not the global Mac transports.
        """
        if not all(hasattr(self,name) for name in
            ("add_tracks_btn","import_btn","grid","zoom",
             "zoom_vertical","export_btn","master_meter",
             "position_label","tempo","loop_btn","float_buttons")):
            return
        compact=self.width()<1580
        very_compact=self.width()<1320
        mode=2 if very_compact else 1 if compact else 0
        if getattr(self,"_transport_compact_state",None)==mode:return
        self._transport_compact_state=mode
        display=self.position_label.parentWidget()
        tempo_panel=self.tempo.parentWidget()
        layout=display.layout()
        if mode:
            display.setFixedWidth(232 if very_compact else 244)
            layout.setContentsMargins(5,2,5,2)
            layout.setSpacing(3)
            self.position_label.setFixedWidth(117 if very_compact else 128)
            self.position_label.setStyleSheet(
                "font-family:Menlo,monospace;font-weight:800;"
                "font-size:17px;color:#55f3fb;min-width:0px;")
            tempo_panel.setFixedWidth(95 if very_compact else 100)
            self.tempo.setFixedWidth(45 if very_compact else 47)
            tempo_panel.layout().setContentsMargins(3,2,3,2)
            tempo_panel.layout().setSpacing(2)
            self.loop_btn.setFixedWidth(68 if very_compact else 70)
            for b in self.float_buttons.values():
                b.setFixedSize(26 if very_compact else 28,28)
            self.add_tracks_btn.setText("+")
            self.import_btn.setText("Imp.")
            sizes=(35,44,45,58 if very_compact else 82,
                   58 if very_compact else 82,58 if very_compact else 70,116 if very_compact else 133)
        else:
            display.setFixedWidth(301)
            layout.setContentsMargins(10,2,10,2)
            layout.setSpacing(8)
            self.position_label.setFixedWidth(167)
            self.position_label.setStyleSheet("")
            tempo_panel.setFixedWidth(128)
            self.tempo.setFixedWidth(59)
            tempo_panel.layout().setContentsMargins(7,3,7,3)
            tempo_panel.layout().setSpacing(5)
            self.loop_btn.setFixedWidth(89)
            for b in self.float_buttons.values():
                b.setFixedSize(32,30)
            self.add_tracks_btn.setText("+ Añadir")
            self.import_btn.setText("Importar")
            sizes=(60,65,52,82,82,70,164)
        add,imp,grid,zoom_h,zoom_v,export,meter=sizes
        self.add_tracks_btn.setFixedWidth(add)
        self.import_btn.setFixedWidth(imp)
        self.grid.setFixedWidth(grid)
        self.zoom.setFixedWidth(zoom_h)
        self.zoom_vertical.setFixedWidth(zoom_v)
        self.export_btn.setFixedWidth(export)
        self.master_meter.setMinimumWidth(max(75,meter-(42 if mode else 0)))
        self.master_volume.setFixedWidth(48 if very_compact else 61 if compact else 82)
        if hasattr(self,"midi_editor_btn"):
            self.midi_editor_btn.setFixedWidth(49 if very_compact else 70 if mode else 86)
            self.midi_editor_btn.setText("MIDI" if very_compact else "Editor MIDI")
            self.master_meter.setMinimumWidth(max(90,meter-(43 if mode else 0)))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"add_tracks_btn"):
            self._fit_new_transport_controls()
        if hasattr(self,"track_table"):
            # Volumen y panorama siguen al lado de M/S como en la referencia.
            # Solo se ocultan si el Compositor se estrecha de forma extrema.
            compact=self.width()<1150
            self.track_table.setColumnHidden(3,compact)
            self.track_table.setColumnHidden(4,compact)
            self.track_table.setColumnHidden(5,False)

    def closeEvent(self,event):
        if hasattr(self,"step_sequencer") and not self.step_sequencer.shutdown():
            event.ignore()
            return
        if hasattr(self,"_live_audio"):self._live_audio.close()
        for dialog in list(self._module_dialogs.values()):
            dialog.close()
        self.stop_play()
        if self.worker is not None and self.worker.isRunning():
            if not self.worker.wait(4500):
                self.status.setText(
                    "Terminando proceso de audio; repite el cierre.")
                event.ignore()
                return
        self._preview_timer.stop()
        self._transport_timer.stop()
        self._preview_pool.shutdown(wait=False,cancel_futures=True)
        super().closeEvent(event)
