"""Бот-заявка: клиент отвечает на вопросы анкеты, заявка уходит владельцу.

Вопросы задаются в config.json (раздел leads). Типы вопросов:
  text — свободный ответ; phone — телефон (кнопка «Отправить номер»);
  options — выбор из вариантов; photo — фото. optional: true — можно пропустить.
У вариантов можно указать цену ("options": [{"text": "...", "price": 5000}]) —
тогда бот посчитает примерную стоимость.
"""
from __future__ import annotations

import re

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup,
                           ReplyKeyboardRemove)

from .common import ADMIN_IDS, DB_PATH, is_admin, kb, notify_admins, now, push_to_sheet, section, user_label
from .records import Records

CFG = section("leads")
QUESTIONS: list[dict] = CFG.get("questions", [])
records = Records(DB_PATH)
router = Router(name="leads")


class Form(StatesGroup):
    answering = State()


def start_text() -> str:
    return f"{CFG.get('title', 'Оставить заявку')}\n{CFG.get('intro', '')}".strip()


def start_markup():
    return kb([[("📝 Оставить заявку", "ld:start")]])


async def start(message: Message) -> None:
    await message.answer(start_text(), reply_markup=start_markup())


def _option_text(opt) -> str:
    return opt["text"] if isinstance(opt, dict) else str(opt)


async def _ask(target: Message, state: FSMContext) -> None:
    data = await state.get_data()
    i = data["i"]
    if i >= len(QUESTIONS):
        await _finish(target, state)
        return
    q = QUESTIONS[i]
    head = f"Вопрос {i + 1} из {len(QUESTIONS)}\n{q['text']}"
    kind = q.get("type", "options" if "options" in q else "text")
    rows = []
    if kind == "options":
        rows = [[(_option_text(o), f"ld:opt:{n}")] for n, o in enumerate(q["options"])]
    if q.get("optional"):
        rows.append([("Пропустить →", "ld:skip")])
    if kind == "phone":
        markup = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📱 Отправить номер", request_contact=True)]],
                                     resize_keyboard=True, one_time_keyboard=True)
        await target.answer(head + "\n(или напишите номер сообщением)", reply_markup=markup)
        if rows:
            await target.answer("Можно пропустить:", reply_markup=kb(rows))
        return
    await target.answer(head, reply_markup=kb(rows) if rows else None)


async def _save(state: FSMContext, value) -> None:
    data = await state.get_data()
    answers = data.get("answers", {})
    answers[QUESTIONS[data["i"]]["id"]] = value
    await state.update_data(answers=answers, i=data["i"] + 1)


def estimate(answers: dict) -> int | None:
    """Сумма цен выбранных вариантов, если у вариантов указаны цены."""
    total, found = 0, False
    for q in QUESTIONS:
        for opt in q.get("options", []):
            if isinstance(opt, dict) and "price" in opt and answers.get(q["id"]) == opt["text"]:
                total += opt["price"]
                found = True
    return total if found else None


def format_answers(answers: dict) -> str:
    lines = []
    for q in QUESTIONS:
        value = answers.get(q["id"])
        if value is None:
            continue
        shown = "📷 фото" if q.get("type") == "photo" else value
        lines.append(f"• {q.get('label', q['text'])}: {shown}")
    return "\n".join(lines)


async def _finish(target: Message, state: FSMContext) -> None:
    data = await state.get_data()
    answers = data.get("answers", {})
    user = data["user"]
    await state.clear()
    record_id = records.add("lead", user["id"], user["name"], answers, now())
    price = estimate(answers)
    price_line = f"\n\n💰 Примерная стоимость: от {price:,} ₽".replace(",", " ") if price else ""
    await target.answer(CFG.get("done", "Спасибо! Мы скоро свяжемся с вами.") + price_line,
                        reply_markup=ReplyKeyboardRemove())
    bot: Bot = target.bot
    text = f"📝 Новая заявка #{record_id}\nОт: {user['name']}\n\n{format_answers(answers)}{price_line}"
    await notify_admins(bot, text)
    row = {"№": record_id, "Клиент": user["name"]}
    for q in QUESTIONS:
        value = answers.get(q["id"], "")
        row[q.get("label", q["text"])] = "фото в Telegram" if q.get("type") == "photo" and value else value
    if price:
        row["Оценка, ₽"] = price
    await push_to_sheet("Заявки", row)
    for q in QUESTIONS:
        if q.get("type") == "photo" and answers.get(q["id"]):
            for admin in ADMIN_IDS:
                try:
                    await bot.send_photo(admin, answers[q["id"]], caption=f"Фото к заявке #{record_id}")
                except Exception:  # админ мог не запустить бота
                    continue


@router.callback_query(F.data == "ld:start")
async def begin(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Form.answering)
    await state.update_data(i=0, answers={}, user={"id": call.from_user.id, "name": user_label(call.from_user)})
    await call.answer()
    await _ask(call.message, state)


@router.callback_query(Form.answering, F.data.startswith("ld:opt:"))
async def option(call: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    q = QUESTIONS[data["i"]]
    n = int(call.data.split(":")[2])
    if "options" not in q or n >= len(q["options"]):
        await call.answer()
        return
    await call.message.edit_text(f"{q['text']}\n✅ {_option_text(q['options'][n])}")
    await _save(state, _option_text(q["options"][n]))
    await _ask(call.message, state)


@router.callback_query(Form.answering, F.data == "ld:skip")
async def skip(call: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await state.update_data(i=data["i"] + 1)
    await call.answer("Пропущено")
    await _ask(call.message, state)


PHONE_RE = re.compile(r"^\+?[\d\s\-()]{10,18}$")


@router.message(Form.answering)
async def answer(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    q = QUESTIONS[data["i"]]
    kind = q.get("type", "options" if "options" in q else "text")
    if kind == "phone":
        if message.contact:
            value = message.contact.phone_number
        elif message.text and PHONE_RE.match(message.text.strip()):
            value = message.text.strip()
        else:
            await message.answer("Похоже, это не номер телефона. Нажмите кнопку или напишите номер, например +7 900 123-45-67.")
            return
    elif kind == "photo":
        if not message.photo:
            await message.answer("Пришлите, пожалуйста, фото" + (" или нажмите «Пропустить»." if q.get("optional") else "."))
            return
        value = message.photo[-1].file_id
    elif kind == "options":
        await message.answer("Выберите вариант кнопкой выше 👆")
        return
    else:
        if not message.text:
            await message.answer("Напишите ответ текстом, пожалуйста.")
            return
        value = message.text.strip()[:1000]
    await _save(state, value)
    await _ask(message, state)


@router.message(Command("leads"))
async def latest(message: Message) -> None:
    if not is_admin(message):
        return
    items = records.latest("lead")
    if not items:
        await message.answer("Заявок пока нет.")
        return
    await message.answer("\n\n".join(
        f"#{r['id']} {r['created_at'][:16].replace('T', ' ')} — {r['user_name']}\n{format_answers(r['data'])}"
        for r in items))
