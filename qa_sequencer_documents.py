"""Private regression: independent MIDI tabs and cursor interaction."""
def run():
    import os,tempfile,mido
    from pathlib import Path
    from types import SimpleNamespace
    from PySide6.QtCore import Qt,QPoint
    from PySide6.QtWidgets import QWidget,QMenuBar,QPushButton,QMessageBox,QHBoxLayout,QLabel
    from PySide6.QtTest import QTest
    from main import StemMIDIApplication
    from compositor_midi_editor import MidiSequencer
    from integrated_window_header import integrated_header
    import file_dialogs
    app=StemMIDIApplication([])
    with tempfile.TemporaryDirectory(prefix="qa_documents_") as tmp:
        path=Path(tmp);owner=QWidget();owner.menu=QMenuBar(owner);owner.main=SimpleNamespace(project_dir=path)
        original=path/"original.mid"
        mf=mido.MidiFile();tr=mf.add_track();tr.append(mido.Message("note_on",note=60,velocity=80));tr.append(mido.Message("note_off",note=60,velocity=0,time=480));mf.save(original)
        original_data=original.read_bytes()
        e=MidiSequencer(owner);e.resize(1510,850);e.show();assert e.open_midi(original);QTest.qWait(80)
        tabs=e.document_tabs
        assert tabs.count()==1 and tabs.tabText(0)=="1"
        assert e.window_drag.cursor().shape()==Qt.OpenHandCursor
        for b in e.window_drag.findChildren(QPushButton):
            assert b.cursor().shape()==Qt.PointingHandCursor,(b.text(),b.toolTip())
        parent=QWidget();row=QHBoxLayout();title=QLabel("QA");row.addWidget(title);header=integrated_header(parent,row,title)
        assert all(b.cursor().shape()==Qt.PointingHandCursor for b in header.findChildren(QPushButton))
        assert title.cursor().shape()==Qt.OpenHandCursor
        e.snapshot();e.current_notes[0]["pitch"]=62;e.redraw();e.seek_tick(120)
        question=QMessageBox.question
        QMessageBox.question=staticmethod(lambda *a,**k: QMessageBox.No)
        assert not e.new_file() and tabs.count()==1 and e.current_notes[0]["pitch"]==62
        QMessageBox.question=staticmethod(lambda *a,**k: QMessageBox.Yes)
        assert e.new_file() and tabs.count()==2 and e._document_number==2
        for pitch in (65,69):
            e.snapshot();e.current_notes.append(dict(start=0,end=960,pitch=pitch,velocity=80,channel=0));e.redraw()
            if pitch==65:assert e.new_file()
        assert tabs.count()==3 and e._document_number==3
        QTest.mouseClick(tabs,Qt.LeftButton,pos=tabs.tabRect(0).center())
        assert e._document_number==1 and e.current_notes[0]["pitch"]==62 and e._live_seek_tick==120
        e.undo();assert e.current_notes[0]["pitch"]==60;e.redo();assert e.current_notes[0]["pitch"]==62
        assert e.select_document(2) and e.current_notes[0]["pitch"]==65
        assert e.select_document(3) and e.current_notes[0]["pitch"]==69
        orig_save=file_dialogs.get_save_file_name
        file_dialogs.get_save_file_name=lambda *a,**k: ("","")
        assert not e.close_document(2,True) and e._document_number==3 and tabs.count()==3
        dest=path/"saved.mid";file_dialogs.get_save_file_name=lambda *a,**k:(str(dest),"")
        assert e.close_document(2,True) and e._document_number==3 and tabs.count()==2
        assert any(m.type=="note_on" and m.note==65 for t in mido.MidiFile(dest).tracks for m in t)
        assert original.read_bytes()==original_data
        assert e.new_file() and e._document_number==4
        assert e.close_document(4,False) and e._document_number==3
        assert [tabs.tabText(i) for i in range(tabs.count())]==["1","3"]
        assert e.persist_project_sequence()
        e.close();QTest.qWait(30)
        f=MidiSequencer(owner);assert f.recover_project_sequence()
        assert f._document_number==3 and f.current_notes[0]["pitch"]==69
        assert f.select_document(1) and f.current_notes[0]["pitch"]==62
        assert f.new_file() and f._document_number==5
        assert f.close_document(5,False) and f._document_number==3
        f.show();QTest.qWait(80)
        button=next(b for b in f.findChildren(QPushButton) if b.text()=="Encajar pistas")
        assert f.document_tabs.mapTo(f,QPoint()).x()>button.mapTo(f,QPoint()).x()
        print("DOCUMENT_TABS_OK",flush=True)
        if os.environ.get("STEMMIDI_QA_DOCUMENTS_IMAGE"):
            f.grab().save(os.environ["STEMMIDI_QA_DOCUMENTS_IMAGE"])
        f.close();file_dialogs.get_save_file_name=orig_save;QMessageBox.question=question
    print("QA_SEQUENCER_DOCUMENTS_OK",flush=True)
