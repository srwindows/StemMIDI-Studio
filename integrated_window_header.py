"""App-local integrated title bar; no change to Cocoa parent relationship."""
from PySide6.QtWidgets import QWidget,QHBoxLayout,QPushButton
from PySide6.QtCore import Qt
from sequencer_arrangement import WindowDrag

def integrated_header(window,layout,title):
    def zoom():
        if window.isMaximized():window.showNormal()
        else:window.showMaximized()
    window.toggle_window_zoom=zoom
    header=WindowDrag(window);header.setObjectName('integratedFloatingTitle');window._integrated_header=header
    row=QHBoxLayout(header);row.setContentsMargins(1,0,1,0);row.setSpacing(6)
    for color,tip,action in (('#ff5f57','Cerrar',window.close),('#febc2e','Minimizar',window.showMinimized),('#28c840','Ampliar / Restaurar',zoom)):
        b=QPushButton('',header);b.setObjectName('integratedTrafficLight');b.setFixedSize(15,15);b.setToolTip(tip);b.setAccessibleName(tip);b.setCursor(Qt.PointingHandCursor)
        b.setStyleSheet('QPushButton#integratedTrafficLight{background:'+color+';border:1px solid #0b324f;border-radius:7px;min-height:0;min-width:0;padding:0;} QPushButton#integratedTrafficLight:hover{border-color:white;}')
        b.clicked.connect(lambda _,fn=action:fn());row.addWidget(b)
    row.addSpacing(6);row.addLayout(layout,1);header.watch(title)
    from PySide6.QtWidgets import QAbstractButton
    for button in header.findChildren(QAbstractButton):button.setCursor(Qt.PointingHandCursor)
    return header
