"""Non-destructive editor of the MIDI set_tempo map."""
import math
import mido
from PySide6.QtCore import Qt,QRectF,QSignalBlocker
from PySide6.QtGui import QPainter,QColor,QPen
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
    QTableWidget,QTableWidgetItem,QHeaderView,QDialogButtonBox,QInputDialog)

class TempoGraph(QWidget):
    def __init__(self,dialog):
        super().__init__(dialog);self.dialog=dialog;self.drag=None
        self.setMinimumHeight(220);self.setMouseTracking(True);self.setToolTip("Doble clic: añadir punto · arrastrar: mover · botón derecho: eliminar")
    def bounds(self):
        return QRectF(50,16,max(1,self.width()-65),max(1,self.height()-43))
    def scale(self):
        points=self.dialog.points
        maximum=max(self.dialog.e.last_tick(),max(t for t,_ in points),self.dialog.e.measure_ticks())
        bpms=[mido.tempo2bpm(v) for _,v in points]
        lo=max(1,min(40,math.floor(min(bpms)/10)*10));hi=max(250,math.ceil(max(bpms)/10)*10)
        return maximum,lo,hi
    def xy(self,tick,micro):
        r=self.bounds();last,lo,hi=self.scale()
        return r.left()+r.width()*tick/last,r.bottom()-r.height()*(mido.tempo2bpm(micro)-lo)/(hi-lo)
    def point(self,x,y):
        r=self.bounds();last,lo,hi=self.scale()
        tick=round(max(0,min(1,(x-r.left())/r.width()))*last)
        step=max(1,self.dialog.e.quant_ticks);tick=round(tick/step)*step
        bpm=max(lo,min(hi,lo+(r.bottom()-y)/r.height()*(hi-lo)))
        return tick,mido.bpm2tempo(round(bpm,2))
    def nearest(self,x,y):
        hits=[((x-a)**2+(y-b)**2,i) for i,(a,b) in enumerate(self.xy(*v) for v in self.dialog.points)]
        return min(hits)[1] if hits and min(hits)[0]<100 else None
    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor("#081a30"));r=self.bounds()
        last,lo,hi=self.scale();p.setPen(QColor("#315674"));p.drawRect(r)
        for i in range(6):
            value=lo+(hi-lo)*i/5;y=r.bottom()-r.height()*i/5
            p.setPen(QColor("#24425c"));p.drawLine(round(r.left()),round(y),round(r.right()),round(y))
            p.setPen(QColor("#bce9f6"));p.drawText(QRectF(0,y-8,47,16),Qt.AlignRight|Qt.AlignVCenter,f"{value:.0f}")
        for i in range(5):
            tick=round(last*i/4);x=r.left()+r.width()*i/4
            p.setPen(QColor("#315674"));p.drawLine(round(x),round(r.top()),round(x),round(r.bottom()))
            bar,beat,*_=self.dialog.e.meter_position(tick)
            p.setPen(QColor("#bce9f6"));p.drawText(QRectF(x-27,r.bottom()+4,54,18),Qt.AlignCenter,f"{bar}.{beat}")
        p.setPen(QPen(QColor("#48e1db"),2))
        coords=[self.xy(*v) for v in self.dialog.points]
        for (x,y),(u,v) in zip(coords,coords[1:]):
            p.drawLine(round(x),round(y),round(u),round(y));p.drawLine(round(u),round(y),round(u),round(v))
        if coords:p.drawLine(round(coords[-1][0]),round(coords[-1][1]),round(r.right()),round(coords[-1][1]))
        for i,(x,y) in enumerate(coords):
            p.setBrush(QColor("#ffcc71" if i==self.dialog.selected else "#8bf4ed"));p.setPen(Qt.NoPen);p.drawEllipse(QRectF(x-4,y-4,8,8))
        p.end()
    def mouseDoubleClickEvent(self,event):
        if event.button()!=Qt.LeftButton:return
        tick,micro=self.point(event.position().x(),event.position().y());self.dialog.put(tick,micro)
    def mousePressEvent(self,event):
        index=self.nearest(event.position().x(),event.position().y())
        if index is None:return
        self.dialog.selected=index;self.dialog.sync()
        if event.button()==Qt.RightButton:self.dialog.remove()
        elif event.button()==Qt.LeftButton:self.drag=index
    def mouseMoveEvent(self,event):
        if self.drag is None or not event.buttons()&Qt.LeftButton:return
        index=self.drag;tick,micro=self.point(event.position().x(),event.position().y());points=self.dialog.points
        if index==0:tick=0
        else:tick=max(points[index-1][0]+1,tick)
        if index+1<len(points):tick=min(points[index+1][0]-1,tick)
        points[index]=(tick,micro);self.dialog.sync()
    def mouseReleaseEvent(self,event):self.drag=None

class TempoMapDialog(QDialog):
    def __init__(self,e):
        super().__init__(e);self.e=e;self.setWindowTitle("Mapa de tempo MIDI");self.resize(790,530)
        self.setWindowFlags(Qt.Tool|Qt.WindowTitleHint|Qt.WindowCloseButtonHint|Qt.WindowMinMaxButtonsHint);self.setSizeGripEnabled(True)
        points=dict(e._tempo_events());points.setdefault(0,500000);self.points=sorted(points.items());self.selected=0
        layout=QVBoxLayout(self);layout.addWidget(QLabel("Mapa de BPM por compás · modifica exclusivamente los eventos de tempo. Las notas conservan su posición y duración en ticks."))
        self.graph=TempoGraph(self);layout.addWidget(self.graph,1)
        self.table=QTableWidget(0,3,self);self.table.setHorizontalHeaderLabels(["Tick MIDI","Compás / pulso","BPM"]);self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setMaximumHeight(170);layout.addWidget(self.table)
        self.table.cellChanged.connect(self.changed);self.table.currentCellChanged.connect(self.select_row)
        row=QHBoxLayout()
        for label,fn in (("Añadir en el cabezal",self.add),("Eliminar punto",self.remove)):
            b=QPushButton(label);b.clicked.connect(fn);row.addWidget(b)
        row.addStretch();layout.addLayout(row)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.button(QDialogButtonBox.Ok).setText("Aplicar mapa");buttons.button(QDialogButtonBox.Cancel).setText("Cancelar");buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.sync()
    def sync(self):
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self.points))
            for i,(tick,micro) in enumerate(self.points):
                bar,beat,*_=self.e.meter_position(tick)
                for j,value in enumerate((str(tick),f"{bar}.{beat}",f"{mido.tempo2bpm(micro):.2f}")):
                    item=QTableWidgetItem(value)
                    if j==1 or (j==0 and i==0):item.setFlags(item.flags()&~Qt.ItemIsEditable)
                    self.table.setItem(i,j,item)
            self.table.setCurrentCell(self.selected,2)
        self.graph.update()
    def select_row(self,i,*_):
        if 0<=i<len(self.points):self.selected=i;self.graph.update()
    def changed(self,i,j):
        if not 0<=i<len(self.points) or j==1:return
        tick,micro=self.points[i]
        try:
            if j==0:
                candidate=max(1,int(self.table.item(i,j).text()))
                if any(t==candidate for k,(t,_) in enumerate(self.points) if k!=i):raise ValueError()
                tick=candidate
            else:
                bpm=float(self.table.item(i,j).text().replace(",","."))
                if not 3.58<=bpm<=60000000:raise ValueError()
                micro=max(1,min(16777215,mido.bpm2tempo(bpm)))
        except (ValueError,OverflowError):self.sync();return
        self.points[i]=(tick,micro);self.points.sort();self.selected=self.points.index((tick,micro));self.sync()
    def put(self,tick,micro):
        points=dict(self.points);points[max(0,tick)]=micro;self.points=sorted(points.items());self.selected=self.points.index((max(0,tick),micro));self.sync()
    def add(self):
        tick=max(0,getattr(self.e,"_live_seek_tick",0))
        if any(t==tick for t,_ in self.points):
            tick+=max(1,self.e.quant_ticks or self.e.ticks_per_beat)
            while any(t==tick for t,_ in self.points):tick+=max(1,self.e.quant_ticks or self.e.ticks_per_beat)
        micro=next((v for at,v in reversed(self.points) if at<=tick),500000);self.put(tick,micro)
    def remove(self):
        if self.selected<=0:return
        self.points.pop(self.selected);self.selected=min(self.selected,len(self.points)-1);self.sync()
    def events(self):return list(self.points)

