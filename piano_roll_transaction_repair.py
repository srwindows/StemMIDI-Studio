"""Transactional director import. Preserve legacy note-level undo entries."""
import copy
from pathlib import Path
from PySide6.QtCore import QSignalBlocker
from piano_roll import PianoRollDialog,parse_file

def capture(e):
    return dict(_roll_document=True,midi=copy.deepcopy(e.midi),
        tracks=copy.deepcopy(e.tracks),initial=copy.deepcopy(getattr(e,'_initial_tracks',[])),
        path=e.current_path,dirty=e.dirty,index=e.track_index,
        selected=set(e.selected_indices),active=e.selected_index,
        loop=(e.loop_start_tick,e.loop_end_tick,e.loop_toggle.isChecked()),
        seek=getattr(e,'_live_seek_tick',0))

def full(s):return isinstance(s,dict) and s.get('_roll_document') is True

def restore_document(e,s):
    live=e._studio_live()
    if live is not None:live.stop()
    e.preview.stop()
    e.midi=copy.deepcopy(s['midi']);e.current_path=s['path']
    e._initial_tracks=copy.deepcopy(s['initial']);e.tracks=copy.deepcopy(s['tracks'])
    e.track_index=max(0,min(s['index'],len(e.tracks)-1))
    e.selected_indices={i for i in s['selected'] if 0<=i<len(e.current_notes)}
    e.selected_index=s['active'] if s['active'] in e.selected_indices else None
    e.loop_start_tick,e.loop_end_tick,enabled=s['loop']
    with QSignalBlocker(e.loop_toggle):e.loop_toggle.setChecked(enabled)
    e._live_seek_tick=s['seek'];e._pending_seek_ms=None;e._edit_revision+=1
    e.dirty=s['dirty']
    e.file_label.setText(e.current_path.name if e.current_path else 'Sin archivo')
    e.update_track_list()
    if e.midi and e.tracks:e.tempo_bpm.setValue(e.current_bpm())
    lane=getattr(e,'professional_expression_editor',None)
    if lane is not None:lane.clear_pending()
    if e.current_path and Path(e.current_path).is_file():e.preview.load(e.current_path)
    else:e.preview.clear()
    e.refresh_midi_list()
    sync_home(e)
    e.redraw()
    e.midiOpened.emit(str(e.current_path or ''))
    e.notesChanged.emit()

def sync_home(e):
    workspace=getattr(e,'workspace',None)
    home=getattr(getattr(workspace,'main',None),'studio_home',None)
    if home is None:return
    home.selected_midi=e.current_path
    home._set_piano_active_name(e.current_path)
    with QSignalBlocker(home.midi_choice):
        if e.current_path:
            i=home.midi_choice.findData(str(e.current_path))
            if i<0:
                home.midi_choice.addItem(e.current_path.name,str(e.current_path))
                i=home.midi_choice.count()-1
            home.midi_choice.setCurrentIndex(i)
        else:home.midi_choice.setCurrentIndex(-1)
    home.piano_preview.set_midi(e.current_path)
    home.piano_preview.set_live_editor(e)

def insert_generated(e,path):
    # Validate before touching editor. Existing unsaved-change consent remains.
    try:parse_file(path)
    except (OSError,ValueError,EOFError,TypeError):return False
    old=capture(e);history=list(e.history)
    # This is an undoable insertion, not a destructive file-open.
    # Do not ask the user to discard edits that we have just captured.
    e.dirty=False
    try:ok=e.open_midi(path)
    except Exception:
        e.dirty=old['dirty'];raise
    if not ok:
        e.dirty=old['dirty'];return False
    e.history=(history+[old])[-80:];e.future=[]
    e.dirty=True
    sync_home(e)
    e.notesChanged.emit()
    return True

def append_generated(e,path):
    if not e.midi or not e.tracks:return False
    midi,tracks=parse_file(path)
    factor=e.ticks_per_beat/midi.ticks_per_beat
    cursor=max(0,int(getattr(e,'_live_seek_tick',0)))
    # Keep existing tempo/meter map and all existing notes unchanged.
    # Allocate distinct channels where possible so a program change cannot
    # change an existing instrument. Percussion remains on GM channel 10.
    used={ch for tr in e.tracks for ch in tr['channels'] if ch!=9}
    source=sorted({ch for tr in tracks for ch in tr['channels'] if ch!=9})
    free=[ch for ch in range(16) if ch!=9 and ch not in used]
    mapping={}
    for ch in source:
        if ch in free:mapping[ch]=ch;free.remove(ch)
    for ch in source:
        if ch not in mapping:
            if not free:raise ValueError('No quedan canales MIDI libres para añadir sin alterar los instrumentos existentes.')
            mapping[ch]=free.pop(0)
    new=[]
    for tr in tracks:
        if not tr['notes']:continue
        t=copy.deepcopy(tr)
        for n in t['notes']:
            n['start']=cursor+round(n['start']*factor);n['end']=max(n['start']+1,cursor+round(n['end']*factor));n['channel']=mapping.get(n['channel'],n['channel'])
        t['channels']=sorted({mapping.get(ch,ch) for ch in tr['channels']})
        other=[]
        for tick,msg in tr['other']:
            if msg.type in ('set_tempo','time_signature','key_signature','track_name','end_of_track'):continue
            if hasattr(msg,'channel'):msg=msg.copy(channel=mapping.get(msg.channel,msg.channel))
            other.append((cursor+round(tick*factor),msg))
        t['other']=other;new.append(t)
    if not new:raise ValueError('El MIDI seleccionado no contiene notas.')
    old=capture(e);live=e._studio_live()
    if live is not None:live.stop()
    e.preview.stop()
    e.history=(e.history+[old])[-80:];e.future=[]
    e.tracks.extend(new);e.track_index=len(e.tracks)-len(new);e.selected_indices.clear();e.selected_index=None
    e.dirty=True;e._edit_revision+=1;e.update_track_list()
    e._live_seek_tick=cursor;e.redraw();e.notesChanged.emit()
    return True

def install():
    C=PianoRollDialog
    if getattr(C,'_transaction_repair',False):return
    old_undo=C.undo;old_redo=C.redo;old_restore=C.restore
    def restore(e,data):
        old_restore(e,data)
        workspace=getattr(e,'workspace',None)
        tab=getattr(getattr(workspace,'main',None),'piano_roll_pro_tab',None)
        if tab is not None and tab.piano is e and hasattr(tab,'recorder'):
            tab.recorder.meter=e.current_meter()
            tab._sync_meter_selector()
            tab.recorder._show_display()
    C.restore=restore
    # Save is a checkpoint, not a destructive history reset.
    import project_transaction
    commit=project_transaction.commit_edited_midi
    def commit_preserving_history(e,*a,**kw):
        history=list(e.history);future=list(e.future)
        result=commit(e,*a,**kw)
        e.history=history;e.future=future
        e._initial_tracks=copy.deepcopy(e.tracks)
        sync_home(e)
        return result
    project_transaction.commit_edited_midi=commit_preserving_history
    def undo(e):
        if not e.history or not full(e.history[-1]):return old_undo(e)
        lane=getattr(e,'professional_expression_editor',None)
        if lane is not None and lane.undo_staged():return
        target=e.history.pop();e.future.append(capture(e));restore_document(e,target)
    def redo(e):
        if not e.future or not full(e.future[-1]):return old_redo(e)
        target=e.future.pop();e.history.append(capture(e));restore_document(e,target)
    # All copy/paste entry points use the same MIDI clipboard.
    def copy_note(e):
        return e.context_copy_notes(e.context_note_keys())
    def paste_note(e):
        return e.context_paste_notes(getattr(e,'_live_seek_tick',0))
    old_copy=C.context_copy_notes;old_paste=C.context_paste_notes
    def context_copy(e,keys):
        result=old_copy(e,keys)
        if result:
            e._clipboard_document=e.midi
            e._clipboard_ppq=e.ticks_per_beat
        return result
    def context_paste(e,tick):
        content=getattr(e,'_context_clipboard',None)
        if not content or not e.tracks:return set()
        # A clipboard from another document must use the destination
        # resolution and active track, never a coincidental track index.
        if getattr(e,'_clipboard_document',None) is e.midi:
            return old_paste(e,tick)
        ppq=max(1,getattr(e,'_clipboard_ppq',e.ticks_per_beat))
        factor=e.ticks_per_beat/ppq
        first=e._context_clipboard_first
        converted=[]
        for _,n in content:
            x=copy.deepcopy(n)
            x['start']=round((n['start']-first)*factor)
            x['end']=x['start']+max(1,round((n['end']-n['start'])*factor))
            x['channel']=e.default_channel()
            converted.append((e.track_index,x))
        try:
            e._context_clipboard=converted;e._context_clipboard_first=0
            return old_paste(e,tick)
        finally:
            e._context_clipboard=content;e._context_clipboard_first=first
    C.context_copy_notes=context_copy;C.context_paste_notes=context_paste
    C.copy_note=copy_note;C.paste_note=paste_note
    # Exporting or saving is not an edit and must not erase Undo/Redo.
    def preserve_history(method):
        def wrapped(e,*args,**kwargs):
            history=list(e.history);future=list(e.future)
            try:return method(e,*args,**kwargs)
            finally:e.history=history;e.future=future
        return wrapped
    C.save_as=preserve_history(C.save_as)
    C.save_file=preserve_history(C.save_file)
    C.undo=undo;C.redo=redo;C.insert_generated_midi=insert_generated;C.append_generated_midi=append_generated;C._transaction_repair=True
    # A periodic catalog refresh is not a user request to open another MIDI.
    from studio_home import StudioHome
    original_refresh=StudioHome.refresh;original_choose=StudioHome.choose_midi
    def choose(home,index):
        e=home.workbench.piano
        if getattr(home,'_roll_refresh_depth',0) and e.dirty:
            candidate=home.midi_choice.itemData(index)
            if not candidate or Path(candidate).resolve()!=e.current_path:
                return
        result=original_choose(home,index)
        if e.current_path and home.midi_choice.currentData()!=str(e.current_path):
            sync_home(e)
        return result
    def refresh(home,*a,**kw):
        home._roll_refresh_depth=getattr(home,'_roll_refresh_depth',0)+1
        try:return original_refresh(home,*a,**kw)
        finally:
            home._roll_refresh_depth-=1
            e=home.workbench.piano
            if e.dirty and e.current_path and home.selected_midi!=e.current_path:
                sync_home(e)
            elif e.dirty and e.current_path and home.midi_choice.currentData()!=str(e.current_path):
                sync_home(e)
    StudioHome.choose_midi=choose;StudioHome.refresh=refresh
