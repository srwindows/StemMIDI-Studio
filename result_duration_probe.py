"""Read fallback audio durations without blocking the GUI."""
from collections import OrderedDict
from math import isfinite
from PySide6.QtCore import QObject,QProcess,QTimer,Signal
from compositor_session import native_audio_tool

class ResultDurationProbe(QObject):
    ready=Signal(object,str)
    def __init__(self,parent=None,program=None):
        super().__init__(parent)
        self.program=program or native_audio_tool("ffprobe")
        self._waiting=OrderedDict()
        self._key=None
        self._process=None
        self._timer=QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timeout)
        self._scheduled=False

    def request(self,key):
        if self._key==key or key in self._waiting:return True
        if len(self._waiting)>=1024:return False
        self._waiting[key]=None
        self._schedule()
        return True

    def _schedule(self):
        if self._process is None and self._waiting and not self._scheduled:
            self._scheduled=True
            QTimer.singleShot(0,self._start)

    def _start(self):
        self._scheduled=False
        if self._process is not None or not self._waiting:return
        self._key,_=self._waiting.popitem(last=False)
        proc=QProcess(self)
        self._process=proc
        proc.finished.connect(self._finished)
        proc.errorOccurred.connect(self._error)
        self._timer.start(12000)
        proc.start(self.program,["-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",self._key[0]])

    def _timeout(self):
        if self._process is not None:self._process.kill()

    def _error(self,error):
        if error==QProcess.FailedToStart:self._complete("—")

    def _finished(self,code,status):
        p=self._process
        if p is None:return
        value="—"
        if code==0 and status==QProcess.NormalExit:
            try:
                n=float(bytes(p.readAllStandardOutput()).decode().strip())
                if isfinite(n) and n>0:value=f"{int(n//60):02d}:{int(n%60):02d}"
            except (ValueError,OverflowError,UnicodeError):pass
        self._complete(value)

    def _complete(self,value):
        p=self._process
        if p is None:return
        key=self._key
        self._timer.stop()
        self._key=None
        self._process=None
        p.deleteLater()
        self.ready.emit(key,value)
        self._schedule()
