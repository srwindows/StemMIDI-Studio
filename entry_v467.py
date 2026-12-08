from safe_midi_input import install as install_safe_midi_input
install_safe_midi_input()
import os,sys
from pathlib import Path
if "__compiled__" in globals():
    sys.frozen=True
    sys._MEIPASS=str(Path(sys.executable).resolve().parent)
root=os.environ.get("STEMMIDI_ENGINE_ROOT")
if root: sys.path.append(root)
if "--stemmidi-audio-worker" in sys.argv:
    from isolated_audio_runtime import run_audio_worker
    sys.exit(run_audio_worker())
if "--stemmidi-midi-export-worker" in sys.argv:
    from midi_export_isolated_runtime import run_worker
    sys.exit(run_worker())
if "--stemmidi-director-worker" in sys.argv:
    from director_isolated_runtime import run_worker
    i=sys.argv.index("--stemmidi-director-worker")
    sys.exit(run_worker(sys.argv[i+1],sys.argv[i+2]))
if "--stemmidi-neural-train" in sys.argv:
    from neural_music_learning import train_registered
    sys.exit(train_registered())
if "--stemmidi-render" in sys.argv:
    from midi_offline_render import cli
    sys.exit(cli())
if "--qa-install" in sys.argv:
    from qa_native_v467 import run
    run()
    sys.exit(0)
from startup_v467 import run,intro_child
if len(sys.argv)>1 and sys.argv[1]=="--intro-child":
    intro_child(Path(sys.argv[2]),Path(sys.argv[3]),float(sys.argv[4]) if len(sys.argv)>4 else None)
else:
    run()
