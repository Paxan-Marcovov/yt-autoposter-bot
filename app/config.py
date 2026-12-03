import os
from pathlib import Path

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_IDS = {int(x) for x in os.environ.get("ADMIN_IDS", "").replace(" ", "").split(",") if x}
API_SERVER = os.environ.get("API_SERVER", "")   # http://tgapi:8081 — локальный сервер Telegram (файлы до 2 ГБ); пусто = обычный (до 20 МБ)
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
WORK = DATA_DIR / "work"
for d in (DATA_DIR, WORK):
    d.mkdir(parents=True, exist_ok=True)
