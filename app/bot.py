"""Главное меню и приём видео. Доступ только для ADMIN_IDS."""
import html
import shutil
import uuid
from pathlib import Path
from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton as B, InlineKeyboardMarkup, Message
from .config import ADMIN_IDS, API_SERVER, WORK

r = Router()
e = html.escape
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")


class OnlyAdmins(BaseMiddleware):
    async def __call__(self, handler, event, data):
        u = data.get("event_from_user")
        if not u or u.id not in ADMIN_IDS:
            return
        return await handler(event, data)


def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[[B(text=t, callback_data=d) for t, d in row] for row in rows if row])


async def edit(q: CallbackQuery, text, markup=None):
    try:
        await q.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:
        await q.message.answer(text, reply_markup=markup, disable_web_page_preview=True)
    try:
        await q.answer()
    except Exception:
        pass


BACK = [("⬅️ Меню", "menu")]
MENU = kb([("▶️ YouTube: настройки и канал", "y")], [("📋 Ролики в ожидании", "y:list")])
LIMIT = "2 ГБ" if API_SERVER else "20 МБ"
HELLO = (f"▶️ <b>Автовыкладка в YouTube</b>\n\nПришлите видео (до {LIMIT}) — бот поставит его в очередь и выложит "
         "на ваш канал по расписанию.\nПодпись к видео станет его названием (необязательно).\n\n"
         "Первый запуск: «▶️ YouTube» → «📖 Как получить ключи» → «🔗 Подключить канал».")


@r.message(CommandStart())
@r.message(Command("menu"))
async def start(m: Message, state: FSMContext):
    await state.clear()
    await m.answer(HELLO, reply_markup=MENU, disable_web_page_preview=True)


@r.callback_query(F.data == "menu")
async def menu(q: CallbackQuery, state: FSMContext):
    await state.clear()
    await edit(q, HELLO, MENU)


@r.message(Command("cancel"))
async def cancel(m: Message, state: FSMContext):
    await start(m, state)


def yt_kb(jid: str):
    return kb([("🚀 Сейчас", f"yq:now:{jid}"), ("📅 В очередь", f"yq:q:{jid}")],
              [("✏️ Описание", f"yq:d:{jid}"), ("✏️ Название", f"yq:t:{jid}")], [("✖️ Не надо", f"yq:no:{jid}")])


async def add_to_youtube(bot: Bot, chat: int, path: Path, caption: str = ""):
    """Ставит файл в очередь YouTube и сообщает об этом (или присылает кнопки — в режиме «кнопка под видео»)."""
    from . import yt
    d = yt.load()
    if not yt.connected(d):
        return await bot.send_message(chat, "❌ YouTube-канал ещё не подключён: меню → «▶️ YouTube» → «🔗 Подключить канал».",
                                      reply_markup=kb([("▶️ YouTube", "y")]))
    meta = yt.render_meta(d)
    if caption.strip():
        t = caption.strip()
        meta["title"] = (t if "#shorts" in t.lower() or not d["title"].lower().endswith("#shorts") else t[:91] + " #shorts")[:100]
    item = yt.enqueue(path, meta, chat, hold=d["mode"] != "auto")
    if d["mode"] == "auto":
        await bot.send_message(chat, f"📺 «{e(meta['title'])}» — в очереди, выйдет по расписанию ({e(d['slots'])}).",
                               reply_markup=kb([("🚀 Выложить сейчас", f"yq:now:{item['id']}"), ("🗑 Убрать", f"yq:no:{item['id']}")]))
    else:
        await bot.send_message(chat, f"▶️ Выложить в YouTube?\n<i>{e(meta['title'])}</i>", reply_markup=yt_kb(item["id"]))
    return item


@r.message(StateFilter(None), F.video | F.document | F.animation)
async def on_video(m: Message, bot: Bot):
    f = m.video or m.animation or m.document
    if m.document and not ((m.document.mime_type or "").startswith("video/") or (m.document.file_name or "").lower().endswith(VIDEO_EXT)):
        return await m.answer("Это не видео. Пришлите видео или видеофайл.")
    if not API_SERVER and (f.file_size or 0) > 20 * 1024 * 1024:
        return await m.answer("❌ Файл больше 20 МБ — без локального сервера Telegram бот не может его скачать (см. README).")
    st = await m.answer("📥 Скачиваю…")
    tmp = WORK / (uuid.uuid4().hex[:8] + (Path(getattr(f, "file_name", None) or "v.mp4").suffix or ".mp4"))
    try:
        tf = await bot.get_file(f.file_id)
        if API_SERVER and Path(tf.file_path).is_absolute() and Path(tf.file_path).exists():
            shutil.move(tf.file_path, tmp)  # локальный сервер Telegram: файл уже на диске
        else:
            await bot.download_file(tf.file_path, destination=tmp)
    except Exception as ex:
        tmp.unlink(missing_ok=True)
        return await st.edit_text(f"❌ Не удалось скачать: {e(str(ex))}")
    try:
        await st.delete()
    except Exception:
        pass
    try:
        await add_to_youtube(bot, m.chat.id, tmp, m.caption or "")
    finally:
        tmp.unlink(missing_ok=True)
