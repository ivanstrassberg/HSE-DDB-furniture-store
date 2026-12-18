import json
import os
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import psycopg
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guard import isolated

import app
import catalog
import orders
import seed
import sync
from storage import ROOT, connect, sqlfile, val

isolated()
report = {"tests": []}


def save(name, actual):
    report["tests"].append({"test": name, "actual": actual, "status": "PASS"})
    print("PASS", name, "·", actual, flush=True)


def need(x):
    if not x:
        raise AssertionError("Нарушен критерий")


def reject(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return
    raise AssertionError("Нет ожидаемого отказа")


def wait(node, q, *args, do_sync=True):
    end = time.monotonic() + 35
    while time.monotonic() < end:
        if do_sync:
            for n in ("office", "shop", "site"):
                sync.tick(n)
        with connect(node) as c:
            if val(c, q, *args):
                return
        time.sleep(0.2)
    raise TimeoutError(q)


def control(action):
    subprocess.run([sys.executable, "local.py", action, "office"], check=True)


def test():
    if (
        os.getenv("COMPOSE_NET")
        or not (ROOT / ".clusters/office/postmaster.pid").exists()
    ):
        raise RuntimeError("Нужен локальный учебный стенд local.py")
    with connect("office", "postgres") as c:
        need(
            Path(val(c, "show data_directory")).resolve()
            == (ROOT / ".clusters/office").resolve()
        )
    client = seed.key(1)
    id = uuid.uuid4()
    second = uuid.uuid4()
    report.update(order=str(id), offline=str(second))
    with connect("site") as c:
        orders.submit(c, id, client, [seed.line(1), seed.line(2)])
    wait("office", "select 1 from заказы where заказ=%s", id)
    with connect("office") as c:
        for price in (None, "NaN", "Infinity", 0, -1, "1.111"):
            reject(
                lambda price=price: orders.edit_order(
                    c, id, 1, [dict(seed.line(1), цена=price)]
                )
            )
        need(val(c, "select count(*) from позиции where заказ=%s", id) == 2)
        with c.transaction(force_rollback=True):
            reject(
                lambda: c.execute("update модели set цена='NaN' where код=1"),
                psycopg.errors.CheckViolation,
            )
    try:
        app.write("admin", "update", {"active": True, "code": 1, "price": "NaN"})
    except HTTPException as e:
        need(e.status_code == 422)
    else:
        raise AssertionError()
    save(
        "10. Стоимость",
        "Шесть некорректных цен отклонены. Состав сохранён. NaN отклонён через API и SQL.",
    )
    with connect("office") as c:
        orders.edit_order(
            c, id, 1, [dict(seed.line(1), цена=31000), dict(seed.line(2), цена=9500)]
        )
        orders.approve(c, id, 40, 2)
    wait(
        "site",
        "select состояние='Ожидает аванса' from состояние_заказа where заказ=%s",
        id,
    )
    data = app.read("client", client, id)
    need(
        data["advance"] == 20000
        and [r["цена"] for r in data["lines"]] == [31000, 9500]
        and [r["цена"] for r in data["original"]] == [30000, 10000]
    )
    save(
        "11. Условия",
        "На сайте видны цены 31 000 и 9 500 ₽. Исходные цены 30 000 и 10 000 ₽ сохранены.",
    )
    with connect("office") as c, c.transaction(force_rollback=True):
        reject(
            lambda: c.execute(
                "update позиции set количество=45 where заказ=%s and номер=1", (id,)
            ),
            psycopg.errors.CheckViolation,
        )
    with connect("office", "postgres") as c, c.transaction(force_rollback=True):
        c.execute("alter table п1 disable trigger защита_позиций; alter table п2 disable trigger защита_позиций")
        c.execute("update позиции set количество=45 where заказ=%s and номер=1", (id,))
        c.execute("set local role operator")
        reject(lambda: orders.pay(c, id, "Аванс", 20000, "BAD-" + str(id)))
    save(
        "12. Комплект",
        "Правка после согласования запрещена. При обходе триггера несовпадение с эталоном блокирует выдачу.",
    )
    gate = Barrier(2)

    def pay(_):
        with connect("office") as c:
            gate.wait(timeout=5)
            orders.pay(c, id, "Аванс", 20000, "PAR-" + str(id))

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(pay, range(2)))
    with connect("office") as c:
        need(
            val(c, "select count(*) from платежи where заказ=%s", id) == 1
            and val(c, "select count(*) from задания where заказ=%s", id) == 2
        )
    save(
        "13. Параллельная оплата",
        "Два соединения одновременно отправили один платёж. В БД ровно одна операция и два задания.",
    )
    wait("shop", "select count(*)=2 from спецификации where заказ=%s", id)
    app.write("shop", "accept", {"id": str(id)})
    wait(
        "office",
        "select последний=2 from ответ_цеха join запрос_сверки using(код) where заказ=%s order by создан desc limit 1",
        id,
    )
    wait("office", "select учтено=2 from итог_выпуска where заказ=%s", id)
    with connect("office", "postgres") as c, c.transaction(force_rollback=True):
        before = val(c, "select версия from состояние_заказа where заказ=%s", id)
        c.execute(
            "update ответ_цеха set проверен=clock_timestamp()+interval '1 second' where код in (select код from запрос_сверки where заказ=%s)",
            (id,),
        )
        c.execute("set local role operator")
        sync.collect(c, id)
        need(val(c, "select версия from состояние_заказа where заказ=%s", id) == before)
    save(
        "14. Версия",
        "Повторное подтверждение без изменения состояния не создало новую версию статуса.",
    )
    control("stop")
    try:
        reject(lambda: connect("office"), psycopg.OperationalError)
        app.write(
            "client",
            "order",
            {"id": str(second), "client": str(client), "items": [seed.line(1)]},
        )
        need(app.read("client", client, second)["selected"]["состояние"] == "Отправлен")
        for num in (1, 2):
            for step in ["Начато", "Готово", "Передано"]:
                app.write(
                    "shop",
                    "stage",
                    {"id": str(id), "num": num, "attempt": 1, "step": step},
                )
        with connect("shop") as c:
            need(val(c, "select count(*) from этапы where заказ=%s", id) == 8)
        save(
            "15. Остановка ЦО",
            "При остановленном сервере ЦО сайт принял новую заявку. В цехе число событий выросло с 2 до 8.",
        )
    finally:
        control("start")
    start = time.monotonic()
    wait("office", "select count(*)=8 from этапы where заказ=%s", id, do_sync=False)
    sync.tick("office")
    with connect("office") as c:
        need(
            val(
                c,
                "select max(последний) from запрос_сверки join ответ_цеха using(код) where заказ=%s",
                id,
            )
            == 2
        )
        need(not val(c, "select 1 from счета where заказ=%s and вид='Остаток'", id))
        need(
            val(c, "select состояние from состояние_заказа where заказ=%s", id)
            != "Изготовлен"
        )
    save(
        "16. Граница",
        "Получены 8 событий, подтверждены 2. Счёт на остаток и статус готовности отсутствуют.",
    )
    wait(
        "site", "select состояние='Изготовлен' from состояние_заказа where заказ=%s", id
    )
    wait("office", "select count(*)=1 from заказы where заказ=%s", second)
    wait("shop", "select учтено=8 from итог_выпуска where заказ=%s", id)
    report["seconds"] = round(time.monotonic() - start, 2)
    with connect("office") as c:
        need(
            val(
                c,
                "select count(*)=1 and sum(сумма)=30000 from счета where заказ=%s and вид='Остаток'",
                id,
            )
        )
        need(
            val(
                c,
                "select max(последний) from запрос_сверки join ответ_цеха using(код) where заказ=%s",
                id,
            )
            == 8
        )
    save(
        "17. Восстановление",
        f"ЦО принял одну заявку, подтвердил 8 событий и выставил единственный остаток 30 000 ₽. Сходимость за {report['seconds']} с после запуска.",
    )
    with connect("office", "postgres") as c, c.transaction(force_rollback=True):
        c.execute(
            "update журнал_событий set вид='Повреждено' where заказ=%s and источник='Цех 1' and событие=8",
            (id,),
        )
        c.execute("set local role operator")
        reject(lambda: orders.pay(c, id, "Остаток", 30000, "FAULT-" + str(id)))
        diff = c.execute(sqlfile("queries/Z3.sql"), {"id": id}).fetchall()
        need([x["событие"] for x in diff] == [8])
        need(
            val(c, "select состояние from состояние_заказа where заказ=%s", id)
            == "Изготовлен"
        )
    with connect("office") as c:
        orders.pay(c, id, "Остаток", 30000, "REST-" + str(id))
    wait("site", "select состояние='Закрыт' from состояние_заказа where заказ=%s", id)
    need(not any(app.audit(id).values()))
    save(
        "18. Конфликт журнала",
        "З3 указал на событие 8. Закрытие заблокировано. После отката и оплаты заказ закрыт, З1–З3 без расхождений.",
    )
    with connect("office") as c:
        catalog.publish(c, True)
        v = catalog.publish(c)
        need(not val(c, "select данные ? 'категории' from снимки where версия=%s", v))
    wait("site", "select версия>=%s from версия_витрины", v)
    with connect("site", "postgres") as c, c.transaction(force_rollback=True):
        c.execute("update версия_витрины set версия=версия-2")
        c.execute("delete from снимки where версия=%s", (v - 1,))
        c.execute("set local role operator")
        reject(lambda: catalog.receive(c))
    with connect("office") as c:
        full = catalog.publish(c, True)
    wait("site", "select 1 from снимки where версия=%s", full, do_sync=False)
    with connect("site", "postgres") as c, c.transaction(force_rollback=True):
        c.execute("update версия_витрины set версия=версия-2")
        c.execute("delete from снимки where версия=%s", (v - 1,))
        c.execute("set local role operator")
        catalog.receive(c)
        need(
            val(c, "select версия from версия_витрины") == full
            and val(c, "select count(*) from модели") == 30
        )
    sync.tick("site")
    save(
        "19. Снимки",
        "Неизменившиеся справочники пропущены в дельте. Разрыв версий выявлен, полная публикация восстановила 30 моделей.",
    )
    with connect("office") as c:
        with c.transaction(force_rollback=True):
            c.execute(
                "update материалы_модели set доступна=false where модель=1 and материал=1"
            )
            reject(lambda: orders.approve(c, second, 40, 1))
            need(not val(c, "select 1 from счета where заказ=%s", second))
        reject(lambda: orders.approve(c, second, 40, 1, 2))
    with connect("shop") as c:
        reject(lambda: sync.step(c, id, 999, 1, "Начато"))
    save(
        "20. Допустимые связи",
        "Запрещённое сочетание модели и материала, выбор бухгалтера менеджером и запуск позиции 999 отклонены.",
    )
    with connect("office") as c:
        with c.transaction(force_rollback=True):
            c.execute("update модели set цена=32000 where код=1")
            need(orders.total(c, id) == 50000)
            need(
                val(c, "select цена from позиции where заказ=%s and номер=1", id)
                == 31000
            )
        reject(lambda: orders.pay(c, id, "Аванс", 1, "PAR-" + str(id)))
    save(
        "21. История",
        "После изменения каталога согласованная цена сохранилась. Повтор номера платежа с другой суммой отклонён.",
    )
    (ROOT / "evidence/review.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    test()
