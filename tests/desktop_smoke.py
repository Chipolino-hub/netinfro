"""Exercise the Qt interface against netinfra_test. Run with python -m tests.desktop_smoke."""
import os
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from PySide6.QtTest import QTest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QDateTimeEdit, QPushButton, QTableWidget

from desktop.data import Inventory, export_csv
from app.config import timezone
from desktop.dialogs import Editor, LoginSettings, Registration
from desktop.window import Login, MainWindow, Workspace, make_application


class TestInventory(Inventory):
    def __init__(self):
        super().__init__("netinfra_test")
        assert self.read("SELECT current_database() AS db")[0]["db"] == "netinfra_test"


def run():
    app = make_application()
    if app.platformName()=="offscreen" and os.name=="nt":
        fonts = Path(os.environ["WINDIR"])/"Fonts"
        for name in ("segoeui.ttf","seguisb.ttf","segoeuib.ttf"):
            assert QFontDatabase.addApplicationFont(str(fonts/name))>=0
    window = MainWindow(TestInventory())
    window.show()
    folder = Path(".local/desktop-preview")
    folder.mkdir(parents=True,exist_ok=True)

    def screenshot(name):
        app.processEvents()
        window.grab().save(str(folder / f"{name}.png"))

    def click(control):
        QTest.mouseClick(control,Qt.MouseButton.LeftButton)
        app.processEvents()

    def login(user,password):
        page = window.centralWidget()
        assert isinstance(page,Login)
        page.username.setText(user)
        page.password.setText(password)
        click(page.submit)

    def commit(action, record=None, initial=None, fail=False):
        dialog = Editor(window,window.inventory,action,record,initial)
        dialog.show()
        app.processEvents()
        if action=="close_request" and not fail:
            dialog.grab().save(str(folder/"close_request.png"))
        click(dialog.submit)
        if fail:
            assert dialog.result_ref is None and dialog.message.text()
            dialog.close()
            return None
        assert dialog.result_ref is not None,(action,dialog.message.text())
        return dialog.result_ref[1]

    tag = uuid4().hex[:10]
    employee_login, employee_password = f"qt-{tag}",uuid4().hex
    page = window.centralWidget()
    app.processEvents()
    assert page.demo_panel.isVisible()
    screenshot("login")
    def fill_registration():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog,Registration)
        dialog.login.setText(employee_login)
        dialog.person.setText("Сотрудник Qt")
        dialog.password.setText(employee_password)
        dialog.repeat.setText(employee_password)
        dialog.save()
    QTimer.singleShot(0,fill_registration)
    click(page.register_button)
    assert page.username.text()==employee_login and "создана" in page.notice.text()
    for role in ("employee","engineer","observer","admin"):
        page = window.centralWidget()
        click(page.demo_buttons[role])
        workspace = window.centralWidget()
        assert isinstance(workspace,Workspace) and window.inventory.demonstration
        assert window.inventory.user["role_code"]==role
        controls = {b.text(): b for b in workspace.base_page.findChildren(QPushButton)}
        if role == "admin":
            click(controls["Пользователи"])
            assert workspace.base_page.section == "users"
        elif role == "engineer":
            assert "Мои открытые заявки" in controls and "Пользователи" not in controls
            click(controls["Без исполнителя"])
            picker = workspace.base_page.filter
            assert picker.currentData() == "unassigned" and picker.findData("queue") >= 0
            QTest.mouseClick(picker, Qt.MouseButton.LeftButton, pos=QPoint(picker.width()-17, picker.height()//2))
            app.processEvents()
            assert picker.view().isVisible()
            QTest.keyClick(picker.view(), Qt.Key.Key_Home)
            QTest.keyClick(picker.view(), Qt.Key.Key_Return)
            assert picker.currentData() == ""
        elif role == "observer":
            assert "Создать заявку" not in controls and "Пользователи" not in controls
            click(controls["Открыть отчёты"])
            assert workspace.section == "reports"
        else:
            assert workspace.section == "report_fault"
            assert set(workspace.nav_buttons) == {"report_fault", "my_requests"}
        window.show_login()
        app.processEvents()
    login("admin","неверный пароль")
    assert isinstance(window.centralWidget(),Login)
    assert "Проверьте" in window.centralWidget().notice.text()
    login("admin",os.environ["DEMO_ADMIN_PASSWORD"])
    workspace = window.centralWidget()
    assert isinstance(workspace,Workspace)
    screenshot("overview")
    inventory = window.inventory
    sample = inventory.read("SELECT * FROM report.v_device_inventory ORDER BY id LIMIT 1")[0]
    def turn_off_quick_login():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog,LoginSettings)
        dialog.switch.setChecked(False)
        dialog.accept()
    QTimer.singleShot(0,turn_off_quick_login)
    workspace.login_settings()
    try:
        window.show_login()
        app.processEvents()
        assert not window.centralWidget().demo_panel.isVisible()
        login("admin",os.environ["DEMO_ADMIN_PASSWORD"])
        workspace = window.centralWidget()
    finally:
        inventory.set_demo_enabled(True)
    dataset = dict(model_id=sample["model_id"],location_id=sample["location_id"],
                   responsible_user_id=sample["responsible_user_id"],lifecycle_status="in_service",technical_condition="operational")
    first = commit("register_device",initial=dict(dataset,inventory_number=f"QT-{tag}",name="Коммутатор лаборатории"))
    second = commit("register_device",initial=dict(dataset,inventory_number=f"QT-{tag}-B",name="Распределительный коммутатор"))
    stock = commit("register_device",initial=dict(dataset,inventory_number=f"STOCK-{tag}",name="Запас",lifecycle_status="stock"))
    click(next(b for b in workspace.base_page.findChildren(QPushButton) if "В эксплуатации" in b.text()))
    assert workspace.base_page.filter.currentData()=="in_service"
    assert not inventory.listing("devices",f"STOCK-{tag}",0,"in_service")
    assert inventory.listing("devices",f"STOCK-{tag}",0,"")[0]["id"]==stock
    assert inventory.listing("devices",f"STOCK-{tag}",0,"stock")[0]["id"]==stock
    assert inventory.listing("devices",sample["location"],0,"operational")
    now = datetime.now(timezone()).replace(second=0,microsecond=0)
    plan = Editor(window,inventory,"create_maintenance_task",initial=dict(device_id=first,work_type="Осмотр",
                  description=tag,responsible_user_id=sample["responsible_user_id"],planned_at=now+timedelta(days=1)))
    assert isinstance(plan.fields["planned_at"],QDateTimeEdit) and plan.fields["planned_at"].calendarPopup()
    plan.save()
    assert plan.result_ref,plan.message.text()
    assert inventory.get("plans",plan.result_ref[1])["planned_at"]==now+timedelta(days=1)
    assert [row["id"] for row in inventory.listing("plans", f"QT-{tag}", 0, "upcoming")] == [plan.result_ref[1]]
    assert not inventory.listing("plans", f"QT-{tag}", 0, "overdue")
    first_port = commit("add_interface",initial={"device_id":first,"name":"eth01","kind":"physical","speed_mbps":"1000"})
    second_port = commit("add_interface",initial={"device_id":second,"name":"eth01","kind":"physical"})
    connection = {"device_a":first,"port_a":first_port,"device_b":second,"port_b":second_port,"medium":"Витая пара"}
    dialog = Editor(window,inventory,"connect_ports",initial=connection)
    assert dialog.device_b.findData(first)==-1
    assert dialog.port_a.currentData()==first_port and dialog.port_b.currentData()==second_port
    assert "↔" in dialog.preview.text()
    dialog.show()
    app.processEvents()
    dialog.grab().save(str(folder/"connection.png"))
    stale = Editor(window,inventory,"connect_ports",initial=dict(connection,label="Кабель тестового стенда"))
    click(dialog.submit)
    assert dialog.result_ref
    stale.show()
    app.processEvents()
    click(stale.submit)
    assert stale.result_ref is None and "занят" in stale.message.text()
    assert stale.fields["label"].text()=="Кабель тестового стенда" and not stale.submit.isEnabled()
    stale.close()
    attached = inventory.ports(first)[0]
    assert attached["link_id"]==dialog.result_ref[1] and attached["peer_device"]==second
    octets = [f"198.{18+(n>>8)%2}.{n%256}.0/24" for n in range(512)]
    used = {str(row["network"]) for row in inventory.read("SELECT network FROM report.v_subnets")}
    # Use a non-overlapping /30 from a fresh benchmark range prefix.
    prefix = next(cidr.removesuffix(".0/24") for cidr in octets if not any(net.startswith(cidr.removesuffix("0/24")) for net in used))
    subnet = commit("create_subnet",initial={"name":f"QT-{tag}","network":prefix+".0/30"})
    assignment = commit("assign_ip",initial={"address":prefix+".1","subnet_id":subnet,"interface_id":first_port})
    assert [r["id"] for r in inventory.listing("addresses",prefix+".",0,"")]==[assignment]
    workspace.navigate("devices")
    workspace.base_page.search.setText(f"QT-{tag}")
    QTest.qWait(330)
    rows = workspace.base_page.findChild(QTableWidget)
    assert rows.rowCount()==2
    workspace.open_record("devices",first)
    workspace.detail.tabs.setCurrentIndex(1)
    screenshot("equipment")
    assert workspace.detail.tabs.currentWidget().findChild(QTableWidget).item(0,1).text()=="Подключён"
    request = commit("create_request",initial={
        "device_id":first,"title":"Проверить маркировку кабеля","description":"Сверить порты с реестром.",
        "request_type":"change","priority":"normal",
    })
    assert inventory.get("requests",request)["due_at"] is None
    commit("claim_request",inventory.get("requests",request))
    commit("start_request",inventory.get("requests",request))
    commit("close_request",inventory.get("requests",request),{"resolution":"Проверено"},fail=True)
    target = inventory.read("SELECT id,row_version FROM report.v_request_list WHERE status='in_progress' AND id<>%s ORDER BY id LIMIT 1",(request,))[0]
    dialog = Editor(window,inventory,"add_work_log",initial={"request_id":target["id"],
                    "request_version":target["row_version"],"duration_minutes":"12","description":"Сверена маркировка","result":"Готово"})
    picker = dialog.fields["request_id"]
    picker.setCurrentIndex(picker.findData(request))
    stale = Editor(window,inventory,"add_work_log",initial=dict(request_id=request,duration_minutes="2",description="Повтор",result="Готово"))
    dialog.save()
    assert dialog.result_ref and inventory.get("works",dialog.result_ref[1])["request_id"]==request
    stale.save()
    assert stale.result_ref is None and "уже изменена" in stale.message.text()
    workspace.open_record("requests",request)
    screenshot("request")
    commit("close_request",inventory.get("requests",request),{"resolution":"Выполнено"})
    assert inventory.get("requests",request)["minutes"]==12
    assert inventory.get("requests",request)["status"]=="closed"
    workspace.open_record("requests",request)
    workspace.detail.tabs.setCurrentIndex(2)
    history = workspace.detail.tabs.currentWidget().findChild(QTableWidget)
    assert history.rowCount()>4
    captured = []
    def inspect_event():
        event = QApplication.activeModalWidget()
        grid = event.findChild(QTableWidget)
        captured.append([grid.horizontalHeaderItem(i).text() for i in range(grid.columnCount())] if grid else [])
        event.grab().save(str(folder/"history.png"))
        event.accept()
    QTimer.singleShot(0,inspect_event)
    history.cellDoubleClicked.emit(0,0)
    assert captured==[["Поле","Было","Стало"]]
    workspace.navigate("reports")
    workspace.base_page.report.setCurrentIndex(workspace.base_page.report.findData("summary"))
    report = workspace.base_page
    export_csv(folder/"report.csv",report.columns,report.records)
    assert f"QT-{tag}" in (folder/"report.csv").read_text(encoding="utf-8-sig")
    assert not report.period_box.isVisible()
    report.report.setCurrentIndex(report.report.findData("work"))
    assert report.period_box.isVisible() and report.start.calendarPopup() and report.end.calendarPopup()
    report.end.setDate(report.start.date())
    assert not report.save_csv.isEnabled()
    assert not any(grid.isVisible() for grid in report.findChildren(QTableWidget))
    report.reload()
    assert not report.save_csv.isEnabled()
    report.end.setDate(report.start.date().addDays(1))
    report.reload()
    assert report.save_csv.isEnabled()
    window.show_login()
    login(employee_login,employee_password)
    workspace = window.centralWidget()
    assert set(workspace.nav_buttons)=={"report_fault","my_requests"}
    form = workspace.base_page
    form.device.setCurrentIndex(form.device.findData(first))
    form.subject.setText("Пропала связь на рабочем месте")
    form.description.setPlainText("На рабочем месте недоступна сеть.")
    click(form.submit)
    assert workspace.section=="my_requests"
    own = inventory.my_requests(0,30)
    assert len(own)==1 and own[0]["status"]=="new"
    fault = own[0]["id"]
    for role in ("engineer","observer"):
        window.show_login()
        login(role,os.environ[f"DEMO_{role.upper()}_PASSWORD"])
        workspace = window.centralWidget()
        assert isinstance(workspace,Workspace) and "admin" not in workspace.nav_buttons
        workspace.navigate("devices")
        assert workspace.base_page.add.isVisible() == (role=="engineer")
        workspace.open_record("devices",first)
        workspace.detail.tabs.setCurrentIndex(1)
        assert workspace.detail.tabs.currentWidget().findChild(QTableWidget).rowCount()==1
        workspace.navigate("requests")
        workspace.open_record("requests",fault)
        record = inventory.get("requests",fault)
        if role=="engineer":
            assert record["priority"] is None and record["due_at"] is None
            commit("claim_request",record)
            dialog = Editor(window,inventory,"triage_request",inventory.get("requests",fault),
                            {"priority":"high","due_at":now+timedelta(days=2)})
            assert dialog.fields["due_at"].calendarPopup() and dialog.date_switches["due_at"].isChecked()
            dialog.save()
            assert dialog.result_ref and inventory.get("requests",fault)["due_at"]==now+timedelta(days=2)
            dialog = Editor(window,inventory,"triage_request",inventory.get("requests",fault))
            dialog.date_switches["due_at"].setChecked(False)
            dialog.save()
            assert dialog.result_ref and inventory.get("requests",fault)["due_at"] is None
            commit("start_request",inventory.get("requests",fault))
            commit("add_work_log",initial=dict(request_id=fault,duration_minutes="8",description="Заменён кабель",result="Связь восстановлена"))
            commit("close_request",inventory.get("requests",fault),{"resolution":"Связь восстановлена"})
        else:
            assert record["status"]=="closed" and record["resolution"]=="Связь восстановлена" and record["priority"]=="high"
            workspace.navigate("overview")
            counts,tickets,plans = inventory.overview()
            assert counts["open"]>=len(tickets)
            assert all(p["planned_at"]>=now for p in plans)
            assert [p["planned_at"] for p in plans]==sorted(p["planned_at"] for p in plans)
            assert all(isinstance(t["overdue"],bool) for t in tickets)
            click(next(b for b in workspace.base_page.findChildren(QPushButton) if b.text().endswith("Открытые заявки")))
            assert workspace.base_page.filter.currentData()=="open"
            workspace.navigate("reports")
            assert workspace.base_page.save_csv.isEnabled()
    window.show_login()
    login(employee_login,employee_password)
    workspace = window.centralWidget()
    click(workspace.nav_buttons["my_requests"])
    assert workspace.base_page.findChild(QTableWidget).item(0,2).text()=="Закрыта"
    inventory.read("SELECT api.sign_out()")
    workspace.base_page.load(0)
    for _ in range(60):
        if isinstance(window.centralWidget(),Login) and window.centralWidget().notice.isVisible():
            break
        QTest.qWait(50)
    page = window.centralWidget()
    assert isinstance(page,Login) and "Сеанс завершён" in page.notice.text() and page.notice.isVisible(), (type(page),page.notice.text())
    window.close()
    print("OK: Qt login, four roles, stock filter, calendar, ports, IP, employee ticket to closure, history, CSV")


if __name__ == "__main__":
    run()
