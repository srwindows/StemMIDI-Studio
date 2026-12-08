"""Transporte MIDI global accesible desde todas las pestañas de StemMIDI Studio.

Reutiliza PreviewPlayer/TiMidity y su medición PCM real, sin sintetizadores
duplicados ni escritura del MIDI original. Una sola reproducción activa.
"""
from __future__ import annotations
import math
from pathlib import Path

from PySide6.QtCore import Qt,QTimer,QSignalBlocker
from PySide6.QtWidgets import (QFrame,QHBoxLayout,QLabel,QComboBox,QPushButton,
                              QSlider,QProgressBar,QFileDialog,QMessageBox)
from preview_player import PreviewPlayer,timecode,AudioRoute
from studio_home import MIDI

class GlobalMidiTransport(QFrame):
    def __init__(self,main):
        super().__init__(main)
        self.main=main
        self.setObjectName("globalMidiTransport")
        self.setMinimumHeight(43)
        self.setMaximumHeight(51)
        self.setStyleSheet("""
        QFrame#globalMidiTransport {
            background:qlineargradient(x1:0,y1:0,x2:0,y2:1,
            stop:0 #0b367a,stop:1 #031634);
            border-top:1px solid #2bb1fc;
        }
        QFrame#globalMidiTransport QPushButton {
            min-height:21px;max-height:27px;padding:2px 8px;
        }
        QFrame#globalMidiTransport QComboBox {min-height:21px;max-height:27px;}
        QFrame#globalMidiTransport QLabel {font-size:11px;color:#c9f5ff;}
        QFrame#globalMidiTransport QProgressBar {
            background:#02142c;border:1px solid #267eb4;
            min-height:7px;max-height:9px;border-radius:3px;
        }
        QFrame#globalMidiTransport QProgressBar::chunk {
            background:#30eacb;border-radius:2px;
        }
        """)
        row=QHBoxLayout(self)
        row.setContentsMargins(8,3,8,4)
        row.setSpacing(5)
        # Compositor: selector de SoundFont por pista + archivo MIDI.
        # En el resto de módulos se conserva el transporte MIDI original.
        self.sf_label=QLabel("SoundFont")
        self.sf_label.setToolTip("Banco que reproduce la pista MIDI seleccionada")
        row.addWidget(self.sf_label)
        self.soundfonts=QComboBox(self)
        self.soundfonts.setObjectName("compositorPerTrackSoundFont")
        self.soundfonts.setMinimumWidth(135)
        self.soundfonts.setFixedWidth(232)
        self.soundfonts.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.soundfonts.setMinimumContentsLength(16)
        self.soundfonts.setToolTip(
            "Banco SF2/SF3 de la pista MIDI seleccionada; cada pista guarda "
            "su propio SoundFont, utilizado también al exportar audio")
        self.soundfonts.currentIndexChanged.connect(self._bank_changed)
        row.addWidget(self.soundfonts,0)
        self.load_bank_btn=QPushButton("Cargar banco…",self)
        self.load_bank_btn.setObjectName("compositorLoadSoundfont")
        self.load_bank_btn.setToolTip(
            "Importar SoundFont SF2/SF3 externo al gestor local de bancos")
        self.load_bank_btn.clicked.connect(self.load_external_bank)
        row.addWidget(self.load_bank_btn)
        self.caption=QLabel("MIDI · GLOBAL")
        self.caption.setToolTip("Reproductor disponible en todas las pestañas. No cambia de módulo.")
        row.addWidget(self.caption)
        self.files=QComboBox(self)
        self.files.setObjectName("globalMidiFiles")
        self.files.setFixedWidth(265)
        self.files.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.files.setMinimumContentsLength(16)
        self.files.setToolTip("MIDI del proyecto activo · selecciona y pulsa ▶. No abre el editor.")
        self.files.currentIndexChanged.connect(self._source_changed)
        row.addWidget(self.files,0)
        self.open_button=QPushButton("Abrir…",self)
        self.open_button.setToolTip("Elegir un MIDI externo para escucharlo, sin importarlo al proyecto.")
        self.open_button.clicked.connect(self._open_clicked)
        row.addWidget(self.open_button)
        self.play=QPushButton("▶",self)
        self.play.setObjectName("globalMidiPlay")
        self.play.setToolTip("Reproducir el MIDI seleccionado o reanudar")
        self.pause=QPushButton("Ⅱ",self)
        self.pause.setToolTip("Pausar o reanudar el MIDI")
        self.stop_button=QPushButton("■",self)
        self.stop_button.setToolTip("Detener la reproducción MIDI")
        for w in (self.play,self.pause,self.stop_button):
            w.setFixedWidth(35)
            row.addWidget(w)
        self.play.clicked.connect(self.play_selected)
        self.pause.clicked.connect(self.toggle_pause)
        self.stop_button.clicked.connect(self.stop)
        self.timeline=QSlider(Qt.Horizontal,self)
        self.timeline.setRange(0,1000)
        self.timeline.setTracking(False)
        self.timeline.setToolTip("Desplazamiento de reproducción MIDI")
        self.timeline.sliderReleased.connect(self.seek)
        row.addWidget(self.timeline,2)
        self.clock=QLabel("00:00 / 00:00",self)
        self.clock.setMinimumWidth(105)
        row.addWidget(self.clock)
        self.vus={}
        self.vu_db={}
        for channel in ("L","R"):
            tag=QLabel(channel,self)
            row.addWidget(tag)
            from studio_vu_unified import UnifiedPercentBar
            meter=UnifiedPercentBar(self)
            meter.setRange(0,100)
            meter.setTextVisible(False)
            meter.setFixedWidth(54)
            row.addWidget(meter)
            self.vus[channel]=meter
            self.vu_db[channel]=tag
        self.status=QLabel("Sin MIDI",self)
        self.status.setMinimumWidth(55)
        self.status.setMaximumWidth(115)
        row.addWidget(self.status)
        self._trailing_space=row.addStretch(1)
        self.preview=PreviewPlayer("MIDI GLOBAL",self)
        self.preview.hide()
        self.preview.error.connect(self._error)
        self.preview.fileLoaded.connect(lambda _:self.refresh())
        self._project_key=None
        self._selected_external=None
        self._catalog=()
        self._cached_scan=0.
        self._followed_preview=None
        self._composer_mode=False
        self._composer_catalog=()
        self._soundfont_catalog=()
        self._last_composer_refresh=0.
        self.sf_label.hide()
        self.soundfonts.hide()
        self.load_bank_btn.hide()
        self._timer=QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self._update_controls()

    def _project_signature(self):
        return (getattr(self.main,"project_id",None),
                str(getattr(self.main,"project_dir",None) or ""))

    def _is_composer(self):
        editor=getattr(self.main,"composer_tab",None)
        return editor is not None and self.main.tabs.currentWidget() is editor

    def _view_mode(self):
        composing=self._is_composer()
        if composing==self._composer_mode:return
        self._composer_mode=composing
        if composing and (
            self.preview._qt_active or self.preview._render is not None):
            self.stop()
        self.sf_label.setVisible(composing)
        self.soundfonts.setVisible(composing)
        self.load_bank_btn.setVisible(composing)
        for control in (self.play,self.pause,self.stop_button,self.timeline,
                        self.clock,self.status,*self.vus.values(),
                        *self.vu_db.values()):
            control.setVisible(not composing)
        self.caption.setText("Pistas MIDI" if composing else "MIDI · GLOBAL")
        self.open_button.setText("Añadir" if composing else "Abrir…")
        self.open_button.setToolTip(
            "Añadir archivos MIDI o audio externos al editor de pistas"
            if composing else
            "Seleccionar un MIDI externo para escucharlo sin importarlo")
        self.files.setToolTip(
            "MIDI del editor de pistas. Selecciona uno para activar su pista."
            if composing else "MIDI del proyecto; pulsa ▶ para escuchar")
        self._catalog=()
        self._composer_catalog=()
        self._cached_scan=0.
        if composing:self._refresh_composer(force=True)
        else:self.refresh_catalog(force=True)

    def _refresh_banks(self,track):
        from compositor_soundfonts import banks
        available=tuple(banks())
        stored=(str(track.get("soundfont")) if track and
                track.get("soundfont") else None)
        if available!=self._soundfont_catalog:
            self._soundfont_catalog=available
            with QSignalBlocker(self.soundfonts):
                self.soundfonts.clear()
                for index,(title,path) in enumerate(available):
                    self.soundfonts.addItem(title,None if index==0 and
                        title.startswith("FluidR3 GM") else path)
                    self.soundfonts.setItemData(
                        index,path,Qt.ToolTipRole)
        index=self.soundfonts.findData(stored)
        with QSignalBlocker(self.soundfonts):
            self.soundfonts.setCurrentIndex(max(0,index))
        enabled=track is not None and track.get("type")=="midi"
        self.soundfonts.setEnabled(enabled and bool(available))
        self.load_bank_btn.setEnabled(enabled)

    def _refresh_composer(self,force=False):
        import time
        editor=getattr(self.main,"composer_tab",None)
        if editor is None:return
        now=time.monotonic()
        if not force and now-self._last_composer_refresh<.2:return
        self._last_composer_refresh=now
        choices=[]
        for t in editor.session.state["tracks"]:
            if t["type"]!="midi":continue
            if not t["clips"]:
                choices.append((t["name"]+" · vacía",t["id"],None))
            for clip in t["clips"]:
                choices.append((t["name"]+" · "+clip["label"],
                                t["id"],clip["id"]))
        identity=tuple(choices)
        selected=editor.selected_track()
        current=(self.files.currentData() if self._composer_mode else None)
        chosen=None
        if selected and selected["type"]=="midi":
            if editor.selected_clip_id and any(c["id"]==
                    editor.selected_clip_id for c in selected["clips"]):
                chosen=(selected["id"],editor.selected_clip_id)
            elif (isinstance(current,tuple) and
                  current[0]==selected["id"]):
                chosen=current
            else:
                chosen=next(((tid,cid) for _,tid,cid in choices
                            if tid==selected["id"]),None)
        if identity!=self._composer_catalog:
            with QSignalBlocker(self.files):
                self.files.clear()
                for label,tid,cid in choices:
                    self.files.addItem(label,(tid,cid))
                    self.files.setItemData(self.files.count()-1,
                        label,Qt.ToolTipRole)
            self._composer_catalog=identity
        index=self.files.findData(chosen) if chosen else -1
        if chosen is not None and index>=0 and self.files.currentIndex()!=index:
            with QSignalBlocker(self.files):self.files.setCurrentIndex(index)
        self._refresh_banks(selected)

    def _composer_selected_midi(self):
        editor=getattr(self.main,"composer_tab",None)
        if editor is None:return
        item=self.files.currentData()
        if not isinstance(item,tuple) or len(item)!=2:return
        track_id,clip_id=item
        try:track=editor.session.track(track_id)
        except (KeyError,StopIteration):return
        row=next((idx for idx,t in enumerate(editor.session.state["tracks"])
                  if t["id"]==track_id),-1)
        if row>=0:editor.track_table.selectRow(row)
        if clip_id:
            editor.select_clip(clip_id)
        self._refresh_banks(track)

    def _bank_changed(self,*_):
        if not self._is_composer():return
        editor=self.main.composer_tab
        track=editor.selected_track()
        if track is None or track["type"]!="midi":return
        bank=self.soundfonts.currentData()
        if bank==track.get("soundfont"):return
        try:
            if editor.session.update_track(track["id"],soundfont=bank):
                if editor._live_audio.active:editor.stop_play()
                editor._live_audio.prewarm_midi(editor.session)
                editor.refresh_timeline(editor.selected_clip_id)
                editor.status.setText(
                    "SoundFont de «"+track["name"]+"»: "+
                    self.soundfonts.currentText()+". Resto de pistas intacto.")
        except (ValueError,OSError) as exc:
            self._refresh_banks(track)
            editor.status.setText("No se pudo seleccionar SoundFont: "+str(exc))

    def load_external_bank(self):
        if not self._is_composer():return
        editor=self.main.composer_tab
        track=editor.selected_track()
        if track is None or track["type"]!="midi":
            editor.status.setText("Selecciona primero una pista MIDI")
            return
        path,_=QFileDialog.getOpenFileName(
            self,"Instalar SoundFont SF2/SF3",str(Path.home()),
            "Bancos SoundFont (*.sf2 *.sf3)")
        if not path:return
        try:
            from compositor_soundfonts import import_bank
            copied=import_bank(path)
            self._soundfont_catalog=()
            self._refresh_banks(track)
            idx=self.soundfonts.findData(copied)
            if idx<0:raise ValueError("No se registró el banco cargado")
            self.soundfonts.setCurrentIndex(idx)
        except (OSError,ValueError) as exc:
            editor.status.setText("SoundFont: "+str(exc))

    def _open_clicked(self):
        if self._is_composer():
            self.main.composer_tab.import_media()
            self._refresh_composer(force=True)
        else:self.open_midi()

    def reset_project(self):
        """Cerrar el MIDI del proyecto anterior y la preescucha temporal."""
        self.preview.clear()
        self._selected_external=None
        self._catalog=()
        self._cached_scan=0.
        self._followed_preview=None
        self._composer_catalog=()
        self._project_key=self._project_signature()
        with QSignalBlocker(self.files):
            self.files.clear()
        self.status.setText("Sin MIDI")
        self.clock.setText("00:00 / 00:00")
        self._update_controls()

    def _inventory(self):
        main=self.main
        project=getattr(main,"project_dir",None)
        if not project:return []
        base=Path(project)
        if not base.is_dir():return []
        work=getattr(main,"workbench",None)
        candidates=[]
        if work is not None:
            for storage_name in ("midi_storage",):
                storage=getattr(work,storage_name,None)
                if storage is None:continue
                candidates.extend(storage.items)
                if storage.composite:candidates.append(storage.composite)
                for version in storage.versions:
                    candidates.extend(version.get("items",()))
                    if version.get("composite"):candidates.append(version["composite"])
            piano=getattr(work,"piano",None)
            if piano is not None and piano.current_path:
                candidates.append(piano.current_path)
        for folder in ("audio_a_midi","piano_roll","resultados",
                       "temporales/midi","temporales/piano_roll"):
            target=base/folder
            if target.is_dir() and not target.is_symlink():
                candidates.extend(
                    path for path in target.rglob("*")
                    if path.suffix.lower() in MIDI and not path.is_symlink())
        unique={}
        for item in candidates:
            try:
                p=Path(item).resolve()
                if p.suffix.lower() not in MIDI or not p.is_file() or p.is_symlink():
                    continue
                # No mezclar proyectos ni recorrer orígenes no relacionados.
                p.relative_to(base.resolve())
                unique[str(p)]=p
            except (OSError,ValueError,TypeError):
                continue
        return sorted(unique.values(),key=lambda p:(p.name.casefold(),str(p)))

    def refresh_catalog(self,force=False):
        import time
        if self._is_composer():
            self._refresh_composer(force=force)
            return
        signature=self._project_signature()
        if signature!=self._project_key:
            self.reset_project()
        now=time.monotonic()
        if not force and now-self._cached_scan<2.:return
        self._cached_scan=now
        paths=self._inventory()
        if self._selected_external and self._selected_external.is_file():
            paths.append(self._selected_external)
        catalog=tuple(str(path) for path in paths)
        if catalog==self._catalog:return
        old=self.files.currentData()
        playing=self.preview.current_file
        with QSignalBlocker(self.files):
            self.files.clear()
            for path in paths:
                self.files.addItem(path.name,str(path))
                index=self.files.count()-1
                self.files.setItemData(index,str(path),Qt.ToolTipRole)
            selected=(old if old in catalog else playing if playing in catalog else None)
            if selected is not None:
                index=self.files.findData(selected)
                if index>=0:self.files.setCurrentIndex(index)
            elif self.files.count():self.files.setCurrentIndex(0)
        self._catalog=catalog
        self._update_controls()

    def select_file(self,path,play=False):
        """Reproducir desde listas del módulo sin cambiar la pestaña."""
        if not path:return False
        try:
            item=Path(path).expanduser().resolve()
            if not item.is_file() or item.suffix.lower() not in MIDI:return False
        except (OSError,ValueError,TypeError):return False
        self.refresh_catalog(force=True)
        index=self.files.findData(str(item))
        if index<0:
            self._selected_external=item
            self.refresh_catalog(force=True)
            index=self.files.findData(str(item))
        if index<0:return False
        self.files.setCurrentIndex(index)
        self._update_controls()
        if play:return self.play_selected()
        return True

    def open_midi(self):
        import file_dialogs
        project=getattr(self.main,"project_dir",None)
        directory=str(project) if project else str(Path.home())
        filename,_=file_dialogs.get_open_file_name(
            self,"Escuchar archivo MIDI",directory,"MIDI (*.mid *.midi *.kar)")
        if filename:self.select_file(filename,play=True)

    def _source_changed(self,_index):
        if self._is_composer():
            self._composer_selected_midi()
            return
        self._update_controls()
        path=self.files.currentData()
        if path:self.status.setText("Listo")
        else:self.status.setText("Sin MIDI")

    def _current_midi_preview(self):
        other=AudioRoute.active_preview()
        if other is not None and other.current_file:
            suffix=Path(other.current_file).suffix.lower()
            if suffix in MIDI and (other._qt_active or other._play_process is not None):
                return other
        return self.preview

    def play_selected(self):
        path=self.files.currentData()
        if not path:return False
        candidate=Path(path)
        if not candidate.is_file():self.refresh_catalog(force=True);return False
        active=AudioRoute.active_preview()
        if (active is not None and active.current_file==str(candidate) and
            (active._play_process is not None or active._qt_active)):
            if active._paused:active.play_pause()
            return True
        # La mezcla en vivo sólo tiene sentido durante la escucha marcada;
        # seleccionar MIDI global la detiene para no reproducir dos fuentes.
        home=getattr(self.main,"studio_home",None)
        if home is not None:
            for attr in ("_sep_listen",):
                source=getattr(home,attr,None)
                if source is not None and source.live.running:source.stop()
            manager=getattr(home,"_floating_manager",None)
            if manager is not None:
                expanded=manager.other_expanders.get(home.midi_card)
                if expanded is not None and expanded.midi_browser.listen.live.running:
                    expanded.midi_browser.listen.stop()
        if self.preview.current_file!=str(candidate):
            return bool(self.preview.load(candidate,autoplay=True))
        if self.preview._render is not None:
            return True
        active=(self.preview._play_process is not None or self.preview._qt_active)
        if active and not self.preview._paused:return True
        self.preview.play_pause()
        return True

    def toggle_pause(self):
        p=self._current_midi_preview()
        active=(p._play_process is not None or p._qt_active)
        if active:p.play_pause()
        elif p.current_file is not None and p._prepared is not None:
            p.play_pause()

    def stop(self):
        self._current_midi_preview().stop()
        self._update_controls()
        self.status.setText("Detenido")

    def seek(self):
        p=self._current_midi_preview()
        if not p.current_file or not p._duration_ms:return
        ms=round(self.timeline.value()/1000*p._duration_ms)
        active=bool(p._play_process is not None or p._qt_active)
        paused=p._paused
        if active:p._stop_audio()
        p._set_clock(ms)
        if active and not paused:p._start_audio(ms)

    @staticmethod
    def _db_norm(value):
        if value<=0:return 0
        db=20*math.log10(max(1e-8,value))
        return max(0,min(100,round((db+60)*100/60)))

    def _update_controls(self):
        item=bool(self.files.currentData() and Path(self.files.currentData()).is_file())
        p=self._current_midi_preview()
        busy=p._render is not None
        running=bool(p._play_process is not None or p._qt_active)
        self.play.setEnabled(item and not busy)
        self.pause.setEnabled(running)
        self.stop_button.setEnabled(running or busy or bool(p.current_file))
        self.timeline.setEnabled(p._duration_ms>0)
        self.play.setText("Ⅱ" if running and not p._paused else "▶")

    def refresh(self):
        self._view_mode()
        if self._is_composer():
            self._refresh_composer()
            return
        self.refresh_catalog()
        p=self._current_midi_preview()
        active=bool(p._play_process is not None or p._qt_active)
        if p is not self.preview and active and p.current_file:
            identity=(id(p),p.current_file)
            if identity!=self._followed_preview:
                self._followed_preview=identity
                self.select_file(p.current_file,play=False)
        if p._render is not None:
            self.status.setText("Sintetizando…")
        elif active:
            self.status.setText("Pausa" if p._paused else "Reproduciendo")
        elif p.current_file:
            self.status.setText("Preparado" if p._prepared is not None else "Sin audio")
        else:self.status.setText("Sin MIDI" if not self.files.count() else "Listo")
        self.clock.setText(p.clock.text())
        if p._duration_ms>0 and not self.timeline.isSliderDown():
            with QSignalBlocker(self.timeline):
                self.timeline.setValue(round(1000*p._position()/p._duration_ms))
        vu=getattr(p,"_measured_vu",None)
        sample=(0.,0.)
        if active and not p._paused and vu is not None:
            sample=vu.sample_at(p._position())[2:]
        for index,channel in enumerate(("L","R")):
            self.vus[channel].setValue(self._db_norm(sample[index]))
            self.vu_db[channel].setToolTip(
                f"{20*math.log10(max(1e-8,sample[index])):.1f} dBFS"
                if sample[index]>0 else "Silencio")
        self._update_controls()

    def _error(self,message):
        self.status.setText("Error")
        self.status.setToolTip(str(message))

    def cleanup(self):
        self._timer.stop()
        self.preview.cleanup()

def install(main):
    shell=main.centralWidget()
    layout=shell.layout()
    bar=GlobalMidiTransport(main)
    layout.addWidget(bar,0)
    main.studio_midi_transport=bar
    def _show_for_tab(*_):
        current=main.tabs.currentWidget()
        visible=current is not getattr(main,"mixer_placeholder",None)
        if not visible and (bar.preview._qt_active or bar.preview._render is not None):
            bar.stop()
        bar.setVisible(visible)
    main.tabs.currentChanged.connect(_show_for_tab)
    main.tabs.currentChanged.connect(lambda *_:bar._view_mode())
    _show_for_tab()
    bar._view_mode()
    return bar
