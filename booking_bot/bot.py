"""Telegram-бот онлайн-записи. Всё, что отличается у разных клиентов, лежит в config.json.

Запуск: BOT_TOKEN=... ADMIN_IDS=123,456 python -m booking_bot.bot
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from .slots import free_slots, parse_hhmm, working_days
from .storage import SlotTaken, Storage

log = logging.getLogger("booking_bot")

CONFIG_PATH = Path(os.getenv("CONFIG_PATH", Path(__file__).with_name("config.json")))
CFG = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
TZ = ZoneInfo(CFG["timezone"])
SERVICES = {s["id"]: s for s in CFG["services"]}
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]

storage = Storage(os.getenv("DB_PATH", "bookings.db"))
dp = Dispatcher()


def now() -> datetime:
    """Текущее время в часовом поясе бизнеса, без tzinfo (так хранится в базе)."""
    return datetime.now(TZ).replace(tzinfo=None)


def kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows]
    )


def fmt_day(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]} {d:%d.%m}"


def fmt_booking(b) -> str:
    service = SERVICES.get(b.service_id, {"title": b.service_id})
    return f"{fmt_day(b.start.date())} {b.start:%H:%M} — {service['title']}"


MAIN_MENU = kb([
    [("📅 Записаться", "book")],
    [("💈 Услуги и цены", "prices"), ("🗓 Мои записи", "my")],
    [("❓ Вопросы", "faq"), ("📍 Контакты", "contacts")],
])


async def notify_admins(bot: Bot, text: str) -> None:
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text)
        except Exception:  # админ мог не запустить бота
            log.exception("Не удалось уведомить админа %s", admin_id)


# ---------- Клиентская часть ----------

@dp.message(CommandStart())
async def start(message: Message) -> None:
    await message.answer(f"Здравствуйте! Это {CFG['business_name']}.\n{CFG['about']}", reply_markup=MAIN_MENU)


@dp.callback_query(F.data == "menu")
async def menu(call: CallbackQuery) -> None:
    await call.message.edit_text("Чем помочь?", reply_markup=MAIN_MENU)


@dp.callback_query(F.data == "prices")
async def prices(call: CallbackQuery) -> None:
    lines = [f"• {s['title']} — {s['price']} ₽ ({s['duration_min']} мин)" for s in CFG["services"]]
    await call.message.edit_text("Услуги и цены:\n" + "\n".join(lines),
                                 reply_markup=kb([[("📅 Записаться", "book")], [("← Меню", "menu")]]))


@dp.callback_query(F.data == "faq")
async def faq(call: CallbackQuery) -> None:
    text = "\n\n".join(f"<b>{item['q']}</b>\n{item['a']}" for item in CFG["faq"])
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb([[("← Меню", "menu")]]))


@dp.callback_query(F.data == "contacts")
async def contacts(call: CallbackQuery) -> None:
    await call.message.edit_text(f"📍 {CFG['address']}\n📞 {CFG['phone']}", reply_markup=kb([[("← Меню", "menu")]]))


@dp.callback_query(F.data == "book")
async def choose_service(call: CallbackQuery) -> None:
    rows = [[(f"{s['title']} · {s['price']} ₽", f"svc:{s['id']}")] for s in CFG["services"]]
    await call.message.edit_text("Выберите услугу:", reply_markup=kb(rows + [[("← Меню", "menu")]]))


@dp.callback_query(F.data.startswith("svc:"))
async def choose_day(call: CallbackQuery) -> None:
    service_id = call.data.split(":")[1]
    service = SERVICES[service_id]
    current = now()
    days = [
        d for d in working_days(current.date(), CFG["days_ahead"], CFG["work_days"])
        if _slots_for(d, service, current)
    ]
    if not days:
        await call.message.edit_text("Свободных окон на ближайшие дни нет 😔", reply_markup=kb([[("← Меню", "menu")]]))
        return
    buttons = [(fmt_day(d), f"day:{service_id}:{d.isoformat()}") for d in days]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    await call.message.edit_text(f"{service['title']}. Выберите день:", reply_markup=kb(rows + [[("← Назад", "book")]]))


def _slots_for(day: date, service: dict, current: datetime) -> list[datetime]:
    return free_slots(
        day, service["duration_min"], parse_hhmm(CFG["work_start"]), parse_hhmm(CFG["work_end"]),
        CFG["slot_step_min"], storage.busy_on(day), current,
    )


@dp.callback_query(F.data.startswith("day:"))
async def choose_time(call: CallbackQuery) -> None:
    _, service_id, day_iso = call.data.split(":")
    day = date.fromisoformat(day_iso)
    slots = _slots_for(day, SERVICES[service_id], now())
    if not slots:
        await call.answer("На этот день окна закончились", show_alert=True)
        return
    buttons = [(f"{s:%H:%M}", f"time:{service_id}:{s:%Y%m%d%H%M}") for s in slots]
    rows = [buttons[i:i + 4] for i in range(0, len(buttons), 4)]
    await call.message.edit_text(f"{fmt_day(day)}. Выберите время:",
                                 reply_markup=kb(rows + [[("← Другой день", f"svc:{service_id}")]]))


@dp.callback_query(F.data.startswith("time:"))
async def confirm(call: CallbackQuery) -> None:
    _, service_id, stamp = call.data.split(":")
    start = datetime.strptime(stamp, "%Y%m%d%H%M")
    service = SERVICES[service_id]
    await call.message.edit_text(
        f"Проверьте запись:\n{service['title']} — {service['price']} ₽\n{fmt_day(start.date())} в {start:%H:%M}",
        reply_markup=kb([[("✅ Подтвердить", f"ok:{service_id}:{stamp}")],
                         [("← Другое время", f"day:{service_id}:{start.date().isoformat()}")]]),
    )


@dp.callback_query(F.data.startswith("ok:"))
async def save(call: CallbackQuery, bot: Bot) -> None:
    _, service_id, stamp = call.data.split(":")
    start = datetime.strptime(stamp, "%Y%m%d%H%M")
    service = SERVICES[service_id]
    if start <= now():
        await call.answer("Это время уже прошло", show_alert=True)
        return
    user = call.from_user
    name = user.full_name + (f" (@{user.username})" if user.username else "")
    try:
        booking = storage.add(user.id, name, service_id, start, service["duration_min"], now())
    except SlotTaken:
        await call.answer("Это время только что заняли, выберите другое", show_alert=True)
        return
    await call.message.edit_text(
        f"Готово! Вы записаны:\n{fmt_booking(booking)}\n\nНапомним заранее. Отменить можно в «Мои записи».",
        reply_markup=kb([[("← Меню", "menu")]]),
    )
    await notify_admins(bot, f"🆕 Новая запись #{booking.id}\n{fmt_booking(booking)}\nКлиент: {name}")


@dp.callback_query(F.data == "my")
async def my_bookings(call: CallbackQuery) -> None:
    bookings = storage.upcoming_for_user(call.from_user.id, now())
    if not bookings:
        await call.message.edit_text("У вас нет предстоящих записей.",
                                     reply_markup=kb([[("📅 Записаться", "book")], [("← Меню", "menu")]]))
        return
    rows = [[(f"❌ Отменить: {fmt_booking(b)}", f"cancel:{b.id}")] for b in bookings]
    text = "Ваши записи:\n" + "\n".join(f"• {fmt_booking(b)}" for b in bookings)
    await call.message.edit_text(text, reply_markup=kb(rows + [[("← Меню", "menu")]]))


@dp.callback_query(F.data.startswith("cancel:"))
async def cancel(call: CallbackQuery, bot: Bot) -> None:
    booking = storage.cancel(int(call.data.split(":")[1]), user_id=call.from_user.id)
    if not booking:
        await call.answer("Запись не найдена", show_alert=True)
        return
    await call.answer("Запись отменена")
    await my_bookings(call)
    await notify_admins(bot, f"❌ Клиент отменил запись #{booking.id}\n{fmt_booking(booking)}\n{booking.user_name}")


# ---------- Владелец бизнеса ----------

def is_admin(message: Message) -> bool:
    return message.from_user is not None and message.from_user.id in ADMIN_IDS


@dp.message(Command("today", "week"))
async def schedule(message: Message) -> None:
    if not is_admin(message):
        return
    days = 1 if message.text.startswith("/today") else 7
    current = now()
    start_of_day = current.replace(hour=0, minute=0, second=0, microsecond=0)
    bookings = storage.upcoming(start_of_day, days)
    if not bookings:
        await message.answer("Записей нет.")
        return
    await message.answer("\n".join(f"#{b.id} {fmt_booking(b)} — {b.user_name}" for b in bookings))


@dp.message(Command("cancel"))
async def admin_cancel(message: Message, bot: Bot) -> None:
    if not is_admin(message):
        return
    parts = message.text.split()
    if len(parts) != 2 or not parts[1].lstrip("#").isdigit():
        await message.answer("Использование: /cancel 12")
        return
    booking = storage.cancel(int(parts[1].lstrip("#")))
    if not booking:
        await message.answer("Активная запись с таким номером не найдена.")
        return
    await message.answer(f"Запись #{booking.id} отменена.")
    try:
        await bot.send_message(booking.user_id, f"К сожалению, ваша запись отменена:\n{fmt_booking(booking)}\n"
                                                f"Свяжитесь с нами: {CFG['phone']}")
    except Exception:
        log.exception("Не удалось уведомить клиента")


@dp.message(Command("id"))
async def my_id(message: Message) -> None:
    """Помогает владельцу узнать свой ID для ADMIN_IDS."""
    await message.answer(f"Ваш Telegram ID: {message.from_user.id}")


# ---------- Напоминания ----------

async def reminders_loop(bot: Bot) -> None:
    while True:
        try:
            for b in storage.due_reminders(now(), CFG["remind_hours_before"]):
                try:
                    await bot.send_message(b.user_id, f"⏰ Напоминаем о записи:\n{fmt_booking(b)}\n📍 {CFG['address']}",
                                           reply_markup=kb([[("❌ Не смогу прийти", f"cancel:{b.id}")]]))
                except Exception:
                    log.exception("Не удалось отправить напоминание #%s", b.id)
                storage.mark_reminded(b.id)
        except Exception:
            log.exception("Ошибка в цикле напоминаний")
        await asyncio.sleep(60)


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    bot = Bot(os.environ["BOT_TOKEN"])
    asyncio.create_task(reminders_loop(bot))
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
