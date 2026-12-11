from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

import psycopg

from app.queries.catalog import ACTIONS, ADMIN, LABELS, SCREENS
from desktop.data import RELATED, display, error_text
from desktop.widgets import button, dialog_header, label, panel, replace, table


FIELDS = {
    "devices": "model_id location_id responsible_user_id serial_number device_type purchase_date commissioned_date",
    "requests": "device_id created_by assignee due_at request_type description resolution cancellation_reason minutes created_at",
    "interfaces": "device_id kind connector_type mac_address speed_mbps is_archived",
    "connections": "port_a port_b medium label comment created_at",
    "subnets": "network purpose is_active",
    "addresses": "interface_id subnet_id assigned_at comment",
    "works": "request_id performer performed_at duration_minutes description result",
    "plans": "device_id request_id work_type planned_at responsible status description",
    "users": "username full_name role_code is_active",
    "locations": "path kind parent_id is_active",
    "manufacturers": "name is_active",
    "types": "name is_active",
    "models": "name manufacturer_id device_type_id description is_active",
}


class Record(QWidget):
    def __init__(self,workspace,section,record):
        super().__init__()
        self.workspace,self.section,self.record = workspace,section,record
        self.inventory = workspace.inventory
        self.ident = record["id"]
        self.related = self.inventory.references(record)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(23,17,23,18)
        top = QHBoxLayout()
        top.addWidget(button("← К списку",workspace.back))
        top.addWidget(label(SCREENS[section].title,"soft"))
        top.addStretch()
        layout.addLayout(top)
        title = next((str(record[key]) for key in ("title","port_name","name","work_type","username","address","label","endpoint_a") if record.get(key)),SCREENS[section].title)
        heading = label(title,"heading")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        chips = QHBoxLayout()
        if section=="devices":
            chips.addWidget(label(record["inventory_number"],"identifier"))
        if section=="requests":
            chips.addWidget(label(f"Заявка № {self.ident}","identifier"))
        for key in ("lifecycle_status","technical_condition","status","priority"):
            if record.get(key):
                value = record[key]
                role = "warning" if value in {"faulty","critical","high","waiting"} else "pill"
                chips.addWidget(label(display(value,key),role))
        chips.addStretch()
        layout.addLayout(chips)
        if section=="devices" or section=="requests":
            actions = QHBoxLayout()
            actions.setSpacing(7)
            self.form_actions(actions, primary_only=True)
            actions.addStretch()
            layout.addLayout(actions)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs,1)
        self.tabs.addTab(self.summary(),"Карточка")
        for tab in RELATED.get(section,{}):
            self.tabs.addTab(Related(self,tab),"История" if tab=="history" else "Порты" if tab=="interfaces" else SCREENS[tab].title)
        self.tabs.currentChanged.connect(self.load_tab)
        if section=="devices":
            self.tabs.setCurrentIndex(0)

    def load_tab(self,index):
        page = self.tabs.widget(index)
        if isinstance(page,Related) and not page.loaded:
            page.reload()

    def edit(self,name,record=None,initial=None):
        self.workspace.edit(name,record,initial)

    def form_actions(self,layout,primary_only=False):
        section,record = self.section,self.record
        primary = {"register_device","update_device","assign_request","claim_request","start_request","resume_request","close_request"}
        for action in SCREENS[section].actions.split():
            if self.inventory.allowed(action,record) and ((action in primary) == primary_only if section in {"devices","requests"} else True):
                layout.addWidget(button(ACTIONS[action][0],lambda checked=False,a=action:self.edit(a,record),
                                        "primary" if action in {"update_device","start_request","close_request"} else None))
        if primary_only and section=="requests" and record["status"]=="in_progress" and self.inventory.allowed("pause_request",record):
            initial = {"request_id":self.ident,"request_version":record["row_version"]}
            layout.addWidget(button("Записать работу",lambda:self.edit("add_work_log",initial=initial),"primary"))

    def summary(self):
        view = QWidget()
        outer = QVBoxLayout(view)
        outer.setContentsMargins(12,12,12,8)
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        frame = QWidget()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(0,0,0,0)
        scroll.setWidget(frame)
        outer.addWidget(scroll)
        summary, body = panel()
        body.addWidget(label("Сведения","section"))
        grid = QGridLayout()
        grid.setColumnStretch(1,1)
        for i,key in enumerate(FIELDS[self.section].split()):
            target = self.related.get(key)
            value = target[2] if target else self.record.get(key)
            name = LABELS.get(key,key)
            if key in {"port_a","port_b"}:
                name = "Первый конец" if key=="port_a" else "Второй конец"
            grid.addWidget(label(name,"caption"),i,0,Qt.AlignmentFlag.AlignTop)
            if target and (target[0] not in ADMIN or self.inventory.user["role_code"]=="admin"):
                field = button(value,lambda checked=False,s=target[0],n=target[1]:self.workspace.open_record(s,n),"link")
                grid.addWidget(field,i,1,Qt.AlignmentFlag.AlignLeft)
            else:
                field = label(display(value,key))
                field.setWordWrap(True)
                grid.addWidget(field,i,1)
        body.addLayout(grid)
        layout.addWidget(summary)
        if self.section=="interfaces":
            actions = QHBoxLayout()
            if self.record["is_free"] and self.inventory.allowed("connect_ports"):
                actions.addWidget(button("Соединить порты",lambda:self.edit("connect_ports",initial={"device_a":self.record["device_id"],"port_a":self.ident}),"primary"))
            if not self.record["is_archived"] and self.record["lifecycle_status"] in {"in_service","maintenance"} and self.inventory.allowed("assign_ip"):
                actions.addWidget(button("Назначить адрес",lambda:self.edit("assign_ip",initial={"interface_id":self.ident})))
            actions.addStretch()
            layout.addLayout(actions)
        optional = QGridLayout()
        group = QWidget()
        group.setLayout(optional)
        buffer = QHBoxLayout()
        self.form_actions(buffer)
        while buffer.count():
            pos = optional.count()
            optional.addWidget(buffer.takeAt(0).widget(),pos//3,pos%3)
        layout.addWidget(group)
        layout.addStretch()
        return view


class Related(QWidget):
    def __init__(self,parent,section):
        super().__init__()
        self.record,self.section,self.inventory = parent,section,parent.inventory
        self.loaded = False
        self.page = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12,12,12,8)
        self.toolbar = QHBoxLayout()
        layout.addLayout(self.toolbar)
        self.box = QVBoxLayout()
        layout.addLayout(self.box,1)
        self.configure()

    def configure(self):
        for section,action in [
            ("interfaces","add_interface"),("connections","connect_ports"),
            ("requests","create_request"),("plans","create_maintenance_task"),("works","add_work_log"),
        ]:
            if self.section != section or not self.inventory.allowed(action):
                continue
            entry = self.record.record
            if self.record.section=="devices" and entry["lifecycle_status"]=="retired":
                continue
            if section=="works":
                if entry["status"]!="in_progress" or not self.inventory.allowed("pause_request",entry):
                    continue
                defaults = {"request_id":entry["id"],"request_version":entry["row_version"]}
            elif section=="connections":
                defaults = {"device_a":entry["id"]}
            else:
                defaults = {"device_id":entry["id"]}
            self.toolbar.addWidget(button(ACTIONS[action][0],lambda checked=False,a=action,v=defaults:self.record.edit(a,initial=v),"primary"))
        self.toolbar.addStretch()
        self.toolbar.addWidget(button("Обновить",self.reload))

    def reload(self):
        try:
            if self.section=="interfaces":
                self.render_ports(self.inventory.ports(self.record.ident))
            else:
                self.render_records(self.inventory.related(self.record.section,self.section,self.record.ident,self.page))
        except psycopg.errors.InvalidAuthorizationSpecification:
            self.record.workspace.window.expired(self.record.workspace)
        except (psycopg.Error,ValueError,KeyError) as exc:
            self.record.workspace.flash(error_text(exc),True)
        else:
            self.loaded = True

    def render_ports(self,records):
        replace(self.box)
        for kind,title in [("physical","Физические порты"),("logical","Логические интерфейсы")]:
            self.box.addWidget(label(title,"section"))
            entries = [item for item in records if item["kind"]==kind]
            if not entries:
                self.box.addWidget(label("Записей нет.","soft"))
                continue
            columns = ["name","port_status","peer","connector_type","speed_mbps"] if kind=="physical" else ["name","mac_address","is_archived"]
            grid = table(columns,entries,lambda item:self.record.workspace.open_record("interfaces",item["id"]))
            self.box.addWidget(grid,1)
            if kind=="physical":
                self.port_buttons(grid,entries)

    def port_buttons(self,grid,entries):
        line = QHBoxLayout()
        open_link = button("Открыть соединение",lambda:self.record.workspace.open_record("connections",entries[grid.currentRow()]["link_id"]))
        open_peer = button("Соседнее устройство",lambda:self.record.workspace.open_record("devices",entries[grid.currentRow()]["peer_device"]))
        connect = button("Подключить порт",lambda:self.record.edit("connect_ports",initial={
            "device_a":self.record.ident,"port_a":entries[grid.currentRow()]["id"]}),"primary")
        for control in (open_link,open_peer,connect):
            control.setEnabled(False)
            line.addWidget(control)
        connect.setVisible(self.inventory.allowed("connect_ports"))
        line.addStretch()
        self.box.addLayout(line)
        def selected():
            index = grid.currentRow()
            item = entries[index] if index>=0 else {}
            open_link.setEnabled(bool(item.get("link_id")))
            open_peer.setEnabled(bool(item.get("peer_device")))
            connect.setEnabled(bool(item.get("is_free")))
        grid.itemSelectionChanged.connect(selected)

    def render_records(self,data):
        replace(self.box)
        if self.section=="history":
            columns = "occurred_at actor action entity_type summary".split()
            handler = self.history_event
        else:
            columns = SCREENS[self.section].columns.split()
            handler = lambda item:self.record.workspace.open_record(self.section,item["id"])
        if data:
            self.box.addWidget(table(columns,data[:50],handler),1)
        else:
            self.box.addWidget(label("Записей нет.","soft"))
        if self.page>0 or len(data)>50:
            pager = QHBoxLayout()
            previous = button("Назад",lambda:self.turn(-1))
            previous.setEnabled(self.page>0)
            after = button("Далее",lambda:self.turn(1))
            after.setEnabled(len(data)>50)
            pager.addWidget(previous)
            pager.addWidget(label(f"Страница {self.page+1}"))
            pager.addWidget(after)
            pager.addStretch()
            self.box.addLayout(pager)

    def history_event(self,event):
        dialog = QDialog(self)
        dialog.setWindowTitle("Событие истории")
        dialog.resize(640,380)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0,0,0,0)
        title = display(event["action"],"action")
        entity = display(event["entity_type"],"entity_type")
        layout.addWidget(dialog_header(f"{title} · {entity}",f"История  /  № {event['entity_id']}"))
        body = QVBoxLayout()
        body.setContentsMargins(20,12,20,12)
        layout.addLayout(body,1)
        body.addWidget(label(f"{display(event['occurred_at'])}   ·   {event['actor']}","recordSubject"))
        if event.get("comment"):
            note = label(event["comment"])
            note.setWordWrap(True)
            body.addWidget(note)
        changes = [{"field":LABELS.get(k,k),"old":display(old,k),"new":display(new,k)}
                   for k,(old,new) in event["changes"].items()]
        if changes:
            body.addWidget(table(("field","old","new"),changes),1)
        else:
            body.addWidget(label("Изменения отображаемых полей отсутствуют.","soft"),1)
        body.addWidget(button("Закрыть",dialog.accept,"primary"),0,Qt.AlignmentFlag.AlignRight)
        dialog.exec()
        dialog.deleteLater()

    def turn(self,step):
        self.page += step
        self.reload()
