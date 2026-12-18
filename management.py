import hashlib
import json
import base64
import re
from decimal import Decimal
import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
import auth
from storage import NODES, connect, rows, one, val
from orders import money, check

router = APIRouter()
refs = {
    "категории": None,
    "цвета": None,
    "материалы": "тип",
    "типы_материалов": None,
    "подразделения": None,
    "должности": None,
}
fields = "артикул название категория описание ширина глубина высота масса гарантия цена доступна".split()
prefixes = {"shop": "m1.", "shop2": "m2.", "office": "of."}


def title(s):
    check(
        isinstance(s, str) and 1 <= len(s.strip()) <= 150 and chr(0) not in s,
        "Введите корректное название",
    )
    return s.strip()


def nextcode(c, t, col="код"):
    return val(c, f"select coalesce(max({col}),0)+1 from {t}")


def models(c):
    return rows(
        c,
        """select м.*,coalesce((select jsonb_agg(to_jsonb(f) order by f.номер) from фотографии f where f.модель=м.код),'[]') photos,array(select материал from материалы_модели where модель=м.код and доступна order by 1) as материалы,
 array(select цвет from цвета_модели where модель=м.код and доступна order by 1) as цвета from модели м order by код""",
    )


def version(row):
    return hashlib.sha256(
        json.dumps(row, ensure_ascii=False, sort_keys=True, default=str).encode()
    ).hexdigest()


def validate_change(c, b, action):
    code = b["model"].get("код") if action == "model" else b.get("code")
    if not code or action not in ("model", "reference", "workshop", "employee"):
        return
    if action == "model":
        old = next((x for x in models(c) if x["код"] == code), None)
    elif action == "employee":
        old = one(
            c,
            "select * from сотрудники left join личные_карточки using(табельный) where табельный=%s",
            code,
        )
    else:
        t = "цеха" if action == "workshop" else b["table"]
        check(t in (*refs, "цеха"), "Неверная таблица")
        old = one(c, f"select * from {t} where код=%s", code)
    check(old, "Запись отсутствует")
    if action == "model" or "expected" in b:
        check(
            b.get("expected") == version(old),
            "Запись уже изменена. Закройте форму, обновите список и повторите правку.",
        )


def edit_ref(c, b):
    t = b["table"]
    check(t in refs, "Справочник недоступен")
    name = title(b["name"])
    code = b.get("code") or nextcode(c, t)
    if t == "материалы":
        c.execute(
            "insert into материалы(код,тип,название) values(%s,%s,%s) on conflict(код) do update set тип=excluded.тип,название=excluded.название",
            (code, b["type"], name),
        )
    else:
        c.execute(
            f"insert into {t}(код,название) values(%s,%s) on conflict(код) do update set название=excluded.название",
            (code, name),
        )
    if t not in ("подразделения", "должности"):
        c.execute(
            f"update {t} set архив=%s where код=%s", (b.get("archive", False), code)
        )
    valid_categories(c)


def valid_categories(c):
    check(
        not val(
            c,
            """select 1 from модели м join категории к on м.категория=к.код where м.доступна and
    (к.архив or exists(select 1 from материалы_модели x join материалы a on a.код=x.материал join типы_материалов т on т.код=a.тип where x.модель=м.код and x.доступна and (a.архив or т.архив))
    or exists(select 1 from цвета_модели x join цвета ц on ц.код=x.цвет where x.модель=м.код and x.доступна and ц.архив)) limit 1""",
        ),
        "Архивная запись связана с активной моделью. Сначала измените связи или снимите модель с продажи.",
    )


def edit_model(c, b):
    m = b["model"]
    code = m.get("код") or nextcode(c, "модели")
    for f in ("артикул", "название"):
        m[f] = title(m[f])
    check(
        isinstance(m["описание"], str) and 1 <= len(m["описание"].strip()) <= 3000,
        "Описание от 1 до 3000 символов",
    )
    for f in ("ширина", "глубина", "высота"):
        check(type(m[f]) is int and 100 <= m[f] <= 5000, "Габариты от 100 до 5000 мм")
    m["цена"] = money(m["цена"], True)
    check(
        Decimal("0") < Decimal(str(m["масса"])) <= 100000
        and type(m["гарантия"]) is int
        and m["гарантия"] >= 0,
        "Проверьте массу и гарантию",
    )
    check(type(m["доступна"]) is bool, "Проверьте доступность")
    cols = ",".join(fields)
    sets = ",".join(f"{k}=excluded.{k}" for k in fields)
    c.execute(
        f"insert into модели(код,{cols}) values(%s,{','.join('%s' for _ in fields)}) on conflict(код) do update set {sets}",
        [code] + [m[k] for k in fields],
    )
    for table, key, items in [
        ("материалы_модели", "материал", m["материалы"]),
        ("цвета_модели", "цвет", m["цвета"]),
    ]:
        check(
            items and all(type(x) is int for x in items),
            "Выберите минимум один материал и один цвет",
        )
        c.execute(f"update {table} set доступна=false where модель=%s", (code,))
        for i in set(items):
            c.execute(
                f"insert into {table} values(%s,%s,true) on conflict(модель,{key}) do update set доступна=true",
                (code, i),
            )
    valid_categories(c)
    photos = m["photos"]
    check(len(photos) <= 5, "Не более пяти изображений")
    c.execute("delete from фотографии where модель=%s", (code,))
    for i, photo in enumerate(photos, 1):
        src = photo["ссылка"]
        if not re.fullmatch(r"/static/item[1-5]\.svg", src):
            check(
                len(src) < 700000
                and src.startswith("data:image/jpeg;base64,")
                and base64.b64decode(src.split(",")[1], validate=True).startswith(
                    b"\xff\xd8\xff"
                ),
                "Выберите JPEG до 500 КБ",
            )
        c.execute(
            "insert into фотографии values(%s,%s,%s,%s)",
            (code, i, src, title(photo.get("подпись") or m["название"])),
        )
    return code


def administration(c, b, action):
    c.execute("select pg_advisory_xact_lock(896610)")
    validate_change(c, b, action)
    if action == "reference":
        edit_ref(c, b)
    elif action == "model":
        return {"code": edit_model(c, b)}
    elif action == "prices":
        for x in b["changes"]:
            check(type(x["active"]) is bool, "Проверьте доступность")
            check(
                val(
                    c,
                    "update модели set цена=%s,доступна=%s where код=%s and цена=%s and доступна=%s returning код",
                    money(x["price"], True),
                    x["active"],
                    x["code"],
                    x["before"],
                    x["was"],
                ),
                "Данные изменились. Обновите список.",
            )
        valid_categories(c)
    elif action == "workshop":
        check(b["code"] in (1, 2) and type(b["active"]) is bool, "Выберите цех")
        c.execute(
            "update цеха set название=%s,действует=%s where код=%s",
            (title(b["name"]), b["active"], b["code"]),
        )
        check(
            val(c, "select 1 from цеха where действует"),
            "Должен остаться хотя бы один работающий цех",
        )
    elif action == "resolve":
        result = c.execute(
            "update конфликты set решено=%s where заказ=%s and время=%s and решено is null",
            (title(b["note"]), b["order"], b["at"]),
        )
        check(result.rowcount == 1, "Конфликт уже обработан или отсутствует")
    elif action == "employee":
        num = b.get("code") or nextcode(c, "сотрудники", "табельный")
        check(
            not val(
                c,
                "select 1 from учётные_записи where табельный=%s and ((роль='manager' and %s<>1) or (роль='finance' and %s<>2))",
                num,
                b["job"],
                b["job"],
            ),
            "Для смены должности измените роль в учётной записи",
        )
        c.execute(
            "insert into сотрудники values(%s,%s,%s,%s) on conflict(табельный) do update set фио=excluded.фио,подразделение=excluded.подразделение,должность=excluded.должность",
            (num, title(b["name"]), b["department"], b["job"]),
        )
        c.execute(
            "update учётные_записи set имя=%s where табельный=%s",
            (title(b["name"]), num),
        )
        card = b.get("card")
        if card:
            c.execute(
                "insert into личные_карточки values(%s,%s,%s,%s) on conflict(табельный) do update set рождение=excluded.рождение,адрес=excluded.адрес,телефон=excluded.телефон",
                (
                    num,
                    card.get("birth") or None,
                    card.get("address"),
                    card.get("phone"),
                ),
            )
    else:
        raise ValueError("Недоступная операция")
    return {"ok": True}


def details(c, d):
    for t in (*refs, "цеха"):
        d[t] = rows(c, f"select * from {t} order by код")
    with connect("office", "hr") as hr:
        d["staff"] = rows(
            hr,
            "select * from сотрудники left join личные_карточки using(табельный) order by табельный",
        )

    for table in (*refs, "цеха", "staff", "models"):
        for row in d[table]:
            row["etag"] = version(row)


@router.get("/staff/accounts", dependencies=[Depends(auth.admin_only)])
def accounts():
    result = []
    down = []
    for node in NODES:
        try:
            with connect(node) as c:
                result.extend(
                    rows(
                        c,
                        "select %s::text as узел,логин,имя,активна,роль,табельный,цех from учётные_записи order by логин",
                        node,
                    )
                )
        except psycopg.Error:
            down.append(node)
    for row in result:
        row["etag"] = version(row)
    return {"accounts": result, "down": down}


def invalidate(login):
    with auth.mutex:
        for key in [key for key, v in auth.sessions.items() if v[1]["login"] == login]:
            auth.sessions.pop(key, None)


@router.post("/staff/accounts")
def manage(b: dict, request: Request):
    u = auth.admin_only(request)
    try:
        node = b["node"]
        check(node in NODES, "Неизвестный узел")
        login = title(b["login"]).lower()
        check(
            login != u["login"] and login != "admin",
            "Основную и собственную запись менять нельзя",
        )
        with connect(node) as c:
            c.execute("select pg_advisory_xact_lock(896610)")
            existing = one(
                c, "select * from учётные_записи where логин=%s for update", login
            )
            pwd = b.get("password", "")
            if b.get("create"):
                check(
                    not existing
                    and node in prefixes
                    and login.startswith(prefixes[node])
                    and re.fullmatch(r"[a-z0-9._-]{4,45}", login),
                    "Логин занят или не соответствует узлу",
                )
                check(8 <= len(pwd.strip()) <= 128, "Пароль от 8 до 128 символов")
                role = b["role"]
                shop = {"shop": 1, "shop2": 2}.get(node)
                check(
                    (shop and role == "master")
                    or (node == "office" and role in ("manager", "finance", "admin")),
                    "Роль не соответствует узлу",
                )
                num = b.get("employee") if role in ("manager", "finance") else None
                if role in ("manager", "finance"):
                    name = val(
                        c,
                        "select фио from сотрудники where табельный=%s and должность=%s",
                        num,
                        1 if role == "manager" else 2,
                    )
                    check(name, "Должность не соответствует роли")
                else:
                    name = title(b["name"])
                c.execute(
                    "insert into учётные_записи values(%s,%s,%s,%s,null,%s,%s,true)",
                    (login, auth.password_hash(pwd), role, name, num, shop),
                )
            else:
                check(
                    existing and type(b["active"]) is bool, "Учётная запись не найдена"
                )
                if "expected" in b:
                    info = {
                        k: existing[k]
                        for k in ("логин", "имя", "активна", "роль", "табельный", "цех")
                    }
                    if b["expected"] != version(dict(info, узел=node)):
                        raise HTTPException(409, "Права уже изменены. Обновите список.")
                if pwd:
                    check(8 <= len(pwd.strip()) <= 128, "Пароль от 8 до 128 символов")
                    c.execute(
                        "update учётные_записи set хеш=%s where логин=%s",
                        (auth.password_hash(pwd), login),
                    )
                if b.get("role") != existing["роль"]:
                    check(
                        node == "office"
                        and existing["роль"] in ("manager", "finance")
                        and b["role"] in ("manager", "finance"),
                        "Изменение роли недоступно",
                    )
                    c.execute(
                        "update сотрудники set должность=%s where табельный=%s",
                        (1 if b["role"] == "manager" else 2, existing["табельный"]),
                    )
                c.execute(
                    "update учётные_записи set активна=%s,роль=%s where логин=%s",
                    (b["active"], b["role"], login),
                )
        invalidate(login)
        return {"ok": True}
    except (ValueError, TypeError, KeyError, psycopg.IntegrityError):
        raise HTTPException(
            422, "Проверьте логин, пароль, должность и привязку сотрудника"
        )


@router.post("/auth/profile")
def profile(request: Request, response: Response, b: dict):
    u = auth.required(request)
    node = auth.account_node(u["login"])
    try:
        with connect(node) as c:
            old = one(
                c,
                "select * from учётные_записи where логин=%s and активна for update",
                u["login"],
            )
            check(
                old
                and auth.password_hash(b["current"], old["хеш"].split("$")[0])
                == old["хеш"],
                "Неверный текущий пароль",
            )
            new = b.get("password")
            if new:
                check(8 <= len(new.strip()) <= 128, "Пароль от 8 до 128 символов")
                c.execute(
                    "update учётные_записи set хеш=%s where логин=%s",
                    (auth.password_hash(new), u["login"]),
                )
            if u["role"] == "client":
                email = b["email"].strip().lower()
                check(len(title(b["name"])) >= 2, "Имя от двух символов")
                phone = b["phone"].strip()
                check(
                    re.fullmatch(r"[a-z0-9._+%-]+@[a-z0-9.-]+\.[a-z]{2,}", email)
                    and len(email) <= 150
                    and re.fullmatch(r"[+\d() -]{7,24}", phone)
                    and len(re.sub(r"\D", "", phone)) >= 7,
                    "Проверьте почту и телефон",
                )
                c.execute(
                    "update клиенты set имя=%s,телефон=%s,почта=%s where код=%s",
                    (title(b["name"]), phone, email, u["client"]),
                )
                c.execute(
                    "update учётные_записи set логин=%s,имя=%s where клиент=%s",
                    (email, title(b["name"]), u["client"]),
                )
            user = one(
                c,
                "select * from учётные_записи where логин=%s",
                email if node == "site" else u["login"],
            )
        invalidate(u["login"])
        return auth.session(request, response, user)
    except psycopg.IntegrityError:
        raise HTTPException(409, "Эта почта занята")
    except (ValueError, TypeError, KeyError) as e:
        raise HTTPException(422, str(e))
