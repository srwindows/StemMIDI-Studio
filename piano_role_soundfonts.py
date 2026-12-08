"""Instrumentación independiente por papel y exportación MIDI del Piano Roll.

Una voz por papel: SoundFont + banco + familia + programa. Los cambios se
escriben como eventos MIDI reales, sin mezclar canales de melodía/acordes.
"""
from __future__ import annotations
import copy
import os
import tempfile
import json
import re
from pathlib import Path

import mido
from PySide6.QtCore import Qt, QSignalBlocker, QTimer
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QMenu, QPushButton, QSizePolicy, QVBoxLayout, QMessageBox,
)
from soundfont_catalog import presets, system_soundfont
from piano_roll import export_file


ROLES=(("melody","Melodía"),("chords","Acordes"),("drum","Batería"))


def _role(track):
    from composition_linked_rhythm import track_role
    return track_role(track)


def _stem(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip(" .")[:70] or "Pista"


class RoleSoundFontStrip:
    def __init__(self, tab):
        self.tab=tab
        self.editor=tab.piano
        self.sections={}
        self._busy=False
        self._midi_key=None
        self.frame=QFrame(self.editor.content_page)
        self.frame.setObjectName("pianoPerRoleSoundFontStrip")
        self.frame.setStyleSheet("""
        QFrame#pianoPerRoleSoundFontStrip{
          background:#082840;border:1px solid #2785af;border-radius:6px;}
        QFrame#pianoPerRoleSoundFontStrip QFrame[roleSection="true"]{
          background:#0c3555;border:1px solid #3b82ae;border-radius:5px;}
        QFrame#pianoPerRoleSoundFontStrip QLabel{
          font-size:10px;color:#bcdeed;}
        QFrame#pianoPerRoleSoundFontStrip QComboBox{
          font-size:10px;color:#f5fbff;background:#103d5d;
          border:1px solid #488db5;border-radius:4px;padding:2px;
          min-height:22px;max-height:25px;}
        QFrame#pianoPerRoleSoundFontStrip QPushButton{
          font-size:10px;font-weight:700;color:#ecfaff;background:#174d75;
          border:1px solid #4297ba;border-radius:4px;
          padding:2px 4px;min-height:22px;max-height:26px;}
        QFrame#pianoPerRoleSoundFontStrip QPushButton:disabled{
          color:#799db4;background:#12344f;border-color:#345871;}
        QFrame#pianoPerRoleSoundFontStrip QPushButton:hover{
          background:#196e8d;border-color:#8ee6ee;}
        """)
        outer=QHBoxLayout(self.frame)
        outer.setContentsMargins(4,4,4,4)
        outer.setSpacing(4)
        for role,label in ROLES:
            section=QFrame(self.frame)
            section.setProperty("roleSection",True)
            section.setObjectName("pianoRoleVoice_"+role)
            section.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
            layout=QVBoxLayout(section)
            layout.setContentsMargins(4,2,4,2)
            layout.setSpacing(3)
            top=QHBoxLayout()
            top.setSpacing(3)
            focus=QPushButton(label,section)
            focus.setObjectName("pianoVoiceRole_"+role)
            focus.setToolTip("Seleccionar pista para editar notas y eventos")
            focus.clicked.connect(lambda _=False,r=role: tab._select_edit_role(r))
            focus.setMaximumWidth(70)
            top.addWidget(focus,0)
            load=QPushButton("SF2…",section)
            load.setObjectName("pianoVoiceLoadSF2_"+role)
            load.setToolTip("Cargar SoundFont solo para "+label.lower())
            load.setMaximumWidth(51)
            load.clicked.connect(lambda _=False,r=role:self.load_sf2(r))
            top.addWidget(load,0)
            sf2=QComboBox(section)
            sf2.setObjectName("pianoVoiceSF2_"+role)
            sf2.setToolTip("SoundFont propio de "+label.lower())
            sf2.setMinimumWidth(70)
            sf2.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
            top.addWidget(sf2,1)
            layout.addLayout(top)
            bottom=QHBoxLayout()
            bottom.setSpacing(3)
            bank=QComboBox(section)
            bank.setObjectName("pianoVoiceBank_"+role)
            family=QComboBox(section)
            family.setObjectName("pianoVoiceFamily_"+role)
            voice=QComboBox(section)
            voice.setObjectName("pianoVoiceInstrument_"+role)
            for caption,combo,width in (("Banco",bank,56),
                                        ("Familia",family,60),
                                        ("Instrumento",voice,82)):
                text=QLabel(caption,section)
                text.setFixedWidth(text.fontMetrics().horizontalAdvance(caption)+3)
                bottom.addWidget(text,0)
                combo.setMinimumWidth(45)
                combo.setMaximumWidth(width)
                combo.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
                bottom.addWidget(combo,1)
            layout.addLayout(bottom)
            outer.addWidget(section,1)
            self.sections[role]={"frame":section,"focus":focus,"sf2":sf2,
                "bank":bank,"family":family,"voice":voice,
                "font":None,"preset":(128,0) if role=="drum" else (0,0)}
            sf2.currentIndexChanged.connect(lambda _,r=role:self.choose_font(r))
            bank.currentIndexChanged.connect(lambda _,r=role:self.choose_bank(r))
            family.currentIndexChanged.connect(lambda _,r=role:self.choose_family(r))
            voice.currentIndexChanged.connect(lambda _,r=role:self.choose_voice(r))
        self.export_button=QPushButton("Exportar MIDI ▾",self.frame)
        self.export_button.setObjectName("pianoExportGeneratedMidi")
        self.export_button.setMinimumWidth(105)
        self.export_button.setMaximumWidth(119)
        self.export_button.setToolTip(
            "Exportar toda la canción multipista o cada pista MIDI independiente")
        self.export_button.clicked.connect(self.show_export_menu)
        outer.addWidget(self.export_button,0,Qt.AlignVCenter)
        self.frame.setFixedHeight(75)
        self.editor.content_layout.insertWidget(1,self.frame,0)
        default=system_soundfont()
        for role in self.sections:
            if default:
                self.set_font(role,default,apply=False)
        self.editor.notesChanged.connect(self.refresh)
        self.editor.midiOpened.connect(lambda *_:self.restore_current())
        QTimer.singleShot(0,self.refresh)

    def _message(self,message,error=False):
        info=getattr(self.tab.tools,"info",None)
        if info is not None:info.setText(str(message))
        if error: QMessageBox.warning(self.editor,"Instrumentos MIDI",str(message))

    def _active_tracks(self,role):
        return [i for i,t in enumerate(self.editor.tracks)
                if t.get("notes") and _role(t)==role]

    def refresh(self):
        if self._busy:return
        for role,details in self.sections.items():
            indices=self._active_tracks(role)
            details["focus"].setEnabled(bool(indices))
            details["focus"].setToolTip(
                f"{len(indices)} pista(s) de {role} disponibles; "
                "el SoundFont/banco/programa se aplica solo a estas pistas")
            if not indices:continue
            first=self.editor.tracks[indices[0]]
            font=first.get("_role_soundfont")
            if font and Path(font).is_file() and str(font)!=str(details["font"]):
                self.set_font(role,Path(font),apply=False)
            # On loading a file, reflect its current voice without
            # overwriting the track as a side effect of updating the UI.
            if not first.get("_role_soundfont"):
                channel=next((int(n["channel"]) for n in first["notes"]),9 if role=="drum" else 0)
                msb=lsb=0
                for tick,msg in first.get("other",[]):
                    if tick!=0 or getattr(msg,"channel",None)!=channel:continue
                    if msg.type=="control_change" and msg.control==0:msb=msg.value
                    elif msg.type=="control_change" and msg.control==32:lsb=msg.value
                bank=(128 if role=="drum" else msb*128+lsb)
                current=(bank,int(first.get("program",0)))
                if details["preset"]!=current:self.select_preset(role,current)

    def set_font(self,role,path,apply=True):
        entry=self.sections[role]
        path=Path(path).expanduser().resolve()
        try:
            values=list(presets(path))
        except (OSError,ValueError) as exc:
            self._message("SF2 inválido: "+str(exc),True)
            return False
        available=[p for p in values if (p[0]==128 if role=="drum" else p[0]!=128)]
        if not available:
            self._message("Este SF2 no contiene "+(
                "kits de batería (banco 128)" if role=="drum" else
                "instrumentos melódicos"),True)
            return False
        entry["font"]=path
        combo=entry["sf2"]
        with QSignalBlocker(combo):
            idx=combo.findData(str(path))
            if idx<0:
                combo.addItem(path.stem,str(path))
                idx=combo.findData(str(path))
            combo.setCurrentIndex(idx)
            combo.setToolTip(str(path))
        previous=entry["preset"]
        groups=sorted({int(p[0]) for p in available})
        with QSignalBlocker(entry["bank"]):
            entry["bank"].clear()
            for value in groups:
                entry["bank"].addItem(
                    "128 · Batería" if value==128 else f"{value:03d}",value)
            wanted=entry["bank"].findData(previous[0])
            entry["bank"].setCurrentIndex(max(0,wanted))
        self._fill_families(role,preserve=previous)
        if apply:self.apply_voice(role)
        return True

    def _fill_families(self,role,preserve=None):
        entry=self.sections[role]
        bank=entry["bank"].currentData()
        if bank is None or not entry["font"]:return
        values=[(b,p,n) for b,p,n in presets(entry["font"]) if b==bank]
        gm_names=("Pianos","Percusión cromática","Órganos","Guitarras",
          "Bajos","Cuerdas","Conjuntos","Metales","Viento madera",
          "Flautas","Sintetizadores lead","Pads","Efectos","Étnicos",
          "Percusión","Efectos sonoros")
        groups=sorted({p//8 for _,p,_ in values})
        current=preserve or entry["preset"]
        target=0 if bank==128 else current[1]//8
        combo=entry["family"]
        with QSignalBlocker(combo):
            combo.clear()
            for group in groups:
                name=("Baterías" if bank==128 else
                      gm_names[group] if bank==0 and group<len(gm_names)
                      else f"Familia {group+1}")
                combo.addItem(name,group)
            wanted=combo.findData(target)
            combo.setCurrentIndex(max(0,wanted))
        self._fill_voices(role,preserve=current)

    def _fill_voices(self,role,preserve=None):
        entry=self.sections[role]
        bank=entry["bank"].currentData()
        family=entry["family"].currentData()
        values=[(b,p,n) for b,p,n in presets(entry["font"])
                if b==bank and p//8==family]
        combo=entry["voice"]
        selected=preserve or entry["preset"]
        with QSignalBlocker(combo):
            combo.clear()
            for b,p,name in values:
                combo.addItem(f"{p+1:03d} · {name}",(b,p))
            idx=next((i for i in range(combo.count())
                      if tuple(combo.itemData(i))==tuple(selected)),-1)
            combo.setCurrentIndex(max(0,idx))
        if combo.currentData() is not None:
            entry["preset"]=tuple(combo.currentData())
            combo.setToolTip(combo.currentText())

    def select_preset(self,role,preset):
        entry=self.sections[role]
        if not entry["font"]:return
        bank,program=map(int,preset)
        if entry["bank"].findData(bank)<0:return
        with QSignalBlocker(entry["bank"]):
            entry["bank"].setCurrentIndex(entry["bank"].findData(bank))
        self._fill_families(role,preserve=(bank,program))

    def choose_font(self,role):
        if self._busy:return
        value=self.sections[role]["sf2"].currentData()
        if value:self.set_font(role,value,apply=True)

    def load_sf2(self,role):
        current=self.sections[role]["font"]
        path,_=QFileDialog.getOpenFileName(self.editor,
            "Cargar SF2 de "+dict(ROLES)[role],
            str(current.parent if current else Path.home()),
            "SoundFont SF2 (*.sf2)")
        if path:self.set_font(role,path,apply=True)

    def choose_bank(self,role):
        if self._busy:return
        self._fill_families(role)
        self.apply_voice(role)

    def choose_family(self,role):
        if self._busy:return
        self._fill_voices(role)
        self.apply_voice(role)

    def choose_voice(self,role):
        if self._busy:return
        entry=self.sections[role]
        if entry["voice"].currentData() is None:return
        entry["preset"]=tuple(entry["voice"].currentData())
        self.apply_voice(role)

    def apply_voice(self,role):
        """Write a bank+program into each matching track; never touch other roles."""
        if self._busy:return False
        entry=self.sections[role]
        if entry["voice"].currentData() is None:return False
        bank,program=map(int,entry["voice"].currentData())
        path=str(entry["font"])
        indices=self._active_tracks(role)
        entry["preset"]=(bank,program)
        if not indices:return True   # A future generated track can be assigned later.
        e=self.editor
        # Plan all channel remaps BEFORE mutation. MIDI program changes act
        # per channel, so different roles must never share that channel.
        occupied={int(n["channel"]) for i,tr in enumerate(e.tracks)
                  if i not in indices for n in tr.get("notes",())}
        used=set(occupied)
        mapping={}
        for index in indices:
            track=e.tracks[index]
            channels=sorted({int(n["channel"]) for n in track["notes"]})
            track_mapping={}
            for channel in channels:
                if role=="drum":dest=9
                elif channel!=9 and channel not in occupied:dest=channel
                else:
                    dest=next((x for x in range(16) if x!=9 and x not in used),None)
                    if dest is None:
                        self._message("Sin canales MIDI libres: no se pueden asignar "
                                      "instrumentos independientes.",True)
                        return False
                track_mapping[channel]=dest
                used.add(dest)
            mapping[index]=track_mapping
        current=all(
            str(e.tracks[i].get("_role_soundfont",""))==path
            and (int(e.tracks[i].get("_role_bank",-1)),
                 int(e.tracks[i].get("program",-1)))==(bank,program)
            and all(a==b for a,b in m.items())
            for i,m in mapping.items())
        if current:return True
        self._busy=True
        try:
            live=getattr(getattr(self.tab,"_direct_transport",None),
                         "piano_live",None)
            # No detener transporte: cambios SF2/programa in-place.
            e.snapshot()
            for i,channels in mapping.items():
                track=e.tracks[i]
                for note in track["notes"]:
                    note["channel"]=channels[int(note["channel"])]
                updated=[]
                for tick,msg in track.get("other",()):
                    ch=getattr(msg,"channel",None)
                    if ch is not None and int(ch) in channels:
                        msg=msg.copy(channel=channels[int(ch)])
                        if msg.type=="program_change":continue
                        if msg.type=="control_change" and msg.control in (0,32):
                            continue
                    updated.append((tick,msg))
                for ch in sorted(set(channels.values())):
                    if bank!=0 and ch!=9:
                        updated.extend((
                            (0,mido.Message("control_change",channel=ch,
                                 control=0,value=min(127,bank//128),time=0)),
                            (0,mido.Message("control_change",channel=ch,
                                 control=32,value=bank%128,time=0)),
                        ))
                    updated.append((0,mido.Message("program_change",
                        channel=ch,program=program,time=0)))
                updated.sort(key=lambda item:item[0])
                track["other"]=updated
                track["channels"]=sorted(set(channels.values()))
                track["program"]=program
                track["_role_bank"]=bank
                track["_role_soundfont"]=path
            e.dirty=True
            e.update_track_list()
            e.redraw()
            if live and live.running:
                channels={c for table in mapping.values() for c in table.values()}
                live.apply_role_soundfont_live(channels,path,bank,program)
            recorder=getattr(self.tab,"recorder",None)
            if recorder is not None and recorder.active_roll is not None:
                recorder._save_active()
            self._message("Instrumento "+entry["voice"].currentText()
                          +" aplicado solo a "+dict(ROLES)[role].lower())
            return True
        finally:
            self._busy=False
            if hasattr(self,"compact"):
                self.compact.sync()

    def _valid_tracks(self):
        if not self.editor.midi:
            raise ValueError("Primero crea o carga una canción MIDI.")
        if not any(track.get("notes") for track in self.editor.tracks):
            raise ValueError("La canción no contiene notas MIDI.")

    def _target(self,path):
        path=Path(path).expanduser()
        return path if path.suffix.lower() in (".mid",".midi") else path.with_suffix(".mid")

    def export_multi(self,path):
        self._valid_tracks()
        destination=self._target(path)
        destination.parent.mkdir(parents=True,exist_ok=True)
        return self._export_validated(self.editor.tracks,destination)

    def _export_validated(self,tracks,destination):
        destination=Path(destination)
        if destination.is_symlink() or (self.editor.current_path and
                destination.resolve()==Path(self.editor.current_path).resolve()):
            raise ValueError("No se permite sobrescribir el MIDI original.")
        if destination.exists():
            raise FileExistsError("El destino ya existe; elige otro nombre: "+str(destination))
        fd,tmp=tempfile.mkstemp(prefix=".midi_export_",suffix=".mid",dir=destination.parent)
        os.close(fd)
        temp=Path(tmp)
        try:
            export_file(self.editor.midi,tracks,temp)
            parsed=mido.MidiFile(str(temp))
            expected=sum(len(t.get("notes",())) for t in tracks)
            actual=sum(m.type=="note_on" and m.velocity>0 for t in parsed.tracks for m in t)
            if actual!=expected:raise ValueError("La exportación no conserva todas las notas.")
            # Atomic publication without replacing any pre-existing file.
            os.link(temp,destination)
            return destination
        finally:
            temp.unlink(missing_ok=True)

    def _single_track_midi(self,track,path):
        """One complete part plus conductor tempo/meter/tonality metadata."""
        conductor={"name":"Tempo y compás","notes":[],"other":[],
                   "channels":[],"program":0}
        globals_seen=set()
        for tr in self.editor.tracks:
            for tick,msg in tr.get("other",()):
                if msg.type not in ("set_tempo","time_signature","key_signature"):
                    continue
                sig=(int(tick),bytes(msg.bin()) if not msg.is_meta else str(msg))
                if sig not in globals_seen:
                    conductor["other"].append((int(tick),msg.copy(time=0)))
                    globals_seen.add(sig)
        part=copy.deepcopy(track)
        part["other"]=[(tick,msg) for tick,msg in part.get("other",())
                       if msg.type not in ("set_tempo","time_signature","key_signature")]
        return self._export_validated([conductor,part],path)

    def export_individual(self,folder,role=None):
        self._valid_tracks()
        root=Path(folder).expanduser()
        root.mkdir(parents=True,exist_ok=True)
        tracks=[tr for tr in self.editor.tracks if tr.get("notes")
                and (role is None or _role(tr)==role)]
        if not tracks:
            raise ValueError("No hay pistas MIDI en esa categoría.")
        written=[]
        for n,track in enumerate(tracks,1):
            title=_stem(track.get("name",f"Pista {n}"))
            base=root/f"{title}.mid"
            path=base
            suffix=2
            while path.exists():
                path=root/f"{title}_{suffix}.mid"
                suffix+=1
            written.append(self._single_track_midi(track,path))
        return written

    def show_export_menu(self):
        popup=QMenu(self.frame)
        whole=popup.addAction("Canción completa · MIDI multipista…")
        separate=popup.addAction("Todas las pistas · MIDI individuales…")
        popup.addSeparator()
        options={}
        for role,name in ROLES:
            options[popup.addAction(name+" · MIDI individual…")]=role
        action=popup.exec(self.export_button.mapToGlobal(
            self.export_button.rect().bottomLeft()))
        if action is None:return
        return self.export_selection(action==whole,options.get(action))

    def export_selection(self,whole,role=None):
        """Route the user's chosen export action to the appropriate writer."""
        try:
            if whole:
                default=(self.editor.current_path.stem if
                         self.editor.current_path else "Canción completa")
                filename,_=QFileDialog.getSaveFileName(self.editor,
                    "Exportar canción MIDI multipista",
                    str(Path.home()/(default+"_multipista.mid")),
                    "Archivo MIDI (*.mid)")
                if not filename:return
                saved=[self.export_multi(filename)]
            else:
                folder=QFileDialog.getExistingDirectory(self.editor,
                    "Carpeta para las pistas MIDI",str(Path.home()))
                if not folder:return
                saved=self.export_individual(folder,role)
            self._message(
                f"{len(saved)} MIDI exportado(s) en {saved[0].parent}")
            return saved
        except (OSError,ValueError,EOFError) as exc:
            self._message("No se pudo exportar: "+str(exc),True)

    def _project_metadata_file(self):
        project=getattr(self.tab.main,"project_dir",None)
        return Path(project)/".stemmidi_piano_sf2_roles.json" if project else None

    def save_current(self,path=None):
        """Local SF2 paths are project metadata; MIDI embeds only bank/program."""
        dest=Path(path or self.editor.current_path) if (path or self.editor.current_path) else None
        manifest=self._project_metadata_file()
        if not dest or not manifest or not dest.is_file():return
        try:
            state=json.loads(manifest.read_text()) if manifest.is_file() else {}
            if not isinstance(state,dict):state={}
            rel=str(dest.relative_to(Path(self.tab.main.project_dir)))
            state[rel]={role:str(entry["font"]) for role,entry in self.sections.items()
                        if entry["font"] and self._active_tracks(role)}
            tmp=manifest.with_suffix(".tmp")
            tmp.write_text(json.dumps(state,indent=2,ensure_ascii=False))
            tmp.replace(manifest)
        except (OSError,ValueError,TypeError):
            pass

    def restore_current(self):
        manifest=self._project_metadata_file()
        path=self.editor.current_path
        if manifest and manifest.is_file() and path:
            try:
                saved=json.loads(manifest.read_text())
                key=str(Path(path).relative_to(Path(self.tab.main.project_dir)))
                for role,font in saved.get(key,{}).items():
                    if role in self.sections and Path(font).is_file():
                        self.set_font(role,font,apply=False)
                        # The MIDI contains the bank/program already; only
                        # restore SF2 path on the parsed in-memory tracks.
                        for i in self._active_tracks(role):
                            self.editor.tracks[i]["_role_soundfont"]=str(Path(font).resolve())
            except (OSError,ValueError,TypeError):
                pass
        self.refresh()


def install(tab):
    controls=RoleSoundFontStrip(tab)
    tab.role_soundfonts=controls
    return controls
