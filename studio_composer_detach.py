"""Dock/undock the REAL Piano Roll Componer page, not cloned widgets.

All melody, harmony and drum controls remain the original live QWidget
instances. User geometry is persisted between sessions. Safe redocking
also runs on normal window closure and host shutdown.
"""
from PySide6.QtCore import Qt,QSettings
from PySide6.QtWidgets import (
    QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
    QComboBox,QApplication
)

class ComposerDetached(QDialog):
    def __init__(self,tab):
        super().__init__(tab.piano)
        self.tab=tab
        self.area=tab.pages["composition"][0]
        self.index=tab.tabs.indexOf(self.area)
        if self.index<0:
            raise RuntimeError("Componer no está acoplado en Piano Roll")
        self.placeholder=QWidget(tab.tabs)
        self.placeholder.setObjectName("compositionDetachedPlaceholder")
        placeholder_layout=QVBoxLayout(self.placeholder)
        explanation=QLabel(
            "El módulo Componer está abierto en una ventana flotante "
            "redimensionable. Los instrumentos y ajustes siguen activos.",
            self.placeholder)
        explanation.setWordWrap(True)
        placeholder_layout.addWidget(explanation)
        dock_here=QPushButton("Acoplar Componer aquí",self.placeholder)
        dock_here.clicked.connect(self.close)
        placeholder_layout.addWidget(dock_here)
        placeholder_layout.addStretch(1)
        tab.tabs.removeTab(self.index)
        tab.tabs.insertTab(self.index,self.placeholder,"Componer")
        tab.tabs.setCurrentIndex(self.index)
        self.setObjectName("stemmidiComposerAllGeneratorsFloating")
        self.setWindowTitle(
            "StemMIDI Studio · Componer · Melodía / Acordes / Batería")
        self.setWindowFlags(
            Qt.Window|Qt.FramelessWindowHint|Qt.WindowCloseButtonHint|
            Qt.WindowMinMaxButtonsHint)
        self.setMinimumSize(1050,490)
        self.setSizeGripEnabled(True)
        self.setStyleSheet("""
           QDialog#stemmidiComposerAllGeneratorsFloating{
              background:#071a35;color:#d8faff;}
           QDialog#stemmidiComposerAllGeneratorsFloating QLabel{
              color:#bfeeff;}
           QDialog#stemmidiComposerAllGeneratorsFloating QPushButton{
              background:#124f80;border:1px solid #54daec;
              color:#e9ffff;border-radius:5px;padding:5px;
              min-height:24px;font-weight:700;}
        """)
        self.content=QVBoxLayout(self)
        self.content.setContentsMargins(6,7,6,6)
        self.content.setSpacing(4)
        header=QHBoxLayout()
        title=QLabel("COMPOSICIÓN IA · AJUSTES COMPLETOS",self)
        title.setStyleSheet(
            "font-weight:800;font-size:14px;color:#75ffee")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(QLabel("Compás",self))
        self.meter=QComboBox(self)
        self.meter.setObjectName("floatingComposerTimeSignature")
        original=tab.ai_meter
        for index in range(original.count()):
            self.meter.addItem(original.itemText(index),
                               original.itemData(index))
        self.meter.setCurrentIndex(original.currentIndex())
        self.meter.currentIndexChanged.connect(original.setCurrentIndex)
        self._meter_source=original
        self._meter_callback=self.meter.setCurrentIndex
        original.currentIndexChanged.connect(self._meter_callback)
        header.addWidget(self.meter,0)
        self.open_full_song=QPushButton(
            "Canción completa · intro, puentes, salida…",self)
        self.open_full_song.clicked.connect(
            lambda:self.tab._show_ai_floating("Canción"))
        header.addWidget(self.open_full_song)
        self.open_neural_director=QPushButton("Director neuronal · Prompt",self)
        self.open_neural_director.setObjectName("floatingDirectNeuralDirector")
        self.open_neural_director.clicked.connect(lambda:self.tab._show_ai_floating("Director"))
        header.addWidget(self.open_neural_director)
        self.dock_button=QPushButton("↙ Acoplar",self)
        self.dock_button.clicked.connect(self.close)
        header.addWidget(self.dock_button)
        from integrated_window_header import integrated_header
        self.content.addWidget(integrated_header(self,header,title))
        self.area.setParent(self)
        self.content.addWidget(self.area,1)
        self.area.show()
        from detached_composer_layout import CompactDetached
        self.compact=CompactDetached(self)
        settings=QSettings("StemMIDI Studio","Composer Floating")
        self.resize(1280,760)
        state=settings.value("geometry")
        if state is not None:
            try:self.restoreGeometry(state)
            except (ValueError,TypeError):pass
        screen=QApplication.primaryScreen()
        if screen and not self.frameGeometry().intersects(
                screen.availableGeometry()):
            target=screen.availableGeometry()
            self.resize(min(1280,target.width()),
                        min(760,target.height()))
            self.move(target.center()-self.rect().center())

    def closeEvent(self,event):
        # Return the shared battery panel before redocking, and keep the
        # cached Director owned by Piano Roll after this window is closed.
        director=self.tab._ai_dialog
        if director is not None and getattr(director,"_composer_owner",director.parentWidget()) is self:
            if not self.tab._retire_cached_director():
                event.ignore()
                return
        try:self._meter_source.currentIndexChanged.disconnect(
            self._meter_callback)
        except (RuntimeError,TypeError):pass
        self.hide()
        if self.area is not None:
            if getattr(self,"compact",None) is not None:
                self.compact.restore();self.compact=None
            settings=QSettings("StemMIDI Studio","Composer Floating")
            settings.setValue("geometry",self.saveGeometry())
            tab=self.tab
            self.content.removeWidget(self.area)
            self.area.setParent(tab.tabs)
            current=tab.tabs.indexOf(self.placeholder)
            if current>=0:tab.tabs.removeTab(current)
            tab.tabs.insertTab(
                self.index,self.area,"Componer")
            tab.tabs.setCurrentIndex(self.index)
            self.area.show()
            self.area=None
            self.placeholder.deleteLater()
            tab._composer_window=None
        super().closeEvent(event)
