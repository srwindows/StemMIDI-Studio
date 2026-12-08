from pathlib import Path
import re
p=Path(__file__).with_name('separation_guitar_studio.py')
data=p.read_text()
old=data
data=data.replace('QProgressBar, QScrollArea, QDoubleSpinBox, QSpinBox, QGroupBox, QSizePolicy)',
                  'QProgressBar, QScrollArea, QDoubleSpinBox, QSpinBox, QGroupBox, QSizePolicy, QSlider, QFrame)')
data=data.replace('from PySide6.QtCore import Qt, QProcess, QProcessEnvironment, QTimer, Signal, QObject',
                  'from PySide6.QtCore import Qt, QProcess, QProcessEnvironment, QTimer, Signal, QObject')

component = '''
class ParameterSlider(QWidget):
    """Compact label + genuine live slider + numeric edit, no separated labels."""
    changed=Signal(int)
    def __init__(self,title,low,high,default,helptext='',parent=None):
        super().__init__(parent)
        self.setMaximumWidth(500)
        line=QHBoxLayout(self);line.setContentsMargins(0,1,0,1);line.setSpacing(6)
        lab=QLabel(title);lab.setMinimumWidth(90);lab.setMaximumWidth(104)
        lab.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        self.slider=QSlider(Qt.Horizontal)
        self.slider.setRange(low,high)
        self.slider.setMinimumWidth(90)
        self.slider.setMaximumWidth(245)
        self.spin=QSpinBox();self.spin.setRange(low,high);self.spin.setFixedWidth(58)
        self.slider.valueChanged.connect(self.spin.setValue)
        self.spin.valueChanged.connect(self.slider.setValue)
        self.spin.valueChanged.connect(self.changed.emit)
        line.addWidget(lab)
        line.addWidget(self.slider,1)
        line.addWidget(self.spin)
        self.setToolTip(helptext)
        lab.setToolTip(helptext)
        self.setValue(default)
    def value(self):return self.spin.value()
    def setValue(self,value):self.spin.setValue(int(value))
    def blockControllers(self,blocked):
        self.slider.blockSignals(blocked);self.spin.blockSignals(blocked)

'''
data=data.replace('class GuitarPanel(QWidget):',component+'class GuitarPanel(QWidget):',1)

init = '''
    def __init__(self,sep,host,parent=None):
        super().__init__(parent)
        self.sep=sep
        self.host=host
        self.process=None
        self._process_log=[]
        self.outputs=[]
        self.rows=[]
        self.meter_data={}
        self.playing=False
        self._fullscreen=None
        self._history=[]
        self._history_index=-1
        self._restoring=False
        self._preset_model=None
        self._compact=True
        self._preview_active=[]
        self.preview_generation=0
        self.preview_active=[]
        self.preview_mix=None
        self.events=Events(self)
        self.events.progress.connect(self.status_message)
        self.events.downloaded.connect(self._download_finished)
        self.events.analyzed.connect(self._analyzed)
        self.events.preview_ready.connect(self._preview_ready)

        self.root=QGridLayout(self)
        self.root.setContentsMargins(4,4,4,4)
        self.root.setHorizontalSpacing(8)
        self.root.setVerticalSpacing(6)

        def card():
            w=QFrame(self)
            w.setFrameShape(QFrame.NoFrame)
            w.setObjectName('guitarStudioCard')
            return w

        # HEADER · Compact and expanded views use the same live widgets.
        self.header_card=card()
        header=QHBoxLayout(self.header_card)
        header.setContentsMargins(4,2,4,2);header.setSpacing(7)
        self.header_title=QLabel('SEPARACIÓN DE GUITARRAS')
        self.header_title.setStyleSheet('font-weight:700;color:#9bdeff;')
        self.header_title.setVisible(False)
        self.model=QComboBox()
        self.model.setMaximumWidth(330)
        self.model.setMinimumWidth(170)
        for key,info in MODELS.items():
            self.model.addItem(info['title'],key)
        self.expand=QPushButton('Ampliar / Maximizar')
        self.expand.setMaximumWidth(145)
        self.expand.clicked.connect(self.toggle_fullscreen)
        header.addWidget(self.header_title)
        header.addWidget(QLabel('Modelo'))
        header.addWidget(self.model,1)
        header.addWidget(self.expand)
        header.addStretch(1)

        # SOURCE + OPTIONAL LARGE MODEL CATALOGUE
        self.source_card=card()
        source_layout=QVBoxLayout(self.source_card)
        source_layout.setContentsMargins(5,2,5,2)
        source_layout.setSpacing(5)
        self.state=QLabel('')
        self.state.setStyleSheet('color:#a8dcf3;')
        source_layout.addWidget(self.state)
        source_line=QHBoxLayout()
        source_line.setSpacing(5)
        self.path=QLineEdit()
        self.path.setPlaceholderText('Audio de origen para separar guitarras')
        self.path.setMaximumWidth(650)
        self.path.setText(sep.file_edit.text().strip())
        browse=QPushButton('Archivo…')
        browse.setMaximumWidth(91)
        browse.clicked.connect(self.choose_audio)
        source_line.addWidget(QLabel('Fuente'))
        source_line.addWidget(self.path,1)
        source_line.addWidget(browse)
        source_layout.addLayout(source_line)
        download=QHBoxLayout();download.setSpacing(5)
        self.download_menu=QComboBox()
        self.download_menu.addItem('Modelos grandes · descargas oficiales…',None)
        for key,info in LARGE_MODELS.items():
            self.download_menu.addItem('%s (≈%.2f GB)'%
                (info['title'],info['size']/1e9),key)
        self.download_menu.setMaximumWidth(485)
        self.download_menu.setMinimumWidth(150)
        self.download_menu.setToolTip('Descargas oficiales sujetas a comprobación de espacio. SAM requiere acceso autorizado.')
        self.install_btn=QPushButton('Instalar')
        self.install_btn.setMaximumWidth(90)
        self.install_btn.clicked.connect(self.install_selected)
        download.addWidget(QLabel('Opcionales'))
        download.addWidget(self.download_menu,1)
        download.addWidget(self.install_btn)
        download.addStretch(1)
        source_layout.addLayout(download)

        # EDITABLE INFERENCE: slider and exact number always side by side.
        self.params_card=card()
        params=QVBoxLayout(self.params_card)
        params.setContentsMargins(5,3,5,3);params.setSpacing(4)
        preset_line=QHBoxLayout();preset_line.setSpacing(6)
        self.preset=QComboBox()
        self.preset.setMaximumWidth(240)
        preset_line.addWidget(QLabel('Preset'))
        preset_line.addWidget(self.preset)
        preset_line.addStretch(1)
        params.addLayout(preset_line)

        self.overlap=ParameterSlider('Solapamiento',1,8,2,
            'Superposición de bloques (num_overlap). Más detalle implica más CPU.')
        self.infer_batch=ParameterSlider('Lote IA',1,12,1,
            'batch_size del fichero de inferencia: consumo de memoria.')
        self.batch=ParameterSlider('Hilos CPU',1,4,3,
            'Hilos de ejecución OMP. No es batch_size.')
        self.chunk_control=ParameterSlider('Bloque (s)',1,30,20,
            'Longitud del segmento en segundos. BS-RoFormer y Mel-Band tienen tamaños de origen distintos.')
        for widget in (self.overlap,self.infer_batch,self.batch,self.chunk_control):
            params.addWidget(widget)
        self.chunk=QComboBox()
        self.chunk.addItem('10 segundos',441000)
        self.chunk.addItem('20 segundos (original)',882000)
        self.chunk.setCurrentIndex(1)
        self.chunk.hide()
        self.normalize=QCheckBox('Normalizar entrada · BS-RoFormer')
        self.normalize.setToolTip('Activar normalización de nivel antes de la inferencia (no modifica el original).')
        params.addWidget(self.normalize)
        fmt_line=QHBoxLayout();fmt_line.setSpacing(6)
        self.out_fmt=QComboBox()
        self.out_fmt.addItems(['WAV sin pérdida','FLAC sin pérdida'])
        self.out_fmt.setMaximumWidth(195)
        fmt_line.addWidget(QLabel('Formato'))
        fmt_line.addWidget(self.out_fmt)
        fmt_line.addStretch(1)
        params.addLayout(fmt_line)
        self.spec_title=QLabel('DATOS DEL MODELO (SOLO LECTURA)')
        self.spec_title.setStyleSheet('color:#95cce4;font-weight:650;')
        self.spec=QLabel('')
        self.spec.setWordWrap(True)
        self.spec.setMaximumWidth(470)
        self.spec.setStyleSheet('color:#a1afc6;')
        params.addWidget(self.spec_title)
        params.addWidget(self.spec)
        params.addStretch(1)

        # ACTION STRIP; undo/redo/reset appear only in the expanded mode.
        self.actions_card=card()
        actions=QHBoxLayout(self.actions_card)
        actions.setContentsMargins(4,3,4,3);actions.setSpacing(6)
        self.run=QPushButton('Separar guitarras')
        self.run.setObjectName('primary')
        self.run.setMinimumWidth(143);self.run.setMaximumWidth(182)
        self.run.clicked.connect(self.start)
        self.cancel=QPushButton('Cancelar')
        self.cancel.setMaximumWidth(97);self.cancel.setEnabled(False)
        self.cancel.clicked.connect(self.stop)
        self.undo_btn=QPushButton('↶ Deshacer')
        self.redo_btn=QPushButton('↷ Rehacer')
        self.reset_btn=QPushButton('Reset')
        for b in (self.undo_btn,self.redo_btn,self.reset_btn):
            b.setMaximumWidth(106)
        self.undo_btn.clicked.connect(self.undo_settings)
        self.redo_btn.clicked.connect(self.redo_settings)
        self.reset_btn.clicked.connect(self.reset_settings)
        actions.addWidget(self.run)
        actions.addWidget(self.cancel)
        actions.addWidget(self.undo_btn)
        actions.addWidget(self.redo_btn)
        actions.addWidget(self.reset_btn)
        actions.addStretch(1)

        # RESULTS · Large proportional area with signal-specific peak meter.
        self.results_card=card()
        result_body=QVBoxLayout(self.results_card)
        result_body.setContentsMargins(5,4,5,4);result_body.setSpacing(5)
        result_header=QHBoxLayout();result_header.setSpacing(5)
        result_caption=QLabel('STEMS GENERADOS · PREESCUCHA SELECTIVA')
        result_caption.setStyleSheet('color:#9bdeff;font-weight:700;')
        self.result_count=QLabel('0 pistas')
        self.all_btn=QPushButton('Marcar todos')
        self.all_btn.setMaximumWidth(115)
        self.all_btn.clicked.connect(self.mark_all)
        result_header.addWidget(result_caption)
        result_header.addWidget(self.result_count)
        result_header.addStretch(1)
        result_header.addWidget(self.all_btn)
        result_body.addLayout(result_header)
        self.progress=QProgressBar()
        self.progress.setRange(0,100)
        self.progress.setValue(0)
        self.progress.setMaximumHeight(14)
        result_body.addWidget(self.progress)
        self.results=QWidget()
        self.result_layout=QVBoxLayout(self.results)
        self.result_layout.setContentsMargins(5,5,5,5)
        self.result_layout.setSpacing(8)
        self.empty=QLabel('Sin resultados. Ejecuta la separación para generar stems.')
        self.result_layout.addWidget(self.empty)
        self.results_scroll=QScrollArea()
        self.results_scroll.setWidgetResizable(True)
        self.results_scroll.setWidget(self.results)
        self.results_scroll.setMinimumHeight(150)
        self.results_scroll.setFrameShape(QFrame.StyledPanel)
        result_body.addWidget(self.results_scroll,1)

        # TRANSPORT · Common in compact / expanded; meters are real PCM.
        self.preview_card=card()
        player_layout=QVBoxLayout(self.preview_card)
        player_layout.setContentsMargins(4,1,4,1);player_layout.setSpacing(4)
        self.preview=PreviewPlayer('PREESCUCHA DE GUITARRAS MARCADAS',self)
        self.preview.set_compact(True)
        self.preview._measured_vu.meter.hide()
        self.preview.setFixedHeight(82)
        self.preview.playStateChanged.connect(self._playing_changed)
        player_layout.addWidget(self.preview)
        master=QHBoxLayout();master.setSpacing(7)
        self.master_meter=QProgressBar()
        self.master_meter.setRange(0,100)
        self.master_meter.setValue(0)
        self.master_meter.setMaximumHeight(18)
        self.master_meter.setFormat('-∞ dBFS')
        self.master_peak=QLabel('Pico: -∞ dBFS')
        master.addWidget(QLabel('VU general'))
        master.addWidget(self.master_meter,1)
        master.addWidget(self.master_peak)
        player_layout.addLayout(master)

        self.bottom_card=card()
        footer=QVBoxLayout(self.bottom_card)
        footer.setContentsMargins(4,1,4,1);footer.setSpacing(3)
        bottom=QHBoxLayout();bottom.setSpacing(8)
        self.remove_btn=QPushButton('Eliminar marcados')
        self.save_btn=QPushButton('Guardar → Resultados')
        self.remove_btn.clicked.connect(self.remove_marked)
        self.save_btn.clicked.connect(self.save_marked)
        for button,bg,edge in (
             (self.save_btn,'#036eb5','#00345b'),
             (self.remove_btn,'#842555','#370b27')):
            button.setMinimumHeight(30)
            button.setMaximumWidth(210)
            button.setStyleSheet(
                'QPushButton {color:#e9f9ff;font-weight:650;'
                'border:1px solid #65bfff;border-bottom:3px solid '+edge+';'
                'border-radius:6px;padding:3px 9px;'
                'background:qlineargradient(x1:0,y1:0,x2:0,y2:1,'
                'stop:0 #318bc5,stop:0.14 '+bg+',stop:1 '+edge+');}'
                'QPushButton:hover {border-color:#d9f5ff;}'
                'QPushButton:pressed {border-bottom:1px solid '+edge+';'
                'padding-top:5px;background:'+edge+';}')
        bottom.addWidget(self.remove_btn)
        bottom.addWidget(self.save_btn)
        bottom.addStretch(1)
        footer.addLayout(bottom)
        self.message=QLabel('Motor local · Sin ejecución en nube')
        self.message.setMaximumHeight(19)
        footer.addWidget(self.message)

        self.model.currentIndexChanged.connect(self.refresh)
        self.preset.currentIndexChanged.connect(self.apply_preset)
        for w in (self.overlap,self.infer_batch,self.batch,self.chunk_control):
            w.changed.connect(self._settings_changed)
        self.normalize.toggled.connect(self._settings_changed)
        self.out_fmt.currentIndexChanged.connect(self._settings_changed)
        self.meter_timer=QTimer(self)
        self.meter_timer.timeout.connect(self.update_meters)
        self.meter_timer.start(80)
        self._record_timer=QTimer(self)
        self._record_timer.setSingleShot(True)
        self._record_timer.setInterval(220)
        self._record_timer.timeout.connect(self._commit_history)
        self._apply_arrangement(False)
        self.refresh()
        self._commit_history()

    def _apply_arrangement(self,expanded):
        self._compact=not expanded
        sections=(self.header_card,self.source_card,self.params_card,
                  self.actions_card,self.results_card,self.preview_card,
                  self.bottom_card)
        for section in sections:self.root.removeWidget(section)
        self.root.setColumnStretch(0,1)
        self.root.setColumnStretch(1,0 if not expanded else 2)
        self.root.setRowStretch(3,0)
        if expanded:
            self.root.setContentsMargins(12,8,12,7)
            self.root.addWidget(self.header_card,0,0,1,2)
            self.root.addWidget(self.source_card,1,0)
            self.root.addWidget(self.params_card,2,0)
            self.root.addWidget(self.actions_card,3,0)
            self.root.addWidget(self.results_card,1,1,3,1)
            self.root.addWidget(self.preview_card,4,0,1,2)
            self.root.addWidget(self.bottom_card,5,0,1,2)
            self.root.setRowStretch(2,1)
            self.results_scroll.setMinimumHeight(370)
            self.header_title.setVisible(True)
            self.spec_title.setVisible(True)
            self.spec.setVisible(True)
        else:
            self.root.setContentsMargins(4,3,4,3)
            self.root.addWidget(self.header_card,0,0,1,2)
            self.root.addWidget(self.source_card,1,0,1,2)
            self.root.addWidget(self.params_card,2,0,1,2)
            self.root.addWidget(self.actions_card,3,0,1,2)
            self.root.addWidget(self.results_card,4,0,1,2)
            self.root.addWidget(self.preview_card,5,0,1,2)
            self.root.addWidget(self.bottom_card,6,0,1,2)
            self.root.setRowStretch(2,0)
            self.root.setRowStretch(4,1)
            self.results_scroll.setMinimumHeight(145)
            self.header_title.setVisible(False)
            self.spec_title.setVisible(False)
            self.spec.setVisible(False)
        for b in (self.undo_btn,self.redo_btn,self.reset_btn):
            b.setVisible(expanded)
        self._update_history_buttons()
        self.root.invalidate()

    def _snapshot(self):
        return {'model':self.current_key(),'overlap':self.overlap.value(),
                'batch':self.batch.value(),'infer_batch':self.infer_batch.value(),
                'chunk_seconds':self.chunk_control.value(),
                'normalize':self.normalize.isChecked(),
                'out_fmt':self.out_fmt.currentIndex(),
                'preset':self.preset.currentText()}

    def _settings_changed(self,*_):
        if not self._restoring:self._record_timer.start()

    def _commit_history(self):
        if self._restoring:return
        snap=self._snapshot()
        if self._history_index>=0 and self._history[self._history_index]==snap:return
        del self._history[self._history_index+1:]
        self._history.append(snap)
        if len(self._history)>70:self._history.pop(0)
        self._history_index=len(self._history)-1
        self._update_history_buttons()

    def _update_history_buttons(self):
        if not hasattr(self,'undo_btn'):return
        self.undo_btn.setEnabled(self._history_index>0)
        self.redo_btn.setEnabled(self._history_index<len(self._history)-1)

    def _restore_snapshot(self,snap):
        self._record_timer.stop()
        self._restoring=True
        try:
            self.model.setCurrentIndex(self.model.findData(snap['model']))
            if self._preset_model!=snap['model']:self.refresh()
            for name in ('overlap','batch','infer_batch'):
                getattr(self,name).setValue(snap[name])
            self.chunk_control.setValue(snap['chunk_seconds'])
            self.normalize.setChecked(snap['normalize'])
            self.out_fmt.setCurrentIndex(snap['out_fmt'])
            ix=self.preset.findText(snap['preset'])
            if ix>=0:self.preset.setCurrentIndex(ix)
        finally:self._restoring=False

    def undo_settings(self):
        self._record_timer.stop()
        self._commit_history()
        if self._history_index>0:
            self._history_index-=1
            self._restore_snapshot(self._history[self._history_index])
            self._update_history_buttons()

    def redo_settings(self):
        if self._history_index<len(self._history)-1:
            self._history_index+=1
            self._restore_snapshot(self._history[self._history_index])
            self._update_history_buttons()

    def reset_settings(self):
        self._record_timer.stop()
        self._restoring=True
        try:
            self.model.setCurrentIndex(0)
            self._preset_model=None
            self.refresh()
            self.preset.setCurrentIndex(1)
            self.apply_preset()
            self.normalize.setChecked(False)
            self.out_fmt.setCurrentIndex(0)
        finally:self._restoring=False
        self._commit_history()
'''
beg=data.index('    def __init__(self,sep,host,parent=None):',data.index('class GuitarPanel(QWidget):'))
end=data.index('    def status_message(self,message):',beg)
data=data[:beg]+init+'\n'+data[end:]

# Replace old model-change/GUI handlers with UI- and history-aware counterparts.
refresh = '''
    def refresh(self,*_):
        key=self.current_key()
        if not key:return
        was_restoring=self._restoring
        self._restoring=True
        try:
            if self._preset_model!=key:
                self._preset_model=key
                self.preset.clear()
                self.preset.addItems(PRESETS_BY_MODEL[key].keys())
                self.preset.setCurrentIndex(1)
                self._preset_defaults(key)
            bs=key in ('electric','acoustic')
            self.normalize.setVisible(bs)
            self.chunk_control.slider.setMaximum(30 if bs else 9)
            self.chunk_control.spin.setMaximum(30 if bs else 9)
            dim='1101' if bs else '256'
            seg=882000 if bs else 132300
            self.spec.setText(
                ('BS-RoFormer' if bs else 'Mel-Band RoFormer')+
                '   ·   44.100 Hz   ·   2 canales   ·   '+('20 s' if bs else '3 s')+
                ' de bloque original\\nDimensión temporal '+dim+
                ' (fija por checkpoint). Peso '+('77,6' if bs else '337')+
                ' MB · destino: '+', '.join(MODELS[key]['outputs'])+
                '. CPU local; sin GPU CUDA en este Mac.')
            self.state.setText(('Instalado' if self.installed(key) else 'No instalado')
              +' · '+MODELS[key]['title'])
            self._sync_chunk()
        finally:self._restoring=was_restoring
        if not was_restoring:self._settings_changed()

    def _preset_defaults(self,key):
        self.overlap.setValue(2)
        self.batch.setValue(3)
        self.infer_batch.setValue(1 if key!='lead' else 2)
        self.chunk_control.setValue(20 if key!='lead' else 3)
        self.normalize.setChecked(False)

    def _sync_chunk(self):
        seconds=self.chunk_control.value()
        samples=int(seconds*44100)
        ix=self.chunk.findData(samples)
        if ix>=0:self.chunk.setCurrentIndex(ix)
        else:
            self.chunk.addItem('%d segundos'%seconds,samples)
            self.chunk.setCurrentIndex(self.chunk.count()-1)

'''
beg=data.index('    def refresh(self,*_):',data.index('class GuitarPanel(QWidget):'))
end=data.index('    def choose_audio(self):',beg)
data=data[:beg]+refresh+data[end:]
preset = '''
    def apply_preset(self,*_):
        key=self.current_key()
        if not key or self.preset.currentText() not in PRESETS_BY_MODEL[key]:return
        overlap,threads=PRESETS_BY_MODEL[key][self.preset.currentText()]
        prior=self._restoring
        self._restoring=True
        try:
            self.overlap.setValue(overlap)
            self.batch.setValue(threads)
            self.infer_batch.setValue(1 if key!='lead' else 2)
            self.chunk_control.setValue(20 if key!='lead' else 3)
            self.normalize.setChecked(False)
        finally:self._restoring=prior
        if not prior:self._settings_changed()
'''
beg=data.index('    def apply_preset(self,*_):')
end=data.index('    def install_selected(self):',beg)
data=data[:beg]+preset+data[end:]
# Runner takes sample counts, not combo label.
data=data.replace("'--chunk',str(self.chunk.currentData()),","'--chunk',str(self.chunk_control.value()*44100),")
# Result count is displayed consistently and changes with selection.
data=data.replace("        self.rows=[];self.outputs=list(files);self.meter_data={}",
                  "        self.rows=[];self.outputs=list(files);self.meter_data={}\\n        self.result_count.setText('%d pistas'%len(files))")
# Full-screen uses native Mac traffic light controls (max/min/close) and a real responsive layout.
old_full='''    def toggle_fullscreen(self):
        if self._fullscreen is None:
            dialog=QDialog(self.window());dialog.setWindowTitle('Separación de guitarras · StemMIDI Studio')
            dialog.setAttribute(Qt.WA_DeleteOnClose,False)
            layout=QVBoxLayout(dialog);layout.setContentsMargins(8,8,8,8)
            self.layout().setContentsMargins(6,6,6,6)
            self.setParent(dialog);layout.addWidget(self)
            self._fullscreen=dialog
            self.expand.setText('Volver al módulo')
            dialog.finished.connect(self._restore)
            dialog.showMaximized()
        else:self._fullscreen.close()
    def _restore(self,*_):
        if self._fullscreen is None:return
        self.setParent(self.host_card.body.parentWidget())
        self.host_card.body.addWidget(self,1)
        self.show()
        self._fullscreen.deleteLater();self._fullscreen=None
        self.expand.setText('Pantalla completa')
        QTimer.singleShot(0,self.sep._final_reflow)
'''
new_full='''    def toggle_fullscreen(self):
        if self._fullscreen is not None:
            self._fullscreen.close()
            return
        # Standard titled macOS window: close (red), minimize (yellow), zoom (green).
        flags=(Qt.Window|Qt.WindowTitleHint|Qt.WindowSystemMenuHint|
               Qt.WindowMinimizeButtonHint|Qt.WindowMaximizeButtonHint|
               Qt.WindowCloseButtonHint)
        dialog=QDialog(self.host,flags)
        dialog.setWindowTitle('StemMIDI Studio · Separación profesional de guitarras')
        dialog.setAttribute(Qt.WA_DeleteOnClose,False)
        dialog.setMinimumSize(870,610)
        layout=QVBoxLayout(dialog);layout.setContentsMargins(2,2,2,2)
        self.host_card.body.removeWidget(self)
        self.setParent(dialog)
        layout.addWidget(self)
        self._fullscreen=dialog
        self.expand.setText('Volver al módulo')
        self._apply_arrangement(True)
        dialog.finished.connect(self._restore)
        dialog.showMaximized()

    def _restore(self,*_):
        dialog=self._fullscreen
        if dialog is None:return
        self._fullscreen=None
        layout=dialog.layout()
        if layout is not None:layout.removeWidget(self)
        self.setParent(self.host_card)
        self.host_card.body.addWidget(self,1)
        self._apply_arrangement(False)
        self.expand.setText('Ampliar / Maximizar')
        self.show()
        dialog.deleteLater()
        QTimer.singleShot(0,self.sep._final_reflow)
'''
if old_full not in data:
    raise Exception('Cannot find old fullscreen section')
data=data.replace(old_full,new_full)
assert data!=old
backup=p.with_name('separation_guitar_studio.py.before_professional_ui_20261116')
if not backup.exists():backup.write_text(old)
p.write_text(data)
print("PATCHED",p,len(data),"BACKUP",backup)
