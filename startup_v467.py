"""Start the approved video in an isolated process before importing the GUI."""
import json,os,subprocess,sys,time,uuid
from pathlib import Path

P=Path(os.environ["STEMMIDI_CANDIDATE_ROOT"]).resolve()
def put(path,data):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2))
    temp.replace(path)

INTRO_DELAY=5.0  # Five seconds from the launch of StemMIDI, not from decoder initialization.

def _macos_video_only(dialog):
    """Hide the menu bar/dock for the isolated intro, without a new Space."""
    if sys.platform != "darwin":
        return False
    try:
        import ctypes as c
        lib=c.CDLL("/usr/lib/libobjc.A.dylib")
        lib.objc_getClass.argtypes=[c.c_char_p];lib.objc_getClass.restype=c.c_void_p
        lib.sel_registerName.argtypes=[c.c_char_p];lib.sel_registerName.restype=c.c_void_p
        address=c.cast(lib.objc_msgSend,c.c_void_p).value
        msg_obj=c.CFUNCTYPE(c.c_void_p,c.c_void_p,c.c_void_p)(address)
        msg_uint=c.CFUNCTYPE(None,c.c_void_p,c.c_void_p,c.c_ulong)(address)
        msg_int=c.CFUNCTYPE(None,c.c_void_p,c.c_void_p,c.c_long)(address)
        app=msg_obj(lib.objc_getClass(b"NSApplication"),lib.sel_registerName(b"sharedApplication"))
        if app:
            # NSApplicationPresentationHideDock | HideMenuBar.
            msg_uint(app,lib.sel_registerName(b"setPresentationOptions:"),10)
        view=int(dialog.winId())
        window=msg_obj(view,lib.sel_registerName(b"window"))
        if window:
            # Above the menu-bar level; scoped to this temporary video window.
            msg_int(window,lib.sel_registerName(b"setLevel:"),25)
        return bool(app and window)
    except (OSError,ValueError,AttributeError,TypeError):
        return False


def intro_child(ready,report,launched=None):
    child_start=time.monotonic()
    launched=child_start if launched is None else float(launched)
    deadline=launched+INTRO_DELAY
    from PySide6.QtCore import Qt,QTimer
    from PySide6.QtWidgets import QApplication
    from intro_video import IntroVideo,activate_intro_on_macos
    app=QApplication([sys.argv[0]]);app.setApplicationName("StemMIDI Studio - Intro")
    app.setQuitOnLastWindowClosed(False)
    stats={"pid":os.getpid(),"start":child_start,"launch":launched,
           "scheduled":deadline,"frames":0,"first_frame":None,"video_end":None,"held":False}
    class ParallelIntro(IntroVideo):
        def __init__(self):
            super().__init__()
            self.finished_video=False
            self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint |
                                Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
            self.screen_video.videoSink().videoFrameChanged.connect(self.observe)
        def start(self):
            if self.finished_video:return
            screen=QApplication.primaryScreen()
            handle=self.windowHandle()
            if screen is not None:
                if handle is not None:handle.setScreen(screen)
                self.setGeometry(screen.geometry())
            stats["play_requested"]=time.monotonic()
            # On macOS a frameless window using the entire real display avoids
            # the Qt fullscreen-Space transition that previously hid the video.
            if sys.platform=="darwin":
                self.show()
                activate_intro_on_macos()
                stats["native_video_only"]=_macos_video_only(self)
                if screen is not None:self.setGeometry(screen.geometry())
                self.raise_();self.activateWindow()
            else:
                self.showFullScreen()
            self.player.play()
            QTimer.singleShot(200,self.record_geometry)
        def record_geometry(self):
            if self.finished_video:return
            screen=self.screen()
            r=self.geometry();v=self.screen_video.geometry();f=self.frameGeometry()
            rect=lambda x:[x.x(),x.y(),x.width(),x.height()]
            stats["screen"]=rect(screen.geometry()) if screen is not None else None
            stats["geometry"]=rect(r);stats["frame_geometry"]=rect(f)
            stats["video_geometry"]=rect(v)
            stats["frameless"]=bool(self.windowFlags() & Qt.FramelessWindowHint)
            stats["cover_screen"]=stats["screen"]==rect(r)==rect(f) and v.width()==r.width() and v.height()==r.height()
            put(report,stats)
        def observe(self,frame):
            if not frame.isValid():return
            stats["frames"]+=1
            if stats["first_frame"] is None:
                stats["first_frame"]=time.monotonic();put(report,stats)
        def finish(self):
            if self.finished_video:return
            self.finished_video=True
            stats["video_end"]=time.monotonic()
            stats["end_of_media"]=self.player.mediaStatus()==self.player.MediaStatus.EndOfMedia
            stats["duration_ms"]=self.player.duration()
            stats["position_ms"]=self.player.position()
            stats["error"]=self.player.errorString()
            self.hide()
            app.quit()
    dialog=ParallelIntro()
    # Decoder and window objects are prepared immediately but nothing is shown
    # before the absolute deadline, even if initialization is unusually fast.
    QTimer.singleShot(max(0,round((deadline-time.monotonic())*1000)),dialog.start)
    app.exec()
    stats["exit"]=time.monotonic();stats["ready_at_exit"]=ready.is_file()
    put(report,stats)
    os._exit(0 if stats["frames"]>0 and stats.get("end_of_media") else 2)

def run():
    d=Path(os.environ["STEMMIDI_WORKSPACE"])/"qa"/"startup_routes"
    if os.environ.get("STEMMIDI_STARTUP_TEST")=="1":d=d/"no_hold_test"
    d.mkdir(parents=True,exist_ok=True)
    run_id=uuid.uuid4().hex;ready=d/"gui_ready.json";report=d/"intro_report.json";launch=d/"launch_report.json"
    for path in (ready,report,launch):path.unlink(missing_ok=True)
    started=time.monotonic()
    native=Path(os.environ["STEMMIDI_NATIVE_INTRO"])
    resources=Path(os.environ.get("STEMMIDI_PORTABLE_RESOURCES",""))
    video=P/"intro"/"StemMIDI_Intro_Definitiva.mp4"
    command=[sys.executable,"--intro-child",str(ready),str(report),str(started)]
    if sys.platform=="darwin" and native.is_file() and video.is_file():
        command=[str(native),str(video),str(ready),str(report),str(started)]
    child=subprocess.Popen(command,stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    state={"pid":os.getpid(),"intro_pid":child.pid,"started":started,"intro_delay_seconds":INTRO_DELAY,"renderer":"native" if command[0]==str(native) else "qt"}
    put(launch,state)
    try:
        # Construct the program while the child decodes the approved intro.
        import project_checkpoint
        from integration import install
        install()
        from main import StemMIDIApplication,MonitorWindow
        from PySide6.QtCore import QTimer
        import studio_shell
        from studio_shell import STYLE_STUDIO
        from route_memory import remember
        original_open_project=studio_shell.open_project
        def open_project(main,path=None):
            result=original_open_project(main,path=path)
            if result and path:
                remember("Abrir proyecto StemMIDI","Proyecto (*.stemmidi *.stemstudio.json)","open",[path])
            return result
        studio_shell.open_project=open_project
        from neon_identity import NEON_GLOBAL_CSS
        from neural_music_learning import IdleNeuralTrainingService
        from intro_video import activate_intro_on_macos
        app=StemMIDIApplication(sys.argv);app.setApplicationName("StemMIDI Studio");app.setApplicationVersion("2.1.467");app.setStyle("Fusion")
        check=Path(studio_shell.__file__).resolve().parent/"assets"/"check_white.svg"
        app.setStyleSheet(STYLE_STUDIO+NEON_GLOBAL_CSS+"\nQCheckBox::indicator:checked {image:url('"+str(check)+"');}\n")
        # No startup modal may interrupt the intro. Show it after handoff.
        os.environ["STEMMIDI_NO_STARTUP_DIALOG"]="1"
        state["construction_start"]=time.monotonic();put(launch,state)
        if os.environ.get("STEMMIDI_STARTUP_TEST")=="1":
            MonitorWindow.auto_start_system_monitor=lambda self:None
        window=MonitorWindow()
        trainer=IdleNeuralTrainingService(window);window._neural_training_service=trainer
        app.aboutToQuit.connect(trainer.shutdown)
        window.ensurePolished()
        # Do not build other windows before the main workspace is ready.
        state["gui_ready"]=time.monotonic();put(ready,{"run_id":run_id,"time":state["gui_ready"]});put(launch,state)
        try:status=child.wait(timeout=40)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:child.wait(timeout=3)
            except subprocess.TimeoutExpired:child.kill();child.wait()
            status=-1
        state["intro_status"]=status;state["intro_exited"]=time.monotonic()
        app.bind_main_window(window);window.show()
        def activate():
            activate_intro_on_macos();window.raise_();window.activateWindow()
            state["visible"]=bool(window.isVisible());state["shown"]=time.monotonic()
            state["intro"]=json.loads(report.read_text()) if report.exists() else {}
            put(launch,state)
        QTimer.singleShot(0,activate)
        def welcome():
            if getattr(app,"_incoming_projects",None) or getattr(app,"_opened_document",False):return
            from model_first_run import startup
            from project_flow import startup as project_startup
            startup(window,lambda:project_startup(window))
        if os.environ.get("STEMMIDI_STARTUP_TEST")=="1":
            QTimer.singleShot(1500,lambda:os._exit(0))
        else:QTimer.singleShot(1000,welcome)
        sys.exit(app.exec())
    except BaseException:
        if child.poll() is None:child.terminate()
        raise

if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="--intro-child":intro_child(Path(sys.argv[2]),Path(sys.argv[3]),float(sys.argv[4]) if len(sys.argv)>4 else None)
    else:run()
