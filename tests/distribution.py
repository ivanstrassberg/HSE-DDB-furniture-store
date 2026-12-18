import json
import sys
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guard import isolated
import setup_db
import app, control, orders, seed, sync, workflow
from storage import NODES, SHOPS, connect, val, rows, sqlfile

isolated()
report = {"tests": []}
buyer = seed.key(1)
ids = [uuid.uuid4() for _ in range(6)]
first = ids[0]


def need(ok, msg):
    if not ok:
        raise AssertionError(msg)


def save(test, actual):
    report["tests"].append(dict(test=test, status="PASS", actual=actual))
    print("PASS", test, "·", actual, flush=True)


def query(node, sql, *params):
    with connect(node) as c:
        return val(c, sql, *params)


def until(f, *nodes):
    end = time.monotonic() + 35
    while time.monotonic() < end:
        for node in nodes:
            sync.tick(node)
        if f():
            return
        time.sleep(0.15)
    raise TimeoutError((nodes, len(report["tests"])))


@contextmanager
def paused(src, dst):
    name = f"sub_{src}_{dst}"
    with connect(dst, "postgres", True) as c:
        c.execute(f"alter subscription {name} disable")
        try:
            until(
                lambda: (
                    not val(
                        c,
                        "select 1 from pg_stat_subscription where subname=%s and pid is not null",
                        name,
                    )
                )
            )
            need(control.topology(c, dst)["issues"], name)
            yield
        finally:
            c.execute(f"alter subscription {name} enable")


def good():
    state = control.nodes(first)
    return (
        all(n["online"] and not n["issues"] for n in state["nodes"])
        and sum(n["filters"] for n in state["nodes"]) == 10
        and sum(s["active"] for n in state["nodes"] for s in n["subs"]) == 6
        and len(state["matrix"] or []) == 8
        and not any(x["расхождения"] for x in state["matrix"])
        and len(state["copies"]) == 8
        and all(x["same"] for x in state["copies"])
    )


until(good)
setup_db.install()
with connect("site", "postgres", True) as c:
    c.execute("alter subscription sub_office_site rename to reserved_for_test")
    try:
        try:
            setup_db.install()
        except RuntimeError as err:
            need("Нет подписки sub_office_site" in str(err), str(err))
            report["guard"] = str(err)
        else:
            raise AssertionError(
                "Потерянную подписку нельзя молча создать без начального копирования"
            )
    finally:
        c.execute("alter subscription reserved_for_test rename to sub_office_site")
until(good)

with connect("office", "postgres") as c, c.transaction(force_rollback=True):
    c.execute("alter publication pub_office_shop drop table спецификации")
    missing = control.topology(c, "office")
    need(
        any("спецификации" in s for s in missing["issues"]),
        "Нет предупреждения о пропуске",
    )
    c.execute("alter publication pub_office_shop add table спецификации where (цех=2)")
    incorrect = control.topology(c, "office")
    need(
        any("фильтр спецификации" in s for s in incorrect["issues"]),
        "Нет предупреждения о фильтре",
    )
    report.update(missing=missing, incorrect=incorrect)
until(good)
save(
    "55. Публикации и подписки",
    "Проверены 6 каналов и 10 фильтров. Пропуск спецификаций и подмена цеха в фильтре обнаружены до изменения данных.",
)


def submit(key):
    with connect("site") as c:
        orders.submit(c, key, buyer, [seed.line(4)])


with ThreadPoolExecutor(6) as pool:
    list(pool.map(submit, ids))
until(
    lambda: query("office", "select count(*)=6 from заказы where заказ=any(%s)", ids),
    "office",
)
until(
    lambda: query(
        "site", "select count(*)=6 from состояние_заказа where заказ=any(%s)", ids
    ),
    "site",
)
with paused("office", "site"):
    with connect("office") as c:
        for i, k in enumerate(ids):
            orders.approve(c, k, 35, 1, shop=i % 2 + 1)
    amount = query("office", "select долг from долги where заказ=%s", first)
    with connect("office", "postgres") as c, c.transaction(force_rollback=True):
        need(
            val(
                c,
                "select count(*)=2 from pg_class where relname in ('п1','п2') and relkind='r'",
            ),
            "Нет двух таблиц",
        )
        need(
            val(
                c,
                """select array_agg(column_name::text order by column_name) = array['заказ','номер'] from
         (select column_name from information_schema.columns where table_schema='public' and table_name='п1'
         intersect select column_name from information_schema.columns where table_schema='public' and table_name='п2') x""",
            ),
            "Неожиданное пересечение",
        )
        c.execute("alter table п1 disable trigger защита_позиций")
        c.execute("update п1 set цена=цена+100 where заказ=%s", (first,))
        c.execute("set local role operator")
        report["fault"] = rows(c, sqlfile("queries/vertical.sql"))[0]
        need(report["fault"]["расхождения"] == 1, "Подмена цены не выявлена")
        try:
            orders.pay(c, first, "Аванс", amount, "BROKEN-" + str(first))
        except ValueError as exc:
            need("редакц" in str(exc), str(exc))
        else:
            raise AssertionError("Платёж принят")
        need(
            not val(c, "select 1 from платежи where заказ=%s", first), "Записан платёж"
        )
    need(not query("office", "select 1 from отклонения_позиций"), "Откат")
    save(
        "56. Физические фрагменты",
        "П1 и П2 пересекаются только по ключу. Изменение цены на 100 ₽ выявлено по архиву, платёж заблокирован. После отката отклонений нет.",
    )
    d = app.read("client", buyer, first)
    need(
        d["selected"]["состояние"] == d["history"][0]["состояние"] == "Согласование"
        and not d["debts"],
        "Пауза",
    )
until(
    lambda: query(
        "site",
        "select count(*)=6 from полученное_состояние where заказ=any(%s) and состояние='Ожидает аванса'",
        ids,
    )
)
d = app.read("client", buyer, first)
need(
    d["selected"]["состояние"] == d["history"][0]["состояние"] == "Ожидает аванса"
    and d["advance"] == d["debts"][0]["долг"] == float(amount),
    "Несогласованная карточка",
)
report["pending_before"] = control.probe("site", first)["pending"]
need(report["pending_before"] >= 6, "Очередь")
sync.tick("site")
need(control.probe("site", first)["pending"] == 0, "Обработка")
save(
    "57. Задержка сайта",
    "При паузе видна предыдущая версия. После доставки, до фоновой обработки, совпали статус, история, аванс и долг. Очередь обработана.",
)

gate = Barrier(2)


def race(move):
    with connect("office") as c:
        gate.wait(10)
        if move:
            try:
                workflow.reroute(c, first, {"shop": 2, "reason": "Загрузка"})
                return 2
            except ValueError as e:
                need("Переназначение" in str(e), str(e))
                return 1
        orders.pay(c, first, "Аванс", amount, "PAY-" + str(first))


def pay(key):
    with connect("office") as c:
        orders.pay(c, key, "Аванс", amount, "PAY-" + str(key))


with paused("office", "shop"):
    with ThreadPoolExecutor(6) as pool:
        assigned, _ = list(pool.map(race, [True, False]))
        list(pool.map(pay, ids[1:]))
    route = {k: (i % 2 + 1 if i else assigned) for i, k in enumerate(ids)}
    with connect("office") as c:
        real = {
            r["заказ"]: r["цех"]
            for r in rows(
                c,
                "select заказ,цех from согласования join выпуск using(заказ,цех) where заказ=any(%s)",
                ids,
            )
        }
        need(real == route, "Назначение расходится с выпуском")
    report["route"] = {str(k): n for k, n in real.items()}
    save(
        "58. Оплата и переназначение",
        "Два соединения одновременно меняли цех и проводили платёж. Все шесть выпусков совпали с окончательными назначениями.",
    )
    with paused("shop2", "office"):
        k = ids[1]
        until(
            lambda: (
                query(
                    "shop2",
                    "select count(*) from спецификации where заказ=any(%s)",
                    ids,
                )
                == list(route.values()).count(2)
            )
        )
        need(
            not query("shop", "select 1 from выпуск where заказ=any(%s)", ids),
            "Цех 1 получил данные на паузе",
        )
        with connect("shop2") as c:
            sync.receive_batch(c, k)
            for action in ["Начато", "Готово", "Передано"]:
                sync.step(c, k, 1, 1, action)
        sync.tick("office")
        sync.tick("shop2")
        need(
            query("shop2", "select count(*) from этапы where заказ=%s", k) == 4, "Этапы"
        )
        need(
            not query("office", "select 1 from этапы where заказ=%s", k)
            and not query(
                "office", "select 1 from счета where заказ=%s and вид='Остаток'", k
            ),
            "Преждевременный итог",
        )
        need(
            any(x["расхождения"] for x in control.nodes(k)["matrix"]),
            "Не видно отставания",
        )
until(
    lambda: (
        query(
            "shop2",
            "select 1 from итог_выпуска where заказ=%s and решение='Изготовлен' and учтено=4",
            k,
        )
        and query(
            "site",
            "select 1 from состояние_заказа where заказ=%s and состояние='Изготовлен'",
            k,
        )
    ),
    "office",
    "shop2",
    "site",
)
save(
    "59. Два разрыва связи",
    "Цех 1 ждал заданий. Цех 2 завершил изделие автономно. ЦО не выставлял остаток до получения событий. Подтверждение вернулось в цех 2 и на сайт.",
)
submit(k)
pay(k)
for _ in range(3):
    for node in NODES:
        sync.tick(node)
until(good)
need(
    query("office", "select count(*)=1 from платежи where заказ=%s", k)
    and query(
        "office", "select count(*)=1 from счета where заказ=%s and вид='Остаток'", k
    ),
    "Дубликат",
)


def read(node, table):
    with connect(node) as c:
        return (
            rows(c, f"select to_jsonb(t)::text as v,заказ from {table} t")
            if table != "ответ_цеха"
            else rows(
                c,
                "select to_jsonb(t)::text as v,заказ from ответ_цеха t join запрос_сверки using(код)",
            )
        )


report["counts"] = {}
for table in (
    "выпуск",
    "задания",
    "спецификации",
    "итог_выпуска",
    "запрос_сверки",
    "попытки",
    "этапы",
    "ответ_цеха",
):
    center = read("office", table)
    counts = []
    for n, node in SHOPS.items():
        expected = Counter(r["v"] for r in center if route.get(r["заказ"]) == n)
        actual = Counter(r["v"] for r in read(node, table) if r["заказ"] in route)
        need(actual == expected, (node, table))
        counts.append(actual.total())
    need(
        sum(counts) > 0
        and (table not in ("выпуск", "задания", "спецификации") or sum(counts) == 6),
        table,
    )
    report["counts"][table] = counts
report["vertical"] = control.nodes(first)["vertical"]
need(report["vertical"]["расхождения"] == 0, "Фрагменты")
save(
    "60. Контроль с трёх узлов",
    "Полные строки восьми таблиц сверены независимыми подключениями к ЦО и обоим цехам. Чужих строк и дублей нет. Повтор заявки, платежа и обработки безопасен.",
)
Path("evidence/distribution.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
)
