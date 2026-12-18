import hashlib
import hmac
import re
import secrets
import threading
import time
import uuid

import psycopg
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from storage import ROOT, connect, one, val

router = APIRouter()
sessions = {}
mutex = threading.Lock()
lifetime = 8 * 3600
staff = {
    "manager": ("office", "manager", "Анна Морозова", 4, None, "Order-2026"),
    "finance": ("office", "finance", "Мария Орлова", 2, None, "Pay-2026"),
    "master1": ("shop", "master", "Алексей Волков", None, 1, "Shop1-2026"),
    "master2": ("shop2", "master", "Максим Лебедев", None, 2, "Shop2-2026"),
    "admin": ("office", "admin", "Администратор", None, None, "Forma-2026"),
}
paths = {
    "client": "/account",
    "manager": "/manager",
    "finance": "/finance",
    "master": "/workshop",
    "admin": "/admin",
}


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return (
        salt
        + "$"
        + hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32
        ).hex()
    )


def initialize():
    for login, (node, role, name, employee, shop, password) in staff.items():
        with connect(node, "postgres") as c:
            if val(c, "select 1 from учётные_записи where логин=%s", login):
                continue
            if employee:
                c.execute(
                    "update сотрудники set фио=%s where табельный=%s", (name, employee)
                )
            c.execute(
                "insert into учётные_записи values(%s,%s,%s,%s,null,%s,%s)",
                (login, password_hash(password), role, name, employee, shop),
            )
    with connect("site") as c:
        if not val(
            c, "select 1 from учётные_записи where логин='client1@example.test'"
        ):
            c.execute(
                "insert into учётные_записи select почта,%s,'client',имя,код,null,null from клиенты where код=%s",
                (password_hash("Client-2026"), uuid.UUID(int=1)),
            )


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    login: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=1, max_length=128)


class Signup(Credentials):
    name: str = Field(min_length=2, max_length=70)
    phone: str = Field(min_length=7, max_length=24)


def token(request):
    return hashlib.sha256(request.cookies.get("forma", "").encode()).hexdigest()


def current(request: Request):
    with mutex:
        key = token(request)
        s = sessions.get(key)
        if s and s[0] > time.monotonic():
            return s[1]
        sessions.pop(key, None)
    return None


def required(request: Request):
    u = current(request)
    if not u:
        raise HTTPException(401, "Войдите в систему")
    if request.headers.get("x-session", u["session"]) != u["session"]:
        raise HTTPException(412, "Аккаунт изменился")
    return u


def admin_only(request: Request):
    u = required(request)
    if u["role"] != "admin":
        raise HTTPException(403, "Нужна учётная запись администратора")
    return u


def session(request, response, account):
    raw = secrets.token_urlsafe(32)
    user = {
        "login": account["логин"],
        "session": secrets.token_hex(12),
        "role": account["роль"],
        "name": account["имя"],
        "client": account["клиент"],
        "shop": account["цех"],
        "employee": account["табельный"],
        "home": paths[account["роль"]],
    }
    now = time.monotonic()
    with mutex:
        sessions.pop(token(request), None)
        for k in [k for k, v in sessions.items() if v[0] <= now]:
            sessions.pop(k)
        sessions[hashlib.sha256(raw.encode()).hexdigest()] = (now + lifetime, user)
    response.set_cookie(
        "forma",
        raw,
        max_age=lifetime,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return user


@router.post("/auth/register")
def register(b: Signup, request: Request, response: Response):
    email = b.login.strip().lower()
    name = b.name.strip()
    phone = b.phone.strip()
    if (
        not re.fullmatch(r"[a-z0-9._+%-]+@[a-z0-9.-]+\.[a-z]{2,}", email)
        or len(name) < 2
        or any(ord(c) < 32 for c in name)
        or not re.fullmatch(r"[+\d() -]{7,24}", phone)
        or len(re.sub(r"\D", "", phone)) < 7
    ):
        raise HTTPException(422, "Проверьте имя, телефон и электронную почту")
    if len(b.password.strip()) < 8:
        raise HTTPException(422, "Пароль должен содержать не менее 8 символов")
    key = uuid.uuid4()
    try:
        with connect("site") as c:
            c.execute(
                "insert into клиенты values(%s,%s,%s,%s)", (key, name, phone, email)
            )
            account = one(
                c,
                "insert into учётные_записи values(%s,%s,'client',%s,%s,null,null) returning *",
                email,
                password_hash(b.password),
                name,
                key,
            )
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "Эта почта уже зарегистрирована")
    return session(request, response, account)


@router.post("/auth/login")
def login(b: Credentials, request: Request, response: Response):
    login = b.login.lower().strip()
    if chr(0) in login:
        raise HTTPException(422, "Некорректный логин")
    node = account_node(login)
    with connect(node) as c:
        account = one(
            c, "select * from учётные_записи where логин=%s and активна", login
        )
    saved = account["хеш"] if account else "0" * 32 + "$" + "0" * 64
    if (
        not hmac.compare_digest(password_hash(b.password, saved.split("$")[0]), saved)
        or not account
    ):
        raise HTTPException(401, "Неверный логин или пароль")
    return session(request, response, account)


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    with mutex:
        sessions.pop(token(request), None)
    response.delete_cookie("forma")
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request):
    return required(request)


@router.get("/")
@router.get("/login")
def home(request: Request):
    u = current(request)
    if u:
        return RedirectResponse(u["home"])
    return FileResponse(ROOT / "web/login.html")


def workplace(request: Request):
    user = current(request)
    if not user:
        return RedirectResponse("/login")
    if request.url.path != user["home"]:
        raise HTTPException(403, "Это рабочее место другой роли")
    return FileResponse(ROOT / "web/index.html")


for path in paths.values():
    router.add_api_route(path, workplace, methods=["GET"])


def account_node(login):
    if "@" in login:
        return "site"
    if login in staff:
        return staff[login][0]
    return (
        "shop"
        if login.startswith("m1.")
        else "shop2"
        if login.startswith("m2.")
        else "office"
    )
