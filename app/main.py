import asyncio
import logging
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.fsm.storage.memory import MemoryStorage
from . import bot as b, ytbot
from .config import ADMIN_IDS, API_SERVER, BOT_TOKEN, DATA_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


async def main():
    props = DefaultBotProperties(parse_mode="HTML")
    if API_SERVER:
        flag = DATA_DIR / ".cloud_logged_out"
        if not flag.exists():  # бота нужно один раз «выписать» из облака Telegram, чтобы он работал через локальный сервер
            cloud = Bot(BOT_TOKEN)
            try:
                await cloud.log_out()
            except Exception as ex:
                logging.warning("log_out: %s", ex)
            await cloud.session.close()
            flag.touch()
        session = AiohttpSession(api=TelegramAPIServer.from_base(API_SERVER, is_local=True), timeout=600)
        bot = Bot(BOT_TOKEN, session=session, default=props)
    else:
        bot = Bot(BOT_TOKEN, default=props)
    for _ in range(30):  # локальный сервер Telegram поднимается не мгновенно
        try:
            await bot.get_me(); break
        except Exception:
            await asyncio.sleep(2)
    if not ADMIN_IDS:
        logging.error("ADMIN_IDS пуст — бот никому не будет отвечать. Впишите свой Telegram ID в .env")
    dp = Dispatcher(storage=MemoryStorage())
    dp.message.outer_middleware(b.OnlyAdmins())
    dp.callback_query.outer_middleware(b.OnlyAdmins())
    dp.include_router(ytbot.r)
    dp.include_router(b.r)
    asyncio.create_task(ytbot.scheduler(bot))
    for uid in ADMIN_IDS:
        try:
            await bot.send_message(uid, "🟢 Бот автовыкладки в YouTube запущен. /start — меню")
        except Exception:
            pass
    await dp.start_polling(bot, allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    asyncio.run(main())
