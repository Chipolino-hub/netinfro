from datetime import datetime
from uuid import uuid4

import psycopg
from PySide6.QtCore import QDate, QTime
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateTimeEdit, QDialog, QFormLayout, QHBoxLayout, QLineEdit, QScrollArea, QTextEdit,
    QVBoxLayout, QWidget,
)

from app.config import timezone
from app.queries.catalog import ACTIONS, ENUMS, LABELS, LOOKUPS
from desktop.data import error_text
from desktop.widgets import button, label


class Editor(QDialog):
    def __init__(self,parent,inventory,action,record=None,initial=None):
        super().__init__(parent)
        self.inventory = inventory
        self.action, self.record = action,record
        self.submission = str(uuid4())
        self.initial = {**(record or {}), **(initial or {})}
        self.fields = {}
        self.date_switches = {}
        self.result_ref = None
        self.setWindowTitle(ACTIONS[action][0])
        self.resize(590, 540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22,19,22,19)
        layout.addWidget(label(ACTIONS[action][0],"heading"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        form = QWidget()
        self.form = QFormLayout(form)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addWidget(scroll,1)
        scroll.setWidget(form)
        if action == "connect_ports":
            self.setup_ports()
        for spec in ACTIONS[action][1].split():
            key = spec.rstrip("?")
            if action=="connect_ports" and key in {"port_a","port_b"}:
                continue
            self.add_field(key,spec.endswith("?"))
        self.message = label("", "error")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(button("Отмена",self.reject))
        self.submit = button("Сохранить",self.save,"primary")
        self.submit.setObjectName("save")
        self.submit.setDefault(True)
        buttons.addWidget(self.submit)
        layout.addLayout(buttons)
        if action=="connect_ports":
            self.update_connection()
        first = next(iter(self.fields.values()),None)
        if first:
            first.setFocus()

    def add_field(self,key,optional):
        value = self.initial.get(key)
        if key in {"due_at","planned_at"}:
            field = QDateTimeEdit()
            field.setCalendarPopup(True)
            field.setDisplayFormat("dd.MM.yyyy HH:mm")
            local = value or datetime.now(timezone())
            if isinstance(local,str):
                local = datetime.fromisoformat(local)
            if local.tzinfo:
                local = local.astimezone(timezone())
            field.setDate(QDate(local.year,local.month,local.day))
            field.setTime(QTime(local.hour,local.minute))
            if optional:
                switch = QCheckBox("Указать срок")
                switch.setChecked(value is not None)
                switch.toggled.connect(field.setEnabled)
                field.setEnabled(switch.isChecked())
                self.form.addRow("",switch)
                self.date_switches[key] = switch
        elif key in ENUMS or key in LOOKUPS:
            field = QComboBox()
            field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            field.setMinimumContentsLength(18)
            options = self.inventory.choices(key,self.action)
            if isinstance(value,bool):
                value = str(value).lower()
            if key in ENUMS and value is None and not optional:
                value = options[0][0]
            self.populate(field, options, value, "Не указано" if optional else "Выберите значение")
        elif key in {"description","comment","resolution","result","reason","purpose"}:
            field = QTextEdit()
            field.setAcceptRichText(False)
            field.setFixedHeight(85)
            field.setPlainText(str(value or ""))
        else:
            field = QLineEdit()
            if key.endswith("_date"):
                field.setPlaceholderText("ГГГГ-ММ-ДД")
            if key == "password":
                field.setEchoMode(QLineEdit.EchoMode.Password)
                value = None
            field.setText(str(value or ""))
        field.setObjectName(key)
        caption = LABELS[key] + (" (необязательно)" if optional else "")
        self.form.addRow(caption,field)
        self.fields[key] = field

    @staticmethod
    def populate(field, options, value, placeholder):
        field.blockSignals(True)
        field.clear()
        field.addItem(placeholder,None)
        for ident,title in options:
            field.addItem(title,ident)
        index = field.findData(value)
        field.setCurrentIndex(max(0,index))
        field.blockSignals(False)

    def setup_ports(self):
        for key, caption in [
            ("device_a","Первое устройство"),("port_a","Его физический порт"),
            ("device_b","Второе устройство"),("port_b","Его физический порт"),
        ]:
            field = QComboBox()
            field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            field.setMinimumContentsLength(18)
            field.setObjectName(key)
            self.form.addRow(caption,field)
            self.fields[key] = field
        self.preview = label("", "soft")
        self.preview.setWordWrap(True)
        self.form.addRow(self.preview)
        self.device_a, self.port_a, self.device_b, self.port_b = self.fields.values()
        self.reload_ports(self.initial)
        self.device_a.currentIndexChanged.connect(self.update_connection)
        self.port_a.currentIndexChanged.connect(self.update_connection)
        self.device_b.currentIndexChanged.connect(self.update_connection)
        self.port_b.currentIndexChanged.connect(self.update_connection)

    def reload_ports(self,current):
        self.ports = self.inventory.available_ports()
        a = current.get("device_a")
        if not a and current.get("port_a"):
            a = next((p["device_id"] for p in self.ports if p["id"] == current["port_a"]),None)
        self.devices = list({p["device_id"]:p["device"] for p in self.ports}.items())
        self.populate(self.device_a,self.devices,a,"Выберите устройство")
        self.update_connection(first=current.get("port_a"), other=current.get("device_b"), second=current.get("port_b"))

    def update_connection(self,_index=None,*,first=None,other=None,second=None):
        a = self.device_a.currentData()
        if first is None:
            first = self.port_a.currentData()
        self.populate(self.port_a,[(p["id"],p["name"]) for p in self.ports if p["device_id"]==a],first,"Выберите порт")
        self.port_a.setEnabled(a is not None)
        if other is None:
            other = self.device_b.currentData()
        can_choose_other = self.port_a.currentData() is not None
        options = [(key,text) for key,text in self.devices if a!=key] if can_choose_other else []
        self.populate(self.device_b,options,other,"Выберите устройство")
        self.device_b.setEnabled(can_choose_other)
        b = self.device_b.currentData()
        if second is None:
            second = self.port_b.currentData()
        self.populate(self.port_b,[(p["id"],p["name"]) for p in self.ports if p["device_id"]==b],second,"Выберите порт")
        self.port_b.setEnabled(b is not None)
        complete = self.port_a.currentData() is not None and self.port_b.currentData() is not None
        if complete:
            self.preview.setText(f"{self.device_a.currentText()} / {self.port_a.currentText()} ↔ {self.device_b.currentText()} / {self.port_b.currentText()}")
        else:
            self.preview.setText("Выберите два устройства со свободными портами." if len(self.devices)<2 else "Выберите оба конца соединения.")
        if hasattr(self,"submit"):
            self.submit.setEnabled(complete)

    def save(self):
        values = {"request_version": self.initial["request_version"]} if "request_version" in self.initial else {}
        for name, widget in self.fields.items():
            if isinstance(widget,QDateTimeEdit):
                values[name] = widget.dateTime().toString("yyyy-MM-ddTHH:mm") if widget.isEnabled() else None
            elif isinstance(widget,QComboBox):
                values[name] = widget.currentData()
            elif isinstance(widget,QTextEdit):
                values[name] = widget.toPlainText()
            else:
                values[name] = widget.text()
        try:
            self.result_ref = self.inventory.save(self.action,self.record,values,self.submission)
        except (psycopg.Error,ValueError,KeyError) as exc:
            self.message.setText(error_text(exc,self.action))
            if self.action == "connect_ports" and getattr(exc,"sqlstate",None) in {"23505","40001"}:
                try:
                    self.reload_ports(values)
                except psycopg.Error:
                    pass
            if "password" in self.fields:
                self.fields["password"].clear()
        else:
            self.accept()
