from psycopg.types.json import Jsonb

from storage import one, rows, val

tables = [
    "категории",
    "типы_материалов",
    "материалы",
    "цвета",
    "модели",
    "фотографии",
    "материалы_модели",
    "цвета_модели",
]
keys = {
    "модели": ["код"],
    "фотографии": ["модель", "номер"],
    "материалы_модели": ["модель", "материал"],
    "цвета_модели": ["модель", "цвет"],
}


def indexed(t, items):
    return {tuple(row[k] for k in keys[t]): row for row in items}


def publish(c, full=False):
    last = one(c, "select * from версия_витрины for update")
    old = last["данные"]
    version = last["версия"] + 1
    full = full or not old
    daily = val(
        c,
        "select coalesce(max(время)<now()-interval '1 day',true) from снимки where данные ? 'категории'",
    )
    data = {}
    patch = {}
    c.execute("lock table " + ",".join(tables) + " in share mode")
    for i, t in enumerate(tables):
        filt = ""
        if t == "модели":
            filt = "where доступна"
        if i > 4:
            filt = "where модель in (select код from модели where доступна)"
        if i > 5:
            filt += " and доступна"
        data[t] = val(
            c,
            f"select coalesce(jsonb_agg(to_jsonb(x) order by to_jsonb(x)::text),'[]') from (select * from {t} {filt}) x",
        )
        if full or i < 4:
            patch[t] = data[t]
        else:
            before = indexed(t, old[t])
            after = indexed(t, data[t])
            patch[t] = {
                "удалить": list(before.keys() - after.keys()),
                "изменить": [v for k, v in after.items() if before.get(k) != v],
                "число": len(after),
            }
    if not daily and not full and all(data[t] == old[t] for t in tables[:4]):
        for t in tables[:4]:
            patch.pop(t)
    c.execute(
        "insert into снимки values (%s,%s,%s,%s,now())",
        (version, 0 if full else version - 1, full, Jsonb(patch)),
    )
    c.execute("update версия_витрины set версия=%s,данные=%s", (version, Jsonb(data)))
    return version


def receive(c):
    local = one(c, "select * from версия_витрины for update")
    v = local["версия"]
    data = local["данные"]
    for s in rows(
        c,
        "select * from снимки where версия>%s and версия>=coalesce((select max(версия) from снимки where полный),0) order by версия",
        v,
    ):
        if not s["полный"] and (s["база"] != v or s["версия"] != v + 1):
            raise ValueError("Разрыв версий. Опубликуйте полный снимок.")
        if not set(keys).issubset(s["данные"]) or (
            s["полный"] and set(s["данные"]) != set(tables)
        ):
            raise ValueError("Неполный пакет витрины")
        for t, part in s["данные"].items():
            if s["полный"] or t not in keys:
                data[t] = part
            else:
                current = indexed(t, data[t])
                for key in part["удалить"]:
                    current.pop(tuple(key), None)
                current.update(indexed(t, part["изменить"]))
                if len(current) != part["число"]:
                    raise ValueError("Нарушена полнота снимка")
                data[t] = list(current.values())
        for t in reversed(tables):
            c.execute(f"delete from {t}")
        for t in tables:
            c.execute(
                f"insert into {t} select * from jsonb_populate_recordset(null::{t},%s)",
                (Jsonb(data[t]),),
            )
        v = s["версия"]
        c.execute("update версия_витрины set версия=%s,данные=%s", (v, Jsonb(data)))


def scheduled(c):
    due = one(
        c,
        "select coalesce(max(время)<now()-interval '1 hour',true) as hourly,coalesce(max(время) filter(where полный)<now()-interval '7 days',true) as weekly,coalesce(max(время) filter(where данные ? 'категории')<now()-interval '1 day',true) as daily from снимки",
    )
    if any(due.values()):
        publish(c, due["weekly"])
