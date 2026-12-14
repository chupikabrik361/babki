"""Общее для всех типов ботов: настройки, админы, клавиатуры, уведомления."""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

log = logging.getLogger("bots")

CONFIG_PATH = Path(os.getenv("CONFIG_PATH", Path(__file__).with_name("config.json")))
CONFIG = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
BOT_TYPE = CONFIG.get("type", "booking")
DB_PATH = os.getenv("DB_PATH", "bookings.db")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()} | set(CONFIG.get("admin_ids", []))
TZ = ZoneInfo(CONFIG.get("timezone", "Europe/Moscow"))


def section(name: str) -> dict:
    """Настройки модуля. В демо-режиме (type=showcase) у каждого модуля свой раздел,
    в обычном боте настройки лежат прямо в корне файла."""
    if BOT_TYPE == "showcase":
        return {"timezone": CONFIG.get("timezone", "Europe/Moscow"), **CONFIG.get(name, {})}
    return CONFIG


def now() -> datetime:
    """Текущее время в часовом поясе бизнеса, без tzinfo."""
    return datetime.now(TZ).replace(tzinfo=None)


def kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows]
    )


def is_admin(message: Message) -> bool:
    return message.from_user is not None and message.from_user.id in ADMIN_IDS


def user_label(user) -> str:
    return user.full_name + (f" (@{user.username})" if user.username else "")


async def notify_admins(bot: Bot, text: str, **kwargs) -> None:
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text, **kwargs)
        except Exception:  # админ мог не запустить бота
            log.exception("Не удалось уведомить админа %s", admin_id)


router = Router(name="common")


@router.message(Command("id"))
async def my_id(message: Message) -> None:
    """Помогает владельцу узнать свой ID для admin_ids. Пока админ не задан, отвечает всем
    (так владелец узнаёт свой ID при первой настройке); потом — только админам."""
    if ADMIN_IDS and not is_admin(message):
        return
    await message.answer(f"Ваш Telegram ID: {message.from_user.id}")


SHEET_WEBHOOK = os.getenv("SHEET_WEBHOOK") or CONFIG.get("sheet_webhook", "")


async def push_to_sheet(sheet: str, row: dict) -> None:
    """Добавляет строку в Google Таблицу клиента через веб-приложение Apps Script
    (код и инструкция: docs/google-sheets.md). Ошибки не мешают работе бота."""
    if not SHEET_WEBHOOK:
        return
    import aiohttp

    payload = {"sheet": sheet, "row": {"Дата": now().strftime("%d.%m.%Y %H:%M"), **row}}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post(SHEET_WEBHOOK, json=payload) as resp:
                if resp.status >= 400:
                    log.warning("Google Таблица ответила %s", resp.status)
    except Exception:
        log.exception("Не удалось записать в Google Таблицу")
