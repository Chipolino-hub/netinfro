"""Exercise the Qt interface against netinfra_test. Run with python -m tests.desktop_smoke."""
import os
from pathlib import Path
from uuid import uuid4

from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTableWidget

from desktop.data import Inventory, export_csv
from desktop.dialogs import Editor
from desktop.window import Login, MainWindow, Workspace, make_application


class TestInventory(Inventory):
    def __init__(self):
        super().__init__("netinfra_test")
        assert self.read("SELECT current_database() AS db")[0]["db"] == "netinfra_test"


def run():
    app = make_application()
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
        click(dialog.submit)
        if fail:
            assert dialog.result_ref is None and dialog.message.text()
            dialog.close()
            return None
        assert dialog.result_ref is not None,(action,dialog.message.text())
        return dialog.result_ref[1]

    screenshot("login")
    login("admin","неверный пароль")
    assert isinstance(window.centralWidget(),Login)
    assert "Проверьте" in window.centralWidget().notice.text()
    login("admin",os.environ["DEMO_ADMIN_PASSWORD"])
    workspace = window.centralWidget()
    assert isinstance(workspace,Workspace)
    screenshot("overview")
    inventory = window.inventory
    sample = inventory.read("SELECT * FROM report.v_device_inventory ORDER BY id LIMIT 1")[0]
    tag = uuid4().hex[:10]
    dataset = dict(model_id=sample["model_id"],location_id=sample["location_id"],
                   responsible_user_id=sample["responsible_user_id"],lifecycle_status="in_service",technical_condition="operational")
    first = commit("register_device",initial=dict(dataset,inventory_number=f"QT-{tag}",name="Коммутатор лаборатории"))
    second = commit("register_device",initial=dict(dataset,inventory_number=f"QT-{tag}-B",name="Распределительный коммутатор"))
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
    commit("claim_request",inventory.get("requests",request))
    commit("start_request",inventory.get("requests",request))
    commit("close_request",inventory.get("requests",request),{"resolution":"Проверено"},fail=True)
    commit("add_work_log",initial={"request_id":request,"duration_minutes":"12","description":"Сверена маркировка","result":"Готово"})
    workspace.open_record("requests",request)
    screenshot("request")
    commit("close_request",inventory.get("requests",request),{"resolution":"Выполнено"})
    assert inventory.get("requests",request)["minutes"]==12
    assert inventory.get("requests",request)["status"]=="closed"
    workspace.open_record("requests",request)
    workspace.detail.tabs.setCurrentIndex(2)
    assert workspace.detail.tabs.currentWidget().findChild(QTableWidget).rowCount()>4
    workspace.navigate("reports")
    workspace.base_page.report.setCurrentIndex(workspace.base_page.report.findData("summary"))
    report = workspace.base_page
    export_csv(folder/"report.csv",report.columns,report.records)
    assert f"QT-{tag}" in (folder/"report.csv").read_text(encoding="utf-8-sig")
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
    window.close()
    print("OK: Qt login, roles, inventory search, guided ports, IP, ticket lifecycle, history, CSV")


if __name__ == "__main__":
    run()
