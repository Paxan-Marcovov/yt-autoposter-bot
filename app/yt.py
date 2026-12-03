"""YouTube: вход через Google «код на устройстве», загрузка видео (resumable upload), очередь и расписание.

Официальный YouTube Data API v3. Ключи (client_id/secret, refresh_token) хранятся в data/yt.json (доступ только у контейнера).
Пока проект Google не прошёл проверку (audit), YouTube делает загруженные через API видео приватными — это ограничение Google.
"""
import asyncio
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import aiohttp

from .config import DATA_DIR

CFG = DATA_DIR / "yt.json"
QUEUE_DIR = DATA_DIR / "ytq"
QUEUE_DIR.mkdir(parents=True, exist_ok=True)
SCOPE = "https://www.googleapis.com/auth/youtube"  # вход «кодом на устройстве» Google разрешает только этот scope
# адреса Google (в тестах подменяются на локальную имитацию)
DEVICE_URL = "https://oauth2.googleapis.com/device/code"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
DEFAULTS = {
    "client_id": "", "client_secret": "", "refresh_token": "", "channel": "",
    "mode": "button",            # button — кнопка под видео | auto — сразу в очередь | off
    "privacy": "public",         # public | unlisted | private
    "title": "{text} #shorts",
    "text": "Новое видео",
    "description": "Подписывайтесь на канал!\n\n#shorts",
    "tags": "shorts,шортс",
    "slots": "12:00, 18:00",     # когда выкладывать из очереди (по серверному времени)
    "daily_limit": 6,            # лимит Google по умолчанию ~6 загрузок в сутки
    "log": [],                   # последние загрузки: [{ts, title, id, ok, err}]
}
_access = {"token": "", "exp": 0.0}


def load() -> dict:
    d = dict(DEFAULTS)
    if CFG.exists():
        try:
            d.update(json.loads(CFG.read_text(encoding="utf-8")))
        except Exception:
            pass
    return d


def save(d: dict):
    CFG.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        CFG.chmod(0o600)
    except Exception:
        pass


def connected(d=None) -> bool:
    d = d or load()
    return bool(d["client_id"] and d["client_secret"] and d["refresh_token"])


class YTError(Exception):
    pass


# ---------- вход: код на устройстве ----------
async def device_start(d: dict) -> dict:
    async with aiohttp.ClientSession() as s:
        async with s.post(DEVICE_URL, data={"client_id": d["client_id"], "scope": SCOPE}) as r:
            j = await r.json()
    if "device_code" not in j:
        raise YTError(j.get("error_description") or j.get("error") or str(j))
    return j  # user_code, verification_url, device_code, interval, expires_in


async def device_poll(d: dict, dev: dict) -> str:
    """Ждёт, пока пользователь введёт код. -> refresh_token."""
    interval = int(dev.get("interval", 5))
    deadline = time.time() + int(dev.get("expires_in", 1800))
    async with aiohttp.ClientSession() as s:
        while time.time() < deadline:
            await asyncio.sleep(interval)
            async with s.post(TOKEN_URL, data={
                    "client_id": d["client_id"], "client_secret": d["client_secret"], "device_code": dev["device_code"],
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code"}) as r:
                j = await r.json()
            if "refresh_token" in j:
                _access.update(token=j["access_token"], exp=time.time() + int(j.get("expires_in", 3600)) - 60)
                return j["refresh_token"]
            err = j.get("error")
            if err == "slow_down":
                interval += 5
            elif err != "authorization_pending":
                raise YTError({"access_denied": "вход отменён", "expired_token": "код устарел — начните заново"}.get(err, j.get("error_description") or err))
    raise YTError("время на ввод кода вышло")


async def token(d: dict) -> str:
    if _access["token"] and time.time() < _access["exp"]:
        return _access["token"]
    async with aiohttp.ClientSession() as s:
        async with s.post(TOKEN_URL, data={
                "client_id": d["client_id"], "client_secret": d["client_secret"],
                "refresh_token": d["refresh_token"], "grant_type": "refresh_token"}) as r:
            j = await r.json()
    if "access_token" not in j:
        raise YTError("Google не принял вход (" + (j.get("error_description") or j.get("error") or "?") +
                      "). Переподключите YouTube в меню бота.")
    _access.update(token=j["access_token"], exp=time.time() + int(j.get("expires_in", 3600)) - 60)
    return _access["token"]


async def channel_title(d: dict) -> str:
    t = await token(d)
    async with aiohttp.ClientSession() as s:
        async with s.get(CHANNELS_URL, params={"part": "snippet", "mine": "true"},
                         headers={"Authorization": f"Bearer {t}"}) as r:
            j = await r.json()
    items = j.get("items") or []
    if not items:
        raise YTError("к этому Google-аккаунту не привязан YouTube-канал")
    return items[0]["snippet"]["title"]


# ---------- загрузка ----------
def render_meta(d: dict, part: int = 0, total: int = 0) -> dict:
    text = d["text"] + (f" — часть {part}" if total > 1 else "")
    title = d["title"].replace("{text}", text).replace("{n}", str(part or 1)).replace("{date}", datetime.now().strftime("%d.%m"))[:100]
    return {"title": title, "description": d["description"][:4900],
            "tags": [t.strip() for t in d["tags"].split(",") if t.strip()][:30]}


async def upload(d: dict, path: Path, meta: dict, on_progress=None) -> str:
    """-> id видео."""
    t = await token(d)
    body = {"snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"], "categoryId": "22"},
            "status": {"privacyStatus": d["privacy"], "selfDeclaredMadeForKids": False}}
    size = path.stat().st_size
    timeout = aiohttp.ClientTimeout(total=3600)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        async with s.post(UPLOAD_URL,
                          params={"uploadType": "resumable", "part": "snippet,status"},
                          headers={"Authorization": f"Bearer {t}", "Content-Type": "application/json; charset=UTF-8",
                                   "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
                          data=json.dumps(body, ensure_ascii=False).encode()) as r:
            if r.status != 200:
                raise YTError(_api_err(await r.text(), r.status))
            url = r.headers["Location"]

        async def chunks():
            sent = 0
            with open(path, "rb") as f:
                while True:
                    b = f.read(1024 * 1024)
                    if not b:
                        break
                    sent += len(b)
                    if on_progress:
                        await on_progress(sent / size)
                    yield b

        async with s.put(url, data=chunks(), headers={"Content-Type": "video/mp4", "Content-Length": str(size)}) as r:
            txt = await r.text()
            if r.status not in (200, 201):
                raise YTError(_api_err(txt, r.status))
            return json.loads(txt)["id"]


def _api_err(txt: str, status: int) -> str:
    try:
        e = json.loads(txt)["error"]
        reason = (e.get("errors") or [{}])[0].get("reason", "")
        return {"quotaExceeded": "исчерпан суточный лимит загрузок Google — продолжу завтра",
                "uploadLimitExceeded": "YouTube временно ограничил загрузки на канале",
                "youtubeSignupRequired": "у аккаунта нет YouTube-канала"}.get(reason, f"{status}: {e.get('message', txt[:200])}")
    except Exception:
        return f"{status}: {txt[:200]}"


# ---------- очередь ----------
def queue() -> list[dict]:
    out = []
    for m in sorted(QUEUE_DIR.glob("*.json")):
        try:
            q = json.loads(m.read_text(encoding="utf-8"))
            if (QUEUE_DIR / q["file"]).exists():
                out.append(q)
        except Exception:
            pass
    return out


def enqueue(src: Path, meta: dict, chat: int, hold: bool = False) -> dict:
    jid = time.strftime("%Y%m%d%H%M%S") + "_" + uuid.uuid4().hex[:6]
    dst = QUEUE_DIR / f"{jid}.mp4"
    import shutil
    shutil.copy(src, dst)
    q = {"id": jid, "file": dst.name, "meta": meta, "chat": chat, "added": time.time(), "hold": hold}
    (QUEUE_DIR / f"{jid}.json").write_text(json.dumps(q, ensure_ascii=False), encoding="utf-8")
    return q


def get(jid: str) -> dict | None:
    m = QUEUE_DIR / f"{jid}.json"
    return json.loads(m.read_text(encoding="utf-8")) if m.exists() else None


def put(q: dict):
    (QUEUE_DIR / f"{q['id']}.json").write_text(json.dumps(q, ensure_ascii=False), encoding="utf-8")


def cleanup(max_hold_days: float = 2):
    """Ролики, которые так и не отправили в YouTube кнопкой, удаляются через 2 дня."""
    for q in queue():
        if q.get("hold") and time.time() - q["added"] > max_hold_days * 86400:
            dequeue(q["id"])


def dequeue(jid: str):
    for p in QUEUE_DIR.glob(f"{jid}.*"):
        p.unlink(missing_ok=True)


def uploaded_today(d: dict) -> int:
    day = time.time() - 86400
    return sum(1 for x in d["log"] if x.get("ok") and x["ts"] > day)


def log_result(d: dict, title: str, vid: str = "", err: str = ""):
    d["log"] = ([{"ts": time.time(), "title": title, "id": vid, "ok": bool(vid), "err": err}] + d["log"])[:30]
    save(d)


def due_slot(d: dict, now: time.struct_time, last_slot: str) -> str | None:
    today = time.strftime("%Y-%m-%d", now)
    hm = now.tm_hour * 60 + now.tm_min
    for t in (d["slots"] or "").replace(" ", "").split(","):
        try:
            h, m = map(int, t.split(":"))
        except ValueError:
            continue
        slot = f"{today} {h:02d}:{m:02d}"
        if 0 <= hm - (h * 60 + m) <= 15 and slot > last_slot:
            return slot
    return None
