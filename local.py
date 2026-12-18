import os
import subprocess
import sys
from pathlib import Path

root = Path(__file__).parent.resolve() / ".clusters"
binpath = os.getenv("PGBIN", "")
action = sys.argv[1] if len(sys.argv) > 1 else "start"
if action not in ["start", "stop"]:
    raise SystemExit("local.py start | stop")
root.mkdir(exist_ok=True)
for port, name in enumerate(["site", "office", "shop", "shop2"], 5433):
    if len(sys.argv) > 2 and name != sys.argv[2]:
        continue
    if os.getenv("FORMA_LAB"):
        if Path(os.environ["FORMA_LAB"]) != root.parent:
            raise SystemExit("Wrong lab directory")
        port = int(os.environ["FORMA_PORTS"].split(",")[port - 5433])
    folder = root / name

    def call(bin, *args, check=True, folder=folder):
        return subprocess.run(
            [str(Path(binpath) / bin), "-D", str(folder), *args], check=check
        )

    if not folder.exists():
        if action == "stop":
            continue
        pw = root / "init.pw"
        pw.write_text(os.getenv("DB_PASSWORD", "demo_only") + "\n")
        try:
            call(
                "initdb",
                "-U",
                "postgres",
                "-E",
                "UTF8",
                "--locale=C",
                "--auth=scram-sha-256",
                "--pwfile=" + str(pw),
            )
        finally:
            pw.unlink(missing_ok=True)
    running = call("pg_ctl", "status", check=False).returncode == 0
    if action == "start" and not running:
        call(
            "pg_ctl",
            "-l",
            str(root / (name + ".log")),
            "-o",
            f"-p {port} -h 127.0.0.1 -c unix_socket_directories= -c wal_level=logical -c jit=off",
            "start",
        )
    if action == "stop" and running:
        call("pg_ctl", "stop")
