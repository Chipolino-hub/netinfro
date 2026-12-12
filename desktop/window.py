from pathlib import Path
from uuid import uuid4

import psycopg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
    QFormLayout, QGridLayout, QLineEdit, QMainWindow, QSplitter, QStackedWidget, QTextEdit,
    QVBoxLayout, QWidget,
)

from app.queries.catalog import ACTIONS, ADMIN, CODES, ENUMS, NETWORK, SCREENS
from app.queries.reports import REPORTS, period
from app.services.presentation import display
from desktop.data import Inventory, error_text, export_csv
from desktop.dialogs import Editor, LoginSettings, Registration
from desktop.records import Record
from desktop.widgets import app_icon, brand, button, dialog_header, label, panel, replace, table


NAVIGATION = (
    ("overview","Обзор"),("devices","Оборудование"),("network","Сеть"),
    ("requests","Заявки"),("plans","Обслуживание"),("reports","Отчёты"),("admin","Справочники"),
)
EMPLOYEE_NAVIGATION = (("report_fault","Сообщить о неисправности"),("my_requests","Мои заявки"))
GROUPS = {
    "network": NETWORK,
    "requests": ("requests","works"),
    "admin": ADMIN,
}
TITLES = dict(NAVIGATION)
PAGE_SIZE = 30


def message(parent, exc):
    if isinstance(exc,psycopg.errors.InvalidAuthorizationSpecification):
        QTimer.singleShot(0,parent,lambda:parent.window.expired(parent))
    else:
        parent.flash(error_text(exc), error=True)


class Login(QWidget):
    def __init__(self,window):
        super().__init__()
        self.window = window
        outer = QHBoxLayout(self)
        outer.setContentsMargins(18,17,18,17)
        outer.addStretch()
        card, card_layout = panel()
        card.setFixedWidth(410)
        card_layout.setContentsMargins(0,0,0,0)
        card_layout.setSpacing(0)
        card_layout.addWidget(dialog_header("Вход в систему","NetInfra  /  Реестр сети"))
        layout = QVBoxLayout()
        card_layout.addLayout(layout)
        layout.setContentsMargins(24,14,24,18)
        layout.setSpacing(7)
        self.username = QLineEdit()
        self.username.setObjectName("username")
        self.password = QLineEdit()
        self.password.setObjectName("password")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        for caption, field in [("Логин",self.username),("Пароль",self.password)]:
            title = label(caption,"caption")
            title.setBuddy(field)
            layout.addWidget(title)
            layout.addWidget(field)
        self.notice = label("","error")
        self.notice.setWordWrap(True)
        self.notice.setVisible(False)
        layout.addWidget(self.notice)
        self.submit = button("Войти",self.sign_in,"primary")
        self.submit.setObjectName("login")
        layout.addWidget(self.submit)
        self.register_button = button("Зарегистрироваться как сотрудник",self.register)
        layout.addWidget(self.register_button)
        self.demo_panel = QFrame()
        self.demo_panel.setObjectName("demoPanel")
        choices = QGridLayout(self.demo_panel)
        choices.setContentsMargins(10,8,10,10)
        choices.addWidget(label("Быстрый вход · учебная база","caption"),0,0,1,2)
        self.demo_buttons = {}
        for idx,role in enumerate(("employee","engineer","observer","admin")):
            control = button(CODES[role],lambda checked=False,r=role:self.quick_login(r),"demoRole")
            choices.addWidget(control,1+idx//2,idx%2)
            self.demo_buttons[role] = control
        self.demo_panel.hide()
        layout.addWidget(self.demo_panel)
        self.demo_refresh = QTimer(self)
        self.demo_refresh.timeout.connect(self.refresh_demo)
        self.demo_refresh.start(15000)
        QTimer.singleShot(0,self,self.refresh_demo)
        self.username.returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(self.sign_in)
        wrapper = QVBoxLayout()
        wrapper.addStretch()
        wrapper.addWidget(card)
        wrapper.addStretch()
        outer.addLayout(wrapper)
        outer.addStretch()
        self.username.setFocus()

    def refresh_demo(self):
        try:
            self.demo_panel.setVisible(self.window.inventory.demo_enabled())
        except (psycopg.Error,KeyError):
            self.demo_panel.hide()

    def register(self):
        dialog = Registration(self,self.window.inventory)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            self.username.setText(dialog.login.text().strip())
            self.password.setFocus()
            self.notice.setProperty("role","soft")
            self.notice.setText("Учётная запись создана. Введите пароль для входа.")
            self.notice.show()
        dialog.deleteLater()

    def quick_login(self,role):
        try:
            if self.window.inventory.quick_login(role):
                self.window.show_workspace()
        except (ValueError,KeyError,psycopg.Error) as exc:
            self.notice.setText(error_text(exc))
            self.notice.show()
            self.refresh_demo()

    def sign_in(self):
        self.submit.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if self.window.inventory.login(self.username.text().strip(),self.password.text()):
                self.password.clear()
                self.window.show_workspace()
            else:
                self.notice.setText("Проверьте логин и пароль.")
                self.notice.show()
        except (psycopg.Error,ValueError,KeyError) as exc:
            self.notice.setText(error_text(exc))
            self.notice.show()
        finally:
            self.password.clear()
            self.submit.setEnabled(True)
            QApplication.restoreOverrideCursor()


class Workspace(QWidget):
    def __init__(self,window,inventory):
        super().__init__()
        self.window, self.inventory = window, inventory
        self.section = "overview"
        self.base_page = self.detail = None
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0,0,0,0)
        self.layout.setSpacing(0)
        header = QFrame()
        header.setProperty("role","header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(22,11,22,11)
        header_layout.addLayout(brand())
        if inventory.demonstration:
            header_layout.addWidget(label("Учебная база","pill"))
        header_layout.addWidget(label(inventory.user["full_name"],"identity"))
        header_layout.addWidget(label(display(inventory.user["role_code"],"role_code"),"pill"))
        if inventory.user["role_code"]=="admin":
            header_layout.addWidget(button("Настройки входа",self.login_settings,"headerButton"))
        header_layout.addWidget(button("Выйти",window.show_login,"headerButton"))
        self.layout.addWidget(header)
        self.nav = QFrame()
        self.nav.setProperty("role","navigation")
        nav_layout = QHBoxLayout(self.nav)
        nav_layout.setContentsMargins(19,6,19,6)
        self.nav_buttons = {}
        navigation = EMPLOYEE_NAVIGATION if inventory.user["role_code"]=="employee" else NAVIGATION
        for key,text in navigation:
            if key=="admin" and inventory.user["role_code"]!="admin":
                continue
            link = button(text,lambda checked=False,k=key:self.navigate(k),"nav")
            link.setObjectName("nav_"+key)
            link.setCheckable(True)
            nav_layout.addWidget(link)
            self.nav_buttons[key] = link
        nav_layout.addStretch()
        self.layout.addWidget(self.nav)
        self.notice = label("")
        self.notice.setWordWrap(True)
        self.notice.hide()
        self.layout.addWidget(self.notice)
        self.body = QStackedWidget()
        self.layout.addWidget(self.body,1)
        self.notice_timer = QTimer(self)
        self.notice_timer.setSingleShot(True)
        self.notice_timer.timeout.connect(self.notice.hide)
        self.navigate(navigation[0][0])

    def login_settings(self):
        try:
            dialog = LoginSettings(self,self.inventory)
            if dialog.exec()==QDialog.DialogCode.Accepted:
                enabled = dialog.switch.isChecked()
                self.inventory.set_demo_enabled(enabled)
                if self.inventory.demonstration and not enabled:
                    self.window.show_login()
                else:
                    self.flash("Настройки входа сохранены.")
        except (psycopg.Error,ValueError) as exc:
            message(self,exc)
        finally:
            if "dialog" in locals():
                dialog.deleteLater()

    def flash(self,text,error=False):
        self.notice.setProperty("role","problem" if error else "success")
        self.notice.style().unpolish(self.notice)
        self.notice.style().polish(self.notice)
        self.notice.setText(text)
        self.notice.show()
        self.notice_timer.start(9500 if error else 4500)

    def navigate(self,section,tech_filter=None):
        if section not in self.nav_buttons:
            self.flash("Раздел недоступен для текущей роли.",True)
            return
        try:
            if section=="report_fault":
                page = FaultForm(self)
            elif section=="my_requests":
                page = MyRequests(self)
            elif section=="overview":
                page = self.overview()
            elif section=="reports":
                page = Reports(self)
            else:
                page = Catalog(self,section,tech_filter)
        except (psycopg.Error,ValueError,KeyError) as exc:
            message(self,exc)
            return
        for old in (self.detail,self.base_page):
            if old:
                self.body.removeWidget(old)
                old.deleteLater()
        self.section,self.base_page,self.detail = section,page,None
        self.body.addWidget(page)
        self.body.setCurrentWidget(page)
        for key,control in self.nav_buttons.items():
            control.setChecked(key==section)

    def overview(self):
        counts,tickets,plans = self.inventory.overview()
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(23,20,23,18)
        layout.setSpacing(13)
        layout.addWidget(label("Состояние инфраструктуры","heading"))
        tiles = QHBoxLayout()
        tiles.setSpacing(12)
        request_tile = ("open","Открытые заявки","requests","open") if self.inventory.user["role_code"]=="observer" else (
            "mine","Мои открытые заявки","requests","mine")
        for key,title,section,tech_filter in [
            ("devices","В эксплуатации","devices","in_service"),
            ("connections","Соединения","network","connections"),
            ("overdue","Просроченные заявки","requests","overdue"),
            request_tile,
        ]:
            tile = button(f"{counts[key]}\n{title}",lambda checked=False,s=section,f=tech_filter:self.navigate(s,f),
                          "metricAlert" if key=="overdue" and counts[key] else "metric")
            tiles.addWidget(tile,1)
        layout.addLayout(tiles)
        queues = QSplitter(Qt.Orientation.Vertical)
        for title,section,columns,records in [
            ("Открытые заявки","requests","title inventory_number status priority assignee due_at overdue",tickets),
            ("Ближайшее обслуживание","plans","work_type inventory_number planned_at responsible status",plans),
        ]:
            group,body = panel()
            top = QHBoxLayout()
            top.addWidget(label(title,"section"))
            top.addStretch()
            top.addWidget(button("Открыть список",lambda checked=False,k=section:self.navigate(k,"open" if k=="requests" else None)))
            body.addLayout(top)
            if records:
                view = table(columns.split(),records,lambda item,k=section:self.open_record(k,item["id"]))
                body.addWidget(view,1)
            else:
                body.addWidget(label("Записей нет.","soft"),1)
            queues.addWidget(group)
        queues.setSizes([260,195])
        layout.addWidget(queues,1)
        return page

    def open_record(self,section,ident):
        try:
            record = self.inventory.get(section,ident)
            if not record:
                self.flash("Запись больше недоступна.",True)
                return
            page = Record(self,section,record)
        except (psycopg.Error,ValueError,KeyError) as exc:
            message(self,exc)
            return
        if self.detail:
            previous,self.detail = self.detail,None
            self.body.removeWidget(previous)
            previous.deleteLater()
        self.detail = page
        self.body.addWidget(page)
        self.body.setCurrentWidget(page)

    def back(self):
        self.body.setCurrentWidget(self.base_page)
        if self.detail:
            self.body.removeWidget(self.detail)
            self.detail.deleteLater()
            self.detail = None

    def edit(self,action,record=None,initial=None):
        try:
            dialog = Editor(self,self.inventory,action,record,initial)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                if dialog.session_error:
                    message(self,dialog.session_error)
                return
            section,ident = dialog.result_ref
            if isinstance(self.base_page,Catalog):
                self.base_page.reload()
            if ident is not None:
                self.open_record(section,ident)
            elif self.detail:
                self.back()
            self.flash("Изменения сохранены.")
        except (psycopg.Error,ValueError,KeyError) as exc:
            message(self,exc)
        finally:
            if "dialog" in locals():
                dialog.deleteLater()


class Catalog(QWidget):
    def __init__(self,workspace,group,initial=None):
        super().__init__()
        self.workspace = workspace
        self.inventory = workspace.inventory
        sections = GROUPS.get(group,(group,))
        self.section = initial if initial in sections else sections[0]
        self.page = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(23,20,23,18)
        heading = QHBoxLayout()
        heading.addWidget(label(TITLES[group],"heading"))
        heading.addStretch()
        layout.addLayout(heading)
        filters = QHBoxLayout()
        if len(sections)>1:
            category = QComboBox()
            for section in sections:
                category.addItem(SCREENS[section].title,section)
            category.setCurrentIndex(sections.index(self.section))
            category.currentIndexChanged.connect(lambda _:self.set_section(category.currentData()))
            filters.addWidget(category)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setAccessibleName("Поиск")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.search_changed)
        filters.addWidget(self.search,1)
        self.filter = QComboBox()
        self.filter.setAccessibleName("Фильтр записей")
        self.filter.currentIndexChanged.connect(lambda _:self.reset())
        filters.addWidget(self.filter)
        filters.addWidget(button("Обновить",self.reload))
        self.add = button("",lambda:self.workspace.edit(SCREENS[self.section].create),"primary")
        filters.addWidget(self.add)
        layout.addLayout(filters)
        self.table_box = QVBoxLayout()
        layout.addLayout(self.table_box,1)
        footer = QHBoxLayout()
        self.count = label("","soft")
        footer.addWidget(self.count)
        footer.addStretch()
        self.previous = button("Назад",lambda:self.turn(-1))
        self.next = button("Далее",lambda:self.turn(1))
        footer.addWidget(self.previous)
        footer.addWidget(self.next)
        layout.addLayout(footer)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.timeout.connect(self.reset)
        self.set_section(self.section,initial)

    def set_section(self,section,initial=None):
        self.section = section
        hints = {"addresses":"IP, интерфейс или подсеть","devices":"Инвентарный номер, название, модель, тип или место"}
        self.search.setPlaceholderText(hints.get(section,f"Поиск · {SCREENS[section].title.lower()}"))
        self.filter.blockSignals(True)
        self.filter.clear()
        for title,key in [("Все записи","")] + {
            "devices":[(CODES[k],k) for k in (*ENUMS["lifecycle_status"].split(),"retired",*ENUMS["technical_condition"].split())],
            "requests":[("Открытые","open"),("Просроченные","overdue"),("Мои открытые","mine")],
            "interfaces":[("Свободные порты","free")],
        }.get(section,[]):
            self.filter.addItem(title,key)
        self.filter.setCurrentIndex(max(0,self.filter.findData(initial)))
        self.filter.setVisible(self.filter.count()>1)
        self.filter.blockSignals(False)
        create = SCREENS[section].create
        self.add.setText(ACTIONS[create][0])
        self.add.setVisible(self.inventory.allowed(create))
        self.reset()

    def search_changed(self):
        self.search_timer.start(260)

    def reset(self):
        self.page = 0
        self.reload()

    def turn(self,step):
        self.page += step
        self.reload()

    def reload(self):
        try:
            data = self.inventory.listing(self.section,self.search.text().strip(),self.page,self.filter.currentData(),PAGE_SIZE)
        except (psycopg.Error,ValueError,KeyError) as exc:
            message(self.workspace,exc)
            return
        self.previous.setEnabled(self.page>0)
        self.next.setEnabled(len(data)>PAGE_SIZE)
        self.count.setText(f"Страница {self.page+1}" if data or self.page else "По заданным условиям записей нет.")
        section = self.section
        view = table(SCREENS[section].columns.split(),data[:PAGE_SIZE],
                     lambda item:self.workspace.open_record(section,item["id"]))
        replace(self.table_box,view)
        if data:
            open_selected = button("Открыть выбранную запись",lambda:self.workspace.open_record(section,data[view.currentRow()]["id"]))
            open_selected.setEnabled(False)
            view.itemSelectionChanged.connect(lambda:open_selected.setEnabled(view.currentRow()>=0))
            self.table_box.addWidget(open_selected,0,Qt.AlignmentFlag.AlignLeft)


class FaultForm(QWidget):
    def __init__(self,workspace):
        super().__init__()
        self.workspace = workspace
        self.submission = str(uuid4())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(23,20,23,18)
        layout.addWidget(label("Сообщить о неисправности","heading"))
        group,body = panel()
        form = QFormLayout()
        self.device = QComboBox()
        self.device.addItem("Выберите оборудование",None)
        for ident,name in workspace.inventory.choices("device_id","report_fault"):
            self.device.addItem(name,ident)
        self.subject = QLineEdit()
        self.description = QTextEdit()
        self.description.setAcceptRichText(False)
        form.addRow("Оборудование",self.device)
        form.addRow("Тема",self.subject)
        form.addRow("Описание",self.description)
        body.addLayout(form)
        self.submit = button("Отправить заявку",self.send,"primary")
        body.addWidget(self.submit,0,Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(group)
        layout.addStretch()

    def send(self):
        values = dict(device_id=self.device.currentData(),title=self.subject.text(),description=self.description.toPlainText())
        try:
            _,ident = self.workspace.inventory.save("report_fault",None,values,self.submission)
        except (psycopg.Error,ValueError,KeyError) as exc:
            message(self.workspace,exc)
            return
        self.workspace.navigate("my_requests")
        self.workspace.flash(f"Заявка № {ident} передана в ИТ.")


class MyRequests(QWidget):
    def __init__(self,workspace):
        super().__init__()
        self.workspace = workspace
        self.page = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(23,20,23,18)
        heading = QHBoxLayout()
        heading.addWidget(label("Мои заявки","heading"))
        heading.addStretch()
        heading.addWidget(button("Обновить",lambda:self.load(0)))
        layout.addLayout(heading)
        self.box = QVBoxLayout()
        layout.addLayout(self.box,1)
        footer = QHBoxLayout()
        self.previous = button("Назад",lambda:self.load(self.page-1))
        self.next = button("Далее",lambda:self.load(self.page+1))
        footer.addStretch()
        footer.addWidget(self.previous)
        footer.addWidget(self.next)
        layout.addLayout(footer)
        self.load(0)

    def load(self,page):
        try:
            records = self.workspace.inventory.my_requests(page,PAGE_SIZE)
        except psycopg.Error as exc:
            message(self.workspace,exc)
            return
        self.page = page
        self.previous.setEnabled(page>0)
        self.next.setEnabled(len(records)>PAGE_SIZE)
        columns = "id title status inventory_number created_at description".split()
        replace(self.box,table(columns,records[:PAGE_SIZE]) if records else label("Заявок пока нет.","soft"))


class Reports(QWidget):
    def __init__(self,workspace):
        super().__init__()
        self.workspace = workspace
        self.records,self.columns = [],[]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(23,20,23,18)
        layout.addWidget(label("Отчёты","heading"))
        row = QHBoxLayout()
        self.report = QComboBox()
        self.report.setAccessibleName("Отчёт")
        for key,(title,*_) in REPORTS.items():
            self.report.addItem(title,key)
        row.addWidget(self.report,1)
        start,end = period({})
        self.start,self.end = QLineEdit(start.date().isoformat()),QLineEdit(end.date().isoformat())
        for control,name in ((self.start,"Начало периода"),(self.end,"Конец периода, исключая")):
            control.setAccessibleName(name)
            control.setToolTip(name+" · ГГГГ-ММ-ДД")
            control.setMaximumWidth(115)
            row.addWidget(control)
        row.addWidget(button("Сформировать",self.reload,"primary"))
        self.save_csv = button("Выгрузить CSV",self.export)
        self.start.textChanged.connect(lambda:self.save_csv.setEnabled(False))
        self.end.textChanged.connect(lambda:self.save_csv.setEnabled(False))
        row.addWidget(self.save_csv)
        layout.addLayout(row)
        self.box = QVBoxLayout()
        layout.addLayout(self.box,1)
        self.report.currentIndexChanged.connect(self.reload)
        self.reload()

    def reload(self):
        key = self.report.currentData()
        self.start.setVisible(key=="work")
        self.end.setVisible(key=="work")
        self.save_csv.setEnabled(False)
        replace(self.box)
        try:
            args = period({"start":self.start.text(),"end":self.end.text()}) if key=="work" else ()
            self.records = self.workspace.inventory.report(key,args)
        except (psycopg.Error,ValueError,KeyError) as exc:
            message(self.workspace,exc)
            return
        self.columns = REPORTS[key][1].split()
        if self.records:
            self.box.addWidget(table(self.columns,self.records),1)
        else:
            self.box.addWidget(label("По выбранным условиям записей нет.","soft"))
        self.save_csv.setEnabled(True)

    def export(self):
        path,_ = QFileDialog.getSaveFileName(self,"Сохранить отчёт","netinfra.csv","CSV (*.csv)")
        if path:
            try:
                self.workspace.inventory.read("SELECT id FROM api.session_user_info()")
                export_csv(path,self.columns,self.records)
            except psycopg.Error as exc:
                message(self.workspace,exc)
            except OSError:
                self.workspace.flash("Не удалось сохранить CSV в выбранную папку.",True)
            else:
                self.workspace.flash("Отчёт сохранён.")


class MainWindow(QMainWindow):
    def __init__(self,inventory=None):
        super().__init__()
        self.inventory = inventory if inventory is not None else Inventory()
        self.setWindowIcon(app_icon())
        self.setWindowTitle("NetInfra · Реестр сети")
        self.setMinimumSize(865,620)
        self.resize(1230,810)
        self.workspace_size = self.size()
        self.show_login()

    def show_login(self):
        try:
            self.inventory.logout()
        except psycopg.OperationalError:
            pass  # Local credentials are cleared even when PostgreSQL is offline.
        if isinstance(self.centralWidget(),Workspace):
            self.workspace_size = self.size()
        self.setCentralWidget(Login(self))
        self.setMinimumSize(450,535)
        self.resize(470,570)
        self.center_on_screen()

    def expired(self,workspace):
        if self.centralWidget() is workspace:
            self.show_login()
            self.centralWidget().notice.setText("Сеанс завершён. Войдите снова.")
            self.centralWidget().notice.show()

    def closeEvent(self,event):
        try:
            self.inventory.logout()
        except psycopg.OperationalError:
            pass
        super().closeEvent(event)

    def show_workspace(self):
        self.setCentralWidget(Workspace(self,self.inventory))
        self.setMinimumSize(865,620)
        area = self.screen().availableGeometry()
        self.resize(min(self.workspace_size.width(),area.width()),min(self.workspace_size.height(),area.height()))
        self.center_on_screen()

    def center_on_screen(self):
        area = self.screen().availableGeometry()
        self.move(area.center()-self.rect().center())


def make_application():
    app = QApplication([])
    app.setApplicationName("NetInfra")
    app.setStyle("Fusion")
    app.setStyleSheet(Path(__file__).with_name("theme.qss").read_text(encoding="utf-8"))
    return app
