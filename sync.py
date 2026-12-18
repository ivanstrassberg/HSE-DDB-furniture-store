import logging

from psycopg import DataError, IntegrityError, OperationalError

import catalog
from orders import check, digest, intake, lock, status, total
from storage import connect, one, rows, val

allowed = {
    None: ["Принято"],
    "Принято": ["Начато"],
    "Начато": ["Готово", "Пауза"],
    "Пауза": ["Продолжено"],
    "Продолжено": ["Готово", "Пауза"],
    "Готово": ["Повреждено", "Передано"],
    "Повреждено": ["Принято"],
    "Передано": [],
}


def log(c, id, num, attempt, step, unit=0, note=None):
    c.execute(
        "insert into этапы(заказ,источник,событие,вид,номер,попытка,единица,пояснение) select %s,(select 'Цех '||цех from выпуск where заказ=%s),coalesce(max(событие),0)+1,%s,%s,%s,%s,%s from этапы where заказ=%s",
        (id, id, step, num, attempt, unit, note, id),
    )


def start(c, id, num, attempt, unit=0, note=None):
    c.execute(
        "insert into попытки values(%s,%s,%s,%s,%s)",
        (
            id,
            num,
            attempt,
            "Первичный выпуск" if attempt == 1 else note or "Повреждение",
            unit,
        ),
    )
    log(c, id, num, attempt, "Принято", unit)


def step(c, id, num, attempt, action, unit=0, note=None):
    c.execute("select pg_advisory_xact_lock(hashtext(%s::text))", (id,))
    prev = one(
        c,
        "select * from этапы where заказ=%s and номер=%s and единица=%s order by событие desc limit 1",
        id,
        num,
        unit,
    )
    check(
        prev
        and prev["попытка"] == attempt
        and action in allowed[prev["вид"]]
        and action != "Принято",
        "Недопустимый этап",
    )
    check(
        not note or isinstance(note, str) and len(note) <= 500,
        "Слишком длинное пояснение",
    )
    log(c, id, num, attempt, action, unit, note)
    if action == "Повреждено":
        start(c, id, num, attempt + 1, unit, note)


def review_state(c, id):
    return (
        one(
            c,
            "select з.код,з.причина,о.решение from запрос_сверки з left join ответ_цеха о using(код) where заказ=%s order by создан desc limit 1",
            id,
        )
        or {}
    )


def refuse(c, id, reason):
    c.execute("select pg_advisory_xact_lock(hashtext(%s::text))", (id,))
    r = review_state(c, id)
    check(
        r.get("код")
        and not r["решение"]
        and not val(c, "select 1 from попытки where заказ=%s", id),
        "Приёмка недоступна. Обновите карточку.",
    )
    c.execute(
        "insert into ответ_цеха(код,последний,решение) values(%s,0,%s)",
        (r["код"], "Отказ · " + reason),
    )


def intact(c, b):
    if not b or b["цех"] not in (1, 2):
        return False
    id = b["заказ"]
    items = rows(c, "select * from спецификации where заказ=%s order by номер", id)
    if any(item.pop("цех") != b["цех"] for item in items):
        return False
    tasks = rows(c, "select номер from задания where заказ=%s order by номер", id)
    return (
        len(items) == b["число"]
        and [t["номер"] for t in tasks] == [i["номер"] for i in items]
        and digest({k: v for k, v in b.items() if k != "хеш"}, items) == bytes(b["хеш"])
    )


def receive_batch(c, id, individual=False):
    c.execute("select pg_advisory_xact_lock(hashtext(%s::text))", (id,))
    batch = one(c, "select * from выпуск where заказ=%s", id)
    check(intact(c, batch), "Заказ не найден или комплект ещё не получен")
    check(
        not (review_state(c, id).get("решение") or "").startswith("Отказ"),
        "Ожидается ответ менеджера",
    )
    check(not val(c, "select 1 from попытки where заказ=%s", id), "Заказ уже принят")
    for item in rows(
        c, "select номер,количество from спецификации where заказ=%s order by номер", id
    ):
        for unit in (
            range(1, item["количество"] + 1)
            if individual and item["количество"] > 1
            else (0,)
        ):
            start(c, id, item["номер"], 1, unit)


def workshop(c):
    c.execute("""insert into ответ_цеха(код,последний,решение)
 select з.код,coalesce((select max(событие) from этапы where заказ=з.заказ),0),'Проверено'
 from запрос_сверки з left join ответ_цеха о using(код) where о.код is null and exists(select 1 from попытки where заказ=з.заказ) on conflict do nothing""")


def site(c):
    try:
        with c.transaction():
            catalog.receive(c)
    except (ValueError, KeyError, TypeError, IntegrityError, DataError):
        logging.getLogger(__name__).exception("Ошибка витрины. Нужен полный снимок.")
    c.execute("""insert into состояние_заказа(заказ,поколение,версия,состояние,расчет,сверка)
 select distinct on (заказ) заказ,поколение,версия,состояние,расчет,сверка from статусы order by заказ,поколение desc,версия desc
 on conflict(заказ) do update set (поколение,версия,состояние,расчет,сверка)=(excluded.поколение,excluded.версия,excluded.состояние,excluded.расчет,excluded.сверка)
 where (excluded.поколение,excluded.версия)>(состояние_заказа.поколение,состояние_заказа.версия)
 or ((excluded.поколение,excluded.версия)=(состояние_заказа.поколение,состояние_заказа.версия)
 and excluded.сверка>coalesce(состояние_заказа.сверка,'-infinity'))""")


def validate(events, nums):
    state = {}
    for n, r in enumerate(events, 1):
        num = (
            (r["номер"], r.get("единица", 0)) if isinstance(nums, dict) else r["номер"]
        )
        prev, attempt = state.get(num, (None, 0))
        expected = attempt + int(r["вид"] == "Принято")
        if (
            r["событие"] != n
            or num not in nums
            or r["вид"] not in allowed[prev]
            or r["попытка"] != expected
        ):
            return n - 1, None
        state[num] = (r["вид"], expected)
    return len(events), state


def assessment(c, id, merge=False):
    if val(c, "select 1 from отклонения_позиций where заказ=%s limit 1", id):
        return
    batch = one(c, "select * from выпуск where заказ=%s", id)
    if not intact(c, batch):
        return
    nums = {}
    for row in rows(
        c,
        "select с.номер,с.количество,exists(select 1 from попытки п where п.заказ=с.заказ and п.номер=с.номер and п.единица>0) поштучно from спецификации с where с.заказ=%s",
        id,
    ):
        for i in range(1, row["количество"] + 1) if row["поштучно"] else (0,):
            nums[(row["номер"], i)] = True
    events = rows(c, "select * from этапы where заказ=%s order by событие", id)
    source = "Цех " + str(batch["цех"])
    if any(e["источник"] != source for e in events):
        return
    end, state = validate(events, nums)
    attempts = {
        (r["номер"], r["попытка"], r["единица"])
        for r in rows(c, "select номер,попытка,единица from попытки where заказ=%s", id)
    }
    if not state or attempts != {
        (e["номер"], e["попытка"], e["единица"]) for e in events
    }:
        return
    if merge:
        c.execute(
            """insert into журнал_событий select * from этапы where заказ=%s and событие<=%s on conflict do nothing""",
            (id, end),
        )
    if events != rows(
        c,
        "select * from журнал_событий where заказ=%s and источник=%s order by событие",
        id,
        source,
    ):
        return
    last = one(
        c,
        """select последний,проверен,решение from запрос_сверки join ответ_цеха using(код)
                 where заказ=%s order by создан desc limit 1""",
        id,
    )
    if last and (last["решение"] != "Проверено" or last["последний"] > end):
        return
    complete = len(state) == len(nums) and all(
        t == "Передано" for t, _ in state.values()
    )
    if complete and (not last or last["последний"] != end):
        return
    return nums, events, end, state, last, complete


def verified(c, id):
    result = assessment(c, id)
    return (
        result
        and result[-1]
        and val(
            c,
            "select решение='Изготовлен' and учтено=%s from итог_выпуска where заказ=%s",
            result[2],
            id,
        )
    )


def collect(c, id):
    current = lock(c, id)
    if current in ("Закрыт", "Изготовлен"):
        return
    review = review_state(c, id)
    if (review.get("решение") or "").startswith("Отказ"):
        if current != "Отклонён цехом":
            from orders import event

            event(c, id, review["решение"])
            status(c, id, "Отклонён цехом")
        return
    result = assessment(c, id, True)
    if not result:
        return
    nums, events, end, state, last, complete = result
    if complete:
        current = "Изготовлен"
        c.execute(
            """insert into счета(заказ,вид,сумма) select заказ,'Остаток',%s-сумма from счета where заказ=%s and вид='Аванс' on conflict do nothing""",
            (total(c, id), id),
        )
    elif any(k == "Пауза" for k, _ in state.values()):
        current = "Приостановлен"
    elif any(r["вид"] == "Начато" for r in events):
        current = "В работе"
    elif len(state) == len(nums):
        current = "Принят цехом"
    stamp = last["проверен"] if last else None
    status(c, id, current, stamp)
    c.execute(
        """insert into итог_выпуска(заказ,учтено,решение,сверка,цех) select заказ,%s,%s,%s,цех from выпуск where заказ=%s
 on conflict(заказ) do update set учтено=excluded.учтено,решение=excluded.решение,сверка=excluded.сверка,версия=итог_выпуска.версия+1,расчет=now()
 where (итог_выпуска.учтено,итог_выпуска.сверка) is distinct from (excluded.учтено,excluded.сверка)""",
        (end, current, stamp, id),
    )


def office(c):
    c.execute(
        "insert into пульс values(1,now()) on conflict(код) do update set время=now() where пульс.время<now()-interval '5 seconds'"
    )
    catalog.scheduled(c)
    intake(c)
    from workflow import apply_answers

    apply_answers(c)
    c.execute("""insert into запрос_сверки(заказ,цех,начало,конец,причина)
 select в.заказ,в.цех,coalesce(и.учтено,0)+1,null,'Проверка журнала'
 from выпуск в left join итог_выпуска и using(заказ)
 cross join lateral (select coalesce(max(событие),0) макс from этапы where заказ=в.заказ) е
 left join lateral (select з.код,з.создан,о.последний,о.решение from запрос_сверки з left join ответ_цеха о using(код)
        where з.заказ=в.заказ order by создан desc limit 1) а on true
 where (и.решение is distinct from 'Изготовлен' or coalesce(а.последний,-1)<е.макс)
 and coalesce(а.решение,'') not like 'Отказ%' and (а.код is null or (а.последний is not null and (а.последний<е.макс or а.создан<now()-interval '10 seconds')))""")
    for r in rows(
        c,
        "select заказ from выпуск join состояние_заказа using(заказ) where состояние not in ('Закрыт','Изготовлен') order by заказ",
    ):
        collect(c, r["заказ"])


def tick(node):
    with connect(node) as c:
        if val(c, "select pg_try_advisory_xact_lock(95542)"):
            {"site": site, "office": office, "shop": workshop, "shop2": workshop}[node](
                c
            )
            return True
        return False


def worker(node, stop):
    offline = False
    while not stop.is_set():
        try:
            tick(node)
            if offline:
                logging.getLogger(__name__).info("Связь с %s восстановлена", node)
            offline = False
        except OperationalError as e:
            if not offline:
                logging.getLogger(__name__).warning(
                    "Узел %s временно недоступен. %s", node, e
                )
            offline = True
        except Exception:
            logging.getLogger(__name__).exception("Обмен %s", node)
        stop.wait(0.65)
