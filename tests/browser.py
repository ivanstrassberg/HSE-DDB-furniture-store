import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from guard import isolated
from playwright.sync_api import expect, sync_playwright

isolated()


def interrupt(*_):
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, interrupt)
port = os.environ["FORMA_PORTS"].split(",")[4]
out = Path("evidence")
out.mkdir(exist_ok=True)


def snap(name):
    page.screenshot(
        path=str(out / (name + ".png")),
        full_page=name[:2] in ("05", "06", "07", "08", "09", "10"),
    )


def click(sel):
    page.locator(sel).click()


def login(user):
    accounts = {
        "manager": "Order-2026",
        "finance": "Pay-2026",
        "master1": "Shop1-2026",
        "master2": "Shop2-2026",
        "admin": "Forma-2026",
        "demo@example.test": "Demo-2026",
    }
    click("#logout")
    page.wait_for_selector("#login")
    page.fill("#login", user)
    page.fill("#password", accounts[user])
    click("#submit")
    page.wait_for_selector("#screen > *")
    page.evaluate("window.scrollTo(0,0)")


def target(user):
    login(user)
    for _ in range(25):
        entry = page.locator("aside button").filter(has_text=code)
        if entry.count():
            if not page.locator("section h2").first.inner_text().endswith(code):
                entry.first.click()
            expect(page.locator("section h2").first).to_contain_text(code)
            return
        page.wait_for_timeout(400)
        page.get_by_text("Обновить", exact=True).click()
    raise RuntimeError(code)


def stage(num, action):
    click(f"#step{num}{action}")
    if action in ("Повреждено", "Пауза"):
        page.fill(
            "#f_reason",
            "Скол на кромке" if action == "Повреждено" else "Замена инструмента",
        )
        click("#commit")
    expect(page.locator(f"#step{num}{action}")).to_have_count(0)


def submit_pay(amount):
    page.fill("#amount", str(amount))
    click("#pay")
    if amount == 8000:
        expect(page.locator("#amount")).to_have_value("9500")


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
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/").close()
            break
        except OSError:
            time.sleep(0.2)
    with sync_playwright() as pw:
        br = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM") or None,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        page = br.new_page(viewport={"width": 1360, "height": 845})
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            page.goto(f"http://127.0.0.1:{port}/")
            snap("01_login")
            click("#registerTab")
            page.fill("#name", "Александр Петров")
            page.fill("#phone", "0000000000")
            page.fill("#login", "demo@example.test")
            page.fill("#password", "Demo-2026")
            snap("02_registration")
            click("#submit")
            page.wait_for_selector("#add1")
            page.select_option("#c1", "2")
            click("#custom1 summary")
            page.fill("#d1_0", "1520")
            page.fill("#d1_1", "820")
            page.fill("#d1_note", "Скруглить углы столешницы")
            page.fill("#d1_0", "1510")
            click("#add1")
            page.get_by_text("Изменить", exact=True).click()
            page.fill("#change0", "1520")
            click("#applyEdit")
            expect(page.locator("#cart")).to_contain_text("1520 × 820")
            page.fill("#d1_0", "1520")
            page.fill("#q2", "2")
            click("#add2")
            page.reload()
            expect(page.locator("#cart")).to_contain_text("1520 × 820")
            expect(page.locator("#cart")).to_contain_text("2 ×")
            page.evaluate("window.scrollTo(0,0)")
            snap("03_cart")
            page.get_by_text("Описание и фото", exact=True).first.click()
            expect(page.locator("dialog")).to_contain_text("Массив")
            click("dialog button")
            click("#submit")
            expect(page.locator("section h2").first).to_contain_text("Заказ")
            code = page.locator("section h2").first.inner_text().split()[-1]
            order = page.evaluate("id")
            print("UI", order, flush=True)
            target("manager")
            page.fill("#question", "Уточните ширину стола")
            click("#clarify")
            expect(page.locator("#resume")).to_be_visible()
            login("demo@example.test")
            page.get_by_text("Мои заказы", exact=True).click()
            page.wait_for_selector("#response", timeout=15000)
            page.fill("#response", "Нужна ширина 1540 мм")
            click("#reply")
            expect(page.locator("#response")).to_have_count(0)
            target("manager")
            for _ in range(25):
                if "1540 мм" in page.locator("#thread").inner_text():
                    break
                page.wait_for_timeout(350)
                page.get_by_text("Обновить", exact=True).click()
            expect(page.locator("#thread")).to_contain_text("1540 мм")
            click("#resume")
            click("#editor summary")
            page.select_option("#shopId", "2")
            page.fill("#advance", "35")
            page.fill("#edit0_0", "1540")
            page.locator(".line-edit").nth(0).locator("input").nth(1).fill("32000")
            expect(page.locator("#approve")).to_be_disabled()
            page.locator(".line-edit").nth(1).locator("input").nth(1).fill("9000")
            page.screenshot(path=str(out / "04_edit.png"), full_page=True)
            page.get_by_text("Сохранить", exact=True).click()
            expect(page.locator("section .meta").first).to_contain_text("Редакция 2")
            expect(page.locator("#shopId")).to_have_value("2")
            expect(page.locator("#advance")).to_have_value("35")
            page.evaluate("window.scrollTo(0,0)")
            expect(page.locator(".contact")).to_contain_text("demo@example.test")
            snap("05_manager")
            click("#offer")
            expect(page.locator("#offer")).to_have_count(0)
            login("demo@example.test")
            page.get_by_text("Мои заказы", exact=True).click()
            page.wait_for_selector("#consent", timeout=15000)
            snap("05b_consent")
            click("#consent")
            expect(page.locator("#consent")).to_have_count(0)
            target("manager")
            for _ in range(25):
                if page.locator("#approve").count():
                    break
                page.wait_for_timeout(400)
                page.get_by_text("Обновить", exact=True).click()
            expect(page.locator("#shopId")).to_have_value("2")
            expect(page.locator("#advance")).to_have_value("35")
            click("#approve")
            expect(page.locator("#approve")).to_have_count(0)
            target("finance")
            submit_pay(8000)
            page.evaluate(
                "()=>{window.print=()=>{window.printed=document.querySelector('#printSheet').textContent}}"
            )
            page.get_by_text("Печать счёта", exact=True).first.click()
            assert "Счёт" in page.evaluate("window.printed") and "₽" in page.evaluate(
                "window.printed"
            )
            snap("06_partial")
            login("demo@example.test")
            page.get_by_text("Мои заказы", exact=True).click()
            expect(page.locator("section .info").first).to_contain_text(
                re.compile("9.500"), timeout=15000
            )
            snap("06b_buyer")
            target("finance")
            submit_pay(9500)
            expect(page.locator("#pay")).to_have_count(0)
            login("master1")
            expect(page.locator("aside button").filter(has_text=code)).to_have_count(0)
            target("master2")
            expect(page.locator("section").first).to_contain_text("1540 × 820")
            expect(page.locator("section").first).to_contain_text("Скруглить углы")
            expect(page.locator("section").first).to_contain_text("M-001")
            page.evaluate(
                "()=>{window.print=()=>{window.printed=document.querySelector('#printSheet').textContent}}"
            )
            click("#printSpec")
            assert "M-001" in page.evaluate(
                "window.printed"
            ) and "₽" not in page.evaluate("window.printed")
            page.check("#individual")
            snap("07_accept")
            click("#accept")
            page.wait_for_selector("#step1Начато")
            for num in (1, "2_2"):
                stage(num, "Начато")
                stage(num, "Готово")
                stage(num, "Передано")
            stage("2_1", "Начато")
            stage("2_1", "Пауза")
            stage("2_1", "Продолжено")
            stage("2_1", "Готово")
            stage("2_1", "Повреждено")
            expect(page.locator("section").first).to_contain_text("Шт. 2 · Передано")
            expect(page.locator("section").first).to_contain_text("Попытка 2")
            snap("08_retry")
            stage("2_1", "Начато")
            stage("2_1", "Готово")
            stage("2_1", "Передано")
            target("finance")
            for _ in range(35):
                if page.locator("#pay").count():
                    break
                page.wait_for_timeout(350)
                page.get_by_text("Обновить", exact=True).click()
            expect(page.locator("#amount")).to_have_value("32500")
            snap("09_balance")
            submit_pay(32500)
            expect(page.locator("#pay")).to_have_count(0)
            login("demo@example.test")
            page.get_by_text("Мои заказы", exact=True).click()
            expect(page.locator("section .tag")).to_have_text("Закрыт", timeout=15000)
            expect(page.locator("section tbody tr").first).to_contain_text(
                re.compile("32.000")
            )
            expect(page.locator("section tbody tr").nth(1)).to_contain_text(
                re.compile("9.000")
            )
            click("#original summary")
            expect(page.locator("#original")).to_contain_text("1520 × 820")
            click("#timeline summary")
            snap("10_closed")
            login("admin")
            snap("11_admin")
            click("#model1")
            expect(page.locator("#f_артикул")).to_have_value("M-001")
            page.screenshot(path=str(out / "11b_model.png"))
            page.set_input_files(
                "#photos",
                dict(
                    name="Стол.png",
                    mimeType="image/png",
                    buffer=page.locator("dialog img").first.screenshot(),
                ),
            )
            click("#commit")
            expect(page.locator("dialog")).to_have_count(0)
            click("#model1")
            expect(page.locator("dialog img")).to_have_count(2)
            page.locator('input[name="remove1"]').check()
            click("#commit")
            expect(page.locator("dialog")).to_have_count(0)
            for tab, selector in (
                ("Справочники", "#refTable"),
                ("Сотрудники", "section .line"),
                ("Учётные записи", "#newAccount"),
            ):
                page.get_by_text(tab, exact=True).first.click()
                page.wait_for_selector(selector)
            snap("11c_access")
            page.get_by_text("Каталог", exact=True).first.click()
            page.wait_for_selector("#p2")
            page.fill("#p2", "10150")
            page.fill("#p3", "45001")
            page.evaluate("notice()")
            click("#save3")
            expect(page.locator("#msg")).to_have_text("Изменения сохранены")
            expect(page.locator("#p2")).to_have_value("10150")
            page.fill("#p2", "10000")
            click("#publish")
            expect(page.locator("#msg")).to_have_text("Изменения опубликованы")
            login("demo@example.test")
            for _ in range(35):
                if re.search(
                    "45.001", page.locator("#products .price").nth(2).inner_text()
                ):
                    break
                page.wait_for_timeout(350)
                page.get_by_text("Обновить", exact=True).click()
            expect(page.locator("#products .price").nth(2)).to_have_text(
                re.compile("45.001")
            )
            login("admin")
            page.fill("#p3", "45000")
            page.evaluate("notice()")
            click("#save3")
            expect(page.locator("#msg")).to_have_text("Изменения сохранены")
            click("#publish")
            expect(page.locator("#msg")).to_have_text("Изменения опубликованы")
            click("#demo")
            page.wait_for_selector("#nodes section")
            page.select_option("#order", order)
            expect(page.locator("#trace div b").nth(2)).to_have_text("Нет записи")
            expect(page.locator("#trace div b").nth(3)).to_have_text("Этапов · 18")
            expect(page.locator("#active")).to_have_text("6 из 6 активны")
            for node in ("site", "office", "shop", "shop2"):
                click(f"button[data-node={node}]")
                page.wait_for_function(
                    "n=>document.querySelector('#notice').textContent.startsWith(titles[n]+' ·')",
                    arg=node,
                )
            click("#refresh")
            expect(page.locator("#notice")).to_be_empty(timeout=15000)
            expect(page.locator("#topology")).to_contain_text("10 из 10")
            expect(page.locator("#pending")).to_contain_text("статусы сайта 0")
            expect(page.locator("#diff")).to_have_text("Расхождений нет")
            expect(page.locator("#matrix tbody tr")).to_have_count(8)
            expect(page.locator("#copies tbody tr")).to_have_count(8)
            expect(page.locator("#applied")).to_contain_text("Все 8 таблиц")
            click("#audit")
            expect(page.locator("#result .pill")).to_have_count(3)
            expect(page.locator("#result .bad")).to_have_count(0)
            page.screenshot(path=str(out / "12_demo.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            for selector in ("#liveBtn", "#labBtn"):
                click(selector)
                if page.evaluate("document.documentElement.scrollWidth>innerWidth"):
                    raise AssertionError("Mobile layout")
            click("#logout")
            page.wait_for_selector("#login")
            snap("13_mobile")
            assert not errors, errors
            (out / "browser.txt").write_text(
                "PASS | "
                + order
                + " | login + registration | 1520 to 1540 mm | shop 2 | 32000 + 2 x 9000 | 8000 + 9500 + 32500 | individual units, pause, 2 attempts for chair 1, 18 events | Z1-Z4 OK | catalog edit OK"
            )
        except Exception:
            print(page.locator("body").inner_text()[:750])
            snap("failed")
            raise
        finally:
            br.close()
finally:
    server.terminate()
    server.wait(timeout=15)
