"""Linked precise slider+numeric value for Composer floating modules 01 and 02.

Only UI of the Composer; the actual clip edits continue through
CompositorSession.edit_clip(), preserving undo, persistence and bounds.
"""
import math
from PySide6.QtCore import Qt,QSignalBlocker
from PySide6.QtWidgets import QWidget,QHBoxLayout,QLabel,QSlider,QSizePolicy

class LinkedParameterSlider(QWidget):
    RESOLUTION=10000
    def __init__(self,title,spin,scale="linear",parent=None):
        super().__init__(parent)
        self.spin=spin
        self.scale=scale
        self.setObjectName("composerParameterSlider")
        row=QHBoxLayout(self)
        row.setContentsMargins(3,3,3,3)
        row.setSpacing(6)
        self.label=QLabel(title,self)
        self.label.setObjectName("composerParameterLabel")
        self.label.setFixedWidth(105)
        row.addWidget(self.label)
        self.slider=QSlider(Qt.Horizontal,self)
        self.slider.setObjectName("composerParameter_"+title.split()[0].lower())
        self.slider.setRange(0,self.RESOLUTION)
        self.slider.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.slider.setMinimumWidth(150)
        self.slider.setFixedHeight(26)
        self.slider.setToolTip(title+": mueve el deslizador o escribe un valor exacto")
        row.addWidget(self.slider,1)
        spin.setParent(self)
        spin.setFixedWidth(105)
        spin.setMinimumHeight(28)
        spin.setAlignment(Qt.AlignRight)
        row.addWidget(spin)
        self.slider.valueChanged.connect(self._slider_changed)
        self.spin.valueChanged.connect(self.sync_from_spin)
        self.sync_from_spin()
    def _scale_factor(self):
        if self.scale=="beat":return 2.
        if self.scale=="fade":return .65
        return 1.5
    def _from_fraction(self,f):
        lo,hi=self.spin.minimum(),self.spin.maximum()
        f=max(0.,min(1.,f))
        if self.scale=="linear":return lo+(hi-lo)*f
        k=self._scale_factor()
        return lo+k*math.expm1(f*math.log1p((hi-lo)/k))
    def _to_fraction(self,value):
        lo,hi=self.spin.minimum(),self.spin.maximum()
        if self.scale=="linear":return (value-lo)/max(1e-9,hi-lo)
        k=self._scale_factor()
        return math.log1p(max(0.,value-lo)/k)/math.log1p((hi-lo)/k)
    def _slider_changed(self,step):
        value=round(self._from_fraction(step/self.RESOLUTION),
                    self.spin.decimals())
        # The spin emits valueChanged; its handler remaps the rounded value
        # back to the slider, without recursive feedback.
        with QSignalBlocker(self.slider):
            self.spin.setValue(value)
    def sync_from_spin(self,*args):
        step=round(max(0.,min(1.,self._to_fraction(self.spin.value())))
                   *self.RESOLUTION)
        with QSignalBlocker(self.slider):
            self.slider.setValue(step)
    def set_edit_enabled(self,enabled):
        self.slider.setEnabled(bool(enabled))
        self.spin.setEnabled(bool(enabled))
