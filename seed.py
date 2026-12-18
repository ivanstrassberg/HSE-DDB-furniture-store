import time
import uuid

import auth
import catalog
import orders
import sync
from storage import connect, val


def key(i):
    return uuid.UUID(int=i)


def line(model):
    return {
        "модель": model,
        "материал": 1,
        "цвет": 1,
        "количество": 1 if model != 2 else 2,
    }


def wait(node, q):
    for _ in range(100):
        if node == "office":
            sync.tick("shop")
            sync.tick("shop2")
        sync.tick(node)
        with connect(node) as c:
            if val(c, q):
                return
        time.sleep(0.2)
    raise TimeoutError(q)


def load():
    with connect("office", "postgres") as c:
        if val(c, "select 1 from установка where код=1"):
            return
    with connect("office") as c:
        if not val(c, "select версия from версия_витрины"):
            catalog.publish(c, True)
    wait("site", "select count(*)>0 from модели")
    with connect("site") as c:
        for i in range(1, 31):
            c.execute(
                "insert into клиенты values(%s,%s,%s,%s) on conflict do nothing",
                (
                    key(i),
                    "Иван Силин" if i == 1 else f"Клиент {i:02}",
                    "000-" + str(i),
                    f"client{i}@example.test",
                ),
            )
            id = key(100 + i)
            if not val(c, "select 1 from отправки where заказ=%s", id):
                orders.submit(c, id, key(i), [line(i), line(i % 30 + 1)])
    wait("office", "select count(*)>=30 from заказы")
    with connect("office") as c:
        for i in range(2, 31):
            id = key(100 + i)
            if not val(c, "select 1 from согласования where заказ=%s", id):
                orders.approve(c, id, 40, 1, shop=1 + i % 2)
                if i >= 3:
                    debt = val(c, "select долг from долги where заказ=%s", id)
                    orders.pay(c, id, "Аванс", 100 if i == 3 else debt, f"SEED-{i}")
    wait("shop", "select count(*)>=28 from спецификации")
    wait("shop2", "select count(*)>=26 from спецификации")
    for i in range(4, 31):
        with connect("shop" if i % 2 == 0 else "shop2") as c:
            if not val(c, "select 1 from попытки where заказ=%s", key(100 + i)):
                sync.receive_batch(c, key(100 + i))
    wait("shop", "select count(*)>=28 from попытки")
    wait("shop2", "select count(*)>=26 from попытки")
    for i in range(6, 31):
        with connect("shop" if i % 2 == 0 else "shop2") as c:
            id = key(100 + i)
            if val(c, "select 1 from этапы where заказ=%s and вид='Начато'", id):
                continue
            for num in (1, 2):
                for action in ["Начато", "Готово", "Передано"]:
                    sync.step(c, id, num, 1, action)
    wait("office", "select count(*)>=25 from счета where вид='Остаток'")
    with connect("office") as c:
        for i in range(8, 31):
            id = key(100 + i)
            debt = val(c, "select долг from долги where заказ=%s and вид='Остаток'", id)
            if debt:
                orders.pay(c, id, "Остаток", debt, f"REST-{i}")
    sync.tick("site")
    auth.initialize()
    with connect("office", "postgres") as c:
        c.execute("insert into установка values(1) on conflict do nothing")


if __name__ == "__main__":
    load()
