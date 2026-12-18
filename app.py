import logging
import threading
import uuid
from contextlib import asynccontextmanager

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

import management
import workflow
import auth
import catalog
import control
import orders
import sync
from storage import NODES, ROOT, SHOPS, connect, rows, sqlfile, val


@asynccontextmanager
async def lifespan(app):
    stop = threading.Event()
    tasks = [
        threading.Thread(target=sync.worker, args=(n, stop), daemon=True) for n in NODES
    ]
    for t in tasks:
        t.start()
    yield
    stop.set()
    for t in tasks:
        t.join(timeout=4)
    if control.runner and control.runner.is_alive():
        control.runner.join()


default_client = uuid.UUID(int=1)
app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(auth.router)
app.include_router(management.router)
app.include_router(control.router)
app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")


@app.middleware("http")
async def protect(request, call_next):
    if request.url.path.startswith(
        "/static/"
    ) and not request.url.path.lower().endswith((".css", ".js", ".svg")):
        return JSONResponse({"detail": "Нет страницы"}, 404)
    if request.method == "POST" and (
        request.headers.get("x-forma") != "local"
        or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
    ):
        return JSONResponse({"detail": "Запрос отклонён"}, 403)
    response = await call_next(request)
    if (
        request.method == "GET"
        and request.url.path in (*auth.paths.values(), "/demo", "/control")
        and response.status_code in (401, 403)
        and "text/html" in request.headers.get("accept", "")
    ):
        return RedirectResponse(
            "/login#demo"
            if response.status_code == 401 and request.url.path in ("/demo", "/control")
            else "/"
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


session_user = Depends(auth.required)


def permit(role, user):
    target = SHOPS[user["shop"]] if user["role"] == "master" else user["role"]
    if target != role:
        raise HTTPException(403, "Операция недоступна")


@app.get("/api/{role}")
def view(role: str, request: Request, id: uuid.UUID | None = None, user=session_user):
    permit(role, user)
    if "client" in request.query_params or "role" in request.query_params:
        raise HTTPException(403, "Пользователь определяется сеансом")
    return read(role, user["client"], id)


@app.post("/api/{role}/{action}")
def perform(role: str, action: str, b: dict, user=session_user):
    permit(role, user)
    if any(k in b for k in ("client", "manager", "role", "employee")):
        raise HTTPException(403, "Пользователь определяется сеансом")
    if role == "client":
        b["client"] = str(user["client"])
    if role == "manager":
        b["manager"] = user["employee"]
    return write(role, action, b)


roles = {
    "client": "site",
    "manager": "office",
    "finance": "office",
    "admin": "office",
    "shop": "shop",
    "shop2": "shop2",
}


def validate_role(role):
    if role not in roles:
        raise HTTPException(404, "Роль не найдена")
    return roles[role]


def list_orders(c, node, client):
    state = "полученное_состояние" if node == "site" else "состояние_заказа"
    if node in SHOPS.values():
        return rows(
            c,
            """select в.заказ,в.цех,в.число,в.редакция,case when (select решение from запрос_сверки з left join ответ_цеха using(код) where з.заказ=в.заказ order by создан desc limit 1) like 'Отказ%' then 'Отклонён цехом' when not exists(select 1 from попытки where заказ=в.заказ) then 'Ожидает приёмки' else coalesce(и.решение,'Принят цехом') end as состояние,и.учтено
  from выпуск в left join итог_выпуска и using(заказ) order by (select max(время) from этапы э where э.заказ=в.заказ) desc nulls first,в.заказ""",
        )
    return rows(
        c,
        f"""select з.заказ,з.создан,к.имя,з.редакция,з.аванс,з.менеджер,с.версия,с.расчет,с.сверка,
 р.причина,coalesce(с.состояние,р.решение,'Отправлен') as состояние from заказы з join клиенты к on к.код=з.клиент
 left join {state} с using(заказ) left join решения р using(заказ)
 where (%s::uuid is null or з.клиент=%s) order by з.создан desc,з.заказ""",
        client,
        client,
    )


def read(role: str, client: uuid.UUID = default_client, id: uuid.UUID | None = None):
    node = validate_role(role)
    with connect(node) as c:
        c.execute("set transaction isolation level repeatable read, read only")
        d = {
            "node": node,
            "orders": list_orders(c, node, client if node == "site" else None),
        }
        if role == "client":
            d["profile"] = c.execute(
                "select имя,телефон,почта from клиенты where код=%s", (client,)
            ).fetchone()
            d["catalog_lag"] = val(
                c,
                "select coalesce((select max(версия) from снимки)>версия,false) from версия_витрины",
            )
            d["stale"] = val(
                c,
                "select coalesce(max(время)<now()-interval '30 seconds',true) from пульс",
            )
        if role in ("manager", "client", "admin"):
            d.update(
                models=management.models(c),
                categories=rows(
                    c, "select * from категории where not архив order by код"
                ),
                types=rows(c, "select * from типы_материалов order by код"),
                materials=rows(c, "select * from материалы order by код"),
                colors=rows(c, "select * from цвета order by код"),
                version=val(c, "select версия from версия_витрины"),
            )
        if role == "manager":
            d["shops"] = rows(
                c, "select код,название from цеха where действует order by код"
            )
        if role == "admin":
            d["orders"] = rows(
                c,
                "select в.заказ,в.цех,coalesce(и.решение,'Ожидание') as состояние,coalesce(и.учтено,0) as учтено from выпуск в left join итог_выпуска и using(заказ) order by расчет desc",
            )

        workflow.overview(c, d, role)
        if role == "admin":
            management.details(c, d)
            return d
        if not d["orders"] and id is not None:
            raise HTTPException(404, "Заказ недоступен")
        if not d["orders"]:
            return d
        if id is None:
            id = d["orders"][0]["заказ"]
        selected = next((x for x in d["orders"] if x["заказ"] == id), None)
        if not selected:
            raise HTTPException(404, "Заказ недоступен")
        d["selected"] = selected
        if node in SHOPS.values():
            d["can_accept"] = sync.intact(
                c, c.execute("select * from выпуск where заказ=%s", (id,)).fetchone()
            ) and not val(c, "select 1 from попытки where заказ=%s", id)
            d["lines"] = rows(
                c,
                """select с.*, э.вид,э.попытка from спецификации с left join lateral
   (select вид,попытка from этапы э where э.заказ=с.заказ and э.номер=с.номер order by событие desc limit 1) э on true
   where с.заказ=%s order by с.номер""",
                id,
            )
        elif role != "admin":
            d["lines"] = rows(
                c,
                "select п.*,м.название,а.название as материал_текст,ц.название as цвет_текст from позиции п left join модели м on м.код=п.модель left join материалы а on а.код=п.материал left join цвета ц on ц.код=п.цвет where п.заказ=%s order by п.номер",
                id,
            )
            if node == "site":
                terms = val(
                    c,
                    """select с.условия from статусы с join полученное_состояние т using(заказ,поколение)
                where заказ=%s and с.версия<=т.версия and с.условия is not null order by с.версия desc limit 1""",
                    id,
                )
                if terms:
                    d["original"] = d["lines"]
                    d["lines"] = terms["позиции"]
                    d["advance"] = terms["аванс"]
            if node == "office":
                selected["цех"] = val(
                    c, "select цех from согласования where заказ=%s", id
                )
                d["debts"] = rows(
                    c, "select * from долги where заказ=%s order by вид", id
                )
                if role == "finance":
                    d["paid"] = rows(
                        c, "select * from платежи where заказ=%s order by поступил", id
                    )
        if node != "site":
            d["events"] = rows(
                c,
                "select * from журнал_событий where заказ=%s order by время desc,событие desc",
                id,
            )
        if role == "manager":
            for entry in d["events"]:
                if entry["источник"] == "ЦО" and entry["вид"].startswith(
                    ("Платёж ", "Возврат ")
                ):
                    entry["вид"] = entry["вид"].split(" ", 1)[0]
        workflow.enrich(c, d, role, id)
        return d


def audit(id):
    result = {}
    with connect("office") as c:
        code = val(c, "select цех from выпуск where заказ=%s", id)
        orders.check(code in SHOPS, "Нет выпуска")
    for i, node in enumerate(["office", SHOPS[code], "office"], 1):
        with connect(node) as c:
            check = val(c, "select 1 from выпуск where заказ=%s", id)
            orders.check(check, "Комплект ещё не доставлен")
            result["З" + str(i)] = c.execute(
                sqlfile(f"queries/Z{i}.sql").replace(
                    "remote.",
                    "remote2." if node == "office" and code == 2 else "remote.",
                ),
                {"id": id},
            ).fetchall()
    return result


def write(role: str, action: str, b: dict):
    node = validate_role(role)
    try:
        id = uuid.UUID(b["id"]) if b.get("id") else None
        if (role, action) == ("admin", "audit"):
            return audit(id)
        if (role, action) == ("admin", "fragments"):
            with connect("office") as c:
                c.execute("set transaction isolation level repeatable read, read only")
                return rows(c, sqlfile("queries/Z4.sql"))
        with connect(
            node, "hr" if role == "admin" and action == "employee" else "operator"
        ) as c:
            match (role, action):
                case (
                    "admin",
                    "model"
                    | "prices"
                    | "employee"
                    | "reference"
                    | "workshop"
                    | "resolve",
                ):
                    return management.administration(c, b, action)
                case "manager", "withdraw":
                    workflow.withdraw(c, id, b)
                case "manager", "offer":
                    workflow.ask(c, id, b, "Условия")
                case "client", "reply":
                    workflow.feedback(c, id, b)
                case "manager", "reroute":
                    workflow.reroute(c, id, b)
                case "manager", "retry":
                    workflow.retry(c, id, b)
                case "finance", "refund":
                    workflow.refund(c, id, b)
                case (("shop" | "shop2"), "refuse"):
                    sync.refuse(c, id, workflow.reason(b))
                case "client", "order":
                    orders.check(id, "UUID обязателен")
                    orders.submit(c, id, uuid.UUID(b["client"]), b["items"])
                case "manager", "approve":
                    workflow.approve_check(c, id, b)
                    orders.approve(
                        c,
                        id,
                        b["percent"],
                        b["revision"],
                        b.get("manager", 1),
                        b.get("shop", 1),
                    )
                case "manager", "edit":
                    orders.edit_order(c, id, b["revision"], b["items"])
                case "manager", "clarify" | "resume":
                    expected, next_state = (
                        ("Согласование", "На уточнении")
                        if action == "clarify"
                        else ("На уточнении", "Согласование")
                    )
                    orders.check(
                        orders.lock(c, id) == expected
                        and val(c, "select редакция from заказы where заказ=%s", id)
                        == b["revision"],
                        "Статус или редакция изменились",
                    )
                    if action == "clarify":
                        workflow.ask(c, id, b, "Вопрос")
                    orders.status(c, id, next_state)
                    orders.event(c, id, next_state)
                case "manager", "cancel":
                    orders.check(
                        orders.lock(c, id) == "Согласование", "Отмена недоступна"
                    )
                    orders.check(
                        val(c, "select редакция from заказы where заказ=%s", id)
                        == b["revision"],
                        "Редакция устарела",
                    )
                    orders.status(c, id, "Отменён")
                    orders.event(c, id, "Отменён")
                case "finance", "pay":
                    orders.pay(c, id, b["kind"], b["amount"], b["ref"])
                case (("shop" | "shop2"), "accept"):
                    sync.receive_batch(c, id, b.get("individual") is True)
                case (("shop" | "shop2"), "stage"):
                    note = (
                        workflow.reason(b)
                        if b["step"] in ("Повреждено", "Пауза")
                        else None
                    )
                    sync.step(
                        c, id, b["num"], b["attempt"], b["step"], b.get("unit", 0), note
                    )
                case "admin", "update":
                    c.execute("select pg_advisory_xact_lock(896610)")
                    orders.check(
                        type(b["active"]) is bool and type(b["code"]) is int,
                        "Проверьте модель и доступность",
                    )
                    orders.check(
                        val(
                            c,
                            "update модели set цена=%s,доступна=%s where код=%s returning код",
                            orders.money(b["price"], True),
                            b["active"],
                            b["code"],
                        ),
                        "Нет такой модели",
                    )
                    management.valid_categories(c)
                case "admin", "publish":
                    catalog.publish(c, b.get("full", False))
                case _:
                    raise HTTPException(403, "Операция недоступна")
        return {"ok": True}
    except (
        KeyError,
        ValueError,
        TypeError,
        ArithmeticError,
        AttributeError,
        psycopg.DataError,
    ) as e:
        raise HTTPException(422, str(e))
    except psycopg.IntegrityError:
        raise HTTPException(
            409, "Нарушена целостность данных. Проверьте сумму, номер и состав заказа."
        )


@app.exception_handler(psycopg.Error)
async def unavailable(request, exc):

    logging.getLogger(__name__).error("%s", exc)
    return JSONResponse({"detail": "Ошибка БД. Проверьте связь с узлом."}, 503)
