"""Acerca de, créditos y licencia: metadatos reales, no texto ficticio.

La versión de un ejecutable macOS procede de Info.plist. El autor de un
componente ajeno NO se presenta como autor de StemMIDI y las licencias de
terceros permanecen independientes del código original.
"""
from __future__ import annotations
import html
import plistlib
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QDialog, QLabel, QTabWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QTextBrowser, QPlainTextEdit, QPushButton, QMenuBar,
)


REPOSITORY="https://github.com/srwindows/StemMIDI-Studio"
LICENSE_URL="https://polyformproject.org/licenses/noncommercial/1.0.0"


def _bundle_root():
    exe=Path(sys.executable).absolute()
    if exe.parent.name=="MacOS" and exe.parent.parent.name=="Contents":
        return exe.parent.parent
    return None


def version_info():
    """Read the current build's *actual* version, without guessing."""
    bundle=_bundle_root()
    source=Path(__file__).resolve().parent
    version=None
    build=None
    if bundle is not None:
        try:
            meta=plistlib.loads((bundle/"Info.plist").read_bytes())
            version=str(meta.get("CFBundleShortVersionString") or "").strip() or None
            build=str(meta.get("CFBundleVersion") or "").strip() or None
        except (OSError,TypeError,ValueError,KeyError):
            pass
    if not version:
        for candidate in (source/"VERSION",source/"Resources"/"VERSION"):
            try:
                version=candidate.read_text(encoding="utf-8").strip()
                if version:break
            except OSError:
                continue
    try:
        date=datetime.fromtimestamp(Path(sys.executable).stat().st_mtime)
        stamp=date.strftime("%d/%m/%Y %H:%M")
    except OSError:
        stamp="No disponible"
    return {
        "version":version or "No disponible",
        "build":build or version or "No disponible",
        "date":stamp,
        "platform":"macOS" if sys.platform=="darwin" else sys.platform,
        "repo":REPOSITORY,
    }


def license_text():
    """The shipped LICENSE file; no reconstructed or shortened legal terms."""
    bundle=_bundle_root()
    source=Path(__file__).resolve().parent
    candidates=[]
    if bundle is not None:
        candidates.extend((
            bundle/"Resources"/"LICENSE",
            bundle/"Resources"/"licenses"/"LICENSE",
        ))
    candidates.append(source/"LICENSE")
    for path in candidates:
        try:
            content=path.read_text(encoding="utf-8").strip()
            if content:return content
        except (OSError,UnicodeError):
            continue
    return ("No se encuentra el texto de licencia del proyecto en este "
            "paquete. Consulta la licencia correspondiente en el repositorio: "
            +REPOSITORY)


def _rich_view(text):
    editor=QTextBrowser()
    editor.setObjectName("studioAboutText")
    editor.setHtml(text)
    editor.setOpenExternalLinks(True)
    return editor


def _about_html(v):
    version=html.escape(v["version"])
    build=html.escape(v["build"])
    date=html.escape(v["date"])
    return f"""
    <h2>StemMIDI Studio</h2>
    <p><b>Estación de trabajo de audio y MIDI</b></p>
    <table cellspacing="5" cellpadding="6">
    <tr><td><b>Versión</b></td><td>{version}</td></tr>
    <tr><td><b>Compilación</b></td><td>{build}</td></tr>
    <tr><td><b>Fecha del ejecutable</b></td><td>{date}</td></tr>
    <tr><td><b>Sistema</b></td><td>{html.escape(v["platform"])}</td></tr>
    </table>
    <p>Grabación, separación de instrumentos, conversión de audio a MIDI,
    secuenciador multipista, Piano Roll y mezclador.</p>
    <p><b>Repositorio:</b> <a href="{REPOSITORY}">srwindows/StemMIDI-Studio</a></p>
    <p>El código original está sujeto a la licencia PolyForm Noncommercial
    1.0.0 indicada en el paquete. Los componentes de terceros mantienen
    sus licencias propias.</p>
    """


def _credits_html():
    return f"""
    <h2>Créditos</h2>
    <p><b>Proyecto:</b>
    <a href="{REPOSITORY}">StemMIDI Studio · srwindows/StemMIDI-Studio</a>.
    Para atribuciones individuales y contribuciones, consulta el historial
    y los colaboradores del repositorio.</p>
    <h3>Tecnologías utilizadas</h3>
    <ul>
    <li><b>Python y PySide6 (Qt for Python)</b>: aplicación e interfaz.</li>
    <li><b>FFmpeg / FFplay</b>: procesamiento, conversión y preescucha de audio.</li>
    <li><b>FluidSynth y SoundFonts</b>: síntesis y reproducción MIDI.</li>
    <li><b>Mido</b>: lectura y manipulación de datos MIDI.</li>
    <li><b>NumPy / SciPy</b>: procesamiento y cálculo numérico.</li>
    </ul>
    <h3>Modelos de inteligencia artificial y otros recursos</h3>
    <p>Los modelos instalados, datasets, bibliotecas y bancos de sonidos
    pertenecen a sus respectivos autores y titulares. Sus condiciones de
    uso y distribución son independientes de la licencia del programa.</p>
    <p><b>Importante:</b> esta lista describe tecnologías del proyecto;
    no afirma que todos los componentes o modelos opcionales estén
    presentes en cada instalación.</p>
    """


class AboutDialog(QDialog):
    def __init__(self,parent=None,section="about"):
        super().__init__(parent)
        self.setObjectName("studioAppAboutDialog")
        self.setWindowTitle("Acerca de StemMIDI Studio")
        self.resize(760,570)
        self.setMinimumSize(620,440)
        self.setStyleSheet("""
          QDialog#studioAppAboutDialog {background:#061633;color:#e6f6ff;}
          QLabel {color:#e0f8ff;}
          QTabWidget::pane {border:1px solid #258fd0;background:#061633;}
          QTabBar::tab {background:#09265a;color:#d3f1ff;
              padding:8px 16px;border:1px solid #237fc1;}
          QTabBar::tab:selected {background:#1357a2;color:white;}
          QTextBrowser,QPlainTextEdit {background:#071c42;color:#dcefff;
              border:1px solid #276caa;padding:12px;
              font-family:Arial;font-size:12px;}
          QPushButton {background:#0a408a;border:1px solid #35bbf2;
              border-radius:5px;color:#e8fbff;padding:8px 24px;}
        """)
        box=QVBoxLayout(self)
        head=QLabel("StemMIDI Studio · Información de la aplicación")
        head.setStyleSheet("font-size:16px;font-weight:800;color:#75e6ff;")
        box.addWidget(head)
        self.tabs=QTabWidget(self)
        self.tabs.setObjectName("studioAboutTabs")
        self.tabs.addTab(_rich_view(_about_html(version_info())),"Acerca de / Versión")
        self.tabs.addTab(_rich_view(_credits_html()),"Créditos")
        editor=QPlainTextEdit()
        editor.setObjectName("studioLicenseText")
        editor.setReadOnly(True)
        editor.setPlainText(license_text())
        self.tabs.addTab(editor,"Licencia")
        box.addWidget(self.tabs,1)
        foot=QHBoxLayout()
        foot.addStretch()
        close=QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        foot.addWidget(close)
        box.addLayout(foot)
        self.tabs.setCurrentIndex({"about":0,"version":0,"credits":1,
                                   "license":2}.get(section,0))


def show_app_info(main,section="about"):
    dlg=AboutDialog(main,section)
    # Keep a reference while shown for external UI tests.
    main._stem_app_info_dialog=dlg
    return dlg.exec()


def install_app_menu(main,bar,container):
    """Install roles that Cocoa moves to the genuine macOS app menu.

    On other platforms these same actions remain under Archivo.
    """
    if getattr(bar,"_studio_info_installed",False):
        return
    bar._studio_info_installed=True
    roles=QAction.MenuRole
    v=version_info()
    mapping=[
      ("Acerca de StemMIDI Studio…","about",roles.AboutRole),
      (f"Versión {v['version']}","version",roles.ApplicationSpecificRole),
      ("Créditos…","credits",roles.ApplicationSpecificRole),
      ("Licencia…","license",roles.ApplicationSpecificRole),
      ("Preferencias…","preferences",roles.PreferencesRole),
      ("Cerrar StemMIDI Studio","quit",roles.QuitRole),
    ]
    actions={}
    for label,section,role in mapping:
        action=QAction(label,bar)
        action.setObjectName("studioAppMenu_"+section)
        action.setMenuRole(role)
        if section=="preferences":
            action.triggered.connect(lambda checked=False:__import__(
                "studio_shell").preferences(main))
        elif section=="quit":
            action.triggered.connect(main.close)
        else:
            action.triggered.connect(lambda checked=False,s=section:
                                      show_app_info(main,s))
        container.addAction(action)
        actions[section]=action
    bar._studio_info_actions=actions
    main._studio_info_actions=actions
