import pathlib,sys,subprocess,ast,os
n=pathlib.Path(__file__).resolve().parent;p=n.parent.parent.parent; src=n/'fuente'
spec=p.parent.parent/'StemMIDIStudio-PEDAL-INTELIGENTE-20261120.spec'
mods=[]
for node in ast.walk(ast.parse(spec.read_text())):
 if isinstance(node,ast.keyword) and node.arg=='hiddenimports':mods=ast.literal_eval(node.value);break
args=[sys.executable,'-m','nuitka','--mode=app','--macos-app-name=StemMIDI Studio V467 Nativa','--macos-signed-app-name=org.stemmidi.studio.v467.nuitka.test','--macos-app-icon=assets/stemmidi_icon.icns','--macos-app-protected-resource=NSMicrophoneUsageDescription:Captura de audio','--enable-plugin=pyside6','--include-qt-plugins=sensible,multimedia','--disable-cache=ccache','--lto=no','--jobs=12','--assume-yes-for-downloads',f'--output-dir={n}/native_build',f'--report={n}/informe_compilacion.xml','--output-filename=StemMIDIStudioV467','--include-data-dir=assets=assets','--include-data-dir=intro=intro','--include-data-files=first_run_models.json=first_run_models.json','--nofollow-import-to=torch,tensorflow,librosa,numba,basic_pitch,onnxruntime,torchvision','--include-module=mido.backends.rtmidi','--include-module=rtmidi','--include-module=soundcard']
for m in sorted(set(mods)|{'integration','route_memory','project_checkpoint','piano_roll_transaction_repair','compositor_midi_editor','sequencer_arrangement','sequencer_live_audio','director_layout_repair','specialist_controls','keyboard_training_window','cocomposer_panel','studio_file_browser'}):
 if (src/(m+'.py')).is_file():args.append('--include-module='+m)
header=pathlib.Path(sys.prefix)/'lib/python3.12/site-packages/soundcard/coreaudio.py.h'
if header.is_file():args.append(f'--include-data-files={header}=soundcard/coreaudio.py.h')
args.append('entry_v467.py')
print('START V467',len(args),flush=True)
subprocess.run(args,cwd=src,check=True)
