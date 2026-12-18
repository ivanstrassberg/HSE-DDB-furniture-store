import json
import os
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

import psycopg
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guard import isolated

import app
import orders
import seed
import sync
from setup_db import forward, reverse
from storage import NODES, ROOT, SHOPS, connect, rows, sqlfile, val

isolated()
tables = (forward + "," + reverse).split(",")
report = {"tests": [], "servers": {}, "subscriptions": [], "snapshots": {}}
a, b = uuid.uuid4(), uuid.uuid4()
report["orders"] = {"shop": str(a), "shop2": str(b)}
client = seed.key(1)


def need(x, *msg):
    if not x:
        raise AssertionError(msg)


def save(test, actual):
    report["tests"].append({"test": test, "actual": actual, "status": "PASS"})
    print("PASS", test, "·", actual, flush=True)


def get(n, q, *args):
    with connect(n) as c:
        return val(c, q, *args)


def until(fn, active=(), limit=35):
    start = time.monotonic()
    while time.monotonic() - start < limit:
        for node in active:
            sync.tick(node)
        if fn():
            return round(time.monotonic() - start, 3)
        time.sleep(0.15)
    raise TimeoutError(str(fn))


def inventory():
    until(
        lambda: (
            sum(
                get(
                    n, "select count(*) from pg_stat_subscription where pid is not null"
                )
                for n in NODES
            )
            == 6
        )
    )
    for node in NODES:
        with connect(node, "postgres") as c:
            report["servers"][node] = c.execute(
                "select system_identifier::text,inet_server_port() as port,current_setting('wal_level') as wal_level from pg_control_system()"
            ).fetchone()
            for item in rows(
                c,
                "select subname,pid is not null as active,received_lsn::text as received from pg_stat_subscription",
            ):
                report["subscriptions"].append(dict(node=node, **item))
    need(len({r["system_identifier"] for r in report["servers"].values()}) == 4)
    need(
        len(report["subscriptions"]) == 6
        and all(x["active"] for x in report["subscriptions"])
    )
    with connect("office", "postgres") as c:
        filters = rows(
            c,
            "select pubname,tablename,rowfilter from pg_publication_tables where pubname in ('pub_office_shop','pub_office_shop2') order by 1,2",
        )
        report["filters"] = filters
        for num, node in SHOPS.items():
            found = {
                r["tablename"]
                for r in filters
                if r["pubname"] == "pub_office_" + node and str(num) in r["rowfilter"]
            }
            need(found == set(forward.split(",")), found)
    save(
        "22. Топология",
        "Четыре разных system_identifier, шесть активных подписок и десять фильтров публикаций.",
    )


def control(action):
    subprocess.run([sys.executable, "local.py", action, "shop2"], check=True)


def finish(node, id, retry=False):
    for num in (1, 2):
        actions = ["Начато", "Готово", "Передано"]
        if retry and num == 2:
            actions = ["Начато", "Готово", "Повреждено"] + actions
        for k, step in enumerate(actions):
            app.write(
                node,
                "stage",
                {
                    "id": str(id),
                    "num": num,
                    "attempt": 1 + k // 3,
                    "step": step,
                    "reason": "Трещина",
                },
            )


def capture(label):
    obj = {}
    for node in ("office", "shop", "shop2"):
        with connect(node) as c:
            obj[node] = rows(
                c,
                """select в.заказ,в.цех,и.решение,и.учтено,
            (select count(*) from задания where заказ=в.заказ) as заданий,
            (select count(*) from этапы where заказ=в.заказ) as событий
            from выпуск в left join итог_выпуска и using(заказ) where в.заказ in (%s,%s) order by в.цех""",
                a,
                b,
            )
    report["snapshots"][label] = obj
    return obj


def clean():
    data = app.write("admin", "fragments", {})
    report["matrix"] = data
    return len(data) == 8 and all(
        x["расхождения"] == 0 and x["офис"] == x["цех1"] + x["цех2"] for x in data
    )


def inspect():
    report["manifest"] = {}
    for num, node in SHOPS.items():
        key, other = (a, b) if num == 1 else (b, a)
        with connect(node) as c:
            need(not val(c, "select 1 from выпуск where цех<>%s", num))
            need(
                not val(c, "select 1 from этапы where источник<>%s", "Цех " + str(num))
            )
            need(
                not val(
                    c,
                    "select 1 from information_schema.columns where table_schema='public' and column_name in ('цена','сумма','телефон','почта')",
                )
            )
            need(
                not val(
                    c,
                    "select 1 from information_schema.tables where table_schema='public' and table_name in ('клиенты','платежи','счета','личные_карточки')",
                )
            )
            need(
                val(c, "select count(*) from remote.эталон_цеха where заказ=%s", key)
                == 2
            )
            need(not val(c, "select 1 from remote.эталон_цеха where заказ=%s", other))
            matrix = {}
            for t in tables:
                src = (
                    t
                    if t != "ответ_цеха"
                    else "ответ_цеха join запрос_сверки using(код)"
                )
                matrix[t] = [
                    val(c, f"select count(*) from {src} where заказ=%s", k)
                    for k in (key, other)
                ]
                need(matrix[t][0] > 0 and matrix[t][1] == 0, t, matrix[t])
            report["manifest"][node] = matrix
            with c.transaction(force_rollback=True):
                try:
                    c.execute("update выпуск set число=99 where заказ=%s", (key,))
                except psycopg.errors.InsufficientPrivilege:
                    pass
                else:
                    raise AssertionError("Разрешена запись в копию")
        try:
            app.read(node, client, other)
        except HTTPException as e:
            need(e.status_code == 404)
        else:
            raise AssertionError("Доступ к чужому заказу")
        try:
            app.write(
                node,
                "stage",
                {"id": str(other), "num": 1, "attempt": 1, "step": "Начато"},
            )
        except HTTPException as e:
            need(e.status_code == 422)
        else:
            raise AssertionError("Чужая операция")
    s1, s2 = [{r["заказ"] for r in read_ids(node)} for node in SHOPS.values()]
    origin = {r["заказ"] for r in read_ids("office")}
    need(not (s1 & s2) and s1 | s2 == origin)
    report["sets"] = {
        "office": len(origin),
        "shop": len(s1),
        "shop2": len(s2),
        "overlap": len(s1 & s2),
        "missing": len(origin - (s1 | s2)),
    }
    save(
        "27. Изоляция",
        "В восьми таблицах каждого цеха нет чужого заказа. UUID выпусков не пересекаются. Чужой эталон, действия и изменение копии недоступны.",
    )
    save(
        "28. Состав данных",
        "В производственных базах нет клиентских и платёжных таблиц, цен, сумм и контактов.",
    )


def read_ids(node):
    with connect(node) as c:
        return rows(c, "select заказ from выпуск")


def run():
    if (
        os.getenv("COMPOSE_NET")
        or not (ROOT / ".clusters/shop2/postmaster.pid").exists()
    ):
        raise RuntimeError("Нужен стенд local.py")
    with connect("shop2", "postgres") as c:
        need(
            Path(val(c, "show data_directory")).resolve()
            == (ROOT / ".clusters/shop2").resolve()
        )
    inventory()
    with connect("site") as c:
        for id in (a, b):
            orders.submit(c, id, client, [seed.line(1), seed.line(2)])
    until(
        lambda: get(
            "office", "select count(*)=2 from заказы where заказ in (%s,%s)", a, b
        ),
        ["office"],
    )
    with connect("office") as c:
        for num, key in enumerate((a, b), 1):
            orders.approve(c, key, 40, 1, shop=num)
    control("stop")
    try:
        try:
            connect("shop2")
        except psycopg.OperationalError:
            pass
        else:
            raise AssertionError("Узел не остановлен")
        with connect("office") as c:
            for key in (a, b):
                orders.pay(c, key, "Аванс", 20000, "FR-" + str(key))
        until(
            lambda: get(
                "shop", "select count(*)=2 from спецификации where заказ=%s", a
            ),
            ["office", "shop"],
        )
        need(not get("shop", "select 1 from выпуск where заказ=%s", b))
        app.write("shop", "accept", {"id": str(a)})
        finish("shop", a)
        until(
            lambda: get(
                "site",
                "select состояние='Изготовлен' from состояние_заказа where заказ=%s",
                a,
            ),
            ["shop", "office", "site"],
        )
        need(
            get("office", "select состояние from состояние_заказа where заказ=%s", b)
            == "Задания выданы"
        )
        need(
            not get("office", "select 1 from счета where заказ=%s and вид='Остаток'", b)
        )
        need(not any(app.audit(a).values()))
        save(
            "23. Простой цеха 2",
            "При остановленном сервере 2 цех 1 завершил свой заказ. Чужой выпуск в цех 1 не попал. Для заказа 2 остаток не выставлен.",
        )
    finally:
        control("start")
    report["forward_only"] = until(
        lambda: get("shop2", "select count(*)=2 from спецификации where заказ=%s", b)
    )
    need(not get("shop2", "select 1 from попытки where заказ=%s", b))
    app.write("shop2", "accept", {"id": str(b)})
    report["delivery_seconds"] = until(
        lambda: get("shop2", "select count(*)=2 from попытки where заказ=%s", b),
        ["shop2", "office"],
    )
    until(
        lambda: get("shop2", "select учтено=2 from итог_выпуска where заказ=%s", b),
        NODES,
    )
    capture("доставка")
    save(
        "24. Доставка",
        "После старта цех 2 получил один выпуск, две спецификации и два задания. В ЦО вернулись два события приёма.",
    )
    try:
        with connect("office", "postgres", True) as c:
            c.execute("alter subscription sub_shop2_office disable")
        until(
            lambda: (
                not get(
                    "office",
                    "select pid from pg_stat_subscription where subname='sub_shop2_office'",
                )
            )
        )
        finish("shop2", b, True)
        sync.tick("office")
        lag = capture("пауза")
        need(lag["shop2"][0]["событий"] == 12 and lag["office"][1]["событий"] == 2)
        report["lag_Z3"] = app.audit(b)["З3"]
        need([r["событие"] for r in report["lag_Z3"]] == list(range(3, 13)))
        need(
            not get("office", "select 1 from счета where заказ=%s and вид='Остаток'", b)
        )
        save(
            "25. Задержка обратного канала",
            "Подписка цеха 2 в ЦО отключена. В цехе 12 событий, в ЦО 2. З3 показывает пропуск 3–12.",
        )
    finally:
        with connect("office", "postgres", True) as c:
            c.execute("alter subscription sub_shop2_office enable")
    report["reverse_only"] = until(
        lambda: get("office", "select count(*)=12 from этапы where заказ=%s", b)
    )
    need(
        get(
            "office",
            "select count(*) from журнал_событий where заказ=%s and источник='Цех 2'",
            b,
        )
        == 2
    )
    report["recovery_seconds"] = until(
        lambda: get(
            "shop2",
            "select учтено=12 and решение='Изготовлен' from итог_выпуска where заказ=%s",
            b,
        ),
        NODES,
    )
    capture("восстановление")
    with connect("office") as c:
        for key, num, count in [(a, 1, 8), (b, 2, 12)]:
            need(
                val(
                    c,
                    "select count(*) from журнал_событий where заказ=%s and источник=%s",
                    key,
                    "Цех " + str(num),
                )
                == count
            )
            need(
                val(c, "select сумма from счета where заказ=%s and вид='Остаток'", key)
                == 30000
            )
            orders.pay(c, key, "Остаток", 30000, "END-" + str(key))
    until(
        lambda: get(
            "site",
            "select count(*)=2 from состояние_заказа where заказ in (%s,%s) and состояние='Закрыт'",
            a,
            b,
        ),
        NODES,
    )
    need(not any(app.audit(a).values()) and not any(app.audit(b).values()))
    save(
        "26. Консолидация",
        "ЦО учёл 8 и 12 событий соответствующих цехов. Итоги вернулись исполнителям, оба заказа закрыты на сайте. З1–З3 без расхождений.",
    )
    inspect()
    until(clean, NODES)
    save(
        "29. Реконструкция",
        "З4 сравнил полные строки восьми таблиц в обе стороны с учётом номера узла. Расхождений нет.",
    )
    with connect("office", "postgres") as c, c.transaction(force_rollback=True):
        c.execute(
            "update спецификации set ширина=ширина+1 where заказ=%s and номер=1", (b,)
        )
        c.execute("set local role operator")
        diff = rows(c, sqlfile("queries/Z4.sql"))
        report["negative"] = [x for x in diff if x["расхождения"]]
        need(
            len(report["negative"]) == 1
            and report["negative"][0]["таблица"] == "спецификации"
            and report["negative"][0]["расхождения"] == 2
        )
    need(clean())
    save(
        "30. Подмена поля",
        "Изменена ширина на 1 мм без изменения числа строк. З4 обнаружил две несовпадающие версии строки. После отката различий нет.",
    )
    save(
        "31. Канал PostgreSQL",
        "Без обработчиков на узле 2 появились две спецификации. В ЦО уже было 12 исходных событий, пока сводный журнал содержал только 2.",
    )
    with connect("office") as c:
        vertical = rows(c, sqlfile("queries/vertical.sql"))[0]
        report["vertical"] = vertical
        need(
            vertical["позиций"] > 0
            and vertical["позиций"] == vertical["восстановлено"]
            and vertical["расхождения"] == 0
        )
    save(
        "32. Вертикальная фрагментация",
        f"П1 и П2 соединены по заказу и номеру. Восстановлено позиций без расхождений — {vertical['позиций']}.",
    )

    def records(node, table):
        with connect(node) as c:
            return Counter(
                x["v"] for x in rows(c, f"select to_jsonb(t)::text as v from {table} t")
            )

    def copies():
        counts = {}
        for t in [
            "клиенты",
            "отправки",
            "решения",
            "статусы",
            "снимки",
            "пульс",
            "обращения",
            "отклики",
        ]:
            master = records("site", t)
            if (not master and t not in ("обращения", "отклики")) or master != records(
                "office", t
            ):
                return False
            counts[t] = sum(master.values())
        report["copies"] = counts
        return True

    until(copies)
    save(
        "33. Сайт и офис",
        "Полные строки совпали в восьми таблицах обмена сайта и ЦО, включая архивы заявок, версии статусов и снимки.",
    )

    def history(node, table):
        with connect(node) as c:
            return rows(c, f"select * from {table}")

    journal = history("office", "журнал_событий")
    with connect("office") as c:
        accepted = {x["заказ"] for x in rows(c, "select заказ from заказы")}
    parts = {
        "Сайт": [
            r for r in history("site", "журнал_событий") if r["заказ"] in accepted
        ],
        "ЦО": [r for r in journal if r["источник"] == "ЦО"],
        "Цех 1": history("shop", "этапы"),
        "Цех 2": history("shop2", "этапы"),
    }
    original = [r for group in parts.values() for r in group]
    need(
        len({(r["заказ"], r["источник"], r["событие"]) for r in original})
        == len(original)
    )
    need(
        Counter(tuple(sorted(r.items())) for r in original)
        == Counter(tuple(sorted(r.items())) for r in journal)
    )
    report["history"] = {k: len(v) for k, v in parts.items()}
    report["history"]["итого"] = len(journal)
    save(
        "34. Общий журнал",
        f"Объединены четыре исходных фрагмента. Совпало событий — {len(journal)}, включая время, позицию и попытку. Дубликатов нет.",
    )
    (ROOT / "evidence/fragments.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )


if __name__ == "__main__":
    run()
