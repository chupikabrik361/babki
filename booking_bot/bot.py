"""Бот онлайн-записи. Всё, что отличается у разных клиентов, лежит в config.json.

Запуск: BOT_TOKEN=... python -m booking_bot
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from .common import DB_PATH, is_admin, kb, notify_admins, now, push_to_sheet, section, user_label
from .slots import free_slots, parse_hhmm, working_days
from .storage import SlotTaken, Storage

log = logging.getLogger("booking_bot")

CFG = section("booking")
SERVICES = {s["id"]: s for s in CFG["services"]}
_remind = CFG.get("remind_hours_before", [24])
REMIND_STAGES = sorted(_remind if isinstance(_remind, list) else [_remind], reverse=True)
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]

storage = Storage(DB_PATH)
router = Router(name="booking")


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


# ---------- Клиентская часть ----------

def start_text() -> str:
    return f"Здравствуйте! Это {CFG['business_name']}.\n{CFG['about']}"


async def start(message: Message) -> None:
    """Стартовый экран бота записи (в обычном режиме — ответ на /start)."""
    await message.answer(start_text(), reply_markup=MAIN_MENU)


@router.callback_query(F.data == "menu")
async def menu(call: CallbackQuery) -> None:
    await call.message.edit_text("Чем помочь?", reply_markup=MAIN_MENU)


@router.callback_query(F.data == "prices")
async def prices(call: CallbackQuery) -> None:
    lines = [f"• {s['title']} — {s['price']} ₽ ({s['duration_min']} мин)" for s in CFG["services"]]
    await call.message.edit_text("Услуги и цены:\n" + "\n".join(lines),
                                 reply_markup=kb([[("📅 Записаться", "book")], [("← Меню", "menu")]]))


@router.callback_query(F.data == "faq")
async def faq(call: CallbackQuery) -> None:
    text = "\n\n".join(f"<b>{item['q']}</b>\n{item['a']}" for item in CFG["faq"])
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb([[("← Меню", "menu")]]))


@router.callback_query(F.data == "contacts")
async def contacts(call: CallbackQuery) -> None:
    await call.message.edit_text(f"📍 {CFG['address']}\n📞 {CFG['phone']}", reply_markup=kb([[("← Меню", "menu")]]))


@router.callback_query(F.data == "book")
async def choose_service(call: CallbackQuery) -> None:
    rows = [[(f"{s['title']} · {s['price']} ₽", f"svc:{s['id']}")] for s in CFG["services"]]
    await call.message.edit_text("Выберите услугу:", reply_markup=kb(rows + [[("← Меню", "menu")]]))


def _mv(parts: list[str], index: int) -> str:
    """Хвост callback-данных с номером переносимой записи ('' для новой записи)."""
    return f":{parts[index]}" if len(parts) > index else ""


@router.callback_query(F.data.startswith("svc:"))
async def choose_day(call: CallbackQuery) -> None:
    parts = call.data.split(":")
    await _show_days(call, parts[1], _mv(parts, 2))


async def _show_days(call: CallbackQuery, service_id: str, mv: str) -> None:
    service = SERVICES[service_id]
    current = now()
    days = [
        d for d in working_days(current.date(), CFG["days_ahead"], CFG["work_days"])
        if _slots_for(d, service, current)
    ]
    if not days:
        await call.message.edit_text("Свободных окон на ближайшие дни нет 😔", reply_markup=kb([[("← Меню", "menu")]]))
        return
    buttons = [(fmt_day(d), f"day:{service_id}:{d.isoformat()}{mv}") for d in days]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    back = ("← Мои записи", "my") if mv else ("← Назад", "book")
    title = "Перенос записи" if mv else service["title"]
    await call.message.edit_text(f"{title}. Выберите день:", reply_markup=kb(rows + [[back]]))


def _slots_for(day: date, service: dict, current: datetime) -> list[datetime]:
    return free_slots(
        day, service["duration_min"], parse_hhmm(CFG["work_start"]), parse_hhmm(CFG["work_end"]),
        CFG["slot_step_min"], storage.busy_on(day), current,
    )


@router.callback_query(F.data.startswith("day:"))
async def choose_time(call: CallbackQuery) -> None:
    parts = call.data.split(":")
    service_id, day_iso, mv = parts[1], parts[2], _mv(parts, 3)
    day = date.fromisoformat(day_iso)
    slots = _slots_for(day, SERVICES[service_id], now())
    if not slots:
        await call.answer("На этот день окна закончились", show_alert=True)
        return
    buttons = [(f"{s:%H:%M}", f"time:{service_id}:{s:%Y%m%d%H%M}{mv}") for s in slots]
    rows = [buttons[i:i + 4] for i in range(0, len(buttons), 4)]
    await call.message.edit_text(f"{fmt_day(day)}. Выберите время:",
                                 reply_markup=kb(rows + [[("← Другой день", f"svc:{service_id}{mv}")]]))


@router.callback_query(F.data.startswith("time:"))
async def confirm(call: CallbackQuery) -> None:
    parts = call.data.split(":")
    service_id, stamp, mv = parts[1], parts[2], _mv(parts, 3)
    start = datetime.strptime(stamp, "%Y%m%d%H%M")
    service = SERVICES[service_id]
    head = "Перенести запись на новое время?" if mv else "Проверьте запись:"
    await call.message.edit_text(
        f"{head}\n{service['title']} — {service['price']} ₽\n{fmt_day(start.date())} в {start:%H:%M}",
        reply_markup=kb([[("✅ Подтвердить", f"ok:{service_id}:{stamp}{mv}")],
                         [("← Другое время", f"day:{service_id}:{start.date().isoformat()}{mv}")]]),
    )


@router.callback_query(F.data.startswith("ok:"))
async def save(call: CallbackQuery, bot: Bot) -> None:
    parts = call.data.split(":")
    service_id, stamp = parts[1], parts[2]
    start = datetime.strptime(stamp, "%Y%m%d%H%M")
    service = SERVICES[service_id]
    if start <= now():
        await call.answer("Это время уже прошло", show_alert=True)
        return
    if len(parts) > 3:
        await _reschedule(call, bot, int(parts[3]), start)
        return
    user = call.from_user
    name = user_label(user)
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
    await _sheet(booking, "новая")


async def _reschedule(call: CallbackQuery, bot: Bot, booking_id: int, start: datetime) -> None:
    old = storage.get(booking_id)
    try:
        booking = storage.reschedule(booking_id, call.from_user.id, start)
    except SlotTaken:
        await call.answer("Это время только что заняли, выберите другое", show_alert=True)
        return
    if not booking:
        await call.answer("Запись не найдена", show_alert=True)
        return
    await call.message.edit_text(f"Готово! Запись перенесена:\n{fmt_booking(booking)}",
                                 reply_markup=kb([[("← Меню", "menu")]]))
    await _sheet(booking, "перенесена")
    await notify_admins(bot, f"🔁 Перенос записи #{booking.id}\nБыло: {fmt_booking(old)}\n"
                             f"Стало: {fmt_booking(booking)}\n{booking.user_name}")


async def _sheet(b, status: str) -> None:
    service = SERVICES.get(b.service_id, {"title": b.service_id, "price": ""})
    await push_to_sheet("Записи", {"№": b.id, "Статус": status, "Визит": f"{b.start:%d.%m.%Y %H:%M}",
                                   "Услуга": service["title"], "Цена": service.get("price", ""), "Клиент": b.user_name})


@router.callback_query(F.data.startswith("mv:"))
async def start_reschedule(call: CallbackQuery) -> None:
    booking = storage.get(int(call.data.split(":")[1]))
    if not booking or booking.status != "active" or booking.user_id != call.from_user.id:
        await call.answer("Запись не найдена", show_alert=True)
        return
    await _show_days(call, booking.service_id, f":{booking.id}")


@router.callback_query(F.data == "my")
async def my_bookings(call: CallbackQuery) -> None:
    bookings = storage.upcoming_for_user(call.from_user.id, now())
    if not bookings:
        await call.message.edit_text("У вас нет предстоящих записей.",
                                     reply_markup=kb([[("📅 Записаться", "book")], [("← Меню", "menu")]]))
        return
    rows = []
    for b in bookings:
        rows.append([(f"🔁 Перенести: {fmt_booking(b)}", f"mv:{b.id}")])
        rows.append([(f"❌ Отменить: {fmt_booking(b)}", f"cancel:{b.id}")])
    text = "Ваши записи:\n" + "\n".join(f"• {fmt_booking(b)}" for b in bookings)
    await call.message.edit_text(text, reply_markup=kb(rows + [[("← Меню", "menu")]]))


@router.callback_query(F.data.startswith("cancel:"))
async def cancel(call: CallbackQuery, bot: Bot) -> None:
    booking = storage.cancel(int(call.data.split(":")[1]), user_id=call.from_user.id)
    if not booking:
        await call.answer("Запись не найдена", show_alert=True)
        return
    await call.answer("Запись отменена")
    await my_bookings(call)
    await _sheet(booking, "отменена клиентом")
    await notify_admins(bot, f"❌ Клиент отменил запись #{booking.id}\n{fmt_booking(booking)}\n{booking.user_name}")


# ---------- Владелец бизнеса ----------

@router.message(Command("today", "week"))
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


@router.message(Command("cancel"))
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


# ---------- Напоминания ----------

async def reminders_loop(bot: Bot) -> None:
    while True:
        try:
            for b, stage in storage.due_reminders(now(), REMIND_STAGES):
                try:
                    await bot.send_message(b.user_id, f"⏰ Напоминаем о записи:\n{fmt_booking(b)}\n📍 {CFG['address']}",
                                           reply_markup=kb([[("🔁 Перенести", f"mv:{b.id}"),
                                                             ("❌ Не смогу прийти", f"cancel:{b.id}")]]))
                except Exception:
                    log.exception("Не удалось отправить напоминание #%s", b.id)
                storage.mark_reminded(b.id, stage)
        except Exception:
            log.exception("Ошибка в цикле напоминаний")
        await asyncio.sleep(60)
