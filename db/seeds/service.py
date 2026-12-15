"""История обслуживания на дату загрузки. Время аудита остаётся временем импорта."""

from datetime import datetime, time, timedelta
from uuid import uuid4

from app.config import timezone
from app.services.database import call


def populate_service(conn, users, devices, now):
    admin = users["admin"]
    main = users["engineer"]
    lab = users["engineer2"]
    employee = users.get("demo_employee")
    teacher = users.get("teacher")

    def at(offset, hour, minute=0):
        return datetime.combine(now.date() + timedelta(days=offset), time(hour, minute), timezone())

    def plan(number, owner, when, title, description):
        conn.execute("SELECT core.begin_action(%s, true, NULL)", (admin,))
        return conn.execute("""
            INSERT INTO core.maintenance_tasks
                (device_id, responsible_user_id, planned_at, work_type, description, created_by, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id
        """, (devices[number], owner, when, title, description, admin, at(-21, 10))).fetchone()[0]

    def ticket(number, created, title, description, priority, due, *, author=None, owner=None,
               kind="fault", task=None, work=(), waiting=None, resolution=None, cancelled=None):
        # Импортируем даты обращений и работ из учебного журнала. У сотрудника
        # при подаче нет приоритета и срока, их позднее задаёт исполнитель.
        actor = author or admin
        conn.execute("""SELECT set_config('netinfra.actor', %s, true),
                               set_config('netinfra.operation', gen_random_uuid()::text, true),
                               set_config('netinfra.comment', '', true)""", (str(actor),))
        request = conn.execute("""
            INSERT INTO core.service_requests
                (device_id, created_by, created_at, title, description, request_type,
                 priority, due_at, submission_key, assigned_to)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
        """, (devices[number], actor, created, title, description, kind, None if author else priority,
              None if author else due, uuid4(), owner if task else None)).fetchone()[0]
        if task:
            conn.execute("UPDATE core.maintenance_tasks SET row_version=row_version+1 WHERE id=%s", (task,))
            conn.execute("INSERT INTO core.maintenance_requests(task_id, request_id) VALUES (%s,%s)", (task, request))
        version = 1

        def step(action, user, **data):
            nonlocal version
            call(conn, action, user, dict(data, expected_version=version), request)
            version += 1

        if cancelled:
            step("cancel_request", admin, reason=cancelled)
            return
        if not owner:
            return
        if not task:
            step("assign_request", admin, assigned_to=owner)
        if author:
            step("triage_request", owner, priority=priority, due_at=due.isoformat() if due else None)
        step("start_request", owner)
        for finished, minutes, description, result in work:
            conn.execute("SELECT core.begin_action(%s, false, NULL)", (owner,))
            conn.execute("""
                INSERT INTO core.work_logs
                    (request_id, performed_by, performed_at, duration_minutes, description, result)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (request, owner, finished, minutes, description, result))
            conn.execute("UPDATE core.service_requests SET row_version=row_version+1 WHERE id=%s", (request,))
            version += 1
        if waiting:
            step("pause_request", owner, reason=waiting)
        if resolution:
            conn.execute("SELECT core.begin_action(%s, false, NULL)", (owner,))
            conn.execute("""
                UPDATE core.service_requests SET status='closed', closed_at=%s, resolution=%s WHERE id=%s
            """, (work[-1][0] + timedelta(minutes=5), resolution, request))

    def scheduled(number, owner, when, title, description, started, work, resolution=None):
        task = plan(number, owner, when, title, description)
        ticket(number, started, title, description, "normal", when, owner=owner, kind="maintenance",
               task=task, work=work, resolution=resolution)

    scheduled(5, main, at(-12, 12), "Проверка копий",
              "Восстановить учебную папку из ночной копии и сверить контрольные суммы.", at(-12, 9),
              [(at(-12, 9, 50), 35, "Восстановил папку в отдельный каталог.", "Все 86 файлов читаются."),
               (at(-12, 10, 15), 20, "Сверил контрольные суммы с оригиналами.", "Расхождений нет.")],
              "Пробное восстановление прошло успешно. Временный каталог удалён.")
    ticket(9, at(-10, 8, 35), "В трубке слышен треск",
           "При внешних звонках в приёмной слышен треск. На громкой связи звук чистый.",
           "normal", at(-9, 12), author=employee, owner=main,
           work=[(at(-10, 10, 20), 20, "Заменил шнур между трубкой и аппаратом.", "Три пробных звонка без помех.")],
           resolution="Секретарь подтвердил, что помех больше нет.")
    ticket(16, at(-9, 13), "Перенос точки к окну",
           "После перестановки стендов проверить, нужно ли переместить точку доступа в лаборатории.",
           "low", at(-6, 18), kind="change",
           cancelled="После расстановки мебели проверили покрытие на всех стендах. Перенос не требуется.")
    ticket(4, at(-8, 8, 20), "Не открывается общий диск",
           "В бухгалтерии недоступна сетевая папка. Локальные документы открываются.",
           "high", at(-8, 12), author=employee, owner=main,
           work=[(at(-8, 9, 35), 45, "Восстановил подключение общего диска.", "Папка открывается с обоих рабочих мест.")],
           resolution="Доступ к общим документам восстановлен.")
    ticket(15, at(-7, 11), "Место для нового курса",
           "Выделить дополнительное место для образов виртуальных машин к началу практикума.",
           "normal", at(-5, 17), owner=lab, kind="change",
           work=[(at(-6, 12), 40, "Проверил свободное место и увеличил квоту курса.", "Для группы доступно 200 ГБ.")],
           resolution="Тестовый образ успешно загружен и запущен.")
    ticket(21, at(-5, 10), "Нет питания на портах PoE",
           "Снятый с этажа коммутатор передаёт данные, но не подаёт питание на подключённые телефоны.",
           "high", at(-1, 16), owner=lab,
           work=[(at(-5, 14), 30, "Проверил коммутатор с исправным источником питания.", "Подтверждена неисправность блока 48 В.")],
           waiting="Служба снабжения согласовала замену. Ожидаем блок питания 48 В.")
    ticket(12, at(-4, 14), "Пропадает Wi-Fi у каталога",
           "В читальном зале планшет теряет сеть возле стойки электронного каталога.",
           "normal", at(2, 14), author=employee, owner=main,
           work=[(at(-3, 10, 25), 25, "Измерил уровень сигнала рядом со стойкой.", "Помехи возникают только во время занятий.")],
           waiting="Согласуем с библиотекой повторный замер в часы пик.")
    ticket(17, at(-3, 11), "Слабый сигнал на задних рядах",
           "Во время лекции видеосвязь прерывается на последних двух рядах аудитории 214.",
           "normal", at(1, 16), author=teacher, owner=lab,
           work=[(at(-2, 15), 35, "Проверил покрытие в пустой аудитории.", "Назначена проверка с учебной группой.")])
    ticket(11, at(-2, 9), "Перенести телефон к экрану",
           "Перенести аппарат на стол у экрана в переговорной, сохранить внутренний номер.",
           "low", at(5, 17), kind="change")
    scheduled(1, main, at(1, 13), "Проверка оптики", "Сверить маркировку линии ВОЛС-01 и снять показания модулей.",
              at(-1, 9), [(at(-1, 10, 30), 25, "Сверил маркировку в главном корпусе.", "Осталось проверить второй конец линии.")])
    ticket(18, at(-1, 11, 40), "Не слышно собеседника",
           "Телефон кафедры принимает вызовы, но голос слышен только через громкую связь.",
           "normal", None, author=teacher)
    ticket(3, at(-1, 15), "Сбой резервного канала",
           "При контрольном переключении через резервный шлюз часть групп потеряла связь. Основной канал работает.",
           "critical", at(1, 9), owner=main)
    ticket(20, at(-1, 16, 20), "Гостевая сеть недоступна",
           "В переговорной 212 посетители не видят гостевую сеть. Служебная сеть доступна.",
           "normal", None, author=employee)

    plan(6, main, at(-2, 15), "Маркировка линий", "Сверить номера розеток приёмной с панелью в шкафу ТК-1.")
    plan(19, lab, at(1, 10, 30), "Проверка дисков", "Изучить показатели дисков и проверить журнал ошибок массива.")
    plan(2, main, at(3, 18), "Проверка резерва", "После ремонта канала проверить переключение между шлюзами.")
    plan(10, main, at(7, 8, 30), "Замеры в холле", "Проверить сигнал гостевой сети у входа и стойки информации.")
    plan(14, lab, at(14, 17), "Контроль PoE", "Снять показания нагрузки портов в конце учебного дня.")
    plan(4, main, at(28, 19), "Осмотр сервера", "Проверить вентиляторы и журнал температуры файлового сервера.")
    plan(13, lab, at(45, 16, 30), "Осмотр магистрали", "Проверить фиксацию оптических патч-кордов в стойке У-01.")
    task = plan(16, lab, at(4, 11), "Смена крепления", "Установить потолочный кронштейн у окна лаборатории.")
    call(conn, "cancel_maintenance_task", admin,
         {"expected_version": 1, "reason": "Перенос точки отменён после проверки покрытия."}, task)
