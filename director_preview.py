"""Owned, single audio preview; closing never leaves an external player."""
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPushButton
from preview_player import PreviewPlayer,AudioRoute
from director_preview_levels import DirectorLevels,audition_gain,gain_copy,measure_pcm
from concurrent.futures import ThreadPoolExecutor
_GAIN_POOL=ThreadPoolExecutor(max_workers=1,thread_name_prefix="StemMIDI-director-level")
from pathlib import Path

class DirectorAudioPlayer(PreviewPlayer):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self._measured_vu=DirectorLevels(self,self.layout(),self._measured_vu)
        self._midi_audition_gain=8.
        self.volume.setValue(100)
        self.gain_info=QLabel("Ganancia de escucha: —")
        self.gain_info.setStyleSheet("color:#80E6E3;font-weight:600;")
        self.layout().insertWidget(4,self.gain_info)
        self._gain_prepared=None;self._gain_job=None;self._gain_start=None
        self._gain_timer=QTimer(self);self._gain_timer.setInterval(20);self._gain_timer.timeout.connect(self._finish_gain)
    def load(self,path,autoplay=False):
        self._gain_timer.stop();self._gain_start=None;self._gain_prepared=None;self._gain_job=None;self.gain_info.setText("Ganancia de escucha: —")
        ok=super().load(path,False)
        if ok and self._prepared and Path(self._prepared).suffix.lower()==".wav":
            source=Path(self._prepared);dest=self._create_temp(".wav");generation=self._generation
            def prepare():
                try:
                    levels,peak,rms=measure_pcm(source,20);gain=audition_gain(peak,rms)
                    if gain>.05:
                        gain_copy(source,dest,gain);levels,_,_=measure_pcm(dest,20)
                    return gain,dest,levels
                except (OSError,ValueError,EOFError):return 0.,dest,None
            self._gain_job=_GAIN_POOL.submit(prepare)
            def cleanup(future):
                # This callback never touches Qt; remove late abandoned copies.
                if generation!=self._generation or self._origin is None:
                    try:dest.unlink(missing_ok=True)
                    except OSError:pass
            self._gain_job.add_done_callback(cleanup)
        if ok and autoplay:self.play_pause()
        return ok
    def _start_audio(self,start_ms=0):
        # Never start quietly and change gain mid-phrase. Preparation is asynchronous.
        if self._gain_job is not None and not self._gain_job.done():
            self._gain_start=(self._generation,start_ms);self._pending_play=True
            self.status.setText('Preparando nivel de escucha…');self._gain_timer.start();return True
        self._pending_play=False
        if self._gain_job is not None and self._gain_job.done() and self._prepared!=self._gain_prepared:
            try:
                gain,dest,levels=self._gain_job.result()
                if gain>.05 and dest.is_file():
                    self._prepared=dest
                    self.gain_info.setText(f"Ganancia de escucha: +{gain:.1f} dB · original intacto")
                else:self.gain_info.setText("Escucha directa · original intacto")
                if levels is not None:
                    self._measured_vu.stop();self._measured_vu.levels=levels
            except Exception:self.gain_info.setText("Escucha directa · original intacto")
            self._gain_prepared=self._prepared
        elif self._gain_prepared is None:
            self.gain_info.setText("Escucha directa · original intacto")
        return super()._start_audio(start_ms)
    def _finish_gain(self):
        if self._gain_job is not None and not self._gain_job.done():return
        self._gain_timer.stop();start=self._gain_start;self._gain_start=None
        if start is not None and start[0]==self._generation and self._pending_play:
            self._start_audio(start[1])
    def stop(self):
        self._gain_timer.stop();self._gain_start=None
        return super().stop()

class DirectorPreview(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle("Preescucha de la composición")
        self.setMinimumWidth(720)
        self.resize(900,340)
        if parent.windowFlags() & Qt.WindowStaysOnTopHint:
            self.setWindowFlag(Qt.WindowStaysOnTopHint,False)
        box=QVBoxLayout(self)
        self.heading=QLabel("Preescucha · sin insertar en Piano Roll")
        box.addWidget(self.heading)
        self.player=DirectorAudioPlayer("COMPOSICIÓN GENERADA",self)
        box.addWidget(self.player)
        close=QPushButton("Cerrar preescucha")
        close.clicked.connect(self.reject);box.addWidget(close)
        self._closed=False
    def load(self,path,autoplay=True):
        self._closed=False
        ok=self.player.load(path,autoplay=autoplay)
        if ok:self.heading.setText("Preescucha · "+path.name)
        return ok
    def stop_preview(self):
        if self._closed:return
        self._closed=True
        self.player.clear()
        if AudioRoute.active_preview() is self.player:
            AudioRoute._active_player=None
    def done(self,result):
        self.stop_preview()
        super().done(result)
    def closeEvent(self,event):
        self.stop_preview()
        super().closeEvent(event)
    def hideEvent(self,event):
        self.stop_preview()
        super().hideEvent(event)
