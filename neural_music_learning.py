"""Opt-in autonomous idle trainer: local corpus, safe pause, Review only.

Worker uses the same packaged executable with --stemmidi-neural-train;
it never downloads models, uploads source data or promotes candidates.
"""
from __future__ import annotations
from datetime import datetime,timezone
import json,os,signal,subprocess,sys,time
from pathlib import Path
from PySide6.QtCore import QObject,QTimer
from PySide6.QtWidgets import QApplication
from neural_music_model import active_model_dir
from neural_music_sources import allowed_folders,dataset_signature
from autonomous_training_planner import load,can_train,system_snapshot

STATE_FILE="autonomous_learning_state.json"

def _path():
    folder=active_model_dir()
    folder.mkdir(parents=True,exist_ok=True)
    return folder/STATE_FILE

def read_state():
    p=_path()
    if not p.exists():return {}
    if p.is_symlink() or p.stat().st_size>50000:
        raise ValueError("Estado de entrenamiento corrupto")
    return json.loads(p.read_text("utf8"))

def _save_state(data):
    import tempfile
    path=_path()
    fd,temp=tempfile.mkstemp(prefix=".learning_state_",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as output:
            json.dump(data,output,ensure_ascii=False,indent=2)
            output.flush();os.fsync(output.fileno())
        os.replace(temp,path)
    finally:Path(temp).unlink(missing_ok=True)

def train_registered():
    """Called ONLY by explicit worker flag in bundled StemMIDI binary."""
    from neural_music_train import train
    paths=allowed_folders()
    if not paths:raise ValueError("No hay carpetas autorizadas para entrenar")
    signature=dataset_signature(paths)
    if signature["midi_files"]<50:
        raise ValueError("No hay suficientes MIDI aprobados")
    previous=read_state()
    if previous.get("trained_signature")==signature["fingerprint"]:
        print("DATA_UNCHANGED_NO_TRAINING",flush=True)
        return 0
    policy=load()
    if not policy.get("training_enabled"):
        raise PermissionError("Aprendizaje autónomo desactivado")
    # One candidate per training; never overwrite the approved neural model.
    ident=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    path=active_model_dir()/f"candidate_neural_music_{ident}.npz"
    report=train(folders=paths,max_files=min(3200,max(
        1000,int(policy["training_memory_limit_gb"])*350)),
        epochs=5,out=path,
        seed=int(signature["fingerprint"][:8],16))
    if not report.get("holdout_integrity"):
        raise RuntimeError("La división de datos no es independiente")
    good=all(
        report["metrics"][role]["improvement_over_unigram_percent"]>0
        and report["metrics"][role].get(
            "regression_vs_approved_percent",0)<=2
        for role in ("chord","melody","bass"))
    previous.update({
      "trained_signature":signature["fingerprint"] if good else None,
      "last_attempt":datetime.now(timezone.utc).isoformat(),
      "midi_files_seen":signature["midi_files"],
      "pending_review":path.name,
      "test_passed":good,
      "auto_promoted":False
    })
    _save_state(previous)
    print("PENDING_REVIEW",path.name,"TEST_PASSED",good,flush=True)
    return 0 if good else 2

class IdleNeuralTrainingService(QObject):
    def __init__(self,main):
        super().__init__(main)
        self.main=main
        self.process=None
        self.paused=False
        self.process_log=None
        self.dataset=None
        self.last_scan=0.0
        self._triggered_signature=None
        self.timer=QTimer(self)
        self.timer.setInterval(12000)
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    def _is_app_audio_active(self):
        main=self.main
        # Explicit, verified playback and recording states. Unknown active
        # UI activity is conservatively considered audio work.
        pane=getattr(main,"piano_roll_pro_tab",None)
        if pane is not None:
            editor=getattr(pane,"piano",None)
            if editor is not None:
                try:
                    engine=editor._studio_live()
                    if engine is not None and engine.running:return True
                except (RuntimeError,AttributeError):return True
            transport=getattr(pane,"_direct_transport",None)
            if transport is not None:
                try:
                    if transport.piano_live.running:return True
                except (RuntimeError,AttributeError):pass
        # Avoid training while app is being actively used.
        if QApplication.activeWindow() is not None:
            return True
        return False

    def _stop_resume(self,should_run):
        if self.process is None or self.process.poll() is not None:return
        if should_run and self.paused:
            if hasattr(signal,"SIGCONT"):
                os.kill(self.process.pid,signal.SIGCONT)
                self.paused=False
        elif not should_run and not self.paused:
            if hasattr(signal,"SIGSTOP"):
                os.kill(self.process.pid,signal.SIGSTOP)
                self.paused=True

    def _finish_process(self):
        proc=self.process
        if proc is None:return
        result=proc.poll()
        if result is None:return
        if self.process_log:
            self.process_log.close()
        self.process_log=None
        self.process=None
        self.paused=False
        # Never promote anything; the candidate stays in Review.

    def poll(self):
        self._finish_process()
        policy=load()
        if not policy.get("training_enabled"):
            self._stop_resume(False)
            return
        busy=self._is_app_audio_active()
        facts=system_snapshot()
        allowed,reason=can_train(policy,audio_active=busy,
                                snapshot=facts)
        if self.process is not None:
            self._stop_resume(allowed)
            return
        if not allowed:return
        if time.monotonic()-self.last_scan>900 or self.dataset is None:
            paths=allowed_folders()
            self.dataset=dataset_signature(paths) if paths else None
            self.last_scan=time.monotonic()
        if (not self.dataset or self.dataset["midi_files"]<50):
            return
        try:
            previous=read_state()
            if self.dataset["fingerprint"]==previous.get("trained_signature"):
                return
            if self._triggered_signature==self.dataset["fingerprint"]:
                return
            self._start()
            self._triggered_signature=self.dataset["fingerprint"]
        except (OSError,ValueError,PermissionError):return

    def _start(self):
        dest=active_model_dir()
        dest.mkdir(parents=True,exist_ok=True)
        log=dest/"learning_worker_local.log"
        if log.is_symlink():raise ValueError("Log no seguro")
        self.process_log=open(log,"a",encoding="utf8")
        if getattr(sys,"frozen",False):
            cmd=[sys.executable,"--stemmidi-neural-train"]
        else:
            cmd=[sys.executable,
                 str(Path(__file__).resolve().parent/"main.py"),
                 "--stemmidi-neural-train"]
        policy=load()
        env=os.environ.copy()
        threads=str(policy["training_cpu_threads"])
        for name in ("OPENBLAS_NUM_THREADS","OMP_NUM_THREADS",
                     "VECLIB_MAXIMUM_THREADS","MKL_NUM_THREADS"):
            env[name]=threads
        extras={"stdout":self.process_log,"stderr":self.process_log,
                "stdin":subprocess.DEVNULL,"env":env}
        if os.name=="posix":
            extras["start_new_session"]=True
            extras["preexec_fn"]=lambda:os.nice(15)
        self.process=subprocess.Popen(cmd,**extras)
        self.paused=False

    def shutdown(self):
        # Paused subprocesses must not remain orphaned.
        if self.process is not None:
            if self.paused and hasattr(signal,"SIGCONT"):
                try:os.kill(self.process.pid,signal.SIGCONT)
                except ProcessLookupError:pass
            if self.process.poll() is None:
                self.process.terminate()
            self.process=None
        if self.process_log:
            self.process_log.close()
            self.process_log=None
