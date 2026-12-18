import os, sys, json, time, subprocess
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from guard import isolated

isolated()
from playwright.sync_api import sync_playwright
from storage import connect, val
import seed, orders, sync, app

k = seed.key(101)
with connect("office") as c:
    orders.approve(c, k, 35, 1, shop=1)
    orders.pay(
        c, k, "Аванс", val(c, "select долг from долги where заказ=%s", k), "PAUSE-1"
    )


def wait_for(node, q):
    for _ in range(160):
        with connect(node) as c:
            if val(c, q, k):
                return
        time.sleep(0.15)
    raise TimeoutError(q)


wait_for("shop", "select 1 from выпуск where заказ=%s")
with connect("shop") as c:
    sync.receive_batch(c, k)
    sync.step(c, k, 1, 1, "Начато")
    sync.step(c, k, 1, 1, "Пауза", note="Нет материала")
port = os.environ["FORMA_PORTS"].split(",")[4]
url = f"http://127.0.0.1:{port}/"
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
report = {}
try:
    wait_for(
        "site",
        "select 1 from полученное_состояние where заказ=%s and состояние='Приостановлен' and сверка is not null",
    )
    with connect("office", "postgres", True) as c:
        c.execute("alter subscription sub_shop_office disable")
        try:
            for _ in range(100):
                if not val(
                    c,
                    "select 1 from pg_stat_subscription where subname='sub_shop_office' and pid is not null",
                ):
                    break
                time.sleep(0.1)
            if val(
                c,
                "select 1 from pg_stat_subscription where subname='sub_shop_office' and pid is not null",
            ):
                raise TimeoutError("Подписка продолжает работать")
            with connect("shop") as s:
                sync.step(s, k, 1, 1, "Продолжено")
            print(
                "UI Работы возобновлены на локальном узле. Обратная подписка отключена",
                flush=True,
            )
            with sync_playwright() as pw:
                br = pw.chromium.launch(
                    executable_path=os.getenv("CHROMIUM"),
                    args=["--no-sandbox", "--disable-dev-shm-usage"],
                )
                p = br.new_page()
                p.set_default_timeout(12000)
                p.goto(url)
                p.fill("#login", "client1@example.test")
                p.fill("#password", "Client-2026")
                p.click("#submit")
                p.get_by_text("Мои заказы", exact=True).first.click()
                p.wait_for_selector(".tag")
                p.wait_for_function(
                    "()=>data.selected.состояние==='Приостановлен' && Date.now()-Date.parse(data.selected.сверка)>33000",
                    timeout=50000,
                )
                p.get_by_text("Обновить", exact=True).first.click()
                p.wait_for_timeout(1200)
                report = p.evaluate(
                    "()=>({state:data.selected.состояние, seconds:(Date.now()-Date.parse(data.selected.сверка))/1000,staleOffice:data.stale,alert:document.getElementById('msg').textContent})"
                )
                print("UI", report, flush=True)
                if (
                    report["staleOffice"]
                    or report["seconds"] < 30
                    or not report["alert"].startswith("Статус давно")
                ):
                    raise AssertionError(report)
                br.close()
        finally:
            c.execute("alter subscription sub_shop_office enable")
    wait_for(
        "site",
        "select 1 from полученное_состояние where заказ=%s and состояние='В работе'",
    )
    report["recovered"] = app.read("client", seed.key(1), k)["selected"]["состояние"]
    if report["recovered"] != "В работе":
        raise AssertionError(report)
    print("UI восстановление", report["recovered"], flush=True)
    Path("evidence/paused.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2)
    )
finally:
    server.terminate()
    server.wait(20)
