"""Panel de Preferencias: planificación automática, editable y segura.

No activa el entrenamiento. El botón "Aplicar preferencias" guarda una
política de recursos que la futura cola de entrenamiento podrá consultar.
"""
from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QFormLayout,QLabel,QComboBox,
    QPushButton,QSpinBox,QCheckBox,QHBoxLayout,QListWidget,QFileDialog,
    QMessageBox,QGroupBox)
from PySide6.QtCore import Qt
from neural_music_sources import (
    register,review_source,forget_source,read as read_sources,allowed_folders)
from autonomous_training_planner import system_snapshot,recommended,load,effective

class AutomaticTrainingTab(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self._fact=system_snapshot()
        self._recommended=recommended(self._fact)
        self._saved=load()
        self._initializing=True
        lay=QVBoxLayout(self)
        lay.setSpacing(12)
        title=QLabel("PLANIFICACIÓN SEGURA DEL APRENDIZAJE",self)
        title.setStyleSheet("font-size:17px;font-weight:800;color:#9be7f4")
        lay.addWidget(title)
        subtitle=QLabel(
          "StemMIDI calcula automáticamente los recursos apropiados para este "
          "ordenador. Puedes modificar cada límite sin desactivar la "
          "planificación automática. Los modelos entrenados se revisan "
          "antes de utilizarlos, nunca se instalan solos.",self)
        subtitle.setWordWrap(True)
        lay.addWidget(subtitle)
        self.training_enabled=QCheckBox(
            "Activar aprendizaje automático SOLO cuando el equipo esté inactivo",
            self)
        self.training_enabled.setObjectName("enableIdleAutonomousLearning")
        self.training_enabled.setChecked(
            self._saved.get("training_enabled",False))
        self.training_enabled.setToolTip(
            "Solo usa carpetas expresamente autorizadas. "
            "Se interrumpe al trabajar y nunca promociona un modelo solo.")
        lay.addWidget(self.training_enabled)
        form=QFormLayout()
        form.setSpacing(9)
        self.planning=QComboBox(self)
        self.planning.setObjectName("trainingPlanningMode")
        self.planning.addItem("Automático recomendado","automatic")
        self.planning.addItem("Manual supervisado","manual")
        self.planning.setCurrentIndex(max(0,self.planning.findData(
            self._saved.get("planning","automatic"))))
        form.addRow("Planificación",self.planning)
        def spin(name,minval,maxval,suffix):
            widget=QSpinBox(self)
            widget.setObjectName("trainingPlan_"+name)
            widget.setRange(minval,maxval)
            widget.setSuffix(suffix)
            widget.setFixedWidth(145)
            widget.setValue(int(self._saved.get(name,self._recommended[name])))
            form.addRow({
                "idle_minutes":"Inactividad mínima",
                "max_cpu_busy_percent":"Uso de CPU previo máximo",
                "training_cpu_threads":"Hilos máximos de entrenamiento",
                "training_memory_limit_gb":"Memoria máxima",
                "min_free_disk_gb":"Espacio libre mínimo"
            }[name],widget)
            return widget
        self.fields={
          "idle_minutes":spin("idle_minutes",5,120," minutos"),
          "max_cpu_busy_percent":spin("max_cpu_busy_percent",10,60," %"),
          "training_cpu_threads":spin("training_cpu_threads",1,16," hilos"),
          "training_memory_limit_gb":spin("training_memory_limit_gb",1,32," GB"),
          "min_free_disk_gb":spin("min_free_disk_gb",5,100," GB")
        }
        self.power=QCheckBox(
           "En portátiles, entrenar solo conectado a corriente",self)
        self.power.setChecked(bool(self._saved.get(
           "require_ac_power",self._recommended["require_ac_power"])))
        form.addRow("Alimentación",self.power)
        self.mode=QLabel("Review · evaluación obligatoria · aprobación manual",self)
        self.mode.setStyleSheet("color:#f5cc95;font-weight:700")
        form.addRow("Control de modelos",self.mode)
        self.source_info=QLabel(
          "Fuentes: accepted (aprobados), private (requieren permiso) e "
          "imported (pendientes de revisión). Solo procesamiento local.",self)
        self.source_info.setWordWrap(True)
        form.addRow("Protección de datos",self.source_info)
        lay.addLayout(form)
        source_box=QGroupBox("FUENTES LOCALES · PERMISOS POR CARPETA",self)
        source_layout=QVBoxLayout(source_box)
        source_layout.setSpacing(5)
        self.sources=QListWidget(source_box)
        self.sources.setObjectName("learningSourceRegistry")
        self.sources.setMaximumHeight(95)
        self.sources.setToolTip(
            "accepted: autorizado; private: permiso separado; "
            "imported: revisión pendiente. No se suben archivos.")
        source_layout.addWidget(self.sources)
        source_actions=QHBoxLayout()
        self.source_kind=QComboBox(source_box)
        self.source_kind.setObjectName("learningSourceKind")
        for label,kind in (("Imported · pendiente","imported"),
                           ("Accepted · aprobado","accepted"),
                           ("Private · privado","private")):
            self.source_kind.addItem(label,kind)
        source_actions.addWidget(self.source_kind)
        add=QPushButton("Añadir carpeta…",source_box)
        add.clicked.connect(self.add_source)
        source_actions.addWidget(add)
        approve=QPushButton("Aprobar",source_box)
        approve.clicked.connect(self.approve_source)
        source_actions.addWidget(approve)
        remove=QPushButton("Excluir",source_box)
        remove.clicked.connect(self.remove_source)
        source_actions.addWidget(remove)
        source_layout.addLayout(source_actions)
        self.source_status=QLabel(source_box)
        self.source_status.setStyleSheet("color:#82e8d9;font-size:11px")
        source_layout.addWidget(self.source_status)
        lay.addWidget(source_box)
        self._refresh_sources()
        row=QHBoxLayout()
        self.reset=QPushButton("Restablecer recomendación automática",self)
        self.reset.clicked.connect(self.reset_recommendation)
        row.addWidget(self.reset)
        row.addStretch(1)
        lay.addLayout(row)
        self.status=QLabel(self)
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#9acbd9")
        lay.addWidget(self.status)
        lay.addStretch(1)
        for widget in self.fields.values():
            widget.valueChanged.connect(self._edited)
        self.power.toggled.connect(self._edited)
        self.training_enabled.toggled.connect(self._edited)
        self.planning.currentIndexChanged.connect(self._edited)
        self._initializing=False
        self._edited()

    def _refresh_sources(self):
        self.sources.clear()
        from PySide6.QtWidgets import QListWidgetItem
        for source in read_sources():
            status=source["source"]
            allowed=source.get("consent") and source.get("reviewed")
            text=("✓ " if allowed and status!="imported" else "○ ")
            text+=status.upper()+" · "+source["path"]
            item=QListWidgetItem(text,self.sources)
            item.setData(Qt.UserRole,source["path"])
        self.source_status.setText(
            f"{len(allowed_folders())} carpetas autorizadas. "
            "Solo se utilizan localmente, nunca en el instalador.")

    def add_source(self):
        folder=QFileDialog.getExistingDirectory(
            self,"Seleccionar carpeta de entrenamiento local")
        if not folder:return
        kind=self.source_kind.currentData()
        approved=False
        consent=False
        if kind!="imported":
            response=QMessageBox.question(
                self,"Autorizar entrenamiento local",
                "¿Permites utilizar los archivos MIDI de esta carpeta "
                "exclusivamente para entrenar modelos locales, sin subir "
                "ni distribuir los archivos originales?",
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
            if response!=QMessageBox.Yes:return
            approved=consent=True
        try:
            register(folder,status=kind,consent=consent,
                     approved_by_user=approved)
            self._refresh_sources()
        except (OSError,ValueError,PermissionError) as error:
            QMessageBox.warning(self,"Fuente no añadida",str(error))

    def approve_source(self):
        current=self.sources.currentItem()
        if current is None:return
        selected=current.data(Qt.UserRole)
        response=QMessageBox.question(
            self,"Review de fuente MIDI",
            "¿Aprobar esta carpeta para entrenamiento local "
            "y excluirla de los archivos del programa?",
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
        if response!=QMessageBox.Yes:return
        try:
            review_source(selected,accept=True)
            self._refresh_sources()
        except (OSError,ValueError,PermissionError) as error:
            QMessageBox.warning(self,"Fuente no aprobada",str(error))

    def remove_source(self):
        current=self.sources.currentItem()
        if current is None:return
        folder=current.data(Qt.UserRole)
        response=QMessageBox.question(
            self,"Excluir fuente",
            "Dejar de usar esta carpeta en entrenamientos nuevos. "
            "Los originales no se borrarán. ¿Confirmas?",
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
        if response!=QMessageBox.Yes:return
        forget_source(folder)
        self._refresh_sources()

    def reset_recommendation(self):
        self._initializing=True
        self.planning.setCurrentIndex(
            self.planning.findData("automatic"))
        for key,widget in self.fields.items():
            widget.setValue(self._recommended[key])
        self.power.setChecked(self._recommended["require_ac_power"])
        self._initializing=False
        self._edited()

    def _edited(self,*_):
        if self._initializing:return
        facts=self._fact
        values={key:widget.value() for key,widget in self.fields.items()}
        adjusted=sum(values[k]!=self._recommended[k] for k in values)
        adjusted+=int(self.power.isChecked()!=
                      self._recommended["require_ac_power"])
        self.status.setText(
          f"Equipo: {facts['cpu_physical']} núcleos físicos · "
          f"{facts['ram_total_gb']:.1f} GB RAM · "
          f"{facts['disk_free_gb']:.1f} GB libres. "
          + (f"{adjusted} límite(s) ajustado(s) por ti. " if adjusted else
             "Recomendación automática sin cambios. ")
          + ("El entrenador trabajará al quedar inactivo y con fuentes "
             "aprobadas; cada candidato requiere Review. "
             if self.training_enabled.isChecked() else
             "Aprendizaje autónomo desactivado; puedes habilitarlo. "))

    def proposed(self):
        plan=dict(self._recommended)
        plan["planning"]=self.planning.currentData()
        values={key:int(widget.value()) for key,widget in self.fields.items()}
        values["require_ac_power"]=bool(self.power.isChecked())
        plan.update(values)
        plan["user_overrides"]={
            key:val for key,val in values.items()
            if val!=self._recommended[key]}
        # Requisito del usuario: estos límites nunca son editables
        # y siguen activos aunque el resto sea manual.
        plan["mode"]="review"
        plan["train_only_when_idle"]=True
        plan["auto_promote"]=False
        plan["training_enabled"]=bool(
            self.training_enabled.isChecked())
        return effective(plan,self._fact)
