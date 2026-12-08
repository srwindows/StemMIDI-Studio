"""Un solo inspector SF2 vinculado a Melodía/Acordes/Batería.

La barra se superpone exclusivamente al hueco vacío de SALIDA, sin
introducir filas, variar alturas ni desplazar el transporte o el rollo.
Reutiliza el estado y la exportación del motor por papel existente.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QEvent, QSignalBlocker, QTimer
from PySide6.QtWidgets import (
    QComboBox, QFrame, QLabel, QPushButton,
    QHBoxLayout, QSizePolicy,
)
from PySide6.QtCore import Qt

ROLES=("melody","chords","drum")


class CompactRoleSoundFont(QObject):
    def __init__(self,engine):
        super().__init__(engine.editor)
        self.engine=engine
        self.tab=engine.tab
        self.role="melody"
        self._syncing=False
        self.frame=None
        # Las tres tarjetas anteriores permanecen como estado interno,
        # pero no se muestran ni ocupan lugar en la página.
        source=engine.frame
        content=engine.editor.content_layout
        content.removeWidget(source)
        source.hide()
        self._backing=source
        for role,button in self.tab.role_edit_buttons.items():
            button.clicked.connect(lambda _=False,r=role:self.activate(r))
        self.tab.piano.tracks_list.currentItemChanged.connect(self._selection_changed)
        self.tab.piano.midiOpened.connect(lambda *_:QTimer.singleShot(0,self.sync))
        self.tab.piano.notesChanged.connect(lambda:QTimer.singleShot(0,self.sync))

    def attach_to_route(self):
        if self.frame is not None:return
        route=getattr(self.tab,"route_frame",None)
        if route is None:return
        bar=QFrame(route)
        bar.setObjectName("pianoCompactRoleSoundFont")
        bar.setStyleSheet("""
        QFrame#pianoCompactRoleSoundFont{
          background:#0b304d;border:1px solid #357fa7;border-radius:4px;}
        QFrame#pianoCompactRoleSoundFont QLabel{
          color:#d4f2ff;font-size:11px;font-weight:600;border:none;}
        QFrame#pianoCompactRoleSoundFont QComboBox{
          color:#ecfaff;background:#113e60;border:1px solid #4e9dbd;
          border-radius:3px;padding:1px 4px;font-size:11px;
          min-height:25px;max-height:27px;}
        QFrame#pianoCompactRoleSoundFont QPushButton{
          background:#1b5374;color:#e6f8ff;border:1px solid #4394b3;
          border-radius:3px;padding:2px 4px;font-size:11px;
          min-height:25px;max-height:27px;}
        QFrame#pianoCompactRoleSoundFont QPushButton:hover{
          background:#197394;border-color:#7ad9ef;}
        """)
        row=QHBoxLayout(bar)
        row.setContentsMargins(3,1,3,1)
        row.setSpacing(2)
        load=QPushButton("Cargar SF2",bar)
        load.setObjectName("pianoRoleCompactLoadSF2")
        load.setToolTip("Cargar SoundFont para la pista activa, sin tocar otras pistas")
        load.setFixedHeight(27)
        load.setFixedWidth(74)
        load.clicked.connect(self._choose_file)
        row.addWidget(load,0,Qt.AlignVCenter)
        self.combos={}
        # Una sola línea: Etiqueta → Desplegable, sin apilar columnas.
        # Solo se modifica ESTE grupo: no afecta al tamaño del transporte,
        # ni a los controles de salida, ni a la distribución del piano.
        fields=(("sf2","SoundFont",77),
                ("bank","Banco",43),
                ("family","Familia",75),
                ("voice","Instrumento",111))
        self.labels={}
        for key,caption,field_width in fields:
            title=QLabel(caption,bar)
            title.setObjectName("pianoCompactRoleLabel_"+key)
            title.setAlignment(Qt.AlignVCenter|Qt.AlignLeft)
            title.setFixedWidth(title.fontMetrics().horizontalAdvance(caption)+3)
            title.setFixedHeight(27)
            row.addWidget(title,0,Qt.AlignVCenter)
            self.labels[key]=title
            combo=QComboBox(bar)
            # No permitir que el pulido global cambie el ancho al abrir
            # o seleccionar un instrumento con nombre largo.
            combo.setProperty("preserveComboWidth",True)
            combo.setObjectName("pianoCompactRole_"+key)
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            if key=="voice":
                combo.setMinimumWidth(field_width)
                combo.setMaximumWidth(150)
                combo.setFixedHeight(27)
                combo.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
            else:
                combo.setFixedSize(field_width,27)
                combo.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
            row.addWidget(combo,1 if key=="voice" else 0,Qt.AlignVCenter)
            self.combos[key]=combo
            combo.currentIndexChanged.connect(
                lambda _=None,k=key:self._changed(k))
        export=QPushButton("Exportar MIDI ▾",bar)
        export.setObjectName("pianoCompactExportMidi")
        export.setFixedWidth(95)
        export.setFixedHeight(27)
        export.clicked.connect(self.engine.show_export_menu)
        export.setToolTip("Exportar canción multipista o instrumentos individuales")
        row.addWidget(export,0,Qt.AlignVCenter)
        bar.setFixedHeight(35)
        self.frame=bar
        self.engine.frame=bar
        self.engine.export_button=export
        self.export_button=export
        route.installEventFilter(self)
        self.sync()
        bar.show()
        QTimer.singleShot(0,self._position)
        QTimer.singleShot(200,self._position)

    def _position(self):
        if self.frame is None:return
        route=self.tab.route_frame
        status=self.tab.route_status
        # No tocar los widgets originales; empieza tras el texto real
        # de estado y ocupa solo el espacio sobrante de esa misma fila.
        real=status.fontMetrics().horizontalAdvance(status.text())
        start=max(0,status.x()+min(status.width(),real+8))
        room=route.width()-start-4
        # La variante estrecha adapta únicamente los desplegables nuevos.
        if room<365:
            start=max(status.x()+75,route.width()-525)
            room=route.width()-start-4
        self.frame.setGeometry(start,2,max(0,room),35)
        if room>=370:
            self.frame.raise_()

    def eventFilter(self,obj,event):
        if obj is getattr(self.tab,"route_frame",None) and event.type()==QEvent.Resize:
            QTimer.singleShot(0,self._position)
        return super().eventFilter(obj,event)

    def activate(self,role):
        if role not in ROLES:return
        self.role=role
        self.sync()

    def _selection_changed(self,*_):
        tracks=self.tab.piano.tracks
        index=self.tab.piano.track_index
        if 0<=index<len(tracks):
            from composition_linked_rhythm import track_role
            role=track_role(tracks[index])
            if role in ROLES and role!=self.role:self.activate(role)

    def sync(self):
        if self.frame is None or self._syncing:return
        self._syncing=True
        try:
            selected=self.engine.sections[self.role]
            for key,target in self.combos.items():
                source=selected[key]
                with QSignalBlocker(target):
                    target.clear()
                    for index in range(source.count()):
                        target.addItem(source.itemIcon(index),
                                       source.itemText(index),
                                       source.itemData(index))
                    target.setCurrentIndex(source.currentIndex())
                    target.setToolTip(
                        dict((("melody","Melodía"),("chords","Acordes"),
                              ("drum","Batería")))[self.role]+
                        " · "+(source.currentText() or "Sin selección"))
            self.frame.setToolTip(
                {"melody":"Melodía","chords":"Acordes","drum":"Batería"}[self.role]
                +" · SF2, banco, familia e instrumento independientes")
        finally:
            self._syncing=False

    def _changed(self,key):
        if self._syncing:return
        selected=self.engine.sections[self.role]
        target=selected[key]
        source=self.combos[key]
        idx=source.currentIndex()
        if idx<0:return
        new=source.itemData(idx)
        index=next((i for i in range(target.count())
                    if target.itemData(i)==new),-1)
        if index>=0 and index!=target.currentIndex():
            target.setCurrentIndex(index)    # Lógica original, solo papel activo
        self.sync()

    def _choose_file(self):
        self.engine.load_sf2(self.role)
        self.sync()
