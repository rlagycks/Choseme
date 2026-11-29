"""Create local credentials without overwriting existing configuration or printing secrets."""

import os
import secrets
from pathlib import Path

path = Path(__file__).resolve().parents[1] / ".env"
try:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    print("Existing .env preserved.")
else:
    with os.fdopen(fd, "w") as output:
        output.write(f"POSTGRES_PASSWORD={secrets.token_hex(24)}\n")
        output.write(f"GORUMI_LOCAL_TOKEN={secrets.token_urlsafe(32)}\n")
        output.write("GORUMI_PORT=18080\n")
    print("Created backend/.env with local credentials.")
