import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).parent.resolve()
NODES = ["site", "office", "shop", "shop2"]


SHOPS = {1: "shop", 2: "shop2"}


def address(n):
    if os.getenv("FORMA_LAB"):
        if Path(os.environ["FORMA_LAB"]) != ROOT:
            raise RuntimeError("Wrong lab directory")
        return "127.0.0.1", int(os.environ["FORMA_PORTS"].split(",")[NODES.index(n)])
    return (
        (n, 5432) if os.getenv("COMPOSE_NET") else ("127.0.0.1", 5433 + NODES.index(n))
    )


def connect(n, role="operator", autocommit=False):
    host, port = address(n)
    return psycopg.connect(
        host=host,
        port=port,
        dbname="postgres",
        user=role,
        password=os.getenv("DB_PASSWORD", "demo_only"),
        row_factory=dict_row,
        autocommit=autocommit,
        connect_timeout=3,
        options="-c timezone=Europe/Moscow -c statement_timeout=15000",
    )


def rows(c, q, *args):
    return c.execute(q, args or None).fetchall()


def one(c, q, *args):
    return c.execute(q, args or None).fetchone()


def val(c, q, *args):
    row = one(c, q, *args)
    return next(iter(row.values())) if row else None


def sqlfile(name):
    return (ROOT / name).read_text(encoding="utf-8")
