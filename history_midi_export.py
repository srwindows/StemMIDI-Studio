"""Copy a selected immutable MIDI artifact using the normal remembered save picker."""
from pathlib import Path
import os,re,tempfile,shutil
from PySide6.QtWidgets import QMessageBox

def export_selected_midi(parent,source,name):
    from file_dialogs import get_save_file_name
    source=Path(source).resolve(strict=True)
    name=re.sub(r'[^\w .-]+','_',str(name),flags=re.UNICODE).strip(' .')[:100] or 'Composicion'
    if not name.lower().endswith(('.mid','.midi')):name+='.mid'
    path,_=get_save_file_name(parent,'Guardar MIDI seleccionado',str(Path.home()/name),'Archivos MIDI (*.mid *.midi)')
    if not path:return None
    destination=Path(path).expanduser()
    if destination.suffix.lower() not in ('.mid','.midi'):
        destination=destination.with_suffix('.mid')
    managed=[source.parent.parent,Path(__file__).resolve().parent/'generated']
    if os.environ.get('STEMMIDI_WORKSPACE'):managed.extend(Path(os.environ['STEMMIDI_WORKSPACE'])/name for name in ('song_generated','song_generated_trash','director_history_trash'))
    if destination.is_symlink() or any(destination.resolve().is_relative_to(r.resolve()) for r in managed):
        raise ValueError('El historial es de solo lectura. Elige una carpeta de exportación diferente.')
    if destination.exists() and source.samefile(destination):
        raise ValueError('No se puede sobrescribir el MIDI del historial.')
    # The picker already confirms exact existing names; the extension may
    # have changed after selection, so confirm that specific collision.
    if destination.exists() and str(destination)!=path:
        if QMessageBox.question(parent,'Reemplazar archivo',f'¿Reemplazar {destination.name}?',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return None
    fd,tmp=tempfile.mkstemp(prefix='.stemmidi_export_',suffix='.mid',dir=destination.parent)
    try:
        with os.fdopen(fd,'wb') as out, source.open('rb') as inp:
            shutil.copyfileobj(inp,out);out.flush();os.fsync(out.fileno())
        os.replace(tmp,destination)
    finally:Path(tmp).unlink(missing_ok=True)
    return destination


def export_selected_midis(parent,items):
    """One destination picker, no overwrites, rollback newly created files on failure."""
    from file_dialogs import get_existing_directory
    items=[(Path(src).resolve(strict=True),str(name)) for src,name in items]
    if not items:return []
    if len(items)==1:
        saved=export_selected_midi(parent,*items[0])
        return [saved] if saved else []
    folder=get_existing_directory(parent,'Guardar los MIDI seleccionados',str(Path.home()))
    if not folder:return []
    destination=Path(folder).expanduser().resolve(strict=True)
    if not destination.is_dir():raise ValueError('Selecciona una carpeta válida.')
    managed=[src.parent.parent for src,_ in items]+[Path(__file__).resolve().parent/'generated']
    if os.environ.get('STEMMIDI_WORKSPACE'):
        managed.extend(Path(os.environ['STEMMIDI_WORKSPACE'])/name for name in ('song_generated','song_generated_trash','director_history_trash'))
    if any(destination.is_relative_to(r.resolve()) for r in managed):
        raise ValueError('El historial es de solo lectura. Elige otra carpeta.')
    saved=[]
    try:
        for source,name in items:
            name=re.sub(r'[^\w .-]+','_',name,flags=re.UNICODE).strip(' .')[:100] or 'Composicion'
            if name.lower().endswith(('.mid','.midi')):name=Path(name).stem
            n=1
            while True:
                target=destination/(name+('' if n==1 else f'_{n}')+'.mid')
                try:
                    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o644)
                    break
                except FileExistsError:n+=1
            saved.append(target)
            with os.fdopen(fd,'wb') as out, source.open('rb') as inp:
                shutil.copyfileobj(inp,out);out.flush();os.fsync(out.fileno())
        return saved
    except BaseException:
        for target in saved:target.unlink(missing_ok=True)
        raise

