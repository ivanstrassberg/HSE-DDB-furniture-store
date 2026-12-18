import os

import uvicorn

from seed import load
from setup_db import install

if __name__ == "__main__":
    install()
    load()
    uvicorn.run(
        "app:app",
        host="0.0.0.0" if os.getenv("COMPOSE_NET") else "127.0.0.1",
        port=8000,
    )
