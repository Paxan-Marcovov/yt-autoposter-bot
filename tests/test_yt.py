"""YouTube: вход кодом, загрузка, очередь, расписание и кнопки — на локальной имитации Google: python -m tests.test_yt"""
import asyncio, itertools, json, os, tempfile, time
os.environ.update(BOT_TOKEN="1:x", ADMIN_IDS="111111111", DATA_DIR=tempfile.mkdtemp())
from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import Update, Message, Chat, User, CallbackQuery
from pathlib import Path
from app import yt, ytbot, bot as bm

ADMIN = 111111111
G = {"polls": 0, "uploaded": [], "fail_quota": False}


async def device(req):
    d = await req.post(); assert d["scope"] == yt.SCOPE
    return web.json_response({"device_code": "dc", "user_code": "ABCD-EFGH", "verification_url": "https://www.google.com/device", "interval": 0, "expires_in": 60})


async def token(req):
    d = await req.post()
    if d["grant_type"].endswith("device_code"):
        G["polls"] += 1
        if G["polls"] < 2:
            return web.json_response({"error": "authorization_pending"}, status=428)
        return web.json_response({"access_token": "at", "refresh_token": "rt", "expires_in": 3600})
    assert d["refresh_token"] == "rt"
    return web.json_response({"access_token": "at2", "expires_in": 3600})


async def channels(req):
    assert req.headers["Authorization"].startswith("Bearer ")
    return web.json_response({"items": [{"snippet": {"title": "Test Channel"}}]})


async def upload_init(req):
    if G["fail_quota"]:
        return web.json_response({"error": {"message": "quota", "errors": [{"reason": "quotaExceeded"}]}}, status=403)
    meta = await req.json()
    assert meta["status"]["privacyStatus"] in ("public", "unlisted", "private") and "#shorts" in meta["snippet"]["title"]
    G["meta"] = meta
    return web.Response(headers={"Location": str(req.url.with_path("/put"))})


async def upload_put(req):
    body = await req.read()
    G["uploaded"].append(len(body))
    return web.json_response({"id": f"vid{len(G['uploaded'])}"})


ids = itertools.count(100); sent = []
CH = Chat(id=ADMIN, type="private")


class Mock(BaseSession):
    async def make_request(self, bot, method, timeout=None):
        sent.append(method)
        if isinstance(method, AnswerCallbackQuery): return True
        return Message(message_id=next(ids), date=int(time.time()), chat=CH, text=getattr(method, "text", "") or "").as_(bot)
    async def stream_content(self, *a, **k): yield b""
    async def close(self): pass


msg = lambda t: Update(update_id=next(ids), message=Message(message_id=next(ids), date=int(time.time()), chat=CH, from_user=User(id=ADMIN, is_bot=False, first_name="t"), text=t))
cb = lambda d: Update(update_id=next(ids), callback_query=CallbackQuery(id=str(next(ids)), from_user=User(id=ADMIN, is_bot=False, first_name="t"), chat_instance="c", data=d, message=Message(message_id=1, date=int(time.time()), chat=CH, text="x")))
def texts(): return [m.text for m in sent if isinstance(m, (SendMessage, EditMessageText))]
def last(): return texts()[-1]


async def main():
    app = web.Application(client_max_size=100 * 1024 * 1024)
    app.router.add_post("/device", device); app.router.add_post("/token", token); app.router.add_get("/channels", channels)
    app.router.add_post("/upload", upload_init); app.router.add_put("/put", upload_put)
    runner = web.AppRunner(app); await runner.setup(); site = web.TCPSite(runner, "127.0.0.1", 18765); await site.start()
    base = "http://127.0.0.1:18765"
    yt.DEVICE_URL, yt.TOKEN_URL, yt.CHANNELS_URL, yt.UPLOAD_URL = base + "/device", base + "/token", base + "/channels", base + "/upload"

    bot = Bot("1:x", session=Mock(), default=DefaultBotProperties(parse_mode="HTML"))
    dp = Dispatcher(storage=MemoryStorage())
    dp.message.outer_middleware(bm.OnlyAdmins()); dp.callback_query.outer_middleware(bm.OnlyAdmins())
    dp.include_router(bm.r); dp.include_router(ytbot.r)
    go = lambda u: dp.feed_update(bot, u)

    await go(cb("y")); assert "Не подключено" in last()
    await go(cb("y:guide")); assert "TVs and Limited Input" in texts()[-1]
    await go(cb("y:connect")); await go(msg("abc")); assert "не похоже" in last()
    await go(msg("123-abc.apps.googleusercontent.com")); await go(msg("GOCSPX-secret"))
    assert "ABCD-EFGH" in last(), last()
    for _ in range(50):
        await asyncio.sleep(0.1)
        if yt.connected(): break
    await asyncio.sleep(0.3)
    d = yt.load(); assert d["refresh_token"] == "rt" and d["channel"] == "Test Channel", d
    assert any("YouTube подключён" in t for t in texts())
    assert (Path(os.environ["DATA_DIR"]) / "yt.json").exists()

    # настройки
    await go(cb("y:t:mode")); assert yt.load()["mode"] == "auto"
    await go(cb("y:t:mode")); await go(cb("y:t:mode")); assert yt.load()["mode"] == "button"
    await go(cb("y:v:slots")); await go(msg("25:00")); assert "Не понял" in last()
    await go(msg("9.30 21:00")); assert yt.load()["slots"] == "09:30, 21:00"
    await go(cb("y:v:daily_limit")); await go(msg("2")); assert yt.load()["daily_limit"] == 2

    # видео после обработки -> кнопки
    vid = Path(tempfile.mkdtemp()) / "out.mp4"; vid.write_bytes(b"\x00" * 3_000_000)
    await bm.add_to_youtube(bot, ADMIN, vid)
    item = yt.queue()[0]; assert item["hold"] and item["meta"]["title"] == "Новое видео #shorts"
    await go(cb(f"yq:q:{item['id']}")); assert yt.get(item["id"])["hold"] is False
    await bm.add_to_youtube(bot, ADMIN, vid)
    item2 = [x for x in yt.queue() if x["hold"]][0]
    await go(cb(f"yq:no:{item2['id']}")); assert yt.get(item2["id"]) is None
    await bm.add_to_youtube(bot, ADMIN, vid)
    item3 = [x for x in yt.queue() if x["hold"]][0]
    await go(cb(f"yq:now:{item3['id']}"))
    for _ in range(50):
        await asyncio.sleep(0.1)
        if G["uploaded"]: break
    await asyncio.sleep(0.3)
    assert G["uploaded"] == [3_000_000] and yt.get(item3["id"]) is None, texts()[-3:]
    assert any("youtu.be/vid1" in t for t in texts())

    # своё описание и название для конкретного ролика
    await bm.add_to_youtube(bot, ADMIN, vid)
    it_d = [x for x in yt.queue() if x["hold"]][0]
    await go(cb(f"yq:d:{it_d['id']}")); assert "описание" in last()
    await go(msg("Мой текст"))
    m_ = yt.get(it_d["id"])["meta"]
    assert m_["description"].startswith("Мой текст"), m_
    await go(cb(f"yq:t:{it_d['id']}")); await go(msg("Как получить номер за 10 секунд"))
    assert yt.get(it_d["id"])["meta"]["title"] == "Как получить номер за 10 секунд #shorts" and "Выложить?" in last()
    assert yt.load()["tags"] == "shorts,шортс"
    yt.dequeue(it_d["id"])

    # подпись к видео становится названием
    it_c = await bm.add_to_youtube(bot, ADMIN, vid, "Лучший момент")
    assert it_c["meta"]["title"] == "Лучший момент #shorts", it_c["meta"]
    yt.dequeue(it_c["id"])
    # чужой пользователь — бот молчит
    n = len(sent)
    await go(Update(update_id=next(ids), message=Message(message_id=next(ids), date=int(time.time()), chat=Chat(id=7, type="private"), from_user=User(id=7, is_bot=False, first_name="x"), text="/start")))
    assert len(sent) == n
    await go(msg("/start")); assert "Автовыкладка в YouTube" in last()

    # расписание
    lt = lambda h, m: time.struct_time((2026, 11, 23, h, m, 0, 0, 327, 0))
    d = yt.load()
    assert yt.due_slot(d, lt(9, 35), "") == "2026-11-23 09:30" and yt.due_slot(d, lt(9, 35), "2026-11-23 09:30") is None
    assert yt.due_slot(d, lt(10, 0), "") is None
    ok = await ytbot.upload_item(bot, [x for x in yt.queue() if not x["hold"]][0])
    assert ok and len(G["uploaded"]) == 2
    # лимит в сутки (2) исчерпан
    await bm.add_to_youtube(bot, ADMIN, vid); it = yt.queue()[0]; it["hold"] = False; yt.put(it)
    assert await ytbot.upload_item(bot, it) is False and "лимит" in last() and yt.get(it["id"])
    # «Сейчас» при исчерпанном лимите -> ролик сам встаёт в расписание (не ждёт кнопки)
    await bm.add_to_youtube(bot, ADMIN, vid); hb = [x for x in yt.queue() if x["hold"]][0]
    assert await ytbot.upload_item(bot, hb) is False and "поставлен в расписание" in last()
    assert yt.get(hb["id"])["hold"] is False
    yt.dequeue(hb["id"])
    # ошибка квоты Google
    d = yt.load(); d["daily_limit"] = 10; yt.save(d); G["fail_quota"] = True
    assert await ytbot.upload_item(bot, it) is False and "суточный лимит загрузок Google" in last() and yt.get(it["id"])
    # очистка «кнопочных», которые никто не нажал
    await bm.add_to_youtube(bot, ADMIN, vid); h = [x for x in yt.queue() if x["hold"]][0]; h["added"] -= 3 * 86400; yt.put(h)
    yt.cleanup(); assert yt.get(h["id"]) is None
    # список роликов в ожидании
    await bm.add_to_youtube(bot, ADMIN, vid); h1 = [x for x in yt.queue() if x["hold"]][0]
    n = len(sent); await go(cb("y")); assert "Ролики в ожидании" in str(sent[n:])
    await go(cb("y:list")); assert "В расписании" in last() and "Ждут вашей кнопки" in last() and "1." in last(), last()
    n = len(sent); await go(cb(f"y:i:{h1['id']}")); assert any(type(m).__name__ == "SendVideo" for m in sent[n:]), sent[n:]
    n = len(sent); await go(cb(f"y:i:{it['id']}")); assert "в расписании" in str(sent[n:]).lower(), sent[n:]
    await go(cb("y:allq")); assert not any(x["hold"] for x in yt.queue()) and "Ждут кнопки: нет" in last()
    await go(cb("y:i:nope")); yt.dequeue(h1["id"])
    await go(cb("y")); assert "Test Channel" in last() and "Последние загрузки" in last()
    await go(cb("y:off")); assert not yt.connected()
    await runner.cleanup()
    print("YOUTUBE: ВСЕ СЦЕНАРИИ ПРОЙДЕНЫ")

asyncio.run(main())
