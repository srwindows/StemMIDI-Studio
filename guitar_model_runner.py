"""Motor dedicado RoFormer local; no modifica el audio-separator general."""
from __future__ import annotations
import argparse,os,re,subprocess,sys,tempfile,shutil,math
from pathlib import Path

def _emit(kind,*fields):
    """Engine-confirmed units only. No time-based animations or estimates."""
    print("STEMMIDI_GUITAR_PROGRESS|" + kind + "|" +
          "|".join(str(v) for v in fields),flush=True)


def _duration(path):
    try:
        import soundfile as sf
        info=sf.info(str(path))
        return float(info.duration) if info.frames else 0.
    except (OSError,RuntimeError,ValueError,TypeError):
        return 0.


def _run_ffmpeg(command, duration, kind, name="", pass_no=1, passes=1):
    """ffmpeg reports processed media time; percentages never use wall clock.

    Read progress= from stdout, stderr only contains errors (-v error).
    A successful return means 100% decoded/encoded samples.
    """
    cmd=[command[0],"-nostdin","-v","error","-nostats",
         "-stats_period","0.2","-progress","pipe:1"]
    # Original commands include these flags; duplicate global flags are safe
    # but remove duplicated instances for clean FFmpeg invocations.
    remaining=command[1:]
    for option in ("-nostdin","-v"):
        if option in remaining:
            idx=remaining.index(option)
            remaining=remaining[:idx]+remaining[idx+(2 if option=="-v" else 1):]
    if "-y" not in remaining:remaining=["-y"]+remaining
    cmd+=remaining
    total_ms=max(0,int(round(duration*1000)))
    process=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                             text=True,bufsize=1)
    last=-1
    try:
        for line in process.stdout:
            if not line.startswith("out_time="):continue
            try:
                stamp=line.split("=",1)[1].strip()
                h,m,seconds=stamp.split(":")
                done_ms=int(round((int(h)*3600+int(m)*60+float(seconds))*1000))
            except (ValueError,IndexError):
                continue
            if total_ms<=0:continue
            done_ms=min(done_ms,total_ms)
            percent=done_ms*100//total_ms
            if percent==last:continue
            last=percent
            if kind=="prep":
                _emit("prep",done_ms,total_ms)
            else:
                _emit("write",name,done_ms,total_ms,pass_no,passes)
        stderr=process.stderr.read()
        code=process.wait()
        if code:
            raise RuntimeError(
                "FFmpeg error %d: %s"%(code,(stderr or "sin detalles").strip()[-1600:]))
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()
        process.stderr.close()
    if kind=="prep":
        _emit("prep",total_ms if total_ms else 1,total_ms if total_ms else 1)
    else:
        _emit("write",name,total_ms if total_ms else 1,
              total_ms if total_ms else 1,pass_no,passes)


def _install_sf_progress(engine, passes_for):
    """Write the actual SoundFile in blocks and report PCM frames written.

    This patches only this isolated worker subprocess, never the external
    installed RoFormer package, and the last byte is checked on disk.
    """
    import soundfile as sf
    def measured_write(file,data,samplerate,subtype=None,**kwargs):
        import numpy as np
        path=Path(file)
        arr=np.asarray(data)
        if arr.ndim not in (1,2):
            raise ValueError("Forma de audio no válida para SoundFile")
        frames=len(arr)
        channels=1 if arr.ndim==1 else arr.shape[1]
        passes=passes_for(path)
        _emit("write",path.name,0,max(1,frames),1,passes)
        with sf.SoundFile(str(path),"w",samplerate=int(samplerate),
                          channels=int(channels),subtype=subtype,
                          format=kwargs.get("format")) as stream:
            step=65536
            for off in range(0,frames,step):
                block=arr[off:off+step]
                stream.write(block)
                _emit("write",path.name,min(off+len(block),frames),
                      max(1,frames),1,passes)
        if path.stat().st_size<1024:
            raise IOError("El motor no ha escrito el stem: "+path.name)
    engine.sf.write=measured_write


def _set_bs_inference_chunk(text,chunk):
    """Modify only inference.chunk_size; audio.chunk_size is NOT the IA hop.

    Earlier a first-match re.sub changed audio.chunk_size instead. The
    forward pass then returned 881664 samples to a 882000-sample buffer.
    """
    lines=text.splitlines(keepends=True)
    section=None
    changed=0
    for index,line in enumerate(lines):
        section_header=re.match(r'^([A-Za-z_][A-Za-z_0-9-]*):\s*(?:#.*)?$',line.strip())
        if section_header and not line[:1].isspace():
            section=section_header.group(1)
        if section=='inference' and re.match(r'^  chunk_size:\s*\d+',line):
            lines[index]=re.sub(r'^(  chunk_size:)[ \t]*\d+',
                                r'\g<1> '+str(chunk),line,count=1)
            changed+=1
    if changed!=1:
        raise ValueError('El YAML no tiene un inference.chunk_size único')
    return ''.join(lines)


def _safe_inference_chunk(requested,config_yaml):
    """Alinear la salida iSTFT a su salto temporal real.

    BS-RoFormer usa torch.istft sin length; los restos de chunk/hop
    desaparecen, causando 881664 frente a 882000 en la mezcla acumulada.
    """
    match=re.search(r'(?m)^  stft_hop_length:\s*(\d+)\s*$',config_yaml)
    if match is None:
        raise ValueError('Falta el salto STFT en el YAML de guitarra')
    hop=int(match.group(1))
    if hop<1 or hop>8192:
        raise ValueError('Salto STFT del modelo no válido')
    aligned=(int(requested)//hop)*hop
    if aligned<hop*4:
        raise ValueError('Bloque del modelo demasiado pequeño')
    return aligned

def _enable_chunk_progress(inference):
    """Emit real finished Torch chunks, without editing installed IA packages.

    Both local RoFormer engines have the same demix_track loop. Instrument
    that function in memory only; do not infer progress from elapsed time.
    Fail closed: if the upstream loop changes, the GUI remains indeterminate.
    """
    import inspect
    original=inference.demix_track
    source=inspect.getsource(original)
    needle="                i += step\n"
    if source.count(needle)!=1:
        print("El motor no expone contadores de bloques compatibles.",flush=True)
        return False
    addition=(
        "                i += step\n"
        "                print('STEMMIDI_GUITAR_PROGRESS|chunk|%d|%d' % "
        "(min(num_chunks,(i + step - 1) // step),num_chunks),flush=True)\n"
    )
    source=source.replace("            num_chunks = (total_length + step - 1) // step\n",
        "            num_chunks = (total_length + step - 1) // step\n"
        "            print(\'STEMMIDI_GUITAR_PROGRESS|plan|%d\' % num_chunks,flush=True)\n")
    namespace=dict(original.__globals__)
    exec(compile(source.replace(needle,addition),original.__code__.co_filename,'exec'),
         namespace)
    inference.demix_track=namespace['demix_track']
    return True


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--key',choices=('electric','acoustic','lead'),required=True)
    parser.add_argument('--model_path',required=True)
    parser.add_argument('--config_path',required=True)
    parser.add_argument('--input',required=True)
    parser.add_argument('--output_dir',required=True)
    parser.add_argument('--overlap',type=int,default=2)
    parser.add_argument('--batch',type=int,default=1)
    parser.add_argument('--chunk',type=int,default=882000)
    parser.add_argument('--format',choices=('wav','flac'),default='wav')
    parser.add_argument('--normalize',choices=('0','1'),default='0')
    parser.add_argument('--gain-db',type=int,default=0)
    parser.add_argument('--highpass',type=int,default=0)
    parser.add_argument('--sample-rate',type=int,choices=(44100,48000),default=44100)
    parser.add_argument('--extract',choices=('both','target','other'),default='both')
    args=parser.parse_args()
    if not (-12<=args.gain_db<=12 and 0<=args.highpass<=160):
        raise ValueError('Parámetros de salida fuera de rango')
    model=Path(args.model_path).resolve();cfg=Path(args.config_path).resolve()
    source=Path(args.input).resolve();output=Path(args.output_dir).resolve()
    if not all(p.is_file() for p in (model,cfg,source)):
        raise FileNotFoundError('Falta algún archivo de entrada, configuración o modelo')
    if not (1<=args.overlap<=8 and 1<=args.batch<=12 and args.chunk%44100==0 and 44100<=args.chunk<=(1323000 if args.key!='lead' else 396900)):
        raise ValueError('Valores de procesamiento no válidos')
    base=Path(os.environ.get('STEMMIDI_GUITAR_RUNTIME',
       str(Path.home()/'Library/Application Support/StemMIDI Studio/guitar_runtime')))
    package=base/('melband-roformer-infer' if args.key=='lead' else 'bs-roformer-infer')/'src'
    if not package.is_dir():
        raise FileNotFoundError('Falta el motor RoFormer local: '+str(package))
    sys.path.insert(0,str(package))
    ffmpeg=os.environ.get('STEMMIDI_FFMPEG') or shutil.which('ffmpeg')
    if not ffmpeg:
        raise FileNotFoundError('No se encuentra FFmpeg')
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='guitar_infer_') as work:
        root=Path(work);inputfolder=root/'input';inputfolder.mkdir()
        wav=inputfolder/(source.stem+'.wav')
        print('STEMMIDI_GUITAR_PROGRESS|stage|preparacion',flush=True)
        prep=[ffmpeg,'-nostdin','-v','error','-y','-i',str(source)]
        # El motor RoFormer actual no interpreta inference.normalize.
        # Si el usuario lo pide, aplicar normalización REAL antes de la IA.
        if args.key!='lead' and args.normalize=='1':
            prep+=['-af','loudnorm=I=-16:TP=-1.5:LRA=11']
        _run_ffmpeg(prep+['-ar','44100','-ac','2','-c:a','pcm_f32le',str(wav)],
                    _duration(source),"prep")
        # El solapamiento es un parámetro de inferencia real admitido por ambas arquitecturas.
        yaml=cfg.read_text(encoding='utf8')
        if not re.search(r'(?m)^  num_overlap:\s*\d+',yaml):
            raise ValueError('El YAML del modelo no declara num_overlap')
        yaml=re.sub(r'(?m)^(  num_overlap:)\s*\d+',r'\g<1> '+str(args.overlap),yaml,count=1)
        if re.search(r'(?m)^  batch_size:\s*\d+',yaml):
            yaml=re.sub(r'(?m)^(  batch_size:)\s*\d+',r'\g<1> '+str(args.batch),yaml,count=1)
        if args.key=='lead':
            yaml=re.sub(r'(?m)^([ ]{2}chunk_size:)\s*\d+',r'\g<1> '+str(args.chunk),yaml,count=1)
        else:
            aligned_chunk=_safe_inference_chunk(args.chunk,yaml)
            yaml=_set_bs_inference_chunk(yaml,aligned_chunk)
            print('Bloque STFT:',args.chunk,'->',aligned_chunk,
                  'muestras (sin truncamiento iSTFT)',flush=True)
            yaml=re.sub(r'(?m)^(  normalize:)\s*(true|false)',
                        r'\g<1> '+('true' if args.normalize=='1' else 'false'),
                        yaml,count=1)
        custom=root/'config.yaml';custom.write_text(yaml,encoding='utf8')
        if args.key=='lead':
            from mel_band_roformer import inference as engine
        else:
            from bs_roformer import inference as engine
        if not _enable_chunk_progress(engine):
            _emit("stage","sin_contadores_ia")
        def passes_for(path):
            return (2 if (path.suffix.lower()!="."+args.format
                          or args.gain_db!=0 or args.highpass!=0
                          or args.sample_rate!=44100) else 1)
        _install_sf_progress(engine,passes_for)
        proc_folder=engine.proc_folder
        argslist=['--model_path',str(model),'--config_path',str(custom),
            '--input_folder',str(inputfolder),'--store_dir',str(output),'--device','cpu']
        print('Modelo RoFormer:',args.key,'solapamiento:',args.overlap,flush=True)
        proc_folder(argslist)
        print('STEMMIDI_GUITAR_PROGRESS|stage|escritura',flush=True)
        # Los checkpoints de guitarra declarados generan sólo el stem objetivo.
        # La pista residual se obtiene por diferencia PCM respecto al audio normalizado.
        target=[p for p in output.iterdir() if p.suffix.lower() in ('.wav','.flac')]
        if len(target)==1 and args.extract!='target':
            dest=output/(source.stem+'_resto.flac')
            _run_ffmpeg([ffmpeg,'-y','-i',str(wav),'-i',str(target[0]),
                '-filter_complex','[0:a][1:a]amix=inputs=2:weights=1 -1:normalize=0[a]',
                '-map','[a]','-c:a','flac',str(dest)],_duration(wav),
                "write",dest.name,1,passes_for(dest))
        for f in list(output.iterdir()):
            if f.suffix.lower() not in ('.wav','.flac'):
                continue
            changes=(f.suffix.lower()!='.'+args.format or
                     args.gain_db!=0 or args.highpass!=0 or args.sample_rate!=44100)
            if not changes:continue
            processed=f.with_name(f.stem+'.stemmidi_processing.'+args.format)
            filters=[]
            if args.highpass:filters.append('highpass=f=%d'%args.highpass)
            if args.gain_db:filters.append('volume=%ddB'%args.gain_db)
            command=[ffmpeg,'-nostdin','-v','error','-y','-i',str(f)]
            if filters:command+=['-af',','.join(filters)]
            command+=['-ar',str(args.sample_rate),'-c:a',
                      ('flac' if args.format=='flac' else 'pcm_s24le'),
                      str(processed)]
            _run_ffmpeg(command,_duration(f),"write",f.name,2,2)
            if not processed.is_file() or processed.stat().st_size<1024:
                raise IOError('No se ha creado el archivo: '+str(processed))
            dest=f.with_suffix('.'+args.format)
            if dest!=f:f.unlink()
            os.replace(processed,dest)
        # Únicamente entregar las salidas que el usuario pidió.
        # El modelo NO separa guitarristas independientes: filtrar archivos
        # no debe confundirse con cambiar el número de fuentes de la red.
        if args.extract!='both':
            files=[p for p in output.iterdir() if p.suffix.lower() in ('.wav','.flac')]
            if args.key=='lead':
                keep=lambda p: (p.stem.lower().endswith('_lead') if args.extract=='target'
                                else p.stem.lower().endswith('_rhythm'))
            else:
                keep=lambda p: (not p.stem.lower().endswith('_resto') if args.extract=='target'
                                else p.stem.lower().endswith('_resto'))
            selected=[p for p in files if keep(p)]
            if len(selected)!=1:
                raise RuntimeError('El modelo no entregó la salida seleccionada: '+
                                   args.extract+'; revisar nombres y registro')
            for p in files:
                if p not in selected:p.unlink()
        final_files=sorted(x for x in output.iterdir()
                           if x.is_file() and x.suffix.lower() in ('.wav','.flac'))
        import soundfile as sf
        expected_seconds=_duration(wav)
        for generated in final_files:
            if generated.stat().st_size<1024:
                raise IOError('El stem generado no contiene audio válido: '+generated.name)
            metadata=sf.info(str(generated))
            if not metadata.frames or not metadata.samplerate:
                raise IOError('No se pudo verificar el contenido PCM: '+generated.name)
            if expected_seconds>0 and metadata.duration<expected_seconds*.95:
                raise IOError('Stem incompleto: '+generated.name)
            _emit("file",generated.name)
        print('Separación completa:',*(x.name for x in final_files),flush=True)
if __name__=='__main__':
    main()
