from psycopg.types.json import Jsonb
import orders
import sync
from orders import check, event, lock, status, money
from storage import rows, one, val, SHOPS


def reason(b):
    note = b.get("reason", "").strip()
    check(
        2 <= len(note) <= 500 and chr(0) not in note,
        "Укажите причину от 2 до 500 символов",
    )
    return note


def dialog(c, id):
    return rows(
        c,
        """select а.*,о.ответ,о.принято,о.создано время_ответа from обращения а left join отклики о using(код) where а.заказ=%s order by а.создано desc""",
        id,
    )


def proposal(c, id, b):
    c.execute("select pg_advisory_xact_lock(896610)")
    state = lock(c, id)
    rev = val(c, "select редакция from заказы where заказ=%s", id)
    check(state == "Согласование" and rev == b["revision"], "Обновите редакцию")
    check(type(b["percent"]) is int and 30 <= b["percent"] <= 50, "Аванс от 30 до 50 %")
    check(
        val(c, "select действует from цеха where код=%s", b["shop"]), "Цех недоступен"
    )
    contents = orders.snapshot(c, id)
    return dict(позиции=contents, аванс=b["percent"], цех=b["shop"])


def ask(c, id, b, kind):
    if kind == "Условия":
        body = proposal(c, id, b)
        text = "Подтвердите состав, цены и аванс"
    else:
        body = {}
        text = reason(b)
    c.execute(
        "insert into обращения(заказ,редакция,вид,текст,данные) values(%s,%s,%s,%s,%s)",
        (id, b["revision"], kind, text, Jsonb(body)),
    )
    if kind == "Условия":
        status(c, id, "На согласовании у покупателя")
        event(c, id, "Условия переданы покупателю")
    else:
        event(c, id, "Вопрос · " + text)


def feedback(c, id, b):
    check(
        val(
            c,
            "select 1 from заказы where заказ=%s and клиент=%s for update",
            id,
            b["client"],
        ),
        "Заказ недоступен",
    )
    asks = dialog(c, id)
    check(
        asks and str(asks[0]["код"]) == b["key"] and asks[0]["ответ"] is None,
        "Вопрос уже закрыт",
    )
    check(not asks[0]["данные"].get("отзыв"), "Предложение отозвано")
    question = asks[0]["вид"] == "Вопрос"
    expected = "На уточнении" if question else "На согласовании у покупателя"
    check(
        val(c, "select состояние from полученное_состояние where заказ=%s", id)
        == expected,
        "Обновите карточку",
    )
    yes = not question and b.get("yes") is True
    c.execute(
        "insert into отклики values(%s,%s,%s,%s)",
        (b["key"], b["client"], "Подтверждаю" if yes else reason(b), yes),
    )


def apply_answers(c):
    for x in rows(
        c,
        """select з.заказ,а.вид,о.ответ,о.принято from заказы з join состояние_заказа с using(заказ)
    join lateral(select * from обращения where заказ=з.заказ order by создано desc limit 1) а on true join отклики о on о.код=а.код and о.клиент=з.клиент
    where с.состояние='На согласовании у покупателя' and а.вид='Условия' order by з.заказ""",
    ):
        if lock(c, x["заказ"]) == "На согласовании у покупателя":
            event(c, x["заказ"], "Ответ покупателя · " + x["ответ"])
            status(c, x["заказ"], "Согласование")


def withdraw(c, id, b):
    check(lock(c, id) == "На согласовании у покупателя", "Заказ уже обработан")
    m = dialog(c, id)[0]
    check(
        str(m["код"]) == b["key"] and m["вид"] == "Условия" and m["ответ"] is None,
        "Обновите карточку заказа",
    )
    text = "Условия отозваны · " + reason(b)
    c.execute(
        "insert into обращения(заказ,редакция,вид,текст,данные) values(%s,%s,'Условия',%s,%s)",
        (id, m["редакция"], text, Jsonb({"отзыв": str(m["код"])})),
    )
    event(c, id, text)
    status(c, id, "Согласование")


def approve_check(c, id, b):
    details = proposal(c, id, b)
    messages = dialog(c, id)
    initial = val(c, "select данные->'исходные' from отправки where заказ=%s", id)
    if (
        initial != details["позиции"]
        or b["revision"] > 1
        or any(m["вид"] == "Условия" for m in messages)
    ):
        check(
            messages
            and messages[0]["вид"] == "Условия"
            and messages[0]["принято"]
            and messages[0]["редакция"] == b["revision"]
            and messages[0]["данные"] == details,
            "Отправьте текущие условия покупателю и дождитесь подтверждения",
        )


def reroute(c, id, b):
    check(
        lock(c, id) == "Ожидает аванса"
        and not val(c, "select 1 from выпуск where заказ=%s", id),
        "Переназначение возможно только до выдачи заданий",
    )
    shop = b["shop"]
    check(
        shop in SHOPS
        and val(c, "select действует from цеха where код=%s for share", shop),
        "Цех недоступен",
    )
    old = val(c, "select цех from согласования where заказ=%s", id)
    check(old != shop, "Выберите другой цех")
    c.execute("update согласования set цех=%s where заказ=%s", (shop, id))
    event(c, id, f"Цех {old} → {shop} · " + reason(b))


def retry(c, id, b):
    check(lock(c, id) == "Отклонён цехом", "Приёмка не отклонена")
    note = reason(b)
    c.execute(
        "insert into запрос_сверки(заказ,цех,начало,причина) select заказ,цех,1,%s from выпуск where заказ=%s",
        ("Повторная приёмка · " + note, id),
    )
    status(c, id, "Задания выданы")
    event(c, id, "Повторная приёмка · " + note)


def refund(c, id, b):
    state = lock(c, id)
    amount = money(b["amount"])
    ref = b["ref"].strip()
    note = reason(b)
    c.execute("select pg_advisory_xact_lock(4291,hashtext(%s))", (ref,))
    check(
        0 < len(ref) <= 100
        and not val(c, "select 1 from платежи where операция=%s", ref),
        "Проверьте номер возврата",
    )
    payment = one(
        c,
        "select вид,сумма-coalesce((select sum(сумма) from возвраты where операция=п.операция),0) доступно from платежи п where заказ=%s and операция=%s",
        id,
        b["source"],
    )
    check(
        payment and amount <= payment["доступно"], "Превышена сумма исходной операции"
    )
    c.execute(
        "insert into возвраты(код,операция,сумма,основание) values(%s,%s,%s,%s)",
        (ref, b["source"], amount, note),
    )
    event(c, id, "Возврат " + ref + " · " + note)
    if state == "Закрыт":
        status(c, id, "Изготовлен")


def enrich(c, d, role, id):
    if role == "admin":
        return
    if role in SHOPS.values():
        review = sync.review_state(c, id)
        d["review"] = review
        if (review.get("решение") or "").startswith("Отказ"):
            d["can_accept"] = False
            d["selected"]["состояние"] = "Отклонён цехом"
        d["units"] = rows(
            c,
            """select distinct on(номер,единица) э.номер,э.единица,э.попытка,э.вид,э.пояснение,п.основание from этапы э join попытки п using(заказ,номер,попытка,единица) where э.заказ=%s order by номер,единица,событие desc""",
            id,
        )
        d["attempts"] = rows(
            c, "select * from попытки where заказ=%s order by номер,единица,попытка", id
        )
        return
    d["messages"] = dialog(c, id)
    d["history"] = rows(
        c,
        "select состояние,расчет,версия from статусы where заказ=%s order by поколение desc,версия desc",
        id,
    )
    archive = val(c, "select данные->'исходные' from отправки where заказ=%s", id)
    if role == "manager":
        d["original"] = archive
        d["changed_since_order"] = (
            archive != orders.snapshot(c, id) and not d["selected"]["аванс"]
        )
    if role == "client":
        if archive:
            if d.get("advance"):
                d["original"] = archive
            else:
                d["lines"] = archive
        d["debts"] = (
            val(
                c,
                "select итоги from статусы where заказ=%s order by поколение desc,версия desc limit 1",
                id,
            )
            or []
        )
    else:
        d["contact"] = one(
            c,
            "select к.почта,к.телефон from заказы з join клиенты к on к.код=з.клиент where заказ=%s",
            id,
        )
        d["revisions"] = rows(
            c, "select * from редакции where заказ=%s order by редакция desc", id
        )
        if d["selected"]["аванс"]:
            d["lines"] = rows(
                c,
                "select э.*,п.цена from эталон э join позиции п using(заказ,номер) where э.заказ=%s order by э.номер",
                id,
            )
        if role == "finance":
            d["refunds"] = rows(
                c,
                "select в.* from возвраты в join платежи п using(операция) where п.заказ=%s order by время",
                id,
            )
            d["invoices"] = rows(
                c, "select * from счета where заказ=%s order by выставлен", id
            )


def overview(c, d, role):
    if role == "manager":
        d["loads"] = rows(
            c,
            "select ц.код,ц.название,ц.действует,count(в.заказ) filter (where и.решение is distinct from 'Изготовлен') активных,coalesce(sum(в.число) filter (where и.решение is distinct from 'Изготовлен'),0) позиций from цеха ц left join выпуск в on в.цех=ц.код left join итог_выпуска и using(заказ) group by ц.код order by ц.код",
        )
    if role == "finance":
        d["unpaid"] = rows(
            c,
            "select д.*,к.имя from долги д join заказы з using(заказ) join клиенты к on к.код=з.клиент where долг>0 order by з.создан desc",
        )
    if role == "admin":
        d["conflicts"] = rows(
            c,
            "select заказ,время,решено,данные from конфликты order by время desc limit 100",
        )
