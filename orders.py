import hashlib
import json
from decimal import Decimal, InvalidOperation

from psycopg.types.json import Jsonb

from storage import one, rows, val


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def money(value, price=False):
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("Укажите сумму числом") from None
    limit = Decimal("1e10" if price else "1e14")
    check(
        n.is_finite() and 0 < n < limit and n == n.quantize(Decimal(".01")),
        "Недопустимая сумма или точность",
    )
    return n


def valid_items(items, edit=False):
    check(
        isinstance(items, list) and 0 < len(items) <= 100, "Нужно от 1 до 100 позиций"
    )
    for item in items:
        check(
            isinstance(item, dict)
            and all(
                type(item.get(k)) is int and 0 < item[k] < 2**31
                for k in ("модель", "материал", "цвет", "количество")
            )
            and item["количество"] <= 1000,
            "Проверьте состав и количество",
        )
        for field in ("ширина", "глубина", "высота"):
            if field in item:
                check(
                    type(item[field]) is int and 100 <= item[field] <= 5000,
                    "Размеры задаются целыми числами от 100 до 5000 мм",
                )
        note = item.get("примечание")
        check(
            note is None
            or (isinstance(note, str) and len(note) <= 500 and chr(0) not in note),
            "Проверьте примечание",
        )
        if edit or "цена" in item:
            money(item.get("цена"), True)


def digest(batch, items):
    raw = json.dumps(
        [batch, items],
        ensure_ascii=False,
        default=str,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode()).digest()


def event(c, id, name, source="ЦО"):
    c.execute(
        "insert into журнал_событий(заказ,источник,событие,вид) select %s,%s,coalesce(max(событие),0)+1,%s from журнал_событий where заказ=%s and источник=%s",
        (id, source, name, id, source),
    )


def status(c, id, name, stamp=None):
    if stamp:
        cur = c.execute(
            """update состояние_заказа set сверка=%s where заказ=%s and состояние=%s and coalesce(сверка,'-infinity')<%s""",
            (stamp, id, name, stamp),
        )
        if cur.rowcount:
            c.execute(
                """update статусы с set сверка=%s from состояние_заказа т where с.заказ=%s and (с.заказ,с.поколение,с.версия)=(т.заказ,т.поколение,т.версия)""",
                (stamp, id),
            )
            return
    row = one(
        c,
        """insert into состояние_заказа(заказ,состояние,сверка) values(%s,%s,%s)
 on conflict (заказ) do update set состояние=excluded.состояние,версия=состояние_заказа.версия+1,
 расчет=now(),сверка=coalesce(excluded.сверка,состояние_заказа.сверка)
 where состояние_заказа.состояние<>excluded.состояние 
 returning *""",
        id,
        name,
        stamp,
    )
    if row:
        c.execute(
            """insert into статусы select заказ,поколение,версия,состояние,расчет,сверка,
 case when состояние='Ожидает аванса' then (
 select jsonb_build_object('аванс',с.сумма,'позиции',jsonb_agg(jsonb_build_object(
 'ширина',э.ширина,'высота',э.высота,'глубина',э.глубина,'примечание',э.примечание,'номер',э.номер,'артикул',э.артикул,'название',э.название,'материал_текст',э.материал_текст,'цвет_текст',э.цвет_текст,'количество',э.количество,'цена',п.цена) order by э.номер))
 from эталон э join позиции п using(заказ,номер) join счета с using(заказ)
 where э.заказ=т.заказ and с.вид='Аванс' group by с.сумма) end
 from состояние_заказа т where заказ=%s""",
            (id,),
        )


def option(c, item):
    return one(
        c,
        """select м.цена,м.ширина,м.глубина,м.высота from модели м join материалы_модели а on а.модель=м.код join цвета_модели ц on ц.модель=м.код
 where м.код=%s and а.материал=%s and ц.цвет=%s and м.доступна and а.доступна and ц.доступна for share""",
        item["модель"],
        item["материал"],
        item["цвет"],
    )


def add_lines(c, id, items, edit=False):
    valid_items(items, edit)
    for num, it in enumerate(items, 1):
        model = option(c, it)
        check(
            type(it["количество"]) is int and 1 <= it["количество"] <= 1000,
            "Недопустимое количество",
        )
        check(model, "Вариант недоступен")
        price = money(it["цена"], True) if edit else model["цена"]
        if not edit and "цена" in it:
            check(
                money(it["цена"], True) == price,
                "Цена изменилась. Обновите каталог и добавьте позицию заново.",
            )
        c.execute(
            "insert into позиции values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                id,
                num,
                it["модель"],
                it["материал"],
                it["цвет"],
                it["количество"],
                price,
                it.get("примечание"),
                *(it.get(k, model[k]) for k in ("ширина", "глубина", "высота")),
            ),
        )


def submit(c, id, client, items):
    c.execute("select pg_advisory_xact_lock(hashtext(%s))", (str(id),))
    valid_items(items)
    items = [
        {
            k: v
            for k, v in x.items()
            if k
            in (
                "модель",
                "материал",
                "цвет",
                "количество",
                "примечание",
                "цена",
                "ширина",
                "глубина",
                "высота",
            )
        }
        for x in items
    ]
    data = {"клиент": str(client), "позиции": items}
    prev = val(c, "select данные from отправки where заказ=%s", id)
    if prev:
        check(
            {
                k: v
                for k, v in prev.items()
                if k not in ("цены", "число", "редакция", "исходные")
            }
            == data,
            "Конфликт UUID заявки",
        )
        return
    c.execute("insert into заказы(заказ,клиент) values (%s,%s)", (id, client))
    check(
        val(c, "select версия from версия_витрины for share"),
        "Витрина ещё не загружена",
    )
    add_lines(c, id, items)
    data["исходные"] = snapshot(c, id)
    data["число"] = len(items)
    data["редакция"] = 1
    data["цены"] = [
        str(x["цена"])
        for x in rows(c, "select цена from позиции where заказ=%s order by номер", id)
    ]
    c.execute(
        "insert into журнал_событий(заказ,источник,событие,вид,время) select заказ,'Сайт',1,'Отправлен',создан from заказы where заказ=%s",
        (id,),
    )
    c.execute(
        "insert into отправки select %s,версия,%s,now() from версия_витрины",
        (id, Jsonb(data)),
    )


def accept(c, id, data, v, stamp):
    old = one(c, "select * from решения where заказ=%s", id)
    if old:
        if old["данные"] != data:
            c.execute(
                "insert into конфликты(заказ,данные) values (%s,%s)", (id, Jsonb(data))
            )
            return "Конфликт"
        return old["решение"]
    client = data["клиент"]
    if not val(c, "select 1 from клиенты where код=%s", client):
        return
    accepted = (
        0 < v <= val(c, "select версия from версия_витрины")
        and data["позиции"]
        and data.get("число", len(data["позиции"])) == len(data["позиции"])
        and data.get("редакция", 1) == 1
        and ("цены" not in data or len(data["цены"]) == len(data["позиции"]))
        and all(
            (model := option(c, i))
            and ("цены" not in data or Decimal(data["цены"][j]) == model["цена"])
            for j, i in enumerate(data["позиции"])
        )
    )
    decision = "Принят" if accepted else "Отказ"
    reason = None
    if not accepted:
        reason = "Неполная заявка или устаревшая версия витрины. Обновите каталог и отправьте заказ заново."
        for num, item in enumerate(data["позиции"], 1):
            candidate = option(c, item)
            if not candidate:
                reason = f"Позиция {num}. Модель или выбранное сочетание больше недоступны. Выберите другой вариант."
                break
            if (
                len(data.get("цены", [])) >= num
                and Decimal(data["цены"][num - 1]) != candidate["цена"]
            ):
                reason = f"Позиция {num}. Цена изменилась. Проверьте стоимость в обновлённом каталоге."
                break
    c.execute(
        "insert into решения values(%s,%s,%s,%s)", (id, decision, Jsonb(data), reason)
    )
    if accepted:
        c.execute(
            "insert into заказы(заказ,клиент,создан) values(%s,%s,%s)",
            (id, client, stamp),
        )
        add_lines(c, id, data["позиции"])
        c.execute(
            "insert into журнал_событий values(%s,'Сайт',1,'Отправлен',%s,null,null)",
            (id, stamp),
        )
        record_revision(c, id)
        status(c, id, "Согласование")
    return decision


def intake(c):
    for r in rows(
        c,
        "select о.* from отправки о left join решения р using(заказ) where р.заказ is null order by время",
    ):
        accept(c, r["заказ"], r["данные"], r["версия"], r["время"])


def lock(c, id):
    check(
        val(c, "select 1 from заказы where заказ=%s for update", id), "Заказ не найден"
    )
    return val(c, "select состояние from состояние_заказа where заказ=%s", id)


def edit_order(c, id, revision, items):
    check(lock(c, id) == "Согласование", "Редактирование завершено")
    check(
        val(c, "select редакция from заказы where заказ=%s", id) == revision,
        "Редакция устарела",
    )
    valid_items(items, True)
    c.execute("delete from позиции where заказ=%s", (id,))
    add_lines(c, id, items, True)
    event(c, id, "Состав изменён")
    c.execute("update заказы set редакция=редакция+1 where заказ=%s", (id,))
    record_revision(c, id)


def total(c, id):
    return val(c, "select sum(цена*количество) from позиции where заказ=%s", id)


def validate_revision(c, id):
    check(
        not val(c, "select 1 from отклонения_позиций where заказ=%s limit 1", id),
        "Позиции не совпадают с сохранённой редакцией",
    )


def approve(c, id, percent, revision, manager=1, shop=1):
    check(lock(c, id) == "Согласование", "Заказ уже обработан")
    validate_revision(c, id)
    check(
        type(shop) is int
        and shop in (1, 2)
        and val(c, "select действует from цеха where код=%s for share", shop),
        "Выберите действующий цех",
    )
    check(
        type(percent) is int and 30 <= percent <= 50, "Аванс должен быть от 30 до 50 %"
    )
    check(
        val(c, "select редакция from заказы where заказ=%s", id) == revision,
        "Редакция устарела",
    )
    for item in rows(c, "select * from позиции where заказ=%s", id):
        check(option(c, item), "Вариант снят с продажи")
    amount = total(c, id)
    check(
        amount
        and amount >= Decimal(".02")
        and amount * percent / 100 >= Decimal(".005")
        and amount < Decimal("1e14"),
        "Сумма вне диапазона расчёта",
    )
    check(
        type(manager) is int
        and val(
            c,
            "select 1 from сотрудники where табельный=%s and должность=1 for share",
            manager,
        ),
        "Выберите сотрудника отдела продаж",
    )
    c.execute(
        "update заказы set менеджер=%s,аванс=%s where заказ=%s", (manager, percent, id)
    )
    c.execute(
        "insert into согласования(заказ,редакция,способ,цех) values(%s,%s,'Подтверждение менеджера',%s)",
        (id, revision, shop),
    )
    c.execute(
        """insert into эталон select п.заказ,п.номер,м.код,м.артикул,м.название,п.ширина,п.глубина,п.высота,
 а.код,а.название,ц.код,ц.название,п.количество,п.примечание from позиции п join модели м on м.код=п.модель
 join материалы а on а.код=п.материал join цвета ц on ц.код=п.цвет where п.заказ=%s""",
        (id,),
    )
    c.execute(
        "insert into счета(заказ,вид,сумма) values(%s,'Аванс',round(%s,2))",
        (id, total(c, id) * percent / 100),
    )
    event(c, id, "Согласовано")
    status(c, id, "Ожидает аванса")


def issue(c, id):
    check(
        val(
            c,
            "select действует from цеха where код=(select цех from согласования where заказ=%s) for share",
            id,
        ),
        "Цех недоступен",
    )
    items = rows(c, "select * from эталон where заказ=%s order by номер", id)
    check(
        items
        and not val(
            c,
            """select 1 from (select * from п2 where заказ=%s) п
        full join (select заказ,номер,модель,материал,цвет,количество,примечание,ширина,глубина,высота from эталон where заказ=%s) э using(заказ,номер)
        where п is distinct from э limit 1""",
            id,
            id,
        ),
        "Неполный комплект",
    )
    batch = one(
        c,
        "select заказ,цех,редакция,%s::int as число from согласования where заказ=%s",
        len(items),
        id,
    )
    c.execute(
        "insert into выпуск values(%s,%s,%s,%s,%s)",
        (id, batch["цех"], batch["редакция"], len(items), digest(batch, items)),
    )
    c.execute(
        "insert into задания select заказ,номер,%s from эталон where заказ=%s",
        (batch["цех"], id),
    )
    c.execute(
        "insert into спецификации select э.*,%s from эталон э where заказ=%s",
        (batch["цех"], id),
    )
    status(c, id, "Задания выданы")


def pay(c, id, kind, amount, ref):
    amount = money(amount)
    check(
        isinstance(ref, str)
        and 0 < len(ref.strip()) <= 100
        and chr(0) not in ref
        and kind in ("Аванс", "Остаток"),
        "Проверьте вид счёта и номер операции",
    )
    ref = ref.strip()
    check(
        amount.is_finite()
        and amount > 0
        and amount == amount.quantize(Decimal(".01"))
        and ref.strip(),
        "Проверьте сумму и номер",
    )
    lock(c, id)
    c.execute("select pg_advisory_xact_lock(4291,hashtext(%s))", (ref,))
    old = one(c, "select * from платежи where операция=%s", ref)
    if old:
        check(
            str(old["заказ"]) == str(id)
            and old["вид"] == kind
            and old["сумма"] == amount,
            "Конфликт номера платежа",
        )
        return
    check(
        not val(c, "select 1 from возвраты where код=%s", ref),
        "Номер используется для возврата",
    )
    validate_revision(c, id)
    debt = val(c, "select долг from долги where заказ=%s and вид=%s", id, kind)
    check(debt and amount <= debt, "Сумма превышает долг или нет счёта")
    if kind == "Остаток":
        from sync import verified

        check(
            verified(c, id), "Итог выпуска не подтверждён. Проверьте журнал и комплект."
        )
    c.execute(
        "insert into платежи(операция,заказ,вид,сумма) values(%s,%s,%s,%s)",
        (ref, id, kind, amount),
    )
    event(c, id, "Платёж " + ref)
    if amount == debt:
        if kind == "Аванс":
            if not val(c, "select 1 from выпуск where заказ=%s", id):
                issue(c, id)
            elif val(c, "select 1 from счета where заказ=%s and вид='Остаток'", id):
                status(
                    c,
                    id,
                    "Изготовлен"
                    if val(c, "select 1 from долги where заказ=%s and долг>0", id)
                    else "Закрыт",
                )
        else:
            if not val(c, "select 1 from долги where заказ=%s and долг>0", id):
                status(c, id, "Закрыт")


def snapshot(c, id):
    return val(
        c,
        """select jsonb_agg(to_jsonb(x) order by x.номер) from (select п.*,м.название,м.артикул,а.название материал_текст,ц.название цвет_текст from позиции п join модели м on м.код=п.модель join материалы а on а.код=п.материал join цвета ц on ц.код=п.цвет where п.заказ=%s) x""",
        id,
    )


def record_revision(c, id):
    c.execute(
        "insert into редакции(заказ,редакция,состав) select заказ,редакция,%s from заказы where заказ=%s",
        (Jsonb(snapshot(c, id)), id),
    )
