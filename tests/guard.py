import os
from pathlib import Path


def isolated():
    root = Path(__file__).resolve().parents[1]
    if (
        os.getenv("FORMA_LAB") != str(root)
        or not root.name.startswith("forma-lab-")
        or not os.getenv("FORMA_PORTS")
        or os.getenv("COMPOSE_NET")
    ):
        raise SystemExit(
            "Use python run_tests.py or python run_tests.py --ui. Direct runs are disabled to protect your data."
        )
