"""Generate credentials once for this checkout, never print their values."""

import os
import secrets
from pathlib import Path

path = Path(__file__).resolve().parents[1] / ".env"
try:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    pass
else:
    with os.fdopen(fd, "w") as config:
        for name in ("REGISTR_DB_PASSWORD", "REGISTR_DEMO_TOKEN"):
            config.write(f"{name}={secrets.token_hex(32)}\n")
    print("Локальная конфигурация создана в .env")
