"""Запуск бота. Тип задаётся полем "type" в config.json:

  booking  — онлайн-запись (по умолчанию)
  leads    — заявки и анкеты
  shop     — каталог и заказы
  faq      — консультант по частым вопросам
  showcase — демо всех ботов сразу (для портфолио), настройки каждого в своём разделе

Запуск: BOT_TOKEN=... python -m booking_bot
"""
from __future__ import annotations

import asyncio
import importlib
import logging
import os

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, Message

from . import common
from .common import kb

MODULES = {"booking": "bot", "leads": "leads", "shop": "shop", "faq": "faq"}
DEMO_TITLES = {"booking": "📅 Онлайн-запись", "leads": "📝 Заявки и анкеты",
               "shop": "🛒 Каталог и заказы", "faq": "💬 Консультант"}


def _module(kind: str):
    return importlib.import_module(f".{MODULES[kind]}", __package__)


def _start_markup(mod):
    return mod.start_markup() if hasattr(mod, "start_markup") else mod.MAIN_MENU


def build_dispatcher() -> tuple[Dispatcher, list]:
    dp = Dispatcher()
    dp.include_router(common.router)
    kind = common.BOT_TYPE
    if kind == "showcase":
        # Модули с состоянием анкеты — раньше консультанта, который ловит любой текст.
        kinds = [k for k in ("booking", "leads", "shop", "faq") if k in common.CONFIG]
    elif kind in MODULES:
        kinds = [kind]
    else:
        raise SystemExit(f"Неизвестный type в config.json: {kind}")
    mods = {k: _module(k) for k in kinds}
    for mod in mods.values():
        dp.include_router(mod.router)

    start = Router(name="start")
    if kind == "showcase":
        intro = common.CONFIG.get("intro", "Демо ботов для бизнеса. Выберите, что посмотреть:")
        menu = kb([[(DEMO_TITLES[k], f"demo:{k}")] for k in kinds])

        @start.message(CommandStart())
        async def showcase_start(message: Message) -> None:
            await message.answer(intro, reply_markup=menu)

        @start.callback_query(F.data.startswith("demo:"))
        async def open_demo(call: CallbackQuery) -> None:
            mod = mods.get(call.data.split(":")[1])
            if mod:
                await call.message.answer(mod.start_text(), reply_markup=_start_markup(mod))
                await call.message.answer("Вернуться к списку демо — команда /start")
            await call.answer()
    else:
        start.message(CommandStart())(mods[kind].start)
    dp.include_router(start)
    background = [mods["booking"].reminders_loop] if "booking" in mods else []
    return dp, background


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    dp, background = build_dispatcher()
    bot = Bot(os.environ["BOT_TOKEN"])
    for job in background:
        asyncio.create_task(job(bot))
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
