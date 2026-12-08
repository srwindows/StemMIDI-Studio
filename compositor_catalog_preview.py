"""Botón ▶ por archivo, en el navegador del Compositor exclusivamente.

Delegate real, no setItemWidget: conserva el arrastre multipista,
la selección múltiple y el doble clic para insertar archivos.
"""
from pathlib import Path
from PySide6.QtCore import Qt,QEvent,QRect,QSize
from PySide6.QtGui import QColor,QPen,QFont,QPainter
from PySide6.QtWidgets import (
    QStyledItemDelegate,QStyleOptionViewItem,QStyleOptionButton,QStyle,
    QApplication
)

class CatalogPreviewDelegate(QStyledItemDelegate):
    def __init__(self,view,owner):
        super().__init__(view)
        self.view=view
        self.owner=owner
    @staticmethod
    def _button_rect(rect):
        # Proportional compact button: never intrudes into the file name.
        size=max(17,min(24,rect.height()-6))
        return QRect(rect.x()+5,rect.y()+(rect.height()-size)//2,size,size)
    def sizeHint(self,option,index):
        hint=super().sizeHint(option,index)
        return QSize(max(hint.width(),100),max(29,hint.height()))
    def paint(self,painter,option,index):
        opts=QStyleOptionViewItem(option)
        opts.rect=QRect(option.rect)
        opts.rect.setLeft(option.rect.left()+35)
        super().paint(painter,opts,index)
        rect=self._button_rect(option.rect)
        path=index.data(Qt.UserRole)
        current=Path(str(path)) if path else None
        active=(current is not None and
                self.owner._catalog_preview_path==str(current) and
                self.owner._catalog_preview_active)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        painter.setBrush(QColor("#087c9d") if active else QColor("#16476a"))
        painter.setPen(QPen(QColor("#8ae8fc"),1.2))
        painter.drawRoundedRect(rect,4,4)
        painter.setPen(QColor("#f5fdff"))
        f=QFont("Arial",max(8,int(rect.height()*.58)),QFont.Bold)
        painter.setFont(f)
        painter.drawText(rect,Qt.AlignCenter,"■" if active else "▶")
        painter.restore()
    def editorEvent(self,event,model,option,index):
        if (event.type()==QEvent.MouseButtonRelease
                and event.button()==Qt.LeftButton
                and self._button_rect(option.rect).contains(event.pos())):
            path=index.data(Qt.UserRole)
            if path:
                self.owner.preview_catalog_file(Path(path))
                return True
        return super().editorEvent(event,model,option,index)
