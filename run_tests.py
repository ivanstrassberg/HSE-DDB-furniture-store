import argparse
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent


def ports():
    sockets = []
    try:
        for _ in range(5):
            s = socket.socket()
            sockets.append(s)
            s.bind(("127.0.0.1", 0))
        return [s.getsockname()[1] for s in sockets]
    finally:
        for s in sockets:
            s.close()


def suite(emit, ui=False, out=None, pause_only=False):
    chosen = ports()
    folder = Path(tempfile.mkdtemp(prefix="forma-lab-")).resolve()
    env = os.environ.copy()
    for key in [
        "COMPOSE_NET",
        "PGDATA",
        "PGHOST",
        "PGPORT",
        "PGUSER",
        "PGPASSWORD",
        "PGSERVICE",
    ]:
        env.pop(key, None)
    env.update(
        FORMA_LAB=str(folder),
        FORMA_PORTS=",".join(map(str, chosen)),
        DB_PASSWORD=secrets.token_hex(18),
        PYTHONUNBUFFERED="1",
        PYTHONUTF8="1",
    )
    files = {}

    def run(*cmd):
        with subprocess.Popen(
            [sys.executable, *cmd],
            cwd=folder,
            env=env,
            start_new_session=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        ) as job:
            tail = []
            try:
                for line in job.stdout:
                    tail = (tail + [line.strip()])[-38:]
                    if line.startswith(("PASS ", "UI ")):
                        emit(line.strip())
                if job.wait():
                    raise RuntimeError(" ".join(cmd) + "\n" + "\n".join(tail))
            except BaseException:
                if job.poll() is None:
                    job.terminate()
                raise

    try:
        emit("Подготовка четырёх временных баз")
        for f in BASE.glob("*.py"):
            shutil.copyfile(f, folder / f.name)
        for sub in ("tests", "db", "queries", "web"):
            shutil.copytree(
                BASE / sub, folder / sub, ignore=shutil.ignore_patterns("__pycache__")
            )
        (folder / "evidence").mkdir()
        run("local.py", "start")
        run("setup_db.py")
        run("seed.py")
        if pause_only:
            emit("Проверка предупреждения при паузе в цехе")
            run("tests/paused.py")
            result = json.loads(
                (folder / "evidence/paused.json").read_text(encoding="utf-8")
            )
            return {"clean": True, "evidence": {"paused": result}}
        if ui:
            emit("Браузерный сценарий")
            run("tests/browser.py")
        for file, label in [
            ("check", "Заказ и оплата"),
            ("review", "Остановка и восстановление ЦО"),
            ("fragments", "Репликация и разделение по цехам"),
            ("access", "Проверка ролей и доступа через HTTP"),
            ("distribution", "Проверка публикаций, физических фрагментов и задержек"),
        ]:
            emit(label)
            run("tests/" + file + ".py")
        if ui:
            emit("Одновременная работа сотрудников и покупателя")
            run("tests/roles_ui.py")
            files["roles_ui"] = json.loads(
                (folder / "evidence/roles-ui.json").read_text(encoding="utf-8")
            )
            if len(files["roles_ui"]["checks"]) != 9 or files["roles_ui"]["errors"]:
                raise RuntimeError("Не все сценарии ролей завершены")
        for name in ("results", "review", "fragments", "access", "distribution"):
            files[name] = json.loads(
                (folder / "evidence" / (name + ".json")).read_text(encoding="utf-8")
            )
        tests = [t for f in files.values() for t in f.get("tests", [])]
        if len(tests) != 60 or not all(t["status"] == "PASS" for t in tests):
            raise RuntimeError("Не все проверки пройдены")
    finally:
        if list(folder.glob(".clusters/*/PG_VERSION")):
            run("local.py", "stop")
            if list(folder.glob(".clusters/*/postmaster.pid")):
                raise RuntimeError(
                    "Проверьте остановку временных серверов " + str(folder)
                )
        try:
            if out and (folder / "evidence").exists():
                shutil.copytree(folder / "evidence", out, dirs_exist_ok=True)
        finally:
            shutil.rmtree(folder)
        if folder.exists():
            raise RuntimeError("Не удалось удалить временный каталог")
        emit("Временные базы удалены")
    return {"clean": True, "checks": tests, "evidence": files}


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--pause", action="store_true", help="Run the isolated workshop pause scenario"
    )
    mode.add_argument("--ui", action="store_true", help="Include Playwright/Chromium")
    args = parser.parse_args()

    def abort(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, abort)
    out = BASE / "runs" / (time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3))
    result = suite(lambda s: print(s, flush=True), args.ui, out, args.pause)
    (out / "run.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("PASS pause  |  CLEAN  | " if args.pause else "PASS 60/60  |  CLEAN  | ", out)


if __name__ == "__main__":
    main()
