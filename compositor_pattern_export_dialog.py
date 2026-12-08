"""Diálogo explícito de exportación del secuenciador 03."""
from __future__ import annotations
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QComboBox,QPushButton,
    QFormLayout,QDialogButtonBox,QFileDialog,QMessageBox,QGroupBox
)

AUDIO_FORMATS=(("WAV PCM 24 bits",".wav"),("FLAC sin pérdida",".flac"),
               ("MP3 320 kbps",".mp3"),("OGG Vorbis",".ogg"),
               ("AIFF PCM 24 bits",".aiff"),("M4A AAC",".m4a"))
class PatternExportDialog(QDialog):
    def __init__(self,*,folder,name,parent=None):
        super().__init__(parent)
        self.setWindowTitle("Exportar patrón MIDI o convertirlo en audio")
        self.resize(510,340)
        self.setStyleSheet("""
          QDialog{background:#0e2031;color:#e2f5fc;}
          QLabel{color:#d3e8f3;}
          QComboBox,QLineEdit{background:#152d42;color:#ffffff;
            border:1px solid #548bac;padding:6px;border-radius:4px;}
          QPushButton{background:#194968;color:#ffffff;
            border:1px solid #539fc6;padding:6px 12px;border-radius:4px;}
          QPushButton:hover{background:#277498;}
        """)
        root=QVBoxLayout(self)
        root.setSpacing(10)
        title=QLabel("ORIGEN · Patrón MIDI creado en la cuadrícula")
        title.setStyleSheet("color:#8edcf1;font-weight:800")
        root.addWidget(title)

        form=QFormLayout()
        form.setLabelAlignment(Qt.AlignRight|Qt.AlignVCenter)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(9)
        root.addLayout(form)

        self.output_type=QComboBox()
        self.output_type.addItem("MIDI original · guardar notas y eventos","midi")
        self.output_type.addItem("Audio · convertir MIDI con banco SF2","audio")
        form.addRow("Exportar como:",self.output_type)

        self.format=QComboBox()
        self.format.addItem("Archivo MIDI estándar (.mid)",".mid")
        form.addRow("Formato:",self.format)
        self.output_type.currentIndexChanged.connect(self._change_type)

        self.name=QLineEdit(str(name))
        self.name.setPlaceholderText("Nombre sin extensión")
        form.addRow("Nombre:",self.name)

        target=QHBoxLayout()
        target.setContentsMargins(0,0,0,0)
        target.setSpacing(5)
        self.folder=QLineEdit(str(folder))
        browse=QPushButton("Elegir…")
        browse.clicked.connect(self._pick_folder)
        target.addWidget(self.folder,1)
        target.addWidget(browse)
        form.addRow("Guardar en:",target)

        self.resulting=QLabel()
        self.resulting.setStyleSheet("color:#bce0f0")
        root.addWidget(self.resulting)
        self.output_type.currentIndexChanged.connect(self._refresh_target)
        self.format.currentIndexChanged.connect(self._refresh_target)
        self.name.textChanged.connect(self._refresh_target)
        self.folder.textChanged.connect(self._refresh_target)
        self._refresh_target()
        root.addStretch(1)

        buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Exportar")
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self.target=None

    def _change_type(self):
        prev=self.format.currentData()
        self.format.clear()
        if self.output_type.currentData()=="midi":
            self.format.addItem("MIDI estándar (.mid)",".mid")
            self.format.addItem("MIDI estándar (.midi)",".midi")
        else:
            for text,suffix in AUDIO_FORMATS:
                self.format.addItem(text,suffix)
        index=self.format.findData(prev)
        self.format.setCurrentIndex(max(0,index))
        self._refresh_target()

    def _pick_folder(self):
        chosen=QFileDialog.getExistingDirectory(
            self,"Dónde guardar el patrón",self.folder.text() or str(Path.home()))
        if chosen:self.folder.setText(chosen)

    def _destination(self):
        typed=self.name.text().strip()
        if not typed or typed in (".",".."):
            raise ValueError("Escribe un nombre de archivo")
        if any(x in typed for x in ("/","\\","\x00")):
            raise ValueError("El nombre no puede contener rutas o barras")
        ext=self.format.currentData() or ".mid"
        # El formato seleccionado es definitivo, no el que sugiera el nombre.
        for known in (".mid",".midi",".wav",".flac",".mp3",".ogg",".aiff",".aif",".m4a"):
            if typed.lower().endswith(known):
                typed=typed[:-len(known)]
                break
        if not typed.strip():
            raise ValueError("Escribe un nombre de archivo")
        folder=Path(self.folder.text().strip()).expanduser()
        if not folder.is_dir():
            raise ValueError("La carpeta de destino no existe")
        return folder/(typed+ext)

    def _refresh_target(self,*_):
        try:self.resulting.setText("Archivo: "+self._destination().name)
        except ValueError:self.resulting.setText("Indica nombre y carpeta")

    def _validate_and_accept(self):
        try:target=self._destination()
        except ValueError as exc:
            QMessageBox.warning(self,"Exportación",str(exc))
            return
        if target.exists():
            answer=QMessageBox.question(self,"Sobrescribir archivo",
                "Ya existe «"+target.name+"». ¿Quieres reemplazarlo?",
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
            if answer!=QMessageBox.Yes:return
        self.target=target
        self.accept()
