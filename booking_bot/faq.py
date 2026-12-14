"""Бот-консультант: ответы на частые вопросы по кнопкам и поиск по тексту вопроса.

Если ответа нет, вопрос уходит владельцу. Владелец отвечает «ответом» (reply)
на это сообщение в Telegram — бот пересылает ответ клиенту.
"""
from __future__ import annotations

import re

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.types import CallbackQuery, Message

from .common import ADMIN_IDS, kb, notify_admins, section, user_label

CFG = section("faq")
SECTIONS: list[dict] = CFG.get("sections", [])
router = Router(name="faq")
MARK = re.compile(r"#u(\d+)")


def start_text() -> str:
    return f"{CFG.get('title', 'Ответы на вопросы')}\n{CFG.get('intro', 'Выберите тему или просто напишите вопрос.')}".strip()


def start_markup():
    return kb([[(s["title"], f"fq:s:{n}")] for n, s in enumerate(SECTIONS)])


async def start(message: Message) -> None:
    await message.answer(start_text(), reply_markup=start_markup())


@router.callback_query(F.data == "fq:menu")
async def menu(call: CallbackQuery) -> None:
    await call.message.edit_text(start_text(), reply_markup=start_markup())


@router.callback_query(F.data.startswith("fq:s:"))
async def show_section(call: CallbackQuery) -> None:
    n = int(call.data.split(":")[2])
    if n >= len(SECTIONS):
        await call.answer()
        return
    rows = [[(item["q"], f"fq:q:{n}:{m}")] for m, item in enumerate(SECTIONS[n]["items"])]
    rows.append([("← Темы", "fq:menu")])
    await call.message.edit_text(SECTIONS[n]["title"], reply_markup=kb(rows))


@router.callback_query(F.data.startswith("fq:q:"))
async def show_answer(call: CallbackQuery) -> None:
    _, _, n, m = call.data.split(":")
    try:
        item = SECTIONS[int(n)]["items"][int(m)]
    except (IndexError, ValueError):
        await call.answer()
        return
    await call.message.edit_text(f"<b>{item['q']}</b>\n\n{item['a']}", parse_mode="HTML",
                                 reply_markup=kb([[("← Назад", f"fq:s:{n}"), ("Темы", "fq:menu")]]))


WORD = re.compile(r"[a-zа-яё0-9]+")


def _words(text: str) -> set[str]:
    # Грубый стемминг: первые 5 букв слова, чтобы «доставка» и «доставку» совпадали.
    return {w[:5] for w in WORD.findall(text.lower()) if len(w) > 2}


def find_answer(question: str) -> dict | None:
    """Самый похожий вопрос из базы по совпадению слов (без нейросети)."""
    asked = _words(question)
    best, best_score = None, 0.0
    for s in SECTIONS:
        for item in s["items"]:
            known = _words(item["q"] + " " + item.get("keywords", ""))
            if not known:
                continue
            score = len(asked & known) / len(known)
            if score > best_score:
                best, best_score = item, score
    return best if best_score >= 0.34 else None


@router.message(F.func(lambda m: m.reply_to_message is not None and m.from_user.id in ADMIN_IDS))
async def admin_reply(message: Message, bot: Bot) -> None:
    """Ответ владельца на пересланный вопрос уходит клиенту."""
    found = MARK.search(message.reply_to_message.text or "")
    if not found:
        return
    await bot.send_message(int(found.group(1)), f"💬 Ответ на ваш вопрос:\n{message.text}")
    await message.answer("Отправлено клиенту ✅")


@router.message(StateFilter(None), F.text, ~F.text.startswith("/"))
async def free_question(message: Message, bot: Bot) -> None:
    item = find_answer(message.text)
    if item:
        await message.reply(f"<b>{item['q']}</b>\n\n{item['a']}", parse_mode="HTML",
                             reply_markup=kb([[("Не то — спросить человека", "fq:ask")], [("Темы", "fq:menu")]]))
        return
    await _forward(message, message.from_user, bot, message.text)


@router.callback_query(F.data == "fq:ask")
async def ask_human(call: CallbackQuery, bot: Bot) -> None:
    original = call.message.reply_to_message
    await call.answer()
    await call.message.edit_reply_markup(reply_markup=None)
    if original and original.text:
        await _forward(call.message, call.from_user, bot, original.text)
    else:
        await call.message.answer("Напишите вопрос одним сообщением — передадим его администратору.")


async def _forward(message: Message, user, bot: Bot, question: str) -> None:
    await notify_admins(bot, f"❓ Вопрос от {user_label(user)} #u{user.id}\n\n{question}\n\n"
                             f"Ответьте на это сообщение (Reply), и ответ уйдёт клиенту.")
    await message.answer(CFG.get("forwarded", "Не нашёл готового ответа, передал вопрос администратору. "
                                              "Ответим здесь же, обычно в течение часа."))
