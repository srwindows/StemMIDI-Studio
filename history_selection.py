"""Shared row selection helpers; context menu preserves a selected group."""
from PySide6.QtCore import Qt, QItemSelectionModel
from PySide6.QtWidgets import QTableWidget
class HistoryTable(QTableWidget):
    def selectionCommand(self,index,event=None):
        from PySide6.QtCore import QEvent
        if event is not None and event.type() in (QEvent.MouseButtonPress,QEvent.MouseButtonRelease):
            if event.button()==Qt.RightButton and index.isValid() and self.selectionModel().isSelected(index):
                return QItemSelectionModel.NoUpdate
        return super().selectionCommand(index,event)

def selected_ids(table):
    return [table.item(i.row(),0).data(Qt.UserRole) for i in table.selectionModel().selectedRows(0) if table.item(i.row(),0)]

def context_row(table,pos):
    item=table.itemAt(pos)
    if item is None:return False
    if item.data(Qt.UserRole) not in selected_ids(table):
        table.clearSelection();table.selectRow(item.row())
    return True

