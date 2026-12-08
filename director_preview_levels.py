"""Local Director-only PCM peak meter and transparent audition gain."""
import math,wave,threading
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QRectF
from PySide6.QtGui import QPainter,QColor,QPen,QFont
from PySide6.QtWidgets import QWidget
from playback_vu import MeasuredPlaybackVU
from preview_midi_live import limit_director_pcm

def db(v):
    return 20*math.log10(max(1e-12,float(v)))

def measure_pcm(path,frame_ms=100):
    """Native sample-rate, 100 ms per-channel peak and RMS. No resampling."""
    levels=[];peak=0.;squares=0.;count=0
    with wave.open(str(path),'rb') as w:
        if w.getsampwidth()!=2 or w.getnchannels() not in (1,2):raise ValueError('PCM no compatible')
        rate=w.getframerate();channels=w.getnchannels()
        if w.getnframes()>rate*1800:raise ValueError('Audio de más de 30 minutos')
        while raw:=w.readframes(max(1,round(rate*frame_ms/1000))):
            x=np.frombuffer(raw,dtype='<i2').astype(np.float64).reshape(-1,channels)/32768
            p=np.max(np.abs(x),axis=0);r=np.sqrt(np.mean(x*x,axis=0))
            if channels==1:p=np.repeat(p,2);r=np.repeat(r,2)
            levels.append((float(r[0]),float(r[1]),float(p[0]),float(p[1])))
            peak=max(peak,float(p.max()));squares+=float(np.sum(x*x));count+=x.size
    return levels,peak,math.sqrt(squares/max(1,count))

def audition_gain(peak,rms):
    if peak<=0 or rms<=0:return 0.
    return 20*math.log10(2)+max(0.,min(36.,-1.5-db(peak),-16.-db(rms)))

def gain_copy(source,destination,gain_db):
    gain=10**(gain_db/20)
    with wave.open(str(source),'rb') as src,wave.open(str(destination),'wb') as dst:
        dst.setparams(src.getparams())
        while raw:=src.readframes(65536):
            x=np.frombuffer(raw,dtype='<i2').astype(np.float64).reshape(-1,src.getnchannels())/32768
            x*=gain;limit_director_pcm(x)
            dst.writeframes(np.rint(x*32768).astype('<i2').tobytes())

class PeakMeter(QWidget):
    """Bars = current sample peak, turquoise tick = RMS, white = held peak."""
    def __init__(self,parent):
        super().__init__(parent);self.setMinimumHeight(76);self.setMaximumHeight(84)
        self.rms=[0.,0.];self.peaks=[0.,0.];self.held=[0.,0.]
        self.setToolTip('Nivel digital dBFS después del volumen de preescucha. Barra: pico actual; marca turquesa: RMS; blanca: pico retenido. No mide el amplificador físico.')
    def set_levels(self,l,r,lp,rp):
        if not any((l,r,lp,rp)) and not any((*self.rms,*self.peaks,*self.held)):return
        self.rms=[l,r];self.peaks=[lp,rp]
        if not any((l,r,lp,rp)):self.held=[0.,0.]
        else:self.held=[max(v,h*.88) for v,h in zip(self.peaks,self.held)]
        self.update()
    @staticmethod
    def norm(v):return max(0.,min(1.,(db(v)+60)/60))
    @staticmethod
    def label(v):return f'{db(v):.1f}' if v>1e-6 else '−∞'
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        left=22.;right=max(left+80,self.width()-150.);width=right-left
        p.setFont(QFont('Menlo',9));p.setPen(QColor('#a6c5e5'))
        for v in (-60,-48,-36,-24,-12,-6,0):
            if width<260 and v not in (-60,-36,-12,0):continue
            x=left+(v+60)/60*width;p.drawText(QRectF(x-14,0,28,14),Qt.AlignCenter,str(v))
        p.drawText(QRectF(right+8,0,140,14),Qt.AlignLeft,'PICO     RMS dBFS')
        for i,ch in enumerate('LR'):
            y=17+i*24;p.setPen(QColor('#a6c5e5'));p.drawText(QRectF(0,y,20,15),Qt.AlignCenter,ch)
            count=max(8,int(width/11));pitch=width/count
            for n in range(count):
                q=(n+1)/count;active=q<=self.norm(self.peaks[i])
                color=('#2dc8a8' if q<.8 else '#f3ba56' if q<.97 else '#f36b69') if active else '#1c2936'
                p.setPen(Qt.NoPen);p.setBrush(QColor(color));p.drawRoundedRect(QRectF(left+n*pitch,y,max(2,pitch-2),13),2,2)
            for v,color in ((self.rms[i],'#79e7ff'),(self.held[i],'#ffffff')):
                if v>0:
                    x=left+self.norm(v)*width;p.setPen(QPen(QColor(color),2));p.drawLine(int(x),y-2,int(x),y+15)
            p.setPen(QColor('#e6f7ff'));p.drawText(QRectF(right+8,y,140,15),Qt.AlignLeft,f'{self.label(self.peaks[i]):>6}  {self.label(self.rms[i]):>6}')
        p.setFont(QFont('Menlo',8));p.setPen(QColor('#a6c5e5'));p.drawText(QRectF(left,62,self.width()-left,14),Qt.AlignLeft,'Barra: pico actual  ·  turquesa: RMS  ·  blanca: pico retenido')

class DirectorLevels(MeasuredPlaybackVU):
    FRAME_MS=20
    def __init__(self,player,layout,old):
        # Reuse the existing timer and its transport synchronization logic.
        old.stop();old.timer.stop();old.meter.hide();player.playStateChanged.disconnect(old.play_state)
        self.player=player;self.meter=PeakMeter(player)
        layout.replaceWidget(old.meter,self.meter);old.meter.deleteLater()
        self.levels=[];self.generation=0;self.running_process=None
        from PySide6.QtCore import QTimer
        self.timer=QTimer(player);self.timer.setInterval(25);self.timer.timeout.connect(self.update);player.playStateChanged.connect(self.play_state);self._last_index=None
        self.path=None;self.peak=0.;self.rms=0.
    def load(self,path):
        # For Director WAVs use the same PCM samples as Qt, without waiting
        # for an FFmpeg subprocess to probe a local file.
        candidate=Path(path)
        if not getattr(self.player,'_native_qt',False) or candidate.suffix.lower()!='.wav':
            return super().load(path)
        try:
            with wave.open(str(candidate),'rb') as w:
                if w.getsampwidth()!=2 or w.getnchannels() not in (1,2) or w.getnframes()>w.getframerate()*1800:
                    return super().load(path)
        except (wave.Error,OSError,EOFError):
            return super().load(path)
        self.stop();gen=self.generation;levels=self.levels
        def pcm():
            try:
                with wave.open(str(candidate),'rb') as w:
                    ch=w.getnchannels();block=max(1,round(w.getframerate()*self.FRAME_MS/1000))
                    while gen==self.generation:
                        raw=w.readframes(block)
                        if not raw:break
                        x=np.frombuffer(raw,dtype='<i2').astype(np.float64).reshape(-1,ch)/32768
                        p=np.max(np.abs(x),axis=0);r=np.sqrt(np.mean(x*x,axis=0))
                        if ch==1:p=np.repeat(p,2);r=np.repeat(r,2)
                        if gen==self.generation:levels.append(tuple(float(v) for v in (*r,*p)))
            except (wave.Error,OSError,ValueError,EOFError):return
        threading.Thread(target=pcm,daemon=True,name='StemMIDI-DirectorPCM').start()
    def stop(self):
        super().stop();self.path=None;self.peak=self.rms=0.
