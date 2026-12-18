import os
import time

from psycopg import OperationalError, sql
from psycopg.conninfo import make_conninfo

from storage import NODES, SHOPS, address, connect, sqlfile, val

files = {
    "site": ["catalog", "sales", "log", "upgrade", "dialog"],
    "office": [
        "catalog",
        "office",
        "sales",
        "production",
        "billing",
        "routes",
        "log",
        "seed",
        "upgrade",
        "dialog",
        "office6",
        "vertical",
    ],
    "shop": ["production", "routes"],
    "shop2": ["production", "routes"],
}
forward = "выпуск,задания,спецификации,итог_выпуска,запрос_сверки"
reverse = "попытки,этапы,ответ_цеха"
links = [
    ("site", "office", "клиенты,отправки,отклики"),
    ("office", "site", "решения,статусы,снимки,пульс,обращения"),
]
for shop in SHOPS.values():
    links.extend([("office", shop, forward), (shop, "office", reverse)])
secret = os.getenv("DB_PASSWORD", "demo_only")
peers = {
    "office": [("shop", "remote", "reader"), ("shop2", "remote2", "reader")],
    "shop": [("office", "remote", "reader")],
    "shop2": [("office", "remote", "reader2")],
}


def server(c, other, schema, user):
    host, port = address(other)
    c.execute(
        f"CREATE SERVER srv_{other} FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host '{host}',port '{port}',dbname 'postgres',connect_timeout '3')"
    )
    c.execute(
        sql.SQL(
            f"CREATE USER MAPPING FOR operator SERVER srv_{other} OPTIONS (user '{user}',password {{}})"
        ).format(sql.Literal(secret))
    )
    c.execute(f"CREATE SCHEMA {schema} AUTHORIZATION operator")
    c.execute(f"GRANT USAGE ON FOREIGN SERVER srv_{other} TO operator")


def prepare(n):
    for attempt in range(45):
        try:
            c = connect(n, "postgres")
            break
        except OperationalError:
            if attempt == 44:
                raise
            time.sleep(1)
    with c:
        if val(c, "select to_regclass('public.установка')"):
            if not val(c, "select 1 from установка where код=62"):
                raise RuntimeError(
                    "Нужны отдельные каталоги данных v6.2. Сохраните прежний стенд и запустите в новой папке или с новым проектом Compose."
                )
            return
        roles = [("operator", ""), ("reader", ""), ("sender", "REPLICATION")]
        if n == "office":
            roles.extend([("reader2", ""), ("hr", "")])
        for role, extra in roles:
            c.execute(
                sql.SQL("CREATE ROLE {} LOGIN {} PASSWORD {}").format(
                    sql.Identifier(role), sql.SQL(extra), sql.Literal(secret)
                )
            )
        for name in [*files[n], "accounts"]:
            c.execute(sqlfile("db/" + name + ".sql"))
        if n == "office":
            c.execute(
                "ALTER TABLE журнал_событий ADD FOREIGN KEY (заказ,номер,попытка,единица) REFERENCES попытки"
            )
            c.execute("GRANT SELECT ON эталон_цеха TO reader,reader2")
        if n in SHOPS.values():
            num = 1 if n == "shop" else 2
            for table in forward.split(","):
                c.execute(
                    f"ALTER TABLE {table} ADD CONSTRAINT локальный_цех CHECK(цех={num})"
                )
            c.execute(
                f"ALTER TABLE этапы ADD CONSTRAINT источник_узла CHECK(источник='Цех {num}')"
            )
            c.execute("CREATE VIEW журнал_событий AS SELECT * FROM этапы")
            c.execute(f"GRANT SELECT ON {forward},{reverse} TO reader")
        c.execute(
            "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO operator"
        )
        if n == "office":
            c.execute("REVOKE ALL ON личные_карточки FROM operator")
            c.execute(
                "GRANT SELECT, INSERT, UPDATE ON личные_карточки, сотрудники, учётные_записи TO hr"
            )
            c.execute(sqlfile("db/guards.sql"))
            c.execute(
                "REVOKE UPDATE,DELETE ON обращения,редакции,возвраты FROM operator"
            )
            c.execute("GRANT UPDATE(цех) ON согласования TO operator")
        elif n == "site":
            c.execute(
                "REVOKE UPDATE,DELETE ON отправки,отклики,журнал_событий,позиции FROM operator"
            )
        else:
            c.execute("REVOKE UPDATE,DELETE ON попытки,этапы,ответ_цеха FROM operator")
        if n == "site":
            c.execute(
                "alter table учётные_записи add foreign key (клиент) references клиенты"
            )
        if n == "office":
            c.execute(
                "alter table учётные_записи add foreign key (табельный) references сотрудники"
            )
        c.execute("revoke delete on учётные_записи from operator")
        if n == "site":
            c.execute("alter table учётные_записи add check(роль='client')")
        for source, dest, tables in links:
            if source == n:
                c.execute(f"GRANT SELECT ON {tables} TO sender")
                selected = tables
                if dest in SHOPS.values():
                    code = 1 if dest == "shop" else 2
                    selected = ",".join(
                        f"{t} WHERE (цех={code})" for t in tables.split(",")
                    )
                c.execute(
                    f"CREATE PUBLICATION pub_{source}_{dest} FOR TABLE {selected} WITH (publish='insert, update, delete')"
                )
            if dest == n:
                c.execute(f"REVOKE INSERT,UPDATE,DELETE ON {tables} FROM operator")
        if n in peers:
            c.execute("CREATE EXTENSION postgres_fdw")
            for peer in peers[n]:
                server(c, *peer)
        c.execute("CREATE TABLE установка (код int PRIMARY KEY)")
        c.execute("INSERT INTO установка VALUES (62)")


def install():
    for n in NODES:
        prepare(n)
    for source, dest, names in links:
        with connect(dest, "postgres", True) as c:
            sub = f"sub_{source}_{dest}"
            if val(c, "select 1 from pg_subscription where subname=%s", sub):
                continue
            with connect(source, "postgres") as publisher:
                if any(
                    val(db, f"select 1 from {t} limit 1")
                    for db in (publisher, c)
                    for t in names.split(",")
                ):
                    raise RuntimeError(
                        f"Нет подписки {sub}, а данные уже есть. Требуется восстановление канала со сверкой начальных данных."
                    )
            host, port = address(source)
            conn = make_conninfo(
                host=host, port=port, dbname="postgres", user="sender", password=secret
            )
            c.execute(
                sql.SQL(
                    f"CREATE SUBSCRIPTION {sub} CONNECTION {{}} PUBLICATION pub_{source}_{dest} WITH (copy_data=false)"
                ).format(sql.Literal(conn))
            )
    for n, targets in peers.items():
        with connect(n) as c:
            for other, schema, _ in targets:
                tables = forward + "," + reverse if n == "office" else "эталон_цеха"
                if not val(
                    c,
                    "select count(*) from information_schema.foreign_tables where foreign_table_schema=%s",
                    schema,
                ):
                    c.execute(
                        f"IMPORT FOREIGN SCHEMA public LIMIT TO ({tables}) FROM SERVER srv_{other} INTO {schema}"
                    )


if __name__ == "__main__":
    install()
