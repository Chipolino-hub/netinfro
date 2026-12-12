from PySide6.QtCore import QPointF, Qt, QRectF
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.queries.catalog import LABELS
from app.services.presentation import display

EXTRA_LABELS = {"port_status":"Статус порта", "peer":"Другой конец", "summary":"Изменения",
                "field":"Поле", "old":"Было", "new":"Стало"}


def label(text, role=None):
    widget = QLabel(str(text))
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    return widget


def button(text, handler, role=None):
    widget = QPushButton(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if role:
        widget.setProperty("role", role)
    widget.clicked.connect(handler)
    return widget


def panel():
    widget = QFrame()
    widget.setProperty("role", "panel")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(18, 15, 18, 16)
    layout.setSpacing(10)
    return widget, layout


class CircuitMark(QWidget):
    """Network traces drawn at the display's native scale."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(104,62)

    def paintEvent(self,event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for offset,color in ((0,"#57897d"),(12,"#b6e4a5"),(24,"#6fb9a2")):
            points = [QPointF(5,12+offset),QPointF(35-offset/2,12+offset),
                      QPointF(53-offset/2,30+offset),QPointF(92,30+offset)]
            painter.setPen(QPen(QColor(color),1.6))
            painter.drawPolyline(points)
            for point in (points[0],points[-1]):
                painter.setBrush(QColor("#163d36"))
                painter.drawEllipse(point,3,3)


def dialog_header(title,context):
    header = QFrame()
    header.setObjectName("dialogHeader")
    row = QHBoxLayout(header)
    row.setContentsMargins(23,14,20,14)
    column = QVBoxLayout()
    column.setSpacing(3)
    column.addWidget(label(context,"dialogContext"))
    heading = label(title,"dialogTitle")
    heading.setWordWrap(True)
    column.addWidget(heading)
    row.addLayout(column,1)
    row.addWidget(CircuitMark())
    return header


def table(columns, records, open_row=None):
    grid = QTableWidget(len(records), len(columns))
    grid.setHorizontalHeaderLabels([LABELS.get(key,EXTRA_LABELS.get(key,key)) for key in columns])
    grid.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    grid.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    grid.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    grid.setAlternatingRowColors(True)
    grid.setWordWrap(True)
    grid.verticalHeader().hide()
    grid.verticalHeader().setDefaultSectionSize(36)
    grid.horizontalHeader().setMinimumSectionSize(80)
    grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    grid.horizontalHeader().setStretchLastSection(True)
    for col,key in enumerate(columns):
        grid.setColumnWidth(col, 210 if key in {"name","title","work_type","summary","path","location","description"}
                            else 145 if key not in {"id","overdue","count"} else 80)
    for index, record in enumerate(records):
        for col, key in enumerate(columns):
            value = record.get(key)
            text = display(value,key)
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            if key in {"status","priority","technical_condition","port_status","overdue"}:
                if value in {"faulty","critical",True}:
                    item.setForeground(QColor("#a13b2d"))
                elif value in {"waiting","high","Недоступен"}:
                    item.setForeground(QColor("#8c5b13"))
                elif value in {"in_progress","operational","Подключён","Свободен"}:
                    item.setForeground(QColor("#156554"))
            grid.setItem(index,col,item)
    if open_row:
        grid.cellDoubleClicked.connect(lambda row, _col: open_row(records[row]))
    return grid


def replace(layout, widget=None):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            replace(item.layout())
            item.layout().deleteLater()
    if widget:
        layout.addWidget(widget)


def logo(size=40):
    art = QPixmap(size,size)
    art.fill(Qt.GlobalColor.transparent)
    painter = QPainter(art)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size/40,size/40)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#ddefb7"))
    painter.drawRoundedRect(QRectF(1,1,38,38),9,9)
    painter.setPen(QPen(QColor("#19352d"),2))
    painter.drawLine(12,27,20,13)
    painter.drawLine(20,13,28,27)
    painter.drawLine(12,27,28,27)
    for x,y in [(12,27),(20,13),(28,27)]:
        painter.setBrush(QColor("#19352d"))
        painter.drawEllipse(QRectF(x-3,y-3,6,6))
    painter.end()
    return art


def brand():
    layout = QHBoxLayout()
    glyph = QLabel()
    glyph.setPixmap(logo())
    layout.addWidget(glyph)
    layout.addWidget(label("NetInfra", "brand"))
    layout.addStretch()
    return layout


def app_icon():
    return QIcon(logo(64))
