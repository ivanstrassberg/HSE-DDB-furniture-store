import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from guard import isolated
from playwright.sync_api import sync_playwright, expect

isolated()
port = os.environ["FORMA_PORTS"].split(",")[4]
url = f"http://127.0.0.1:{port}"
out = Path("evidence")
errors = []
checks = []
pages = []


def passed(msg):
    checks.append(msg)
    print("UI", msg, flush=True)


def button(p, text):
    return p.get_by_role("button", name=text, exact=True).first


def login(user, pwd):
    p = browser.new_page(viewport={"width": 1340, "height": 920})
    pages.append(p)
    p.set_default_timeout(8000)
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.goto(url)
    p.fill("#login", user)
    p.fill("#password", pwd)
    p.click("#submit")
    p.wait_for_selector("#screen > *")
    return p


def commit(p):
    p.click("#commit")
    p.wait_for_selector("dialog", state="detached")


def refresh(p):
    with p.expect_response(
        lambda r: "/api/" in r.url and r.request.method == "GET"
    ) as reply:
        button(p, "Обновить").click()
    reply.value.finished()
    p.wait_for_timeout(120)


def until(p, condition):
    for _ in range(35):
        if condition():
            return
        p.wait_for_timeout(280)
        refresh(p)
    raise AssertionError(p.locator("#screen").inner_text()[:250])


def select(p, key):
    entry = p.locator("aside button").filter(has_text=key)
    until(p, lambda: entry.count() > 0)
    entry.click()
    expect(p.locator("section h2").first).to_contain_text(key)


def status(p, label):
    until(p, lambda: p.locator("section .tag").first.inner_text() == label)


def pdf(p, trigger, name, contains):
    p.evaluate(
        "()=>{window.print=()=>{window.sheet=document.querySelector('#printSheet').cloneNode(true)}}"
    )
    trigger.click()
    p.evaluate("()=>document.body.appendChild(window.sheet)")
    p.emulate_media(media="print")
    expect(p.locator("#printSheet")).to_contain_text(contains)
    assert p.locator("main").is_hidden()
    raw = p.pdf(
        path=str(out / name),
        format="A4",
        margin=dict(top="14mm", left="12mm", right="12mm"),
    )
    assert raw.startswith(b"%PDF") and len(raw) > 6000
    p.emulate_media(media="screen")
    p.evaluate("()=>window.sheet.remove()")


def run():
    a = login("admin", "Forma-2026")
    a2 = login("admin", "Forma-2026")
    a2.click("#model3")
    a.fill("#p3", "45789")
    a.fill("#p5", "18950")
    a.click("#saveAll")
    expect(a.locator("#msg")).to_contain_text("сохранены")
    a2.fill("#f_описание", "Другая отделка")
    a2.click("#commit")
    expect(a2.locator("dialog .error")).to_contain_text("уже изменена")
    a2.click("dialog button[aria-label]")
    refresh(a2)
    expect(a2.locator("#p3")).to_have_value("45789")
    expect(a2.locator("#p5")).to_have_value("18950")
    passed("Пакет цен и защита от устаревшей карточки во втором сеансе")
    button(a, "Справочники").click()
    for table, value in [
        ("категории", "Банкетки"),
        ("цвета", "Бирюзовый"),
        ("типы_материалов", "Ткань"),
        ("материалы", "Велюр"),
    ]:
        with a.expect_response(lambda r: "/api/admin" in r.url) as resp:
            a.select_option("#refTable", table)
        resp.value.finished()
        a.wait_for_timeout(100)
        button(a, "Добавить").click()
        a.fill("#f_name", value)
        if table == "материалы":
            a.select_option("#f_type", label="Ткань")
        commit(a)
        expect(a.locator(".admin section").first).to_contain_text(value)
    button(a, "Каталог").click()
    button(a, "Новая модель").click()
    for k, v in dict(
        название="Банкетка Лето",
        артикул="QA-B6",
        описание="Мягкое сиденье",
        ширина=850,
        высота=410,
        глубина=490,
        масса=7.5,
        гарантия=18,
        цена=10000,
    ).items():
        a.fill("#f_" + k, str(v))
    a.select_option("#f_категория", label="Банкетки")
    for option in ("Велюр", "Бирюзовый"):
        a.locator("dialog label").filter(has_text=option).locator("input").check()
    commit(a)
    button(a, "Полный снимок").click()
    expect(a.locator("#msg")).to_contain_text("опубликованы")
    c = login("client1@example.test", "Client-2026")
    until(
        c,
        lambda: c.locator("#products h3").filter(has_text="Банкетка Лето").count() == 1,
    )
    c.select_option("select[aria-label=Категория]", label="Банкетки")
    expect(c.locator("#products h3")).to_have_count(1)
    button(c, "Описание и фото").click()
    expect(c.locator("dialog")).to_contain_text("Велюр · Ткань")
    c.click("dialog button")
    button(c, "Добавить").click()
    passed("Создание справочников и модели, полный снимок, фильтр, материал и цвет")
    c.click("#profile")
    c.fill("#f_name", "Покупатель Лето")
    c.fill("#f_email", "buyer61@example.test")
    c.fill("#f_phone", "+7 999 554 85 12")
    c.fill("#f_current", "Client-2026")
    c.fill("#f_password", "Change-2026")
    with c.expect_navigation():
        c.click("#commit")
    expect(c.locator("#person")).to_contain_text("Покупатель Лето")
    expect(c.locator("#cart")).to_contain_text("Банкетка Лето")
    c.click("#logout")
    c.fill("#login", "buyer61@example.test")
    c.fill("#password", "Change-2026")
    c.click("#submit")
    expect(c.locator("#cart")).to_contain_text("Банкетка Лето")
    c.click("#submit")
    c.wait_for_selector("section .tag")
    key = c.locator("section h2").first.inner_text().split()[-1]
    passed("Смена контактов и пароля, повторный вход с сохранённой корзиной")
    button(a, "Сотрудники").click()
    button(a, "Добавить").click()
    a.fill("#f_name", "Менеджер Лето")
    a.fill("#f_address", "Томск")
    a.fill("#f_birth", "1993-07-14")
    a.select_option("#f_job", "1")
    commit(a)
    card = a.locator(".admin .line").filter(has_text="Менеджер Лето")
    card.locator("button").click()
    expect(a.locator("#f_address")).to_have_value("Томск")
    a.fill("#f_address", "Томск, Летняя 1")
    commit(a)
    button(a, "Учётные записи").click()
    a.click("#newAccount")
    a.fill("#f_login", "of.leto")
    a.fill("#f_password", "Staff-2026")
    employee = (
        a.locator("#f_employee option")
        .filter(has_text="Менеджер Лето")
        .first.get_attribute("value")
    )
    a.select_option("#f_employee", employee)
    commit(a)
    m = login("of.leto", "Staff-2026")
    select(m, key)
    expect(m.locator(".contact")).to_contain_text("buyer61@example.test")
    passed("Создание сотрудника и вход нового менеджера")
    m.click("#editor summary")
    m.select_option("#extra", "4")
    button(m, "Добавить").click()
    expect(m.locator(".line-edit")).to_have_count(2)
    m.locator(".line-edit").last.locator("button").click()
    m.fill("#edit0_0", "900")
    button(m, "Сохранить").click()
    expect(m.locator(".meta").first).to_contain_text("Редакция 2")
    m.fill("#advance", "50")
    m.click("#offer")
    m.wait_for_selector("#withdraw")
    m.fill("#withdrawReason", "Нужны другие размеры")
    m.click("#withdraw")
    m.wait_for_selector("#offer")
    until(c, lambda: "Условия отозваны" in c.locator("#screen").inner_text())
    m.click("#offer")
    until(c, lambda: c.locator("#reply").is_visible())
    c.fill("#response", "Нужна ширина 920 мм")
    c.click("#reply")
    status(m, "Согласование")
    expect(m.locator("#thread")).to_contain_text("920 мм")
    m.click("#editor summary")
    m.fill("#edit0_0", "920")
    button(m, "Сохранить").click()
    expect(m.locator(".meta").first).to_contain_text("Редакция 3")
    m.click("#offer")
    until(c, lambda: c.locator("#consent").is_visible())
    c.click("#consent")
    status(m, "Согласование")
    m.click("#approve")
    m.wait_for_selector("#dest")
    m.select_option("#dest", "2")
    m.fill("#reason", "Перераспределение нагрузки")
    button(m, "Переназначить").click()
    expect(m.locator(".meta").first).to_contain_text("Цех № 2")
    m.screenshot(path=str(out / "manager61.png"))
    passed("Правка позиций, отзыв, запрос покупателя, третья редакция и переназначение")
    f = login("finance", "Pay-2026")
    select(f, key)
    expect(f.locator("#amount")).to_have_value("5000")
    pdf(f, button(f, "Печать счёта"), "invoice.pdf", "Банкетка Лето")
    f.fill("#ref", "AV-61")
    f.click("#pay")
    expect(f.locator("#pay")).to_have_count(0)
    w = login("master2", "Shop2-2026")
    select(w, key)
    until(w, lambda: w.locator("#refuse").is_enabled())
    pdf(w, w.locator("#printSpec"), "specification.pdf", "920 × 490")
    w.screenshot(path=str(out / "workshop61.png"))
    w.click("#refuse")
    w.fill("#f_reason", "Ожидаем ткань")
    commit(w)
    status(m, "Отклонён цехом")
    expect(m.locator("section").first).to_contain_text("Ожидаем ткань")
    m.fill("#reason", "Ткань привезли")
    m.locator("button").filter(has_text="Повторить приёмку").click()
    until(w, lambda: w.locator("#accept").is_visible())
    w.click("#accept")
    for step in ["Начато", "Готово", "Передано"]:
        w.click("#step1" + step)
    status(f, "Изготовлен")
    f.fill("#ref", "REST-61")
    f.click("#pay")
    status(c, "Закрыт")
    passed(
        "PDF счёта и спецификации, отказ мастера, повторная приёмка, передача и оплата"
    )
    for amount, available in [(1500, 5000), (3500, 3500)]:
        row = (
            f.locator("div.between")
            .filter(has_text="REST-61")
            .filter(has=f.locator("button"))
        )
        row.get_by_role("button", name="Возврат", exact=True).click()
        expect(f.locator("#f_amount")).to_have_value(str(available))
        f.fill("#f_amount", str(amount))
        f.fill("#f_reason", "Корректировка")
        commit(f)
    expect(f.locator("section").first).to_contain_text("Возвращено полностью")
    expect(f.locator("#amount")).to_have_value("5000")
    status(c, "Изготовлен")
    f.screenshot(path=str(out / "refund61.png"), full_page=True)
    f.click("#pay")
    status(c, "Закрыт")
    passed("Два частичных возврата, доступный остаток и повторное закрытие")
    account = a.locator("#accounts .line").filter(has_text="of.leto")
    account.locator("button").click()
    a.locator("dialog input[name=active]").uncheck()
    commit(a)
    button(m, "Обновить").click()
    m.wait_for_selector("#login")
    account.locator("button").click()
    a.locator("dialog input[name=active]").check()
    a.select_option("dialog select[name=role]", "finance")
    commit(a)
    new = login("of.leto", "Staff-2026")
    expect(new.locator("#title")).to_have_text("Счета и платежи")
    passed("Блокировка активного менеджера и повторный вход бухгалтером")
    button(a, "Конфликты").click()
    a.wait_for_selector(".admin details summary")
    a.locator(".admin details summary").first.click()
    button(a, "Отметить решение").click()
    a.fill("#f_note", "Сохранена первая версия заявки")
    commit(a)
    a.locator(".admin details summary").first.click()
    expect(a.locator(".admin details").first).to_contain_text(
        "Сохранена первая версия заявки"
    )
    passed("Разбор конфликта повторной заявки в панели администратора")
    assert not errors, errors
    (out / "roles-ui.json").write_text(
        json.dumps(
            dict(order=key, checks=checks, errors=errors), ensure_ascii=False, indent=2
        )
    )


server = subprocess.Popen(
    [
        sys.executable,
        "-m",
        "uvicorn",
        "app:app",
        "--port",
        port,
        "--log-level",
        "warning",
    ]
)
try:
    for _ in range(80):
        try:
            urllib.request.urlopen(url).close()
            break
        except OSError:
            time.sleep(0.2)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM"),
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        try:
            run()
        except Exception:
            for i, page in enumerate(pages):
                if not page.is_closed():
                    try:
                        page.screenshot(
                            path=str(out / f"role-failed-{i}.png"), timeout=1500
                        )
                    except Exception:
                        pass
            raise
        finally:
            browser.close()
finally:
    server.terminate()
    server.wait(timeout=15)
