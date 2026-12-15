from datetime import datetime
from uuid import uuid4

import psycopg
from PySide6.QtCore import QDate, QLocale, QTime, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateTimeEdit, QDialog, QFormLayout, QFrame, QHBoxLayout, QLineEdit, QScrollArea, QTextEdit,
    QVBoxLayout, QWidget,
)

from app.config import timezone
from app.queries.catalog import ACTIONS, ENUMS, LABELS, LOOKUPS, SCREENS
from app.services.permissions import ACTION_SCREEN
from desktop.data import error_text
from desktop.widgets import button, dialog_header, label


CONFIRMATIONS = {
    "claim_request":"Вы станете исполнителем этой заявки.",
    "start_request":"Заявка перейдёт в статус «В работе».",
    "resume_request":"Заявка вернётся в работу из ожидания.",
    "start_maintenance_task":"В очереди появится заявка, связанная с этим планом обслуживания.",
    "disconnect_link":"Оба порта освободятся. Сведения о соединении сохранятся в истории.",
    "release_ip":"Адрес освободится для нового назначения.",
    "retire_device":"После списания карточка устройства будет доступна только для просмотра.",
    "archive_interface":"Интерфейс станет недоступен для подключения и назначения адресов.",
    "deactivate_subnet":"Выдача новых адресов из этой подсети прекратится.",
}
DESTRUCTIVE = {"disconnect_link","release_ip","retire_device","archive_interface","deactivate_subnet",
               "cancel_maintenance_task","cancel_request"}


class Registration(QDialog):
    def __init__(self,parent,inventory):
        super().__init__(parent)
        self.inventory = inventory
        self.setWindowTitle("Регистрация сотрудника")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.addWidget(dialog_header("Регистрация сотрудника","NetInfra  /  Учётная запись"))
        body = QVBoxLayout()
        body.setContentsMargins(22,12,22,18)
        layout.addLayout(body)
        form = QFormLayout()
        self.login,self.person,self.password,self.repeat = (QLineEdit() for _ in range(4))
        self.login.setPlaceholderText("Например, ivan.petrov")
        self.person.setPlaceholderText("Иван Петров")
        self.password.setPlaceholderText("От 10 до 128 символов")
        for field in (self.password,self.repeat):
            field.setEchoMode(QLineEdit.EchoMode.Password)
        for caption,field in (("Логин",self.login),("Имя и фамилия",self.person),
                              ("Пароль",self.password),("Повторите пароль",self.repeat)):
            form.addRow(caption,field)
        body.addLayout(form)
        self.notice = label("","error")
        self.notice.hide()
        self.notice.setWordWrap(True)
        body.addWidget(self.notice)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(button("Отмена",self.reject))
        self.submit = button("Создать учётную запись",self.save,"primary")
        buttons.addWidget(self.submit)
        body.addLayout(buttons)
        self.login.setFocus()

    def save(self):
        try:
            self.inventory.register(self.login.text(),self.person.text(),self.password.text(),self.repeat.text())
        except (ValueError, KeyError, psycopg.Error) as exc:
            self.notice.setText(error_text(exc))
            self.notice.show()
            return
        self.password.clear()
        self.repeat.clear()
        self.accept()


class LoginSettings(QDialog):
    def __init__(self,parent,inventory):
        super().__init__(parent)
        self.inventory = inventory
        self.setWindowTitle("Настройки входа")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.addWidget(dialog_header("Настройки входа","NetInfra  /  Администрирование"))
        body = QVBoxLayout()
        body.setContentsMargins(22,12,22,18)
        layout.addLayout(body)
        self.switch = QCheckBox("Разрешить быстрый вход для демонстрации")
        self.switch.setChecked(inventory.demo_enabled())
        body.addWidget(self.switch)
        note = label("Четыре роли открывают общую учебную базу. При выключении действующие демонстрационные сеансы завершаются.","dialogHint")
        note.setWordWrap(True)
        body.addWidget(note)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(button("Отмена",self.reject))
        buttons.addWidget(button("Сохранить",self.accept,"primary"))
        body.addLayout(buttons)
        self.resize(490,self.sizeHint().height())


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
        self.session_error = None
        title, specs = ACTIONS[action]
        self.setWindowTitle(title)
        self.setObjectName("operationDialog")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint,False)
        section = SCREENS[ACTION_SCREEN[action]].title
        context = f"{section}  /  № {record['id']}" if record else section
        layout = QVBoxLayout(self)
        layout.setSpacing(0)
        layout.setContentsMargins(0,0,0,0)
        layout.addWidget(dialog_header(title,context))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        form = QWidget()
        form.setObjectName("editorBody")
        self.form = QFormLayout(form)
        self.form.setContentsMargins(24,18,24,16)
        self.form.setVerticalSpacing(10)
        self.form.setHorizontalSpacing(16)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addWidget(scroll,1)
        scroll.setWidget(form)
        if record:
            name = record.get("title") or record.get("inventory_number") or record.get("work_type") or record.get("name")
            if name:
                subject = label(name,"recordSubject")
                subject.setWordWrap(True)
                self.form.addRow(subject)
        if action in CONFIRMATIONS:
            explanation = label(CONFIRMATIONS[action],"dialogHint")
            explanation.setWordWrap(True)
            self.form.addRow(explanation)
        if action == "connect_ports":
            self.setup_ports()
        for spec in ACTIONS[action][1].split():
            key = spec.rstrip("?")
            if action=="connect_ports" and key in {"port_a","port_b"}:
                continue
            self.add_field(key,spec.endswith("?"))
        self.message = label("", "formError")
        self.message.setWordWrap(True)
        self.message.hide()
        layout.addWidget(self.message)
        footer = QFrame()
        footer.setObjectName("dialogFooter")
        buttons = QHBoxLayout(footer)
        buttons.setContentsMargins(20,12,20,12)
        buttons.addStretch()
        cancel = button("Отмена",self.reject)
        buttons.addWidget(cancel)
        self.submit = button(title if not specs or action in DESTRUCTIVE else "Сохранить",
                             self.save,"danger" if action in DESTRUCTIVE else "primary")
        self.submit.setObjectName("save")
        self.submit.setDefault(action not in DESTRUCTIVE)
        cancel.setDefault(action in DESTRUCTIVE)
        buttons.addWidget(self.submit)
        layout.addWidget(footer)
        ideal_height = layout.sizeHint().height() - scroll.sizeHint().height() + self.form.sizeHint().height() + 14
        screen = self.screen().availableGeometry()
        width = 620
        if "device_id" in self.fields or action == "connect_ports":
            width = min(850, screen.width() - 48)
        self.resize(width, min(ideal_height, screen.height() - 64, 720))
        if action=="connect_ports":
            self.update_connection()
        first = next(iter(self.fields.values()),None)
        if first:
            first.setFocus()
        elif action in DESTRUCTIVE:
            cancel.setFocus()

    def add_field(self,key,optional):
        value = self.initial.get(key)
        if key in {"due_at","planned_at"}:
            field = QDateTimeEdit()
            field.setLocale(QLocale("ru_RU"))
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
            field.setObjectName(key)
            field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            field.setMinimumContentsLength(18)
            if key=="request_id" and self.action=="add_work_log":
                requests = self.inventory.work_requests()
                options = [(r["id"],f"№ {r['id']} · {r['title']}") for r in requests]
                self.request_versions = {r["id"]:r["row_version"] for r in requests}
                if value in self.request_versions and "request_version" in self.initial:
                    self.request_versions[value] = self.initial["request_version"]
            else:
                options = self.inventory.choices(key,self.action,(self.record or {}).get(key))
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
                field.setPlaceholderText("От 10 до 128 символов")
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
            field.setItemData(field.count()-1, title, Qt.ItemDataRole.ToolTipRole)
        if options and field.objectName() in {"device_a", "device_b", "device_id"}:
            width = max(field.fontMetrics().horizontalAdvance(title) for _, title in options) + 52
            field.view().setMinimumWidth(min(width, field.screen().availableGeometry().width() - 48))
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
        values = {}
        for name, widget in self.fields.items():
            if isinstance(widget,QDateTimeEdit):
                values[name] = widget.dateTime().toString("yyyy-MM-ddTHH:mm") if widget.isEnabled() else None
            elif isinstance(widget,QComboBox):
                values[name] = widget.currentData()
            elif isinstance(widget,QTextEdit):
                values[name] = widget.toPlainText()
            else:
                values[name] = widget.text()
        if self.action=="add_work_log":
            values["request_version"] = self.request_versions.get(values["request_id"])
        try:
            self.result_ref = self.inventory.save(self.action,self.record,values,self.submission)
        except psycopg.errors.InvalidAuthorizationSpecification as exc:
            self.session_error = exc
            self.reject()
        except (psycopg.Error,ValueError,KeyError) as exc:
            self.message.setText(error_text(exc,self.action))
            self.message.show()
            if self.action == "connect_ports" and getattr(exc,"sqlstate",None) in {"23505","40001"}:
                try:
                    self.reload_ports(values)
                except psycopg.Error:
                    pass
            if "password" in self.fields:
                self.fields["password"].clear()
        else:
            self.accept()
