"""Typed MIDI event list; transactionally edit events without losing unknown metadata."""
import json
import mido
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QTableWidget,QTableWidgetItem,
    QPushButton,QHeaderView,QAbstractItemView,QDialogButtonBox,QMessageBox,QInputDialog)

TEMPLATES={
    "Control continuo CC":{"type":"control_change","control":11,"value":100},
    "Cambio de instrumento":{"type":"program_change","program":0},
    "Pitch bend":{"type":"pitchwheel","pitch":0},
    "Presión de canal":{"type":"aftertouch","value":0},
    "Presión por nota":{"type":"polytouch","note":60,"value":0},
    "Tempo (microsegundos por negra)":{"type":"set_tempo","tempo":500000},
    "Compás":{"type":"time_signature","numerator":4,"denominator":4},
    "Tonalidad":{"type":"key_signature","key":"C"},
    "Marcador":{"type":"marker","text":"Sección"},
    "Letra":{"type":"lyrics","text":""},
    "Texto":{"type":"text","text":""},
    "SysEx":{"type":"sysex","data":[]}
}
META={"set_tempo","time_signature","key_signature","marker","lyrics","text"}
def edit_events(editor):
    track=editor.tracks[editor.track_index]
    dlg=QDialog(editor);dlg.setWindowTitle("Eventos MIDI · "+track["name"]);dlg.resize(900,540);dlg.setSizeGripEnabled(True)
    layout=QVBoxLayout(dlg)
    layout.addWidget(QLabel("Edita ticks y parámetros MIDI. Las notas se editan en la lista de notas." if hasattr(editor,"arrangement") else "Edita ticks y parámetros MIDI en formato JSON. Las notas se editan en el Piano Roll."))
    table=QTableWidget(0,3);table.setHorizontalHeaderLabels(["Tick absoluto","Tipo","Parámetros MIDI"])
    table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(2,QHeaderView.Stretch)
    table.setSelectionBehavior(QAbstractItemView.SelectRows);table.setSelectionMode(QAbstractItemView.ExtendedSelection)
    layout.addWidget(table,1)
    def add(tick,msg):
        row=table.rowCount();table.insertRow(row)
        payload=msg.dict();payload.pop("time",None)
        table.setItem(row,0,QTableWidgetItem(str(tick)))
        item=QTableWidgetItem(msg.type);item.setFlags(item.flags()&~Qt.ItemIsEditable);table.setItem(row,1,item)
        table.setItem(row,2,QTableWidgetItem(json.dumps(payload,ensure_ascii=False)))
    for tick,msg in sorted(track["other"],key=lambda x:x[0]):
        add(tick,msg)
    row=QHBoxLayout();layout.addLayout(row)
    def new():
        label,ok=QInputDialog.getItem(dlg,"Añadir evento","Tipo:",list(TEMPLATES),0,False)
        if not ok:return
        data=dict(TEMPLATES[label]);typ=data.pop("type")
        if typ in META:msg=mido.MetaMessage(typ,**data)
        elif typ=="sysex":msg=mido.Message(typ,**data)
        else:msg=mido.Message(typ,channel=next(iter(track.get("channels",[])),0),**data)
        add(getattr(editor,"_live_seek_tick",0),msg)
        table.scrollToBottom()
    def remove():
        for i in sorted({x.row() for x in table.selectedIndexes()},reverse=True):table.removeRow(i)
    for name,fn in (("Añadir evento…",new),("Eliminar seleccionados",remove)):
        b=QPushButton(name);b.clicked.connect(fn);row.addWidget(b)
    row.addStretch()
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText("Aplicar");buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
    layout.addWidget(buttons);buttons.rejected.connect(dlg.reject)
    def apply():
        output=[]
        try:
            for i in range(table.rowCount()):
                tick=int(table.item(i,0).text())
                if tick<0 or tick>1000000000:raise ValueError("Tick fuera de rango")
                data=json.loads(table.item(i,2).text());typ=data.pop("type");data.pop("time",None)
                if typ=="note_on" or typ=="note_off":
                    # Unmatched source note-offs may be retained but not created in this list.
                    original=table.item(i,1).text()
                    if original!=typ:raise ValueError("Utiliza el editor de notas")
                if typ=="end_of_track":raise ValueError("El final de pista se calcula automáticamente")
                try:msg=mido.Message(typ,time=0,**data)
                except LookupError:msg=mido.MetaMessage(typ,time=0,**data)
                except ValueError:
                    # Known meta types also raise ValueError in some Mido versions.
                    msg=mido.MetaMessage(typ,time=0,**data)
                output.append((tick,msg))
        except Exception as exc:
            QMessageBox.warning(dlg,"Evento MIDI inválido",str(exc));return
        editor.snapshot();track["other"]=sorted(output,key=lambda x:x[0])
        track["channels"]=sorted(set(track.get("channels",[]))|set(n["channel"] for n in track["notes"])|{m.channel for _,m in output if hasattr(m,"channel")})
        editor.update_track_list();editor.redraw();dlg.accept()
    buttons.accepted.connect(apply);dlg.exec()

