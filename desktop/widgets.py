from PySide6.QtCore import QPointF, Qt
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


def metric(title, value, handler, *, alert=False):
    tile = button(title, handler, "metricAlert" if alert else "metric")
    tile.setAccessibleName(f"{title} — {value}")
    row = QHBoxLayout(tile)
    row.setContentsMargins(16, 5, 14, 30)
    row.addWidget(label(str(value), "metricValue"))
    row.addStretch()
    return tile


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
        for offset,color in ((0, "#93a9c1"), (12, self.palette().windowText().color()), (24, "#657e9a")):
            points = [QPointF(5,12+offset),QPointF(35-offset/2,12+offset),
                      QPointF(53-offset/2,30+offset),QPointF(92,30+offset)]
            painter.setPen(QPen(QColor(color),1.6))
            painter.drawPolyline(points)
            for point in (points[0],points[-1]):
                painter.setBrush(QColor("white"))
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
    header = grid.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setMinimumSectionSize(80)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    widths = {"id": 80, "overdue": 115, "count": 110, "inventory_number": 165, "device_type": 165}
    if "title" in columns and "priority" in columns:
        widths.update(title=280, status=108, priority=110)
    if "duration_minutes" in columns:
        widths.update(description=350, result=240)
    if "description" in columns or "location" in columns and "model" in columns:
        grid.verticalHeader().setMinimumSectionSize(36)
        grid.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    long_fields = {"name", "title", "work_type", "summary", "path", "location", "description"}
    for col,key in enumerate(columns):
        grid.setColumnWidth(col, widths.get(key, 210 if key in long_fields else 145))
    if "full_name" in columns:
        header.setSectionResizeMode(columns.index("full_name"), QHeaderView.ResizeMode.Stretch)
    elif "location" in columns:
        header.setSectionResizeMode(columns.index("location"), QHeaderView.ResizeMode.Stretch)
    else:
        header.setStretchLastSection(True)
    for index, record in enumerate(records):
        for col, key in enumerate(columns):
            value = record.get(key)
            text = display(value,key)
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            if key in ("due_at", "planned_at") and record.get("overdue"):
                item.setForeground(QColor("#a13b2d"))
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


def overview_table(columns, records, open_row):
    grid = table(columns, records, open_row)
    grid.setProperty("overview", True)
    grid.setShowGrid(False)
    grid.setAlternatingRowColors(False)
    grid.verticalHeader().setDefaultSectionSize(35)
    header = grid.horizontalHeader()
    header.setStretchLastSection(False)
    header.setMinimumSectionSize(70)
    widths = {"inventory_number": 108, "status": 140 if "work_type" in columns else 105,
              "priority": 112, "assignee": 136,
              "due_at": 150, "planned_at": 150, "responsible": 160}
    for index, key in enumerate(columns):
        if key == "inventory_number":
            grid.horizontalHeaderItem(index).setText("Устройство")
        if key in widths:
            grid.setColumnWidth(index, widths[key])
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    return grid


def replace(layout, widget=None):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            replace(item.layout())
            item.layout().deleteLater()
    if widget:
        layout.addWidget(widget)


def logo(color, size=32):
    art = QPixmap(size * 2, size * 2)
    art.fill(Qt.GlobalColor.transparent)
    painter = QPainter(art)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 12, size / 12)
    painter.setPen(QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPolygon([QPointF(4,17), QPointF(10,5), QPointF(14,5), QPointF(20,17), QPointF(18,19), QPointF(6,19)])
    painter.drawPolyline([QPointF(6,18), QPointF(12,12), QPointF(18,18)])
    painter.drawLine(12,12,12,6)
    painter.end()
    art.setDevicePixelRatio(2)
    return art


def brand(color):
    layout = QHBoxLayout()
    layout.setSpacing(12)
    glyph = QLabel()
    glyph.setPixmap(logo(color))
    layout.addWidget(glyph)
    layout.addWidget(label("NetInfra", "brand"))
    return layout


def app_icon():
    return QIcon(logo("#28517b", 64))
