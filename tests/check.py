import json
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import HTTPException
from guard import isolated
from psycopg.errors import InsufficientPrivilege

import app
import catalog
import orders
import seed
import sync
from storage import NODES, connect, one, rows, sqlfile, val

isolated()
id = uuid.uuid4()
client = seed.key(1)
out = Path("evidence")
out.mkdir(exist_ok=True)
result = {"id": str(id), "tests": [], "states": []}


def save(name, observed):
    result["tests"].append({"test": name, "actual": observed, "status": "PASS"})
    print("PASS", name, "·", observed, flush=True)


def require(cond):
    if not cond:
        raise AssertionError("Проверка не пройдена")


def rejected(fn):
    try:
        fn()
    except (ValueError, InsufficientPrivilege):
        return
    raise AssertionError("Операция должна быть отклонена")


def wait(n, q, *args):
    for _ in range(75):
        if n == "office":
            sync.tick("shop")
        sync.tick(n)
        with connect(n) as c:
            if val(c, q, *args):
                return
        time.sleep(0.15)
    raise TimeoutError(q)


def state(label):
    a = {"stage": label}
    for n in NODES:
        with connect(n) as c:
            if n in ("shop", "shop2"):
                a[n] = one(
                    c,
                    "select count(*) as события,max(попытка) as попытка from этапы where заказ=%s",
                    id,
                )
            else:
                a[n] = one(
                    c,
                    "select состояние,версия from состояние_заказа where заказ=%s",
                    id,
                )
    result["states"].append(a)


def channel(enable):
    with connect("office", "postgres", True) as c:
        c.execute(
            "alter subscription sub_shop_office " + ("enable" if enable else "disable")
        )
        if not enable:
            for _ in range(40):
                if not val(
                    c,
                    "select pid from pg_stat_subscription where subname='sub_shop_office'",
                ):
                    return
                time.sleep(0.1)
            raise TimeoutError("Пауза подписки")


def check():
    with connect("office") as c:
        c.execute("update модели set доступна=false where код=30")
        v = catalog.publish(c)
    try:
        wait("site", "select версия>=%s from версия_витрины", v)
        with connect("site") as c:
            require(not val(c, "select 1 from модели where код=30"))
    finally:
        with connect("office") as c:
            c.execute("update модели set доступна=true where код=30")
            v = catalog.publish(c, True)
    wait("site", "select count(*)=30 from модели")
    save(
        "01. Витрина", "Скрытие модели и возврат полным снимком. 30 → 29 → 30 моделей."
    )
    lines = [seed.line(1), seed.line(2)]
    with connect("site") as c:
        orders.submit(c, id, client, lines)
        orders.submit(c, id, client, lines)
        rejected(lambda: orders.submit(c, id, client, lines[:1]))
    wait("office", "select 1 from заказы where заказ=%s", id)
    with connect("office") as c:
        record = one(c, "select * from отправки where заказ=%s", id)
        require(
            orders.accept(c, id, record["данные"], record["версия"], record["время"])
            == "Принят"
        )
        require(
            orders.accept(
                c, id, {"клиент": str(client), "позиции": lines[:1]}, 1, record["время"]
            )
            == "Конфликт"
        )
        require(val(c, "select count(*) from позиции where заказ=%s", id) == 2)
        orders.edit_order(
            c,
            id,
            1,
            [dict(x, цена=30000 if i == 0 else 10000) for i, x in enumerate(lines)],
        )
        rejected(lambda: orders.approve(c, id, 40, 1))
    save(
        "02. Повтор заявки",
        "Принят один заказ, две позиции. Изменённый повтор и старая редакция отклонены.",
    )
    with connect("office") as c:
        for pct in [29, 51]:
            rejected(lambda pct=pct: orders.approve(c, id, pct, 2))
        for pct in [30, 50]:
            with c.transaction(force_rollback=True):
                orders.approve(c, id, pct, 2)
                require(
                    val(c, "select сумма from счета where заказ=%s", id) == 500 * pct
                )
        orders.approve(c, id, 40, 2)
        orders.pay(c, id, "Аванс", 8000, "A" + str(id))
        require(not val(c, "select 1 from выпуск where заказ=%s", id))
    save(
        "03. Аванс",
        "29 и 51 % отклонены, 30 и 50 % приняты. При 8 000 из 20 000 ₽ выпуск отсутствует.",
    )
    with connect("office") as c:
        for _ in range(2):
            orders.pay(c, id, "Аванс", 12000, "B" + str(id))
        require(val(c, "select count(*) from платежи where заказ=%s", id) == 2)
        require(val(c, "select count(*) from задания where заказ=%s", id) == 2)
    save(
        "04. Повтор платежа",
        "Две операции, суммарно 20 000 ₽, один выпуск и два задания.",
    )
    wait("shop", "select count(*)=2 from спецификации where заказ=%s", id)
    app.write("shop", "accept", {"id": str(id)})
    with connect("shop") as c:
        for num in (1, 2):
            for action in [
                "Начато",
                "Готово",
                "Передано" if num == 1 else "Повреждено",
            ]:
                sync.step(c, id, num, 1, action)
    wait("office", "select учтено=9 from итог_выпуска where заказ=%s", id)
    wait("site", "select состояние='В работе' from состояние_заказа where заказ=%s", id)
    with connect("office") as c:
        require(val(c, "select count(*) from попытки where заказ=%s", id) == 3)
        require(val(c, "select count(*) from счета where заказ=%s", id) == 1)
    state("Повторная попытка")
    save(
        "05. Повреждение",
        "В работе. Три попытки по двум заданиям, один счёт, девять событий цеха.",
    )
    try:
        channel(False)
        with connect("shop") as c:
            for a in ["Начато", "Готово", "Передано"]:
                sync.step(c, id, 2, 2, a)
        sync.tick("office")
        state("Подписка остановлена")
        with connect("office") as c:
            require(val(c, "select учтено from итог_выпуска where заказ=%s", id) == 9)
            diff = c.execute(sqlfile("queries/Z3.sql"), {"id": id}).fetchall()
            require([r["событие"] for r in diff] == [10, 11, 12])
            result["lag"] = diff
    finally:
        channel(True)
    start = time.monotonic()
    wait("office", "select учтено=12 from итог_выпуска where заказ=%s", id)
    wait(
        "site", "select состояние='Изготовлен' from состояние_заказа where заказ=%s", id
    )
    elapsed = round(time.monotonic() - start, 2)
    state("Обмен восстановлен")
    save(
        "06. Остановка подписки",
        f"В цехе 12 событий, в ЦО 9. После включения поступили 10–12. Сайт получил «Изготовлен» за {elapsed} с.",
    )
    with connect("office", "postgres") as c:
        events = rows(c, "select * from этапы where заказ=%s order by событие", id)
        require(sync.validate(events[:6] + events[7:], {1, 2}) == (6, None))
        with c.transaction(force_rollback=True):
            c.execute(
                "delete from журнал_событий where заказ=%s and источник='Цех 1' and событие=7",
                (id,),
            )
            c.execute("set local role operator")
            gap = c.execute(sqlfile("queries/Z3.sql"), {"id": id}).fetchall()
            require([r["событие"] for r in gap] == [7])
            result["gap"] = gap
    save(
        "07. Пропуск",
        "З3 выявил событие 7. Проверка последовательности остановилась на 6. Тестовая транзакция отменена.",
    )
    with connect("office", "postgres") as c, c.transaction(force_rollback=True):
        c.execute("alter table п1 disable trigger защита_позиций; alter table п2 disable trigger защита_позиций")
        c.execute(
            "insert into позиции select заказ,3,модель,материал,цвет,количество,цена,примечание,ширина,глубина,высота from позиции where заказ=%s and номер=1",
            (id,),
        )
        c.execute("set local role operator")
        missing = c.execute(sqlfile("queries/Z1.sql"), {"id": id}).fetchall()
        require(len(missing) == 1 and missing[0]["номер"] == 3)
    with connect("shop", "postgres") as c, c.transaction(force_rollback=True):
        c.execute(
            "update спецификации set ширина=ширина+1 where заказ=%s and номер=2",
            (id,),
        )
        c.execute("set local role operator")
        fields = c.execute(sqlfile("queries/Z2.sql"), {"id": id}).fetchall()
        require(len(fields) == 1 and fields[0]["поле"] == "ширина")
    result["negative"] = [missing, fields]
    save(
        "08. Сверки",
        "З1 обнаружил позицию 3 без задания. З2 выявил ширину стула 451 вместо 450 мм. Оба изменения отменены.",
    )
    with connect("office") as c:
        orders.pay(c, id, "Остаток", 30000, "C" + str(id))
    wait("site", "select состояние='Закрыт' from состояние_заказа where заказ=%s", id)
    with connect("shop") as c:
        rejected(lambda: sync.step(c, id, 2, 2, "Начато"))
        rejected(lambda: c.execute("update выпуск set число=3 where заказ=%s", (id,)))
        c.rollback()
    try:
        app.read("client", seed.key(2), id)
    except HTTPException as e:
        require(e.status_code == 404)
    else:
        raise AssertionError("Виден чужой заказ")
    result["audit"] = app.audit(id)
    require(not any(result["audit"].values()))
    state("Закрытие")
    save(
        "09. Закрытие и доступ",
        "Остаток 30 000 ₽ принят. Чужой заказ скрыт, повторный запуск и правка копии отклонены. З1–З3 без расхождений.",
    )
    result["tables"] = {}
    result["subscriptions"] = []
    result["columns"] = []
    for n in NODES:
        with connect(n, "postgres") as c:
            result["postgres"] = val(c, "show server_version")
            result["subscriptions"] += rows(
                c, "select subname,pid is not null as active from pg_stat_subscription"
            )
            result["tables"][n] = {
                r["tablename"]: val(c, 'select count(*) from "' + r["tablename"] + '"')
                for r in rows(
                    c,
                    "select tablename from pg_tables where schemaname='public' order by tablename",
                )
            }
            result["columns"] += rows(
                c,
                """select %s as node,table_name,column_name,data_type,is_nullable from information_schema.columns where table_schema='public' order by table_name,ordinal_position""",
                n,
            )
    require(
        len(result["subscriptions"]) == 6
        and all(s["active"] for s in result["subscriptions"])
    )
    (out / "results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )


if __name__ == "__main__":
    check()
