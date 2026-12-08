"""Segment-based MIDI arrangement workspace; no piano keyboard or note grid."""
import copy, math, uuid, sys
from PySide6.QtCore import Qt, QRectF, QRect, QLine, QSignalBlocker, QSize, QEvent
from PySide6.QtGui import QColor, QPainter, QPen, QShortcut, QKeySequence, QPixmap
from PySide6.QtWidgets import (QAbstractScrollArea,QWidget,QVBoxLayout,QHBoxLayout,QLabel,
 QPushButton,QSpinBox,QSlider,QDial,QComboBox,QDialog,QDialogButtonBox,QTableWidget,QTableWidgetItem,
 QHeaderView,QAbstractItemView,QMenu,QMessageBox,QInputDialog,QGridLayout,QSizePolicy,QTabBar,QAbstractButton)
import mido
from piano_roll import note_name
from sequencer_record_level import DEFAULT_TRACK_VOLUME

COLORS=("#087fbb","#255fd4","#b72c97","#18a06e","#b48019","#7853c4")
def ident():return uuid.uuid4().hex
def regions(track,bar):
    groups={}
    prev=None;end=-1
    for n in sorted(track["notes"],key=lambda n:(n["start"],n["end"])):
        if not n.get("_seq_segment"):
            if prev is None or n["start"]-end>=bar:prev=ident()
            n["_seq_segment"]=prev
        prev=n["_seq_segment"];end=max(end,n["end"])
        groups.setdefault(prev,[]).append(n)
    return [(key,min(n["start"] for n in ns),max(n["end"] for n in ns),ns) for key,ns in groups.items()]

class TrackMeter(QWidget):
    def __init__(self,parent):
        super().__init__(parent);self.levels=(0.,0.);self.held=[0.,0.]
        self.setToolTip("L/R · pico PCM posfader y paneo · dBFS · máximo retenido hasta pulsar")
    def set_levels(self,values):
        prev=self.levels;self.levels=tuple(values[2:4]) if values else (0.,0.)
        old=self.held;self.held=[max(v,h) for v,h in zip(values[4:6] if values and len(values)>=6 else self.levels,self.held)]
        if self.held!=old:self._peak_tip()
        if self.isVisible() and (prev!=self.levels or old!=self.held):self.update()
    def _peak_tip(self):
        fmt=lambda x:f"{20*math.log10(x):.1f}" if x>0 else "−∞"
        self.setToolTip(f"Pico máximo L {fmt(self.held[0])} / R {fmt(self.held[1])} dBFS · posfader y paneo · clic para reiniciar")
    def mousePressEvent(self,event):
        self.held=list(self.levels);self._peak_tip();self.update()
    def paintEvent(self,event):
        from studio_vu_unified import db_fraction
        from PySide6.QtGui import QFont
        p=QPainter(self);p.fillRect(self.rect(),QColor("#041321"))
        top=3;h=max(1,self.height()-6);n=min(24,max(4,h//2))
        for c,level in enumerate(self.levels):
            x=1+c*6
            for j in range(n):
                db=-60+60*(j+1)/n
                color=("#44ff9b" if db<=-12 else "#e6f45a" if db<=-3 else "#ff4d68") if j/n<db_fraction(level) and level>0.001 else "#183c50"
                p.fillRect(QRectF(x,top+h-(j+1)*h/n,5,max(1,h/n-.6)),QColor(color))
            if self.held[c]>=.001:p.fillRect(QRectF(x,top+h*(1-db_fraction(self.held[c])),5,1.5),QColor("#ffffff"))
        p.setFont(QFont("Menlo",7 if self.height()>=40 else 6));p.setPen(QColor("#94efff"))
        marks=(0,-12,-24,-36,-48,-60) if h>=65 else (0,-30,-60) if h>=25 else (0,-60)
        for db in marks:
            y=top+h*(-db/60);p.drawLine(13,round(y),16,round(y));p.drawText(QRectF(17,max(0,min(self.height()-9,y-4)),26,9),Qt.AlignLeft|Qt.AlignVCenter,str(db))
        p.end()

class NeonPan(QDial):
    def paintEvent(self,event):
        from PySide6.QtGui import QPen
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        size=min(self.width(),self.height())-4
        if size<5:return
        center=self.rect().center();r=size/2;rect=QRectF(center.x()-r,center.y()-r,size,size)
        p.setPen(QPen(QColor("#285b88"),2));p.setBrush(QColor("#0b2747"));p.drawEllipse(rect)
        p.setPen(QPen(QColor("#386684"),2));p.drawArc(rect.adjusted(1,1,-1,-1),225*16,-270*16)
        angle=90-135*self.value()/100
        p.setPen(QPen(QColor("#39effa"),2));p.drawArc(rect.adjusted(1,1,-1,-1),90*16,round((angle-90)*16))
        rad=math.radians(angle);x=center.x()+math.cos(rad)*r*.74;y=center.y()-math.sin(rad)*r*.74
        p.setPen(QPen(QColor("#a0fff0"),2,Qt.SolidLine,Qt.RoundCap));p.drawLine(center.x(),center.y(),round(x),round(y));p.end()
class LaneMix(QWidget):
    def __init__(self,a,i):
        super().__init__(a.viewport());self.a=a;self.i=i
        self.meter=TrackMeter(self);self.meter.setGeometry(1,1,43,66)
        self.volume=QSlider(Qt.Horizontal,self);self.volume.setRange(0,100);self.volume.setGeometry(20,12,76,20)
        self.vol_label=QLabel(self);self.vol_label.setGeometry(20,0,80,13)
        self.pan=NeonPan(self);self.pan.setRange(-100,100);self.pan.setNotchesVisible(False);self.pan.setGeometry(20,32,33,33)
        self.pan_label=QLabel(self);self.pan_label.setGeometry(55,37,50,25)
        for label in (self.vol_label,self.pan_label):label.setStyleSheet("color:#b4dbea;font-size:10px;background:transparent;")
        self.setStyleSheet("QDial {background:transparent;} QSlider::groove:horizontal {height:4px;background:#274f6b;} QSlider::sub-page:horizontal {background:#4cd5db;} QSlider::handle:horizontal {background:#a6f0ee;width:9px;margin:-3px 0;border-radius:3px;}")
        self._drag={}
        for control,key in ((self.volume,"_seq_volume"),(self.pan,"_seq_pan")):
            control.sliderPressed.connect(lambda k=key:self._drag.__setitem__(k,False))
            control.sliderReleased.connect(lambda k=key:self._drag.pop(k,None))
            control.valueChanged.connect(lambda val,k=key:self.change(k,val))
        self.volume.setToolTip("Volumen de pista (no modifica los eventos MIDI existentes)")
        self.pan.setToolTip("Panorama de pista · centro = 0")
        self.sync()
        for widget in (self,self.meter,self.volume,self.pan,self.vol_label,self.pan_label):
            widget.setContextMenuPolicy(Qt.CustomContextMenu)
            widget.customContextMenuRequested.connect(lambda pt,w=widget:self.a.track_context(w.mapToGlobal(pt),self.i))
    def layout_for_height(self,h):
        self.meter.setGeometry(0,0,42,max(8,h))
        full=h>=65
        self.vol_label.setVisible(full);self.pan_label.setVisible(full)
        if full:
            self.vol_label.setGeometry(45,0,85,13);self.volume.setGeometry(45,13,83,19)
            self.pan.setGeometry(45,32,33,33);self.pan_label.setGeometry(80,35,48,26)
        elif h>=36:
            self.volume.setGeometry(44,0,85,15)
            size=min(29,h-15);self.pan.setGeometry(44,15,size,size)
            self.pan_label.setGeometry(76,15,53,max(16,h-15));self.pan_label.show()
        else:
            self.volume.setGeometry(44,0,57,max(12,h))
            size=min(30,max(12,h));self.pan.setGeometry(101,max(0,(h-size)//2),size,size)
    def sync(self):
        if not 0<=self.i<len(self.a.e.tracks):return
        t=self.a.e.tracks[self.i]
        with QSignalBlocker(self.volume):self.volume.setValue(round(t.get("_seq_volume",DEFAULT_TRACK_VOLUME)*100))
        with QSignalBlocker(self.pan):self.pan.setValue(round(t.get("_seq_pan",0.)*100))
        self.labels()
    def labels(self):
        self.vol_label.setText(f"VOL {self.volume.value()}%")
        value=self.pan.value();self.pan_label.setText("PAN\n"+("C" if not value else f"{abs(value)} {'I' if value<0 else 'D'}"))
    def change(self,key,value):
        checkpoint=not self._drag.get(key,False)
        self.a.e.set_track_mix(self.i,key,value/100,checkpoint)
        if key in self._drag:self._drag[key]=True
        self.labels()
class Arrangement(QAbstractScrollArea):
    HEAD=468; MIX=140; CYCLE_H=17; RULER=44; ROW=80
    def __init__(self,e):
        super().__init__(e);self.e=e;self.scale=78.;self.ROW=80;self._fit_x=False;self._fit_y=False;self.mix_controls={};self.track_levels={};self.cache=[];self.instruments=[];self.selected=set();self.drag=None;self.delta=0;self.drop_track=None;self.clipboard=[];self.play_tick=0;self._bar_ticks=1920;self._last_tick=0;self._paint_revision=0;self._layer=None;self._layer_key=None;self._cycle_drag=None;self._cycle_preview=None
        self.setMinimumHeight(250);self.setFocusPolicy(Qt.StrongFocus);self.viewport().setMouseTracking(True)
        for sb in (self.horizontalScrollBar(),self.verticalScrollBar()):sb.valueChanged.connect(self.viewport().update)
        self.verticalScrollBar().valueChanged.connect(self._place_mix)
        self.setToolTip("Selecciona segmentos; Ctrl/Cmd para selección múltiple. Arrastra para mover; doble clic para editar eventos de nota.")
    def px(self,t):return self.HEAD+t*self.scale/self._bar_ticks-self.horizontalScrollBar().value()
    def tick(self,x):return max(0,round((x-self.HEAD+self.horizontalScrollBar().value())*self._bar_ticks/self.scale))
    def row(self,y):return (int(y)-self.RULER+self.verticalScrollBar().value())//self.ROW
    def refresh(self):
        self._bar_ticks=max(1,self.e.measure_ticks());self._last_tick=self.e.last_tick();self._paint_revision+=1
        self.cache=[regions(t,self._bar_ticks) for t in self.e.tracks]
        from compositor_midi_editor import track_program
        from soundfont_catalog import presets
        banks={};self.instruments=[]
        for tr in self.e.tracks:
            if not tr.get("channels"):self.instruments.append("Mapa / eventos globales");continue
            bank=tr.get("_seq_bank") or self.e.general_bank
            if bank not in banks:
                try:banks[bank]={(b,p):n for b,p,n in presets(bank)}
                except (ValueError,OSError):banks[bank]={}
            b,p=track_program(tr);self.instruments.append(banks[bank].get((b,p),f"Banco {b} · Prog. {p}"))
        self.selected&={(i,k) for i,rs in enumerate(self.cache) for k,*_ in rs}
        self.ranges();self._sync_mix();
        if self._fit_x:self.fit()
        if self._fit_y:self._apply_fit_tracks()
        self.viewport().update()
    def _sync_mix(self):
        channels={i for i,t in enumerate(self.e.tracks) if t.get("channels")}
        for i in list(self.mix_controls):
            if i not in channels:self.mix_controls.pop(i).deleteLater()
        for i in channels:
            if i not in self.mix_controls:self.mix_controls[i]=LaneMix(self,i)
            else:self.mix_controls[i].sync()
        self._place_mix()
    def _place_mix(self,*_):
        if not hasattr(self,"mix_controls"):return
        vs=self.verticalScrollBar().value();height=self.viewport().height()
        for i,w in self.mix_controls.items():
            y=self.RULER+i*self.ROW-vs
            # Hide controls outside visible tracks; clip partially visible top to avoid ruler overlap.
            if y<self.RULER or y+self.ROW>height+1:
                if not w.isHidden():w.hide()
                continue
            geo=QRect(self.HEAD-self.MIX+2,y+1,self.MIX-4,max(9,self.ROW-2))
            if w.geometry()!=geo:w.setGeometry(geo)
            if getattr(w,"_last_layout_height",None)!=geo.height():
                w.layout_for_height(geo.height());w._last_layout_height=geo.height()
            if w.isHidden():w.show()
    def reset_track_meters(self):
        for w in self.mix_controls.values():w.meter.held=[0.,0.];w.meter.set_levels(None);w.meter._peak_tip()
    def set_track_levels(self,levels):
        self.track_levels=levels
        for i,w in self.mix_controls.items():w.meter.set_levels(levels.get(str(i)))
    def ranges(self):
        w=self.viewport().width();h=self.viewport().height();bar=self._bar_ticks
        length=max(1,math.ceil(max(self._last_tick,self.play_tick)/bar)) if self._fit_x else max(16,math.ceil(max(self._last_tick,self.play_tick)/bar)+8)
        self.horizontalScrollBar().setPageStep(max(1,w-self.HEAD))
        self.horizontalScrollBar().setRange(0,max(0,round(length*self.scale)-max(1,w-self.HEAD)))
        self.verticalScrollBar().setPageStep(max(1,h-self.RULER))
        self.verticalScrollBar().setSingleStep(max(1,self.ROW//2))
        self.verticalScrollBar().setRange(0,max(0,len(self.cache)*self.ROW-max(1,h-self.RULER)))
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self._fit_x:self.fit()
        if self._fit_y:self._apply_fit_tracks()
        self.ranges();self._place_mix()
    def fit(self):
        self._fit_x=True
        bars=max(1,math.ceil(self._last_tick/self._bar_ticks))
        self.scale=max(.001,min(360.,(self.viewport().width()-self.HEAD-6)/bars))
        if hasattr(self.e,"horizontal_zoom"):
            with QSignalBlocker(self.e.horizontal_zoom):self.e.horizontal_zoom.setValue(round(10*math.log2(self.scale)))
        self.horizontalScrollBar().setValue(0);self.ranges();self.viewport().update()
    def set_zoom(self,value):
        self._fit_x=False;self.scale=2**(value/10);self.ranges();self.viewport().update()
    def set_vertical_zoom(self,value):
        self._fit_y=False;old=self.ROW
        anchor=self.verticalScrollBar().value()/max(1,old)
        self.ROW=max(14,min(144,int(value)))
        self.ranges();self.verticalScrollBar().setValue(round(anchor*self.ROW))
        self._place_mix();self.viewport().update()
    def _apply_fit_tracks(self):
        height=max(14,min(144,(self.viewport().height()-self.RULER)//max(1,len(self.cache))))
        self.ROW=height
        if hasattr(self.e,"vertical_zoom"):
            with QSignalBlocker(self.e.vertical_zoom):self.e.vertical_zoom.setValue(height)
            self.e.vertical_zoom_value.setText(f"{height} px")
        self.ranges();self.verticalScrollBar().setValue(0);self._place_mix();self.viewport().update()
    def fit_tracks(self):
        self._fit_y=True;self._apply_fit_tracks();self.fit()
    def _header_rects(self,i):
        y=self.RULER+i*self.ROW-self.verticalScrollBar().value()
        if self.ROW<45:
            h=max(10,min(19,self.ROW-4));yy=y+(self.ROW-h)/2
            return (QRectF(self.HEAD-self.MIX-112,yy,19,h),QRectF(self.HEAD-self.MIX-91,yy,19,h),QRectF(self.HEAD-self.MIX-70,yy,19,h),
                    QRectF(self.HEAD-self.MIX-48,yy,43,h))
        return (QRectF(self.HEAD-self.MIX-77,y+3,22,18),QRectF(self.HEAD-self.MIX-52,y+3,22,18),QRectF(self.HEAD-self.MIX-27,y+3,22,18),
                QRectF(self.HEAD-self.MIX-58,y+self.ROW-21,51,18))
    def _instrument_rect(self,i):
        y=self.RULER+i*self.ROW-self.verticalScrollBar().value()
        if self.ROW<45:
            h=max(10,min(19,self.ROW-4));return QRectF(140,y+(self.ROW-h)/2,self.HEAD-self.MIX-257,h)
        return QRectF(8,y+self.ROW-21,self.HEAD-self.MIX-73,18)
    def set_position(self,tick,follow=False):
        old=self.play_tick;oldx=round(self.px(old));self.play_tick=tick
        if tick==0 and old!=0:self.horizontalScrollBar().setValue(0)
        if old==tick:return
        x=round(self.px(tick));w=self.viewport().width()
        if follow and (x<self.HEAD or x>w-30) and not self._fit_x:
            if tick>self._last_tick:self.ranges()
            self.horizontalScrollBar().setValue(max(0,round(tick*self.scale/self._bar_ticks-(w-self.HEAD)*.25)))
            x=round(self.px(tick))
        # Only redraw the two thin playhead strips, not all musical content.
        h=self.viewport().height()
        if oldx>=self.HEAD:self.viewport().update(QRect(oldx-2,0,5,h))
        if x>=self.HEAD:self.viewport().update(QRect(x-2,0,5,h))
    def paintEvent(self,event):
        vp=self.viewport();w=vp.width();h=vp.height()
        if w<=0 or h<=0:return
        # Cache everything except the moving playhead. Track meters are actual child widgets.
        key=(w,h,vp.devicePixelRatioF(),self._paint_revision,self.scale,self.ROW,
             self.horizontalScrollBar().value(),self.verticalScrollBar().value(),self.e.track_index,
             frozenset(self.selected),bool(self.drag),self.delta,
             self.e.loop_toggle.isChecked(),self.e.loop_start_tick,self.e.loop_end_tick,self._cycle_preview,self.e.quant_ticks,
             tuple((bool(t.get("_seq_mute")),bool(t.get("_seq_solo")),t.get("_seq_bank")) for t in self.e.tracks))
        if self._layer_key!=key or self._layer is None:
            dpr=vp.devicePixelRatioF()
            layer=QPixmap(max(1,round(w*dpr)),max(1,round(h*dpr)));layer.setDevicePixelRatio(dpr)
            p=QPainter(layer);p.setFont(vp.font());self._paint_static(p,w,h);p.end()
            self._layer=layer;self._layer_key=key
        p=QPainter(vp);p.drawPixmap(0,0,self._layer)
        x=round(self.px(self.play_tick))
        if self.HEAD<=x<w:
            p.setPen(QPen(QColor("#ffcc64"),2));p.drawLine(x,0,x,h)
        self._paint_cycle_guides(p,w,h)
        p.end()
    def _cycle_guides(self):
        if self._cycle_drag is None or self._cycle_preview is None:return ()
        mode,anchor,_,_=self._cycle_drag;lo,hi=self._cycle_preview
        if mode=="move":return (lo,hi)
        if mode=="start":return (lo,)
        if mode=="end":return (hi,)
        return (lo if lo<anchor else hi,)
    def _paint_cycle_guides(self,p,w,h):
        p.save();p.setClipRect(self.HEAD,0,max(0,w-self.HEAD),h)
        for tick in self._cycle_guides():
            x=round(self.px(tick))
            if self.HEAD<=x<w:
                p.setPen(QPen(QColor("#041829"),4));p.drawLine(x,self.CYCLE_H,x,h)
                p.setPen(QPen(QColor("#a3fff1"),2,Qt.DashLine));p.drawLine(x,self.CYCLE_H,x,h)
        p.restore()
    def _paint_static(self,p,w,h):
        p.fillRect(0,0,w,h,QColor("#091d34"))
        vs=self.verticalScrollBar().value();bar=self._bar_ticks
        scroll=self.horizontalScrollBar().value();factor=self.scale/bar
        px=lambda t:self.HEAD+t*factor-scroll
        p.setPen(QColor("#83f4ff"));p.drawText(8,22,"PISTA / INSTRUMENTO")
        p.save();p.setClipRect(self.HEAD,0,max(0,w-self.HEAD),h)
        start=max(0,int(self.horizontalScrollBar().value()/self.scale));step=max(1,math.ceil(43/self.scale))
        for b in range(start-start%step,start+int((w-self.HEAD)/self.scale)+step+2,step):
            x=round(px(b*bar));p.setPen(QColor("#265d8a"));p.drawLine(x,self.RULER,x,h);p.setPen(QColor("#95cee3"));p.drawText(x+4,self.RULER-5,str(b+1))
        quant=self.e.quant_ticks;division_lines=[]
        if quant and quant*factor>=7:
            first=max(0,math.floor(scroll/factor/quant));last=math.ceil((scroll+w-self.HEAD)/factor/quant)
            division_lines=[(round(px(j*quant)),j*quant%bar==0) for j in range(first,last+1)]
        # Dedicated region lane above the time ruler. Remains visible when off.
        p.fillRect(QRectF(self.HEAD,0,max(0,w-self.HEAD),self.CYCLE_H),QColor("#08172d"))
        if self.e.midi:
            lo,hi=self._cycle_preview or (self.e.loop_start_tick,self.e.loop_end_tick)
            a,b=px(lo),px(hi);active=self.e.loop_toggle.isChecked() or self._cycle_preview is not None
            left=max(self.HEAD,a);right=min(w,b)
            if right>left:
                p.setBrush(QColor("#f1be4b" if active else "#4a3c30"));p.setPen(QPen(QColor("#ffe3a2" if active else "#b28659"),1))
                p.drawRoundedRect(QRectF(left,2,right-left,self.CYCLE_H-4),2,2)
                for edge in (a,b):
                    if self.HEAD<=edge<=w:
                        p.setPen(QPen(QColor("#fff5c9" if active else "#c9a785"),2));p.drawLine(round(edge),2,round(edge),self.CYCLE_H-2)
                if right-left>=77:
                    p.setPen(QColor("#182131" if active else "#f5d49f"))
                    p.drawText(QRectF(left+5,1,right-left-10,self.CYCLE_H-2),Qt.AlignCenter,f"BUCLE {lo//bar+1} – {hi//bar+1}")
        p.setPen(QColor("#3875a0"));p.drawLine(self.HEAD,self.CYCLE_H,w,self.CYCLE_H)
        p.save();p.setClipRect(self.HEAD,self.RULER,max(0,w-self.HEAD),max(0,h-self.RULER))
        for i in range(max(0,vs//self.ROW),min(len(self.cache),(vs+h)//self.ROW+1)):
            y=self.RULER+i*self.ROW-vs
            p.fillRect(self.HEAD,y,w-self.HEAD,self.ROW-1,QColor("#142e59" if i%2 else "#0b2448"))
            # Regenerate the grid above the background of each track.
            for b in range(start-start%step,start+int((w-self.HEAD)/self.scale)+step+2,step):
                x=round(px(b*bar));p.setPen(QColor("#265d8a"));p.drawLine(x,y,x,y+self.ROW)
            if division_lines:
                p.setPen(QColor("#1d4265"));p.drawLines([QLine(x,y,x,y+self.ROW) for x,major in division_lines if not major])
            for key,a,b,ns in self.cache[i]:
                selected=(i,key) in self.selected
                shift=self.delta if selected and self.drag else 0
                xx=px(a+shift);ww=max(5,px(b+shift)-xx)
                if xx+ww<self.HEAD or xx>w:continue
                pad=min(5,max(1,self.ROW//8));rect=QRectF(xx,y+pad,ww,self.ROW-2*pad);color=QColor(COLORS[i%len(COLORS)])
                p.setBrush(color);p.setPen(QPen(QColor("#ffdc82") if selected else color.lighter(145),2 if selected else 1));p.drawRoundedRect(rect,3,3)
                if ww>40 and self.ROW>=18:
                    p.save();p.setClipRect(rect);p.setPen(QColor("#f4faff"));p.drawText(rect.adjusted(4,0,-3,-max(0,self.ROW//2-5) if self.ROW>=35 else 0),Qt.AlignLeft|Qt.AlignVCenter,self.e.tracks[i]["name"]+" · "+str(len(ns))+" notas")
                    p.setPen(QColor("#d7f7f6"))
                    # Small silhouette of rhythmic attacks, not a piano roll.
                    stride=max(1,len(ns)//150)
                    if self.ROW>=35:
                        xs={round(px(n["start"]+shift)) for n in ns[::stride]}
                        lines=[QLine(nx,y+self.ROW//2+3,nx,y+self.ROW-8) for nx in xs if self.HEAD<=nx<=w]
                        if lines:p.drawLines(lines)
                    p.restore()
        p.restore()
        p.restore()
        p.save();p.setClipRect(0,self.RULER,self.HEAD,max(0,h-self.RULER))
        for i in range(max(0,vs//self.ROW),min(len(self.cache),(vs+h)//self.ROW+1)):
            y=self.RULER+i*self.ROW-vs;tr=self.e.tracks[i]
            p.fillRect(0,y,self.HEAD-1,self.ROW-1,QColor("#155a87" if i==self.e.track_index else "#102c51"))
            m,sfsolo,rec,sf=self._header_rects(i)
            p.setPen(QColor("#e4f5ff"))
            compact=self.ROW<45;namew=127 if compact else self.HEAD-self.MIX-95
            name=p.fontMetrics().elidedText(f"{i+1:02}  {tr['name']}",Qt.ElideRight,namew)
            p.drawText(QRectF(9,y if compact else y+3,namew,self.ROW if compact else 20),Qt.AlignVCenter|Qt.AlignLeft,name)
            ch=",".join(str(c+1) for c in tr.get("channels",[])) or "—"
            instrument=f"CH {ch} · {self.instruments[i]}"
            field=self._instrument_rect(i)
            if tr.get("channels"):
                p.setPen(QColor("#407a98"));p.setBrush(QColor("#16394e"));p.drawRoundedRect(field,3,3)
                p.setPen(QColor("#b9e7f5"));p.drawText(field.adjusted(4,0,-16,0),Qt.AlignLeft|Qt.AlignVCenter,
                          p.fontMetrics().elidedText(instrument,Qt.ElideRight,int(field.width()-23)))
                p.drawText(field.adjusted(field.width()-15,0,0,0),Qt.AlignCenter,"▾")
            else:
                p.setPen(QColor("#8bbdd5"));p.drawText(field,Qt.AlignLeft|Qt.AlignVCenter,self.instruments[i])
            for rect,key,label in ((m,"_seq_mute","M"),(sfsolo,"_seq_solo","S")):
                p.fillRect(rect,QColor("#9c6134" if tr.get(key) else "#223e55"));p.setPen(QColor("#eaf6fe"));p.drawText(rect,Qt.AlignCenter,label)
            if tr.get("channels"):
                p.fillRect(rec,QColor("#c43849" if tr.get("_seq_arm") else "#223e55"));p.setPen(QColor("#fff0f0"));p.drawText(rec,Qt.AlignCenter,"R")
                p.setBrush(QColor("#167b91" if tr.get("_seq_bank") else "#193d58"))
                p.setPen(QColor("#4b98b1"));p.drawRoundedRect(sf,3,3);p.setPen(QColor("#eaf6fe"));p.drawText(sf,Qt.AlignCenter,"SF2…")
        p.restore()
        p.fillRect(0,0,self.HEAD,self.RULER,QColor("#12314d"));p.setPen(QColor("#8ce0ee"));p.drawText(9,self.RULER-5,"PISTA  /  INSTRUMENTO  /  SF2");p.drawText(self.HEAD-self.MIX+2,self.RULER-5,"L/R  dBFS   MEZCLA");p.setPen(QColor("#edc77f"));p.drawText(9,13,"REGIÓN DE BUCLE  ·  arrastra en la banda →")
        if not self.cache:p.setPen(QColor("#99cbdc"));p.drawText(self.HEAD+30,90,"Abre un MIDI o crea una secuencia nueva.")
    def hit(self,x,y):
        i=self.row(y)
        if x<self.HEAD or y<self.RULER or not 0<=i<len(self.cache):return None
        for key,a,b,ns in reversed(self.cache[i]):
            if self.px(a)<=x<=max(self.px(a)+5,self.px(b)):return i,key
    def select_track(self,i):
        if 0<=i<len(self.e.tracks):
            self.e.track_index=i;self.e.selected_indices.clear();self.e.selected_index=None;self.e._refresh_seq()
    def _cycle_limit(self):
        return max(self._bar_ticks,math.ceil(self._last_tick/self._bar_ticks)*self._bar_ticks)
    def _cycle_snap(self,x):
        bar=self._bar_ticks
        return max(0,min(self._cycle_limit(),round(self.tick(x)/bar)*bar))
    def _cycle_mode(self,x):
        lo,hi=self.e.loop_start_tick,self.e.loop_end_tick
        left,right=self.px(lo),self.px(hi)
        margin=min(7.,max(2.,(right-left)*.25))
        if abs(x-left)<=margin:return "start"
        if abs(x-right)<=margin:return "end"
        if left<x<right:return "move"
        return "create"
    def _begin_cycle(self,x):
        mode=self._cycle_mode(x);anchor=self._cycle_snap(x)
        self._cycle_drag=(mode,anchor,self.e.loop_start_tick,self.e.loop_end_tick)
        self._cycle_preview=(self.e.loop_start_tick,self.e.loop_end_tick)
        if mode=="create":
            anchor=min(anchor,self._cycle_limit()-self._bar_ticks)
            self._cycle_drag=(mode,anchor,anchor,anchor+self._bar_ticks)
            self._cycle_preview=(anchor,anchor+self._bar_ticks)
        self.viewport().setCursor(Qt.SizeHorCursor);self.viewport().update()
    def _move_cycle(self,x):
        if self._cycle_drag is None:return
        mode,anchor,lo,hi=self._cycle_drag;bar=self._bar_ticks;limit=self._cycle_limit()
        tick=self._cycle_snap(x)
        if mode=="start":new=(min(tick,hi-bar),hi)
        elif mode=="end":new=(lo,max(lo+bar,tick))
        elif mode=="move":
            delta=max(-lo,min(limit-hi,tick-anchor));new=(lo+delta,hi+delta)
        else:
            new=(tick,anchor) if tick<anchor else (anchor,max(anchor+bar,tick))
        self._cycle_preview=(max(0,new[0]),min(limit,new[1]))
        self.viewport().update()
    def mousePressEvent(self,ev):
        if self.e._recording:return
        x,y=ev.position().x(),ev.position().y()
        if y<self.RULER:
            if x>=self.HEAD and self.e.midi and ev.button()==Qt.LeftButton:
                if y<self.CYCLE_H:self._begin_cycle(x)
                else:self.e.seek_tick(self.tick(x))
            return
        i=self.row(y);hit=self.hit(x,y)
        if ev.button()==Qt.RightButton:
            if hit and x>=self.HEAD:
                if i!=self.e.track_index:self.select_track(i)
                if hit not in self.selected:self.selected={hit}
                self.viewport().update();self.context(ev.globalPosition().toPoint())
            else:self.track_context(ev.globalPosition().toPoint(),i if 0<=i<len(self.cache) else None)
            return
        if 0<=i<len(self.cache):
            if i!=self.e.track_index:self.select_track(i)
            if x<self.HEAD:
                if ev.button()!=Qt.LeftButton:return
                point=ev.position();mute,solo,rec,sf=self._header_rects(i)
                if rec.contains(point) and self.e.tracks[i].get("channels"):
                    self.e.arm_track(i)
                elif sf.contains(point) and self.e.tracks[i].get("channels"):
                    self.e.choose_bank(True)
                elif self._instrument_rect(i).contains(point) and self.e.tracks[i].get("channels"):
                    self.e.choose_track_instrument(i)
                elif mute.contains(point) or solo.contains(point):
                    key="_seq_mute" if mute.contains(point) else "_seq_solo"
                    self.e._live_mix_edit=True
                    try:self.e.snapshot();self.e.tracks[i][key]=not self.e.tracks[i].get(key)
                    finally:self.e._live_mix_edit=False
                    self.e.live.mix();self.e._refresh_seq()
                return
        if ev.button()==Qt.RightButton:
            if hit and hit not in self.selected:self.selected={hit}
            self.viewport().update();self.context(ev.globalPosition().toPoint());return
        if ev.button()!=Qt.LeftButton:return
        if hit:
            if ev.modifiers()&(Qt.ControlModifier|Qt.MetaModifier|Qt.ShiftModifier):
                if hit in self.selected:self.selected.remove(hit)
                else:self.selected.add(hit)
            elif hit not in self.selected:self.selected={hit}
            self.drag=(x,self.tick(x));self.delta=0
        else:self.selected.clear();self.e.seek_tick(self.tick(x))
        self.viewport().update()
    def mouseMoveEvent(self,ev):
        x,y=ev.position().x(),ev.position().y()
        if self._cycle_drag is not None:
            if ev.buttons()&Qt.LeftButton:
                if x>self.viewport().width()-20:self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()+20)
                elif x<self.HEAD+20:self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-20)
                self._move_cycle(max(self.HEAD,x))
            return
        if y<self.CYCLE_H and x>=self.HEAD and self.e.midi:
            self.viewport().setToolTip("Arrastra para crear una región de bucle. Arrastra los extremos para ajustar; el centro para mover. BUCLE activa/desactiva.")
            self.viewport().setCursor(Qt.OpenHandCursor if self._cycle_mode(x)=="move" else Qt.SizeHorCursor);return
        i=self.row(y)
        if not self.drag and x<self.HEAD and y>=self.RULER and 0<=i<len(self.cache):
            tr=self.e.tracks[i]
            if self._header_rects(i)[3].contains(ev.position()) and tr.get("channels"):
                from pathlib import Path
                bank=tr.get("_seq_bank") or self.e.general_bank
                self.viewport().setToolTip(f"Cargar SoundFont de esta pista · {Path(bank).name}\n{self.instruments[i]}")
                self.viewport().setCursor(Qt.PointingHandCursor)
            elif self._header_rects(i)[2].contains(ev.position()) and tr.get("channels"):
                self.viewport().setToolTip("R · Armar o desarmar esta pista para grabar (una sola pista)");self.viewport().setCursor(Qt.PointingHandCursor)
            elif self._instrument_rect(i).contains(ev.position()) and tr.get("channels"):
                from pathlib import Path
                self.viewport().setToolTip(f"Elegir instrumento · {Path(tr.get('_seq_bank') or self.e.general_bank).name}")
                self.viewport().setCursor(Qt.PointingHandCursor)
            else:
                self.viewport().setToolTip(tr["name"]);self.viewport().unsetCursor()
        else:
            self.viewport().setToolTip("Seleccionar y arrastrar segmentos MIDI");self.viewport().unsetCursor()
        if self.drag and ev.buttons()&Qt.LeftButton:
            x=ev.position().x()
            if x>self.viewport().width()-20:self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()+20)
            elif x<self.HEAD+20:self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-20)
            raw=self.tick(x)-self.drag[1];step=max(1,self.e.quant_ticks)
            self.delta=round(raw/step)*step;self.viewport().update()
    def mouseReleaseEvent(self,ev):
        if self._cycle_drag is not None:
            self._move_cycle(max(self.HEAD,ev.position().x()))
            lo,hi=self._cycle_preview;self._cycle_drag=None;self._cycle_preview=None
            self.e.set_loop_range(lo,hi,activate=True)
            self.viewport().unsetCursor();self.viewport().update();return
        delta=self.delta;self.drag=None;self.delta=0
        if delta:self.move(delta)
        self.viewport().update()
    def mouseDoubleClickEvent(self,ev):
        hit=self.hit(ev.position().x(),ev.position().y())
        if hit:self.selected={hit};self.select_track(hit[0]);self.note_list()
    def chosen(self):
        return [(i,k,a,b,ns) for i,rs in enumerate(self.cache) for k,a,b,ns in rs if (i,k) in self.selected]
    def _events(self,i,a,b):
        # Track initialization stays at tick zero; conductor is never moved.
        return [(j,t,m) for j,(t,m) in enumerate(self.e.tracks[i]["other"]) if a<=t<b and hasattr(m,"channel") and not (t==0 and (m.type=="program_change" or m.type=="control_change" and m.control in (0,32,7,10)))]
    def move(self,delta):
        rows=self.chosen()
        if not rows or not self.e._editable():return
        delta=max(delta,-min(a for _,_,a,_,_ in rows))
        if not delta:return
        self.e.snapshot()
        moved={}
        for i,k,a,b,ns in rows:
            for n in ns:n["start"]+=delta;n["end"]+=delta
            for j,t,m in self._events(i,a,b):moved.setdefault(i,{})[j]=(t+delta,m)
        for i,events in moved.items():
            tr=self.e.tracks[i];tr["other"]=[events.get(j,v) for j,v in enumerate(tr["other"])]
        self.e.redraw()
    def copy(self):
        rows=self.chosen()
        if not rows:return
        origin=min(a for _,_,a,_,_ in rows);first=min(i for i,*_ in rows)
        self.clipboard=[(i-first,a-origin,copy.deepcopy(ns),[(t-a,m.copy()) for _,t,m in self._events(i,a,b)]) for i,k,a,b,ns in rows]
    def paste(self,tick=None,track=None):
        if not self.clipboard or not self.e._editable():return
        tick=self.e._live_seek_tick if tick is None else tick;track=self.e.track_index if track is None else track
        if any(track+off>=len(self.e.tracks) or not self.e.tracks[track+off].get("channels") for off,*_ in self.clipboard):
            self.e.record_status.setText("Selecciona pistas instrumentales suficientes para pegar.");return
        self.e.snapshot();self.selected.clear()
        for off,relative,ns,events in self.clipboard:
            i=track+off;tr=self.e.tracks[i];ch=tr["channels"][0];key=ident();a=min(n["start"] for n in ns);delta=tick+relative-a
            tr["notes"].extend(dict(n,start=n["start"]+delta,end=n["end"]+delta,channel=ch,_seq_segment=key) for n in ns)
            tr["other"].extend((tick+relative+t,m.copy(channel=ch)) for t,m in events)
            self.selected.add((i,key))
        self.e.redraw()
    def duplicate(self):
        rows=self.chosen()
        if not rows:return
        self.copy();tick=math.ceil(max(b for _,_,_,b,_ in rows)/self.e.measure_ticks())*self.e.measure_ticks()
        self.paste(tick,min(i for i,*_ in rows))
    def delete(self):
        rows=self.chosen()
        if not rows or not self.e._editable():return
        self.e.snapshot();remove={}
        for i,k,a,b,ns in rows:
            tr=self.e.tracks[i];tr["notes"]=[n for n in tr["notes"] if n.get("_seq_segment")!=k]
            remove.setdefault(i,set()).update(j for j,_,_ in self._events(i,a,b))
        for i,ids in remove.items():self.e.tracks[i]["other"]=[v for j,v in enumerate(self.e.tracks[i]["other"]) if j not in ids]
        self.selected.clear();self.e.redraw()
    def split(self):
        tick=self.play_tick;rows=[r for r in self.chosen() if r[2]<tick<r[3]]
        if not rows or not self.e._editable():return
        self.e.snapshot()
        for i,k,a,b,ns in rows:
            key=ident();tr=self.e.tracks[i]
            for n in ns:
                if n["start"]>=tick:n["_seq_segment"]=key
                elif n["end"]>tick:
                    tr["notes"].append(dict(n,start=tick,_seq_segment=key));n["end"]=tick
            self.selected.add((i,key))
        self.e.redraw()
    def join(self):
        rows=self.chosen();by={}
        for i,k,a,b,ns in rows:by.setdefault(i,[]).extend(ns)
        if len(rows)<2 or not self.e._editable():return
        self.e.snapshot();self.selected.clear()
        for i,ns in by.items():
            key=ident()
            for n in ns:n["_seq_segment"]=key
            self.selected.add((i,key))
        self.e.redraw()
    def select_all(self):
        self.selected={(i,k) for i,rs in enumerate(self.cache) for k,*_ in rs};self.viewport().update()
    def note_list(self):
        if not self.e._editable():return
        rows=self.chosen();i=self.e.track_index;tr=self.e.tracks[i]
        if not tr.get("channels"):
            self.e.events_dialog();return
        keys={k for j,k,*_ in rows if j==i}
        edit_notes(self.e,tr,keys)
    def track_context(self,pos,i=None):
        if self.e._recording:return
        e=self.e;menu=QMenu(self)
        def add(title,fn,enabled=True):
            a=menu.addAction(title,lambda checked=False:fn())
            a.setEnabled(bool(enabled));return a
        add("Nueva pista MIDI",e.add_track)
        add("Pegar pista MIDI",e.paste_track,getattr(e,"_track_clipboard",None) is not None and e.midi)
        if i is not None and 0<=i<len(e.tracks):
            self.select_track(i);tr=e.tracks[i];menu.addSeparator()
            if tr.get("channels"):
                add("Desarmar pista (R)" if tr.get("_seq_arm") else "Armar pista para grabar (R)",lambda:e.arm_track(i))
                add("Elegir instrumento…",lambda:e.choose_track_instrument(i))
                add("Cargar SoundFont…",lambda:e.choose_bank(True))
                add("Cuantizar pista completa",lambda:e.quantize_whole_track(i),bool(tr["notes"]))
                add("Reforzar nivel de grabación",lambda:e.match_recorded_level(i),bool(tr["notes"]))
                add("Ajustar ganancia de pista grabada…",lambda:e.set_recorded_gain(i),bool(tr["notes"]))
                if tr.get("_seq_record_gain",1.)>1.:add("Restaurar nivel original",lambda:e.set_recorded_gain(i,0),True)
            add("Copiar pista",e.copy_track);add("Duplicar pista",e.duplicate_track)
            add("Renombrar pista…",e.rename_track);add("Editar eventos…",e.events_dialog)
            add("Eliminar pista…",e.remove_track,len(e.tracks)>1)
        menu.exec(pos)
    def context(self,pos):
        menu=QMenu(self)
        for title,fn in (("Editar notas en lista…",self.note_list),("Copiar segmentos",self.copy),("Pegar en cabezal",self.paste),("Duplicar segmentos",self.duplicate),("Dividir en cabezal",self.split),("Unir segmentos",self.join),("Eliminar segmentos",self.delete)):
            menu.addAction(title,lambda checked=False,f=fn:f())
        menu.exec(pos)

def edit_notes(e,tr,keys):
    dlg=QDialog(e);dlg.setWindowTitle("Lista de notas MIDI · "+tr["name"]);dlg.resize(780,540);dlg.setSizeGripEnabled(True)
    layout=QVBoxLayout(dlg);layout.addWidget(QLabel("Posición y duración en ticks · tono MIDI 0–127 · velocidad 1–127 · canal 1–16"))
    table=QTableWidget(0,5);table.setHorizontalHeaderLabels(["Posición","Duración","Nota","Velocidad","Canal"]);table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch);table.setSelectionBehavior(QAbstractItemView.SelectRows);table.setSelectionMode(QAbstractItemView.ExtendedSelection);layout.addWidget(table)
    def add(n):
        row=table.rowCount();table.insertRow(row)
        for c,v in enumerate((n["start"],n["end"]-n["start"],n["pitch"],n["velocity"],n["channel"]+1)):
            item=QTableWidgetItem(str(v))
            if c==0:item.setData(Qt.UserRole,n.get("_seq_segment"))
            table.setItem(row,c,item)
    subset=[n for n in tr["notes"] if not keys or n.get("_seq_segment") in keys]
    for n in sorted(subset,key=lambda n:(n["start"],n["pitch"])):add(n)
    row=QHBoxLayout();layout.addLayout(row)
    b=QPushButton("Añadir nota");b.clicked.connect(lambda:add(dict(start=getattr(e,"_live_seek_tick",0),end=getattr(e,"_live_seek_tick",0)+e.ticks_per_beat,pitch=60,velocity=90,channel=next(iter(tr.get("channels",[])),0),_seq_segment=next(iter(keys),ident()))));row.addWidget(b)
    def remove():
        for i in sorted({x.row() for x in table.selectedIndexes()},reverse=True):table.removeRow(i)
    b=QPushButton("Eliminar selección");b.clicked.connect(remove);row.addWidget(b);row.addStretch()
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.button(QDialogButtonBox.Ok).setText("Aplicar");buttons.button(QDialogButtonBox.Cancel).setText("Cancelar");layout.addWidget(buttons);buttons.rejected.connect(dlg.reject)
    def apply():
        notes=[]
        try:
            for r in range(table.rowCount()):
                a,d,p,v,c=[int(table.item(r,j).text()) for j in range(5)]
                if not(0<=a<=1000000000 and 0<d<=1000000000 and 0<=p<=127 and 1<=v<=127 and 1<=c<=16):raise ValueError("Valores MIDI fuera de rango")
                notes.append(dict(start=a,end=a+d,pitch=p,velocity=v,channel=c-1,_seq_segment=table.item(r,0).data(Qt.UserRole) or ident()))
        except (ValueError,AttributeError) as exc:QMessageBox.warning(dlg,"Nota inválida",str(exc));return
        e.snapshot();tr["notes"]=[n for n in tr["notes"] if keys and n.get("_seq_segment") not in keys]+notes;e.redraw();dlg.accept()
    buttons.accepted.connect(apply);dlg.exec()

class CompactTools(QWidget):
    """One row on wide displays; wrap whole groups rather than splitting related controls."""
    def __init__(self,parent):
        super().__init__(parent);self.groups=[];self.grid=QGridLayout(self);self.grid.setContentsMargins(0,0,0,0);self.grid.setSpacing(4);self._columns=None
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
    def group(self):
        w=QWidget(self);r=QHBoxLayout(w);r.setContentsMargins(4,1,4,1);r.setSpacing(3)
        w.setObjectName("seqToolGroup");self.groups.append(w);return r
    def reflow(self):
        if not self.groups:return
        widths=[w.sizeHint().width() for w in self.groups]
        available=max(1,self.width())
        rows=[];row=[];used=0
        for i,width in enumerate(widths):
            if row and used+width+4>available:rows.append(row);row=[];used=0
            row.append(i);used+=width+4
        if row:rows.append(row)
        signature=tuple(tuple(r) for r in rows)
        if signature==self._columns:return
        self._columns=signature
        while self.grid.count():self.grid.takeAt(0)
        for ri,indices in enumerate(rows):
            for ci,i in enumerate(indices):
                if i==len(self.groups)-1:self.grid.addWidget(self.groups[i],ri,ci,1,1)
                else:self.grid.addWidget(self.groups[i],ri,ci,1,1,Qt.AlignLeft)
        for i in range(5):self.grid.setColumnStretch(i,0)
        if len(rows)==1:self.grid.setColumnStretch(len(rows[0])-1,1)
        self.updateGeometry()
    def resizeEvent(self,event):
        super().resizeEvent(event);self.reflow()
class DocumentTabs(QTabBar):
    """Numbered document selector directly after Encajar pistas."""
    def __init__(self,e):
        super().__init__(e);self.e=e
        self.setObjectName("seqDocumentTabs");self.setCursor(Qt.PointingHandCursor)
        self.setExpanding(False);self.setUsesScrollButtons(True);self.setDrawBase(False)
        self.setMinimumWidth(80);self.setMaximumWidth(190);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.setStyleSheet("QTabBar::tab {background:#123852;color:#c9f4ff;border:1px solid #388ee0;border-radius:3px;min-width:23px;padding:3px 4px;} QTabBar::tab:selected {background:#087e92;color:white;border-color:#70f9ef;} QTabBar::tab:hover {background:#1261ac;}")
        self.currentChanged.connect(self._selected)
    def sizeHint(self):
        hint=super().sizeHint();hint.setWidth(80);return hint
    def _selected(self,index):
        if index>=0:self.e.select_document(self.tabData(index))
    def contextMenuEvent(self,event):
        i=self.tabAt(event.pos())
        if i<0 or self.e._recording:return
        number=self.tabData(i);menu=QMenu(self)
        menu.addAction("Cerrar y guardar…",lambda:self.e.close_document(number,True))
        menu.addAction("Cerrar sin guardar",lambda:self.e.close_document(number,False))
        menu.addSeparator();menu.addAction("Cancelar")
        menu.exec(event.globalPos())

class WindowDrag(QWidget):
    """Frameless title area: only background and read-only labels move it."""
    def __init__(self,e):
        super().__init__(e);self.e=e;self.start=None;self.press_pos=None;self.max_anchor=None
        self.setToolTip("Arrastrar ventana · doble clic para ampliar/restaurar")
        self.setCursor(Qt.OpenHandCursor)
    def watch(self,widget):
        if isinstance(widget,QAbstractButton):
            widget.setCursor(Qt.PointingHandCursor);return
        widget.installEventFilter(self);widget.setCursor(Qt.OpenHandCursor)
    def cancel(self):
        self.start=None;self.press_pos=None;self.max_anchor=None;self.setCursor(Qt.OpenHandCursor)
    def eventFilter(self,obj,event):
        kind=event.type()
        if kind in (QEvent.MouseButtonPress,QEvent.MouseMove,QEvent.MouseButtonRelease,QEvent.MouseButtonDblClick):
            return self._drag(event)
        return super().eventFilter(obj,event)
    def _drag(self,event):
        kind=event.type();point=event.globalPosition().toPoint()
        if kind==QEvent.MouseButtonDblClick and event.button()==Qt.LeftButton:
            self.cancel();self.e.toggle_window_zoom();return True
        if kind==QEvent.MouseButtonPress and event.button()==Qt.LeftButton:
            frame=self.e.frameGeometry();self.press_pos=point;self.start=point-frame.topLeft()
            self.max_anchor=max(0.,min(1.,self.start.x()/max(1,frame.width()))) if self.e.isMaximized() else None
            self.setCursor(Qt.ClosedHandCursor);return True
        if kind==QEvent.MouseMove and self.start is not None and event.buttons()&Qt.LeftButton:
            if self.max_anchor is not None:
                if (point-self.press_pos).manhattanLength()<6:return True
                ratio=self.max_anchor;self.e.showNormal();self.max_anchor=None
                self.start.setX(round(self.e.width()*ratio));self.start.setY(min(24,self.start.y()))
            self.e.move(point-self.start);return True
        if kind==QEvent.MouseButtonRelease and event.button()==Qt.LeftButton:
            self.cancel();return True
        return False
    def mousePressEvent(self,event):
        if not self._drag(event):super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if not self._drag(event):super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):
        if not self._drag(event):super().mouseReleaseEvent(event)
    def mouseDoubleClickEvent(self,event):
        if not self._drag(event):super().mouseDoubleClickEvent(event)

def install_arrangement(e):
    # Keep underlying MIDI model/transport API, never display the old piano UI.
    for s in e.findChildren(QShortcut):s.setEnabled(False)
    e.page_scroll.hide()
    panel=QWidget(e);panel.setObjectName("seqPanel");root=QVBoxLayout(panel);root.setContentsMargins(8,6,8,6);root.setSpacing(5);e.layout().addWidget(panel)
    def button(row,title,fn):
        b=QPushButton(title);b.setCursor(Qt.PointingHandCursor);b.clicked.connect(lambda checked=False:fn());row.addWidget(b);return b
    def row():
        r=QHBoxLayout();r.setSpacing(5);root.addLayout(r);return r
    menu=e.seq_menu;menu.clear()
    if sys.platform!="darwin":root.addWidget(menu)
    else:menu.hide()
    a=Arrangement(e);e.arrangement=a;e.overview=a
    def add(name,actions):
        m=menu.addMenu(name)
        for title,fn in actions:m.addAction(title,lambda checked=False,f=fn:f())
    add("Archivo",[("Nuevo",e.new_file),("Abrir MIDI…",e.choose_file),("Guardar MIDI como…",e.save_as),("Enviar a Archivos y resultados",lambda:e.send_midi(False)),("Enviar al editor del compositor",lambda:e.send_midi(True)),("Cerrar",e.close)])
    add("Edición",[("Deshacer",e.undo),("Rehacer",e.redo),("Seleccionar todos los segmentos",a.select_all),("Copiar",a.copy),("Pegar en cabezal",a.paste),("Eliminar segmentos",a.delete)])
    add("Pistas",[("Añadir pista",e.add_track),("Duplicar pista",e.duplicate_track),("Renombrar pista",e.rename_track),("Eliminar pista…",e.remove_track),("Cambiar canal…",e.change_channel),("SoundFont general…",lambda:e.choose_bank(False)),("SoundFont individual…",lambda:e.choose_bank(True)),("Usar banco general",e.clear_bank),("Volumen CC7…",lambda:e.set_controller(7,"Volumen")),("Panorama CC10…",lambda:e.set_controller(10,"Panorama"))])
    def selected_notes(fn):
        # Note operations apply to the selected segments of the active track.
        keys={k for i,k,*_ in a.chosen() if i==e.track_index}
        e.selected_indices={i for i,n in enumerate(e.current_notes) if n.get("_seq_segment") in keys}
        fn();e.selected_indices.clear()
    def quantize_selection():
        rows=a.chosen()
        if not rows:return e.quantize_scope(False)
        if not e._editable() or not e.quant_ticks:return
        targets=[note for _,_,_,_,notes in rows for note in notes]
        strength=e.quant_strength.value()/100
        if not targets:return
        e.snapshot()
        for n in targets:
            start=n["start"];delta=round((e.snap_tick(start)-start)*strength)
            n["start"]=max(0,start+delta);n["end"]=max(n["start"]+1,n["end"]+delta)
        e.redraw()
    def loop_range():
        first,ok=QInputDialog.getInt(e,"Rango de bucle","Compás inicial:",1+e.loop_start_tick//e.measure_ticks(),1,100000)
        if not ok:return
        last,ok=QInputDialog.getInt(e,"Rango de bucle","Compás final (inclusive):",max(first,e.loop_end_tick//e.measure_ticks()),first,100000)
        if ok:e.set_loop_range((first-1)*e.measure_ticks(),last*e.measure_ticks(),activate=True)
    add("Segmentos",[("Duplicar",a.duplicate),("Dividir en cabezal",a.split),("Unir",a.join),("Cuantizar selección / pista",quantize_selection),("Cuantizar todas",lambda:e.quantize_scope(True)),("Transportar…",lambda:selected_notes(e.transpose_notes)),("Desplazar…",lambda:selected_notes(e.shift_notes)),("Editar notas en lista…",a.note_list),("Eventos MIDI…",e.events_dialog)])
    add("Transporte",[("Inicio",lambda:e.seek_tick(0)),("Reproducir",e.preview_play),("Pausa",e.pause_toggle),("Detener",e.preview_stop),("Final",lambda:e.seek_tick(e.last_tick())),("Seleccionar bucle…",loop_range),("Grabar MIDI",e.toggle_record)])
    add("Vista",[("Encajar canción",a.fit),("Encajar pistas",a.fit_tracks)])
    def label(text):
        w=QLabel(text);w.setObjectName("seqSection");w.setFixedWidth(86);return w
    def separator(r):
        from PySide6.QtWidgets import QFrame
        line=QFrame();line.setFrameShape(QFrame.VLine);line.setStyleSheet("color:#346184");r.addWidget(line)
    # Integrated dark title/header, with the native system menu on macOS.
    header=WindowDrag(e);header.setObjectName("seqWindowHeader");e.window_drag=header
    r=QHBoxLayout(header);r.setContentsMargins(0,0,0,0);r.setSpacing(5);root.addWidget(header)
    for color,tip,fn in (("#ff5f57","Cerrar",e.close),("#febc2e","Minimizar",e.showMinimized),("#28c840","Ampliar / Restaurar",e.toggle_window_zoom)):
        ctl=button(r,"",fn);ctl.setFixedSize(15,15);ctl.setToolTip(tip)
        ctl.setStyleSheet(f"QPushButton {{background:{color};border:1px solid #0b324f;border-radius:7px;min-height:0;min-width:0;padding:0;}} QPushButton:hover {{border-color:white;}}")
    title=QLabel("SECUENCIADOR MIDI");title.setObjectName("seqSection");r.addWidget(title);header.watch(title);separator(r)
    button(r,"Nuevo",e.new_file);button(r,"Abrir MIDI…",e.choose_file);r.addWidget(e.save_button);e.save_button.setCursor(Qt.PointingHandCursor)
    e.send_button=QPushButton("Enviar",header);e.send_button.setCursor(Qt.PointingHandCursor);e.send_button.setToolTip("Enviar el MIDI editado al proyecto o al arreglo")
    e.send_menu=QMenu(e.send_button)
    e.send_menu.addAction("Archivos y resultados",lambda:e.send_midi(False))
    e.send_menu.addAction("Editor del compositor",lambda:e.send_midi(True))
    e.send_button.setMenu(e.send_menu);r.addWidget(e.send_button)
    e.file_label.setMinimumWidth(80);e.file_label.setMaximumWidth(380);e.file_label.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Preferred);r.addWidget(e.file_label)
    r.addSpacing(12);r.addWidget(e.sequencer_info);r.addStretch(1)
    header.watch(e.file_label);header.watch(e.sequencer_info)
    from sequencer_transport_bar import SequencerTransportBar
    e.transport_bar=SequencerTransportBar(e,a,loop_range,quantize_selection)
    root.addWidget(e.transport_bar)
    tools=CompactTools(panel);e.compact_tools=tools;root.addWidget(tools)
    def tag(r,caption):
        w=QLabel(caption);w.setObjectName("seqSection");r.addWidget(w)
    r=tools.group();tag(r,"GRAB.");e.in_device.setMaximumWidth(135);r.addWidget(e.in_device);button(r,"↻",e._refresh_inputs).setFixedWidth(25);e.count_in.setMaximumWidth(65);r.addWidget(e.count_in);e.follow_cursor.setText("Seguir");e.follow_cursor.setToolTip("Seguir cursor de reproducción");r.addWidget(e.follow_cursor)
    r=tools.group();tag(r,"EDICIÓN");r.addWidget(e.undo_btn);r.addWidget(e.redo_btn);e.undo_btn.setFixedWidth(58);e.redo_btn.setFixedWidth(58)
    for title,fn,w,tip in (("+ Pista",e.add_track,48,"Añadir pista"),("Duplic.",a.duplicate,49,"Duplicar segmentos"),("Dividir",a.split,43,"Dividir segmento"),("Unir",a.join,34,"Unir segmentos"),("Borrar",a.delete,43,"Borrar segmentos"),("Notas",a.note_list,43,"Editar notas"),("Eventos",e.events_dialog,49,"Lista de eventos MIDI")):
        b=button(r,title,fn);b.setFixedWidth(w);b.setToolTip(tip)
    e.quant_strength.setMaximumWidth(58);r.addWidget(e.quant_strength);button(r,"Cuantizar",quantize_selection).setFixedWidth(62)
    r=tools.group();tag(r,"BANCO");e.general_label.setMaximumWidth(100);r.addWidget(e.general_label);button(r,"SF2…",lambda:e.choose_bank(False))
    r=tools.group();tag(r,"VISTA");r.addWidget(QLabel("H"));zoom=QSlider(Qt.Horizontal);e.horizontal_zoom=zoom;zoom.setRange(-100,85);zoom.setValue(63);zoom.setFixedWidth(57);zoom.valueChanged.connect(a.set_zoom);r.addWidget(zoom)
    button(r,"Canción",a.fit).setToolTip("Encajar toda la canción horizontalmente")
    r.addWidget(QLabel("V"));e.vertical_zoom=QSlider(Qt.Horizontal);e.vertical_zoom.setRange(14,144);e.vertical_zoom.setValue(a.ROW);e.vertical_zoom.setFixedWidth(57);e.vertical_zoom.setToolTip("Altura de las pistas en el secuenciador");r.addWidget(e.vertical_zoom)
    e.vertical_zoom_value=QLabel(f"{a.ROW} px");e.vertical_zoom_value.setFixedWidth(40);r.addWidget(e.vertical_zoom_value)
    e.vertical_zoom.valueChanged.connect(a.set_vertical_zoom);e.vertical_zoom.valueChanged.connect(lambda v:e.vertical_zoom_value.setText(f"{v} px"))
    button(r,"Encajar pistas",a.fit_tracks).setToolTip("Encajar todas las pistas y toda la canción")
    r.addSpacing(5)
    e.document_tabs=DocumentTabs(e);r.addWidget(e.document_tabs,1)
    e._refresh_document_tabs()
    tools.reflow()
    root.addWidget(a,1)
    r=row();r.addWidget(e.timeline,1);r.addWidget(e.position_label);separator(r);r.addWidget(e.record_status)
    panel.setStyleSheet("QWidget#seqToolGroup QPushButton {font-size:11px;padding:1px 3px;} QWidget#seqToolGroup QLabel,QWidget#seqToolGroup QCheckBox {font-size:11px;} QWidget#seqToolGroup {background:#092a4e;border:1px solid #226caa;border-radius:4px;} QLabel#seqSection {color:#83f7ff;font-weight:bold;padding-right:4px;} QFrame#seqReadout {background:#061727;border:1px solid #33769b;border-radius:5px;} QLabel#seqData {color:#68f5e6;font-weight:bold;} QLabel#seqInfo {background:transparent;padding:0px;}");e.instrument.setMinimumWidth(180);e.instrument.setMaximumWidth(260)
    for key,fn in (("Ctrl+Z",e.undo),("Ctrl+Shift+Z",e.redo),("Ctrl+A",a.select_all),("Ctrl+C",a.copy),("Ctrl+V",a.paste),("Delete",a.delete),("Backspace",a.delete),("Space",e.transport_toggle),("Home",lambda:e.seek_tick(0)),("End",lambda:e.seek_tick(e.last_tick()))):
        sc=QShortcut(QKeySequence(key),panel);sc.setContext(Qt.WidgetWithChildrenShortcut);sc.activated.connect(fn)
    e.setMinimumSize(1050,550);e.setWindowTitle("StemMIDI Studio · Secuenciador MIDI");a.refresh()

