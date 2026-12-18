import logging
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

import catalog
import hashlib
import json
import auth
import run_tests
import sync
from storage import NODES, ROOT, connect, rows, sqlfile, val

router = APIRouter(dependencies=[Depends(auth.admin_only)])
lock = threading.Lock()
state = {"phase": "idle", "log": [], "result": None, "clean": False}
runner = None


def check(request):
    if (
        request.headers.get("x-forma") != "local"
        or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
    ):
        raise HTTPException(403, "Нужна локальная панель")


@router.get("/demo")
@router.get("/control")
def home():
    return FileResponse(ROOT / "web/control.html")


def applied(c, node):
    snapshot = c.execute("select * from версия_витрины").fetchone()

    def fingerprint(items):
        values = sorted(
            json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            for item in items
        )
        return hashlib.sha256("\n".join(values).encode()).hexdigest()

    tables = {}
    for name in catalog.tables:
        records = (
            snapshot["данные"].get(name, [])
            if node == "office"
            else val(c, f"select coalesce(jsonb_agg(to_jsonb(x)), '[]') from {name} x")
        )
        tables[name] = fingerprint(records)
    return dict(version=snapshot["версия"], tables=tables)


def topology(c, node):
    import re
    from setup_db import links
    from storage import SHOPS

    issues = []
    filters = 0
    pubs = {
        x["pubname"]: x
        for x in rows(
            c,
            "select pubname,pubinsert and pubupdate and pubdelete and not pubtruncate as ok from pg_publication",
        )
    }
    tables = {}
    for x in rows(
        c,
        """select pubname,schemaname,tablename,rowfilter,attnames from pg_publication_tables""",
    ):
        tables.setdefault(x["pubname"], {})[(x["schemaname"], x["tablename"])] = x
    subs = {
        x["subname"]: x
        for x in rows(
            c,
            "select subname,subenabled,subpublications from pg_subscription where subdbid=(select oid from pg_database where datname=current_database())",
        )
    }
    ready = {}
    for x in rows(
        c,
        """select s.subname,t.relname from pg_subscription_rel r join pg_subscription s on s.oid=r.srsubid
        join pg_class t on t.oid=r.srrelid where r.srsubstate='r' and t.relnamespace='public'::regnamespace""",
    ):
        ready.setdefault(x["subname"], set()).add(x["relname"])
    for src, dst, names in links:
        pub = f"pub_{src}_{dst}"
        sub = f"sub_{src}_{dst}"
        expected = set(names.split(","))
        if node == src:
            if not pubs.get(pub, {}).get("ok"):
                issues.append(pub + " · проверьте операции публикации")
            actual = tables.get(pub, {})
            if set(actual) != {("public", t) for t in expected}:
                issues.append(pub + " · неверный состав таблиц")
            code = next((k for k, v in SHOPS.items() if v == dst), None)
            for t in sorted(expected):
                row = actual.get(("public", t))
                if not row:
                    issues.append(pub + " · отсутствует " + t)
                    continue
                expr = re.sub(r'[()"\s]', "", row["rowfilter"] or "")
                if expr != (f"цех={code}" if code else ""):
                    issues.append(pub + " · неверный фильтр " + t)
                elif code:
                    filters += 1
                if len(row["attnames"]) != val(
                    c,
                    "select count(*) from pg_attribute where attrelid=%s::regclass and attnum>0 and not attisdropped",
                    "public." + t,
                ):
                    issues.append(pub + " · неполный набор столбцов " + t)
        if node == dst:
            rec = subs.get(sub, {})
            if not rec.get("subenabled") or rec.get("subpublications") != [pub]:
                issues.append(sub + " · подписка отключена или источник изменён")
            if ready.get(sub, set()) != expected:
                issues.append(sub + " · не все таблицы готовы")
    return {"issues": issues, "filters": filters}


def pending(c, node):
    if node == "site":
        return val(
            c,
            """select count(*) from полученное_состояние п full join состояние_заказа с using(заказ)
            where to_jsonb(п) is distinct from to_jsonb(с)""",
        )
    if node == "office":
        return val(
            c,
            "select count(*) from отправки left join решения using(заказ) where решение is null",
        )
    return 0


def probe(node, order):
    try:
        with connect(node) as c:
            c.execute("set transaction isolation level repeatable read, read only")
            subs = rows(
                c,
                "select subname, pid is not null as active, received_lsn::text as lsn from pg_stat_subscription where relid is null order by subname",
            )
            sales = node in ("office", "site")
            total = val(
                c,
                "select count(*) from заказы"
                if sales
                else "select count(*) from выпуск",
            )
            trace = None
            if order:
                if sales:
                    trace = val(
                        c,
                        "select состояние from состояние_заказа where заказ=%s",
                        order,
                    )
                elif val(c, "select 1 from выпуск where заказ=%s", order):
                    trace = "Этапов · " + str(
                        val(c, "select count(*) from этапы where заказ=%s", order)
                    )
            signatures = {}
            if sales:
                for table in (
                    "клиенты",
                    "отправки",
                    "решения",
                    "статусы",
                    "снимки",
                    "пульс",
                    "обращения",
                    "отклики",
                ):
                    signatures[table] = c.execute(
                        f"select count(*) as n,md5(string_agg(v,'|' order by v collate \"C\")) as h from (select to_jsonb(t)::text as v from {table} t) q"
                    ).fetchone()
            return {
                **topology(c, node),
                "pending": pending(c, node),
                "catalog": applied(c, node) if sales else None,
                "signatures": signatures,
                "node": node,
                "total": total,
                "subs": subs,
                "trace": trace,
                "online": True,
            }
    except psycopg.Error:
        return {"node": node, "online": False, "subs": []}


@router.get("/ops/nodes")
def nodes(order: uuid.UUID | None = None):
    orders = []
    vertical = matrix = None
    try:
        with connect("office") as c:
            orders = rows(
                c,
                "select з.заказ,с.состояние,в.цех from заказы з join состояние_заказа с using(заказ) left join выпуск в using(заказ) order by з.создан desc,з.заказ",
            )
            if not order and orders:
                order = next(
                    (x["заказ"] for x in orders if x["цех"]), orders[0]["заказ"]
                )
            vertical = rows(c, sqlfile("queries/vertical.sql"))[0]
    except psycopg.Error:
        pass
    with ThreadPoolExecutor(4) as pool:
        info = list(pool.map(lambda n: probe(n, order), NODES))
    if all(r["online"] for r in info[1:]):
        try:
            with connect("office") as c:
                c.execute("set transaction isolation level repeatable read, read only")
                matrix = rows(c, sqlfile("queries/Z4.sql"))
        except psycopg.Error:
            pass
    site, office = [item.pop("signatures", {}) for item in info[:2]]
    copies = [
        {
            "name": k,
            "site": site[k]["n"],
            "office": office[k]["n"],
            "same": site[k] == office[k],
        }
        for k in site
        if k in office
    ]
    return {
        "copies": copies,
        "applied": bool(
            info[0].get("catalog") and info[0]["catalog"] == info[1].get("catalog")
        ),
        "nodes": info,
        "orders": orders,
        "selected": order,
        "vertical": vertical,
        "matrix": matrix,
    }


@router.post("/ops/tick/{node}")
def tick(node: str, request: Request):
    check(request)
    if node not in NODES:
        raise HTTPException(404, "Нет узла")
    try:
        return {"done": sync.tick(node)}
    except psycopg.Error:
        raise HTTPException(503, "Узел недоступен или обработка прервана")


def execute():
    def emit(message):
        with lock:
            state["log"].append(message)
            if message == "Временные базы удалены":
                state["clean"] = True

    try:
        result = run_tests.suite(emit)
        with lock:
            state.update(phase="passed", result=result)
    except Exception:
        logging.getLogger(__name__).exception("Ошибка проверки")
        with lock:
            state.update(phase="failed")


@router.post("/ops/tests")
def start(request: Request):
    global runner
    check(request)
    with lock:
        if os.getenv("FORMA_LAB"):
            raise HTTPException(403, "Вложенный запуск запрещён")
        if state["phase"] == "running":
            raise HTTPException(409, "Проверка уже запущена")
        state.update(phase="running", log=[], result=None, clean=False)
        runner = threading.Thread(target=execute, daemon=False)
        runner.start()
    return {"phase": "running"}


@router.get("/ops/tests")
def progress():
    with lock:
        return {
            "phase": state["phase"],
            "log": state["log"].copy(),
            "clean": state["clean"],
            "matrix": (state["result"] or {})
            .get("evidence", {})
            .get("fragments", {})
            .get("matrix"),
        }


@router.get("/ops/result")
def download():
    with lock:
        if not state["result"]:
            raise HTTPException(404, "Нет результата")
        return JSONResponse(
            state["result"],
            headers={"Content-Disposition": "attachment; filename=forma-run.json"},
        )
