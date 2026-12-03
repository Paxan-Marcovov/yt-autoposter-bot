"""Меню «▶️ YouTube»: подключение канала, шаблоны, очередь и расписание выкладки."""
import asyncio
import html
import logging
import time
from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from . import yt
from .bot import BACK, edit, kb

r = Router()
e = html.escape
log = logging.getLogger("yt")
MODE = {"button": "кнопка под видео", "auto": "сразу в очередь", "off": "выключено"}
PRIV = {"public": "открытый", "unlisted": "по ссылке", "private": "приватный"}

GUIDE = (
    "📖 <b>Как получить ключи Google (один раз, ~15 минут)</b>\n\n"
    "1. Откройте https://console.cloud.google.com → войдите тем Google-аккаунтом, где ваш YouTube-канал.\n"
    "2. Вверху «Выбрать проект» → <b>Новый проект</b> → любое название → Создать.\n"
    "3. Меню ☰ → <b>APIs & Services → Library</b> → найдите <b>YouTube Data API v3</b> → <b>Enable</b>.\n"
    "4. <b>APIs & Services → OAuth consent screen</b> (или «Google Auth Platform»): тип <b>External</b>, "
    "название приложения любое, ваша почта → сохранить. Затем <b>Publish app / В производство</b> "
    "(иначе вход будет слетать каждые 7 дней).\n"
    "5. <b>APIs & Services → Credentials → Create credentials → OAuth client ID</b>, тип "
    "<b>TVs and Limited Input devices</b> (Телевизоры и устройства с ограниченным вводом) → Create.\n"
    "6. Скопируйте <b>Client ID</b> и <b>Client secret</b> и нажмите в боте «🔗 Подключить канал».\n\n"
    "При входе Google покажет «Приложение не проверено» — это ваше же приложение: «Дополнительно» → «Перейти».\n\n"
    "⚠️ Пока Google не проверил проект, видео, загруженные через API, будут <b>приватными</b>. Чтобы выходили открытыми — "
    "подайте бесплатную заявку: https://support.google.com/youtube/contact/yt_api_form (YouTube API Services — Audit). "
    "До одобрения бот всё равно заливает ролики, а открыть их можно в YouTube Studio одним нажатием.")


class Y(StatesGroup):
    cid = State(); secret = State(); value = State(); item = State()


def view():
    d = yt.load()
    if yt.connected(d):
        st = f"✅ Канал: <b>{e(d['channel'] or 'подключён')}</b>"
    elif d["client_id"]:
        st = "⚠️ Ключи есть, но вход не завершён — нажмите «🔗 Подключить канал»"
    else:
        st = "❌ Не подключено — сначала «📖 Как получить ключи»"
    q = yt.queue()
    wait, hold = [x for x in q if not x.get("hold")], [x for x in q if x.get("hold")]
    last = "\n".join(f"{'✅' if x['ok'] else '❌'} {time.strftime('%d.%m %H:%M', time.localtime(x['ts']))} {e(x['title'][:40])}"
                     + (f" — {e(x['err'][:80])}" if x.get("err") else "") for x in d["log"][:5]) or "пока не было"
    t = (f"▶️ <b>YouTube</b>\n{st}\n\n"
         f"Режим: <b>{MODE[d['mode']]}</b> · видимость: <b>{PRIV[d['privacy']]}</b>\n"
         f"Выкладка по расписанию: <b>{e(d['slots'])}</b> (по одному ролику), лимит в сутки: <b>{d['daily_limit']}</b>\n"
         f"Сегодня загружено: {yt.uploaded_today(d)} · в очереди: <b>{len(wait)}</b>" + (f", ждут кнопки: {len(hold)}" if hold else "") + "\n\n"
         f"Название: <code>{e(d['title'])}</code> ({{text}} = «{e(d['text'])}»)\n\n<b>Последние загрузки:</b>\n{last}")
    return t, kb([("🔗 Подключить канал", "y:connect"), ("📖 Как получить ключи", "y:guide")],
                 [(f"⚙️ {MODE[d['mode']]}", "y:t:mode"), (f"👁 {PRIV[d['privacy']]}", "y:t:privacy")],
                 [("🕐 Время выкладки", "y:v:slots"), ("🔢 Лимит", "y:v:daily_limit")],
                 [("✏️ Текст названия", "y:v:text"), ("📝 Описание", "y:v:description"), ("🏷 Теги", "y:v:tags")],
                 [(f"📋 Ролики в ожидании ({len(q)})", "y:list")],
                 [("🚀 Выложить следующий сейчас", "y:next"), ("🗑 Очистить очередь", "y:clear")],
                 [("🔌 Отключить", "y:off")] if d["refresh_token"] else [], [("🔄 Обновить", "y")], BACK)


@r.callback_query(F.data == "y")
async def menu(q: CallbackQuery, state: FSMContext):
    await state.clear()
    await edit(q, *view())


@r.callback_query(F.data == "y:guide")
async def guide(q: CallbackQuery):
    await q.message.answer(GUIDE, disable_web_page_preview=True, reply_markup=kb([("🔗 Подключить канал", "y:connect")], [("▶️ YouTube", "y")]))
    await q.answer()


TOG = {"mode": list(MODE), "privacy": list(PRIV)}


@r.callback_query(F.data.startswith("y:t:"))
async def toggle(q: CallbackQuery, state: FSMContext):
    k = q.data[4:]
    d = yt.load()
    d[k] = TOG[k][(TOG[k].index(d[k]) + 1) % len(TOG[k])]
    yt.save(d)
    await menu(q, state)


ASK = {"slots": "Во сколько выкладывать (по одному ролику на каждое время)? Через запятую, например <code>10:00, 15:00, 20:00</code>",
       "daily_limit": "Максимум загрузок в сутки (Google по умолчанию разрешает ~6). Число 1–50:",
       "text": "Основной текст названия (подставляется в {text}). Например: <code>Смешной момент со стрима</code>",
       "description": "Описание под видео (ссылки, хештеги):",
       "tags": "Теги через запятую:"}


@r.callback_query(F.data.startswith("y:v:"))
async def ask(q: CallbackQuery, state: FSMContext):
    k = q.data[4:]
    await state.set_state(Y.value)
    await state.update_data(key=k)
    await edit(q, ASK[k] + f"\n\nСейчас: <code>{e(str(yt.load()[k]))}</code>\nОтмена — /cancel")


@r.message(Y.value, F.text)
async def set_value(m: Message, state: FSMContext):
    k = (await state.get_data())["key"]
    v = m.text.strip()
    d = yt.load()
    if k == "slots":
        import re
        ts = []
        for t in re.split(r"[,;\s]+", v):
            try:
                h, mi = map(int, t.replace(".", ":").split(":")); assert 0 <= h < 24 and 0 <= mi < 60; ts.append(f"{h:02d}:{mi:02d}")
            except Exception:
                return await m.answer("Не понял время. Пример: <code>10:00, 18:00</code>")
        v = ", ".join(sorted(set(ts)))
    elif k == "daily_limit":
        try:
            v = int(v); assert 1 <= v <= 50
        except Exception:
            return await m.answer("Нужно число от 1 до 50.")
    elif k == "text":
        v = v[:80]
    d[k] = v
    yt.save(d)
    await state.clear()
    t, mk = view()
    await m.answer("✅ Сохранено.\n\n" + t, reply_markup=mk, disable_web_page_preview=True)


# ---------- подключение ----------
@r.callback_query(F.data == "y:connect")
async def connect(q: CallbackQuery, state: FSMContext):
    await state.set_state(Y.cid)
    await edit(q, "Пришлите <b>Client ID</b> (заканчивается на <code>.apps.googleusercontent.com</code>).\n"
                  "Нет ключей — сначала «📖 Как получить ключи». Отмена — /cancel")


@r.message(Y.cid, F.text)
async def got_cid(m: Message, state: FSMContext):
    v = m.text.strip()
    if not v.endswith(".apps.googleusercontent.com"):
        return await m.answer("Это не похоже на Client ID — он заканчивается на .apps.googleusercontent.com")
    await state.update_data(cid=v)
    await state.set_state(Y.secret)
    await m.answer("Теперь <b>Client secret</b> (обычно начинается с <code>GOCSPX-</code>). Сообщение с ним я сразу удалю.")


@r.message(Y.secret, F.text)
async def got_secret(m: Message, state: FSMContext, bot: Bot):
    v = m.text.strip()
    try:
        await m.delete()
    except Exception:
        pass
    d = yt.load()
    d["client_id"], d["client_secret"] = (await state.get_data())["cid"], v
    d["refresh_token"] = ""
    yt.save(d)
    await state.clear()
    try:
        dev = await yt.device_start(d)
    except Exception as ex:
        return await m.answer(f"❌ Google не принял ключи: {e(str(ex))}\nПроверьте, что тип клиента — «TVs and Limited Input devices».",
                              reply_markup=kb([("▶️ YouTube", "y")]))
    msg = await m.answer(f"🔑 Откройте <b>{e(dev.get('verification_url', 'https://www.google.com/device'))}</b> на телефоне или ПК,\n"
                         f"введите код: <code>{e(dev['user_code'])}</code>\n"
                         "и выберите аккаунт с вашим YouTube-каналом. Жду до 30 минут…", disable_web_page_preview=True)
    asyncio.create_task(_finish(bot, m.chat.id, msg.message_id, d, dev))


async def _finish(bot: Bot, chat: int, mid: int, d: dict, dev: dict):
    try:
        rt = await yt.device_poll(d, dev)
        d = yt.load()
        d["refresh_token"] = rt
        yt.save(d)
        try:
            d["channel"] = await yt.channel_title(d)
            yt.save(d)
        except Exception as ex:
            await bot.send_message(chat, f"⚠️ Вход есть, но канал не найден: {e(str(ex))}")
        await bot.edit_message_text(f"✅ YouTube подключён: <b>{e(d['channel'] or '?')}</b>", chat_id=chat, message_id=mid,
                                    reply_markup=kb([("▶️ YouTube", "y")]))
    except Exception as ex:
        await bot.edit_message_text(f"❌ Подключение не удалось: {e(str(ex))}", chat_id=chat, message_id=mid,
                                    reply_markup=kb([("🔗 Попробовать снова", "y:connect")]))


@r.callback_query(F.data == "y:off")
async def disconnect(q: CallbackQuery, state: FSMContext):
    d = yt.load()
    d["refresh_token"], d["channel"] = "", ""
    yt.save(d)
    yt._access.update(token="", exp=0)
    await menu(q, state)


@r.callback_query(F.data == "y:clear")
async def clear(q: CallbackQuery, state: FSMContext):
    for x in yt.queue():
        yt.dequeue(x["id"])
    await menu(q, state)


# ---------- список роликов, ждущих выкладки ----------
def list_view():
    q = yt.queue()
    wait, hold = [x for x in q if not x.get("hold")], [x for x in q if x.get("hold")]
    d = yt.load()
    when = lambda x: time.strftime("%d.%m %H:%M", time.localtime(x["added"]))
    t = "📋 <b>Ролики, которые ещё не в YouTube</b>\n\n"
    t += (f"📅 <b>В расписании</b> — выйдут сами ({e(d['slots'])}), по порядку:\n" +
          "\n".join(f"{i}. {e(x['meta']['title'][:60])} <i>· {when(x)}</i>" for i, x in enumerate(wait, 1))
          if wait else "📅 В расписании: пусто")
    t += ("\n\n⏳ <b>Ждут вашей кнопки</b> — без нажатия не выйдут, через 2 дня удаляются:\n" +
          "\n".join(f"{i}. {e(x['meta']['title'][:60])} <i>· {when(x)}</i>" for i, x in enumerate(hold, 1))
          if hold else "\n\n⏳ Ждут кнопки: нет")
    t += "\n\nНажмите на ролик — пришлю его с кнопками." if q else ""
    rows = [[(f"📅 {i}. {x['meta']['title'][:30]}", f"y:i:{x['id']}")] for i, x in enumerate(wait, 1)]
    rows += [[(f"⏳ {i}. {x['meta']['title'][:30]}", f"y:i:{x['id']}")] for i, x in enumerate(hold, 1)]
    if hold:
        rows.append([(f"📅 Все ждущие ({len(hold)}) — в расписание", "y:allq")])
    return t, kb(*rows[:40], [("🔄 Обновить", "y:list"), ("▶️ YouTube", "y")])


@r.callback_query(F.data == "y:list")
async def show_list(q: CallbackQuery, state: FSMContext):
    await state.clear()
    await edit(q, *list_view())


@r.callback_query(F.data == "y:allq")
async def all_to_schedule(q: CallbackQuery, state: FSMContext):
    n = 0
    for x in yt.queue():
        if x.get("hold"):
            x["hold"] = False
            yt.put(x)
            n += 1
    await q.answer(f"В расписание: {n}")
    await show_list(q, state)


@r.callback_query(F.data.startswith("y:i:"))
async def show_item(q: CallbackQuery):
    from aiogram.types import FSInputFile
    from .bot import yt_kb
    item = yt.get(q.data[4:])
    if not item:
        return await q.answer("Ролик уже выложен или удалён", show_alert=True)
    await q.answer("Отправляю ролик…")
    if item.get("hold"):
        cap, mk = "⏳ Ждёт вашей кнопки", yt_kb(item["id"])
    else:
        pos = next((i for i, x in enumerate([x for x in yt.queue() if not x.get("hold")], 1) if x["id"] == item["id"]), 0)
        cap = f"📅 В расписании, {pos}-й по очереди"
        mk = kb([("🚀 Выложить сейчас", f"yq:now:{item['id']}"), ("🗑 Убрать", f"yq:no:{item['id']}")],
                [("✏️ Описание", f"yq:d:{item['id']}"), ("✏️ Название", f"yq:t:{item['id']}")])
    cap = f"{cap}\n<b>{e(item['meta']['title'])}</b>"
    try:
        await q.message.answer_video(FSInputFile(yt.QUEUE_DIR / item["file"]), caption=cap, reply_markup=mk, supports_streaming=True)
    except Exception:
        await q.message.answer(cap + "\n(видео не удалось прислать)", reply_markup=mk)


# ---------- кнопки под готовым видео ----------
@r.message(Y.item, F.text)
async def item_text(m: Message, state: FSMContext):
    from .bot import yt_kb
    dd = await state.get_data()
    item = yt.get(dd["jid"])
    await state.clear()
    if not item:
        return await m.answer("Ролик уже обработан или удалён.")
    v = m.text.strip()
    if dd["field"] == "description":
        item["meta"]["description"] = v[:4900]
    else:
        if "#shorts" not in v.lower():
            v = (v[:91] + " #shorts")
        item["meta"]["title"] = v[:100]
    yt.put(item)
    await m.answer(f"✅ Сохранено для этого ролика.\n<b>{e(item['meta']['title'])}</b>\n\n{e(item['meta']['description'])}\n\nВыложить?",
                   reply_markup=yt_kb(item["id"]), disable_web_page_preview=True)


@r.callback_query(F.data.startswith("yq:"))
async def queue_action(q: CallbackQuery, bot: Bot, state: FSMContext):
    _, act, jid = q.data.split(":")
    item = yt.get(jid)
    if not item:
        return await q.answer("Ролик уже обработан или удалён", show_alert=True)
    if act not in ("d", "t"):
        try:
            await q.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
    if act in ("d", "t"):  # своё описание / название для этого ролика
        await state.set_state(Y.item)
        await state.update_data(jid=jid, field="description" if act == "d" else "title")
        await q.answer()
        cur = item["meta"]["description" if act == "d" else "title"]
        return await q.message.answer(
            ("Пришлите <b>описание</b> для этого ролика."
             if act == "d" else "Пришлите <b>название</b> для этого ролика (до 100 символов). #shorts добавлю сам, если его нет.")
            + f"\n\nСейчас:\n<code>{e(cur)}</code>\n\nОтмена — /cancel")
    if act == "no":
        yt.dequeue(jid)
        return await q.answer("Не выкладываем")
    if act == "q":
        item["hold"] = False
        yt.put(item)
        await q.answer("Добавлено в очередь YouTube")
        return await q.message.answer(f"📺 В очереди YouTube, выйдет по расписанию ({e(yt.load()['slots'])}).")
    await q.answer("Загружаю…")
    asyncio.create_task(upload_item(bot, item))


@r.callback_query(F.data == "y:next")
async def next_now(q: CallbackQuery, bot: Bot):
    items = [x for x in yt.queue() if not x.get("hold")]
    if not items:
        return await q.answer("Очередь пуста", show_alert=True)
    await q.answer("Загружаю следующий…")
    asyncio.create_task(upload_item(bot, items[0]))


_busy = asyncio.Lock()


def _to_schedule(item: dict):
    """Не получилось выложить сейчас (лимит, ошибка) — ролик встаёт в расписание, а не ждёт кнопки и не удаляется."""
    cur = yt.get(item["id"])
    if cur and cur.get("hold"):
        cur["hold"] = False
        yt.put(cur)


async def upload_item(bot: Bot, item: dict) -> bool:
    async with _busy:
        d = yt.load()
        if not yt.connected(d):
            await bot.send_message(item["chat"], "❌ YouTube не подключён — меню «▶️ YouTube».")
            return False
        if yt.uploaded_today(d) >= d["daily_limit"]:
            _to_schedule(item)
            await bot.send_message(item["chat"], f"⏸ Достигнут лимит {d['daily_limit']} загрузок за сутки — ролик поставлен "
                                                 f"в расписание и выйдет автоматически ({e(d['slots'])}), когда лимит освободится.")
            return False
        st = await bot.send_message(item["chat"], f"⏫ Загружаю в YouTube: {e(item['meta']['title'])}…")
        last = [0.0]

        async def prog(x):
            if time.time() - last[0] > 4:
                last[0] = time.time()
                try:
                    await st.edit_text(f"⏫ Загружаю в YouTube… {int(x * 100)}%")
                except Exception:
                    pass
        try:
            vid = await yt.upload(d, yt.QUEUE_DIR / item["file"], item["meta"], prog)
        except Exception as ex:
            yt.log_result(yt.load(), item["meta"]["title"], err=str(ex))
            _to_schedule(item)
            await st.edit_text(f"❌ YouTube: {e(str(ex))}\nРолик поставлен в расписание — бот попробует снова в следующее время выкладки.")
            log.warning("upload: %s", ex)
            return False
        yt.log_result(yt.load(), item["meta"]["title"], vid)
        yt.dequeue(item["id"])
        priv = "" if d["privacy"] != "public" else ("\n\nℹ️ Если видео оказалось приватным — это ограничение Google до проверки проекта "
                                                    "(см. «📖 Как получить ключи»). Открыть его можно в YouTube Studio.")
        await st.edit_text(f"✅ Выложено: https://youtu.be/{vid}{priv}", disable_web_page_preview=True)
        return True


async def scheduler(bot: Bot):
    last_slot = ""
    while True:
        try:
            yt.cleanup()
            d = yt.load()
            if yt.connected(d) and d["mode"] != "off":
                slot = yt.due_slot(d, time.localtime(), d.get("last_slot", last_slot))
                if slot:
                    d["last_slot"] = last_slot = slot
                    yt.save(d)
                    items = [x for x in yt.queue() if not x.get("hold")]
                    if items:
                        await upload_item(bot, items[0])
        except Exception:
            log.exception("yt scheduler")
        await asyncio.sleep(30)
