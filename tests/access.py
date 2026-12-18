import http.cookiejar
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from guard import isolated

isolated()
port = os.environ["FORMA_PORTS"].split(",")[4]
url = f"http://127.0.0.1:{port}"
tests = []


def check(ok):
    if not ok:
        raise AssertionError("Проверка прав доступа не выполнена")


def save(title, msg):
    tests.append({"test": title, "status": "PASS", "actual": msg})
    print("PASS", title, "·", msg, flush=True)


def browser():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(path, payload=None, expected=200, cookie=None):
        headers = {"X-Forma": "local", "Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        request = urllib.request.Request(
            url + path,
            headers=headers,
            data=None if payload is None else json.dumps(payload).encode(),
        )
        try:
            r = opener.open(request, timeout=20)
        except urllib.error.HTTPError as error:
            r = error
        with r:
            if r.status != expected:
                raise AssertionError((path, expected, r.status, r.read()[:180]))
            return (
                json.load(r)
                if r.headers.get_content_type() == "application/json"
                else None
            )

    return call, jar


def account(name, password):
    call, _ = browser()
    call("/auth/login", {"login": name, "password": password})
    return call


def wait(fn):
    for _ in range(90):
        if fn():
            return
        time.sleep(0.2)
    raise TimeoutError("Не получены данные")


def run():
    guest, _ = browser()
    for path in [
        "/demo",
        "/ops/nodes",
        "/ops/tests",
        "/ops/result",
        "/api/admin",
        "/api/client",
    ]:
        guest(path, expected=401)
    guest("/ops/tests", {}, 401)
    guest("/api/manager/approve", {}, 401)
    guest("/auth/login", {"login": "admin", "password": "invalid"}, 401)
    save(
        "35. Гость",
        "Закрыты рабочие данные, панель, выгрузка и запуск тестов. Неверный пароль отклонён.",
    )
    client, jar = browser()
    b = {
        "login": "access@example.test",
        "password": "Test-2121",
        "name": "Тест доступа",
        "phone": "0000000000",
    }
    client("/auth/register", dict(b, role="admin"), 422)
    check(client("/auth/register", b)["role"] == "client")
    guest("/auth/register", b, 409)
    check(not client("/api/client")["orders"])
    client("/api/client?client=" + str(uuid.UUID(int=1)), expected=403)
    client("/api/client?id=" + str(uuid.UUID(int=101)), expected=404)
    client("/api/client/order", {"client": str(uuid.UUID(int=1))}, 403)
    save(
        "36. Покупатель",
        "Регистрация без выбора роли. Повтор почты, доступ к чужому заказу и подмена клиента отклонены.",
    )
    manager = account("manager", "Order-2026")
    finance = account("finance", "Pay-2026")
    m1 = account("master1", "Shop1-2026")
    m2 = account("master2", "Shop2-2026")
    admin = account("admin", "Forma-2026")
    for actor in (manager, finance, m1, m2, client):
        actor("/admin", expected=403)
        actor("/demo", expected=403)
        actor("/ops/tests", {}, 403)
        actor("/ops/tick/site", {}, 403)
        actor("/ops/result", expected=403)
        actor("/api/admin/update", {}, 403)
    client("/api/manager/approve", {}, 403)
    manager("/api/finance/pay", {}, 403)
    finance("/api/manager/edit", {}, 403)
    admin("/api/shop/stage", {}, 403)
    admin("/demo")
    d = admin("/ops/nodes")
    check(len(d["matrix"]) == 8 and len(d["copies"]) == 8)
    save(
        "37. Сотрудники",
        "Пять неадминистративных аккаунтов не получили доступ к панели и управлению узлами. Действия бухгалтера и менеджера разделены.",
    )
    order = str(uuid.uuid4())
    item = {
        "модель": 1,
        "материал": 1,
        "цвет": 2,
        "количество": 1,
        "ширина": 1520,
        "высота": 751,
        "глубина": 820,
        "примечание": "Без острых углов",
    }
    client("/api/client/order", {"id": order, "items": [dict(item, ширина=0)]}, 422)
    client("/api/client/order", {"id": order, "items": [item]})
    wait(lambda: any(x["заказ"] == order for x in manager("/api/manager")["orders"]))
    payload = {"id": order, "revision": 1}
    manager("/api/manager/clarify", dict(payload, reason="Проверить размеры"))
    manager("/api/manager/approve", dict(payload, shop=2, percent=40), 422)
    manager("/api/manager/resume", payload)
    manager(
        "/api/manager/edit", dict(payload, items=[dict(item, ширина=1540, цена=30000)])
    )
    confirmation = {"id": order, "revision": 2, "shop": 2, "percent": 40}
    manager("/api/manager/approve", dict(confirmation, manager=1), 403)
    manager("/api/manager/approve", confirmation, 422)
    manager("/api/manager/offer", confirmation)
    wait(
        lambda: (
            client("/api/client?id=" + order)["selected"]["состояние"]
            == "На согласовании у покупателя"
        )
    )
    q = client("/api/client?id=" + order)["messages"][0]
    client("/api/client/reply", dict(id=order, key=q["код"], yes=True))
    wait(
        lambda: (
            manager("/api/manager?id=" + order)["selected"]["состояние"]
            == "Согласование"
        )
    )
    manager("/api/manager/approve", confirmation)
    check(manager("/api/manager?id=" + order)["selected"]["менеджер"] == 4)
    check(not any(x["заказ"] == order for x in m2("/api/shop2")["orders"]))
    finance(
        "/api/finance/pay",
        {"id": order, "kind": "Аванс", "amount": 12000, "ref": "ACCESS-" + order},
    )
    wait(lambda: any(x["заказ"] == order for x in m2("/api/shop2")["orders"]))
    d = m2("/api/shop2?id=" + order)
    check(
        d["can_accept"]
        and d["lines"][0]["ширина"] == 1540
        and d["lines"][0]["цвет"] == 2
    )
    save(
        "38. Размеры и согласование",
        "Менеджер изменил ширину с 1520 на 1540 мм. В цех 2 поступили согласованные размеры и цвет после оплаты аванса.",
    )
    m1("/api/shop2", expected=403)
    m1("/api/shop?id=" + order, expected=404)
    m1("/api/shop/accept", {"id": order}, 422)
    stage = {"id": order, "num": 1, "attempt": 1, "step": "Начато"}
    m2("/api/shop2/stage", stage, 422)
    m2("/api/shop2/accept", {"id": order})
    m2("/api/shop2/accept", {"id": order}, 422)
    for step in ("Начато", "Готово", "Передано"):
        m2("/api/shop2/stage", dict(stage, step=step))
    wait(
        lambda: (
            client("/api/client?id=" + order)["selected"]["состояние"] == "Изготовлен"
        )
    )
    finance(
        "/api/finance/pay",
        {"id": order, "kind": "Остаток", "amount": 18000, "ref": "END-" + order},
    )
    wait(lambda: client("/api/client?id=" + order)["selected"]["состояние"] == "Закрыт")
    d = client("/api/client?id=" + order)
    check(d["original"][0]["ширина"] == 1520 and d["lines"][0]["ширина"] == 1540)
    save(
        "39. Приёмка",
        "Чужой цех, запуск до приёмки и повторная приёмка заблокированы. После передачи и оплаты заказ закрыт на сайте.",
    )
    token = next(iter(jar)).value
    client("/auth/logout", {})
    guest("/auth/me", expected=401, cookie="forma=" + token)
    reopened = account(b["login"], b["password"])
    check(reopened("/api/client?id=" + order)["selected"]["состояние"] == "Закрыт")
    save(
        "40. Сеанс",
        "После выхода старый сеанс недействителен. Повторный вход сохранил доступ к своему заказу.",
    )
    client = reopened
    customer = lambda: client("/api/client?id=" + order)
    office = lambda: manager("/api/manager?id=" + order)
    profile = dict(
        name="Новый покупатель",
        phone="+7 999 111 22 33",
        email="renamed@example.test",
        password="Profile-2026",
        current=b["password"],
    )
    client("/auth/profile", dict(profile, current="wrong"), 422)
    client("/auth/profile", profile)
    guest("/auth/login", dict(login=b["login"], password=b["password"]), 401)
    client = account(profile["email"], profile["password"])
    wait(lambda: office()["contact"]["почта"] == profile["email"])
    check(customer()["selected"]["имя"] == profile["name"])
    save(
        "41. Профиль",
        "Изменены логин, пароль и контакты. История доступна. Офис получил новый адрес.",
    )
    source = "END-" + order
    debit = dict(
        id=order,
        source=source,
        ref="REF-" + order,
        reason="Исправление суммы",
        amount=1300,
    )
    finance("/api/finance/refund", debit)
    finance("/api/finance/refund", dict(debit, ref="OVER-" + order, amount=17000), 422)
    wait(
        lambda: (
            customer()["selected"]["состояние"] == "Изготовлен"
            and customer()["debts"][-1]["долг"] == 1300
        )
    )
    finance(
        "/api/finance/pay",
        dict(id=order, kind="Остаток", ref="FIX-" + order, amount=1300),
    )
    wait(lambda: customer()["selected"]["состояние"] == "Закрыт")
    check(len(finance("/api/finance?id=" + order)["refunds"]) == 1)
    save(
        "42. Корректировка",
        "Возврат 1300 ₽ снова открыл долг. Лишний возврат отклонён. После доплаты заказ снова закрыт.",
    )
    order = str(uuid.uuid4())
    client("/api/client/order", dict(id=order, items=[dict(item, количество=2)]))
    wait(lambda: any(x["заказ"] == order for x in manager("/api/manager")["orders"]))
    payload = dict(id=order, revision=1)
    manager("/api/manager/clarify", dict(payload, reason="Уточните материал"))
    wait(lambda: customer()["selected"]["состояние"] == "На уточнении")
    answer = dict(id=order, key=customer()["messages"][0]["код"], reason="Массив дуба")
    client("/api/client/reply", answer)
    client("/api/client/reply", answer, 422)
    wait(lambda: office()["messages"][0]["ответ"] == answer["reason"])
    manager("/api/manager/resume", payload)
    manager(
        "/api/manager/edit", dict(payload, items=[dict(item, цена=25000, количество=2)])
    )
    terms = dict(id=order, revision=2, shop=1, percent=35)
    manager("/api/manager/offer", terms)
    wait(lambda: customer()["selected"]["состояние"] == "На согласовании у покупателя")
    client(
        "/api/client/reply",
        dict(id=order, key=customer()["messages"][0]["код"], yes=True),
    )
    wait(lambda: office()["selected"]["состояние"] == "Согласование")
    manager("/api/manager/approve", dict(terms, percent=40), 422)
    manager("/api/manager/approve", terms)
    check(len(office()["revisions"]) == 2 and office()["debts"][0]["сумма"] == 17500)
    save(
        "43. Переписка",
        "Ответ доставлен в ЦО один раз. Подмена принятого аванса 35 % на 40 % отклонена.",
    )
    move = dict(id=order, shop=2, reason="Загрузка цеха 1")
    manager("/api/manager/reroute", move)
    finance(
        "/api/finance/pay",
        dict(id=order, kind="Аванс", amount=8000, ref="PART-" + order),
    )
    wait(lambda: customer()["debts"] and customer()["debts"][0]["долг"] == 9500)
    check("paid" not in customer() and "refunds" not in customer())
    finance(
        "/api/finance/pay",
        dict(id=order, kind="Аванс", amount=9500, ref="PART2-" + order),
    )
    manager("/api/manager/reroute", dict(move, shop=1), 422)
    shop = lambda: m2("/api/shop2?id=" + order)
    wait(
        lambda: (
            any(x["заказ"] == order for x in m2("/api/shop2")["orders"])
            and shop()["review"].get("код")
        )
    )
    check("contact" not in shop() and shop()["selected"]["редакция"] == 2)
    m1("/api/shop?id=" + order, expected=404)
    save(
        "44. Переназначение",
        "До выпуска цех 1 заменён на цех 2. Сайт показал долг 9500 ₽. После выдачи заданий перенос заблокирован.",
    )
    m2("/api/shop2/refuse", dict(id=order, reason="Нет заготовок"))
    m2("/api/shop2/accept", dict(id=order), 422)
    wait(lambda: office()["selected"]["состояние"] == "Отклонён цехом")
    manager("/api/manager/retry", dict(id=order, reason="Заготовки поступили"))
    wait(lambda: shop()["can_accept"])
    m2("/api/shop2/accept", dict(id=order, individual=True))
    check(len(shop()["units"]) == 2)
    save(
        "45. Повторная приёмка",
        "Причина отказа доставлена в ЦО. После решения менеджера один выпуск принят поштучно.",
    )

    def perform(unit, step, attempt=1, expected=200, reason=""):
        m2(
            "/api/shop2/stage",
            dict(id=order, num=1, attempt=attempt, unit=unit, step=step, reason=reason),
            expected,
        )

    perform(1, "Начато")
    perform(1, "Пауза", expected=422)
    perform(1, "Пауза", reason="Замена инструмента")
    wait(lambda: office()["selected"]["состояние"] == "Приостановлен")
    for step in ("Начато", "Готово", "Передано"):
        perform(2, step)
    perform(1, "Продолжено")
    perform(1, "Готово")
    perform(1, "Повреждено", reason="Трещина столешницы")
    check(
        shop()["units"][1]["вид"] == "Передано" and shop()["units"][0]["попытка"] == 2
    )
    wait(lambda: office()["selected"]["состояние"] == "В работе")
    check(len(office()["debts"]) == 1)
    for step in ("Начато", "Готово", "Передано"):
        perform(1, step, 2)
    wait(lambda: office()["selected"]["состояние"] == "Изготовлен")
    check(len(office()["debts"]) == 2 and len(shop()["attempts"]) == 3)
    save(
        "46. Поштучное производство",
        "Пауза и брак первой единицы не изменили вторую. До передачи обеих единиц счёт на остаток отсутствовал.",
    )
    client("/staff/accounts", expected=403)
    admin(
        "/api/admin/employee",
        dict(
            name="Новый сотрудник",
            job=1,
            department=1,
            card=dict(birth="1998-01-03", address="Томск", phone="7777777"),
        ),
    )
    emp = admin("/api/admin")["staff"][-1]
    check(emp["адрес"] == "Томск")
    actor = dict(
        node="office",
        login="of.test",
        password="Forma-2088",
        role="manager",
        employee=emp["табельный"],
    )
    admin("/staff/accounts", dict(actor, create=True))
    created = account(actor["login"], actor["password"])
    created("/api/manager")
    admin("/staff/accounts", dict(actor, role="finance", active=False))
    created("/auth/me", expected=401)
    guest("/auth/login", dict(login=actor["login"], password=actor["password"]), 401)
    admin("/staff/accounts", dict(actor, role="finance", active=True))
    updated = account(actor["login"], actor["password"])
    updated("/api/manager", expected=403)
    updated("/api/finance")
    save(
        "47. Персонал",
        "Проверены личная карточка, выдача доступа, смена роли, блокировка, завершение сеанса и повторный вход.",
    )
    admin("/api/admin/reference", dict(table="цвета", name="Песочный"))
    color = admin("/api/admin")["цвета"][-1]["код"]
    model = admin("/api/admin")["models"][0]
    copy = dict(
        model,
        артикул="ТЕСТ-6",
        название="Стол песочный",
        цвета=[color],
        материалы=[1],
        цена=27000,
    )
    copy.pop("код")
    code = admin("/api/admin/model", dict(model=copy))["code"]
    admin(
        "/api/admin/reference",
        dict(table="цвета", code=color, name="Песочный", archive=True),
        422,
    )
    admin(
        "/api/admin/prices",
        dict(
            changes=[
                dict(code=code, before=27000, price=28000, was=True, active=True),
                dict(code=1, before=1, was=True, price=42, active=True),
            ]
        ),
        422,
    )
    check(admin("/api/admin")["models"][-1]["цена"] == 27000)
    admin("/api/admin/publish", {})
    wait(
        lambda: any(
            m["код"] == code and m["цвета"] == [color] for m in customer()["models"]
        )
    )
    admin(
        "/api/admin/prices",
        dict(
            changes=[
                dict(
                    code=1,
                    before=model["цена"],
                    price=model["цена"],
                    was=True,
                    active=False,
                )
            ]
        ),
    )
    admin("/api/admin/publish", {})
    wait(lambda: not any(m["код"] == 1 for m in customer()["models"]))
    initial = customer()["original"][0]
    check(
        initial["название"] == model["название"]
        and initial["материал_текст"] == "Дуб"
        and initial["примечание"] == item["примечание"]
    )
    wait(lambda: all(x["same"] for x in admin("/ops/nodes")["copies"]))
    wait(lambda: admin("/ops/nodes")["applied"])
    save(
        "48. Публикация и архив",
        "Новые цвет и модель доставлены. Ошибка второй цены отменила весь пакет. Исходная заявка сохранила название, материал и комментарий снятой модели.",
    )
    stale = next(m for m in admin("/api/admin")["models"] if m["код"] == 5)
    admin(
        "/api/admin/prices",
        dict(
            changes=[
                dict(code=5, before=stale["цена"], price=18321, was=True, active=True)
            ]
        ),
    )
    admin("/api/admin/model", dict(model=stale, expected=stale["etag"]), 422)
    fresh = next(m for m in admin("/api/admin")["models"] if m["код"] == 5)
    check(fresh["цена"] == 18321)
    admin(
        "/api/admin/model",
        dict(model=dict(fresh, описание="Новая отделка"), expected=fresh["etag"]),
    )
    save(
        "49. Параллельная работа",
        "Старая карточка отклонена. После обновления списка изменение описания сохранило новую цену.",
    )

    def new():
        nonlocal order
        order = str(uuid.uuid4())
        client("/api/client/order", dict(id=order, items=[dict(item, модель=4)]))
        wait(
            lambda: any(x["заказ"] == order for x in manager("/api/manager")["orders"])
        )
        return dict(id=order, revision=1, shop=1, percent=30)

    terms = new()
    manager("/api/manager/approve", dict(terms, percent=29), 422)
    manager("/api/manager/approve", dict(terms, percent=51), 422)
    manager("/api/manager/approve", terms)
    check(office()["debts"][0]["сумма"] == 6600)
    save(
        "50. Границы аванса",
        "Исходный заказ согласован с авансом 30 %. Значения 29 и 51 % отклонены.",
    )
    terms = new()
    manager("/api/manager/offer", terms)
    wait(lambda: customer()["selected"]["состояние"] == "На согласовании у покупателя")
    first = customer()["messages"][0]["код"]
    manager(
        "/api/manager/withdraw", dict(id=order, key=first, reason="Исправить габариты")
    )
    wait(lambda: customer()["selected"]["состояние"] == "Согласование")
    client("/api/client/reply", dict(id=order, key=first, yes=True), 422)
    manager("/api/manager/approve", terms, 422)
    manager("/api/manager/offer", terms)
    wait(lambda: customer()["selected"]["состояние"] == "На согласовании у покупателя")
    second = customer()["messages"][0]["код"]
    manager(
        "/api/manager/withdraw", dict(id=order, key=first, reason="Старое окно"), 422
    )
    client(
        "/api/client/reply",
        dict(id=order, key=second, yes=False, reason="Требуется другой размер"),
    )
    wait(lambda: office()["selected"]["состояние"] == "Согласование")
    manager("/api/manager/approve", terms, 422)
    manager("/api/manager/cancel", terms)
    wait(lambda: customer()["selected"]["состояние"] == "Отменён")
    manager("/api/manager/approve", terms, 422)
    check(not office()["debts"] and not office()["selected"]["цех"])
    save(
        "51. Отзыв и отказ",
        "Старый ответ и отзыв новой оферты старым ключом запрещены. После отказа покупателя заказ отменён без счёта и выпуска.",
    )
    terms = new()
    material = next(x for x in admin("/api/admin")["материалы"] if x["код"] == 1)
    change = dict(
        table="материалы",
        code=1,
        type=material["тип"],
        name="Сосна",
        expected=material["etag"],
    )
    admin("/api/admin/reference", change)
    admin("/api/admin/reference", dict(change, name="Липа"), 422)
    manager("/api/manager/approve", terms, 422)
    check(
        office()["original"][0]["материал_текст"] == "Дуб"
        and office()["changed_since_order"]
    )
    manager("/api/manager/offer", terms)
    wait(lambda: customer()["selected"]["состояние"] == "На согласовании у покупателя")
    offer = customer()["messages"][0]
    check(offer["данные"]["позиции"][0]["материал_текст"] == "Сосна")
    client("/api/client/reply", dict(id=order, key=offer["код"], yes=True))
    wait(lambda: office()["selected"]["состояние"] == "Согласование")
    manager("/api/manager/approve", terms)
    wait(lambda: customer()["selected"]["состояние"] == "Ожидает аванса")
    check(
        customer()["lines"][0]["материал_текст"] == "Сосна"
        and customer()["original"][0]["материал_текст"] == "Дуб"
    )
    save(
        "52. Изменение справочника",
        "После замены дуба на сосну согласование потребовало ответа клиента. Исходная и принятая версии различаются.",
    )
    admin(
        "/api/admin/reference",
        dict(table="материалы", code=1, type=material["тип"], name="Дуб"),
    )
    admin("/api/admin/workshop", dict(code=1, name="Основной цех", active=False))
    admin("/api/admin/workshop", dict(code=2, name="Второй цех", active=False), 422)
    payment = dict(id=order, ref="DISABLED-" + order, kind="Аванс", amount=6600)
    finance("/api/finance/pay", payment, 422)
    check(
        not finance("/api/finance?id=" + order)["paid"]
        and office()["debts"][0]["долг"] == 6600
    )
    manager("/api/manager/reroute", dict(id=order, shop=2, reason="Цех закрыт"))
    finance("/api/finance/pay", payment)
    wait(lambda: any(x["заказ"] == order for x in m2("/api/shop2")["orders"]))
    m1("/api/shop?id=" + order, expected=404)
    check(shop()["lines"][0]["материал_текст"] == "Сосна")
    admin("/api/admin/workshop", dict(code=1, name="Основной цех", active=True))
    save(
        "53. Недоступное назначение",
        "При закрытии цеха платёж и выпуск откатились вместе. Повтор после переноса создал задание только во втором цехе с принятым материалом.",
    )
    refund = dict(
        id=order,
        ref="BACK-" + order,
        source=payment["ref"],
        amount=1000,
        reason="Частичный возврат",
    )
    finance("/api/finance/refund", refund)
    finance("/api/finance/refund", refund, 409)
    finance("/api/finance/pay", dict(payment, ref=refund["ref"], amount=1000), 422)
    finance("/api/finance/pay", dict(payment, ref="REPEAT-" + order, amount=1000))
    check(
        len(finance("/api/finance?id=" + order)["refunds"]) == 1
        and office()["debts"][0]["долг"] == 0
        and len(shop()["lines"]) == 1
    )
    manager_view = office()
    finance_view = finance("/api/finance?id=" + order)
    check("refunds" not in manager_view and "paid" not in manager_view)
    check(
        manager_view["debts"] == finance_view["debts"]
        and len(finance_view["paid"]) == 2
    )
    for code in (payment["ref"], refund["ref"], "REPEAT-" + order):
        check(code not in json.dumps(manager_view) and code in json.dumps(finance_view))
    wait(lambda: all(x["same"] for x in admin("/ops/nodes")["copies"]))
    save(
        "54. Возврат после выпуска",
        "Дублирование возврата и повтор его номера в платеже заблокированы. Доплата не создала второй выпуск.",
    )
    Path("evidence/access.json").write_text(
        json.dumps({"tests": tests, "order": order}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


server = subprocess.Popen(
    [
        sys.executable,
        "-m",
        "uvicorn",
        "app:app",
        "--host",
        "127.0.0.1",
        "--port",
        port,
        "--log-level",
        "warning",
    ]
)
try:
    for _ in range(60):
        try:
            urllib.request.urlopen(url, timeout=1).close()
            break
        except OSError:
            time.sleep(0.2)
    run()
finally:
    server.terminate()
    server.wait(timeout=20)
