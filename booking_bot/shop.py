"""Бот-каталог с корзиной и заказами (кафе, кондитерские, цветы, небольшие магазины).

Каталог в config.json (раздел shop): категории → товары с ценами. Клиент собирает
корзину, выбирает доставку или самовывоз, оставляет телефон — заказ уходит владельцу.
Владелец меняет статус заказа кнопками, клиент получает уведомление.
"""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup,
                           ReplyKeyboardRemove)

from .common import ADMIN_IDS, DB_PATH, is_admin, kb, notify_admins, now, push_to_sheet, section, user_label
from .records import Records

CFG = section("shop")
CATEGORIES: list[dict] = CFG.get("categories", [])
ITEMS = {item["id"]: item for cat in CATEGORIES for item in cat["items"]}
DELIVERY = CFG.get("delivery", {})
STATUSES = {"accepted": "✅ принят", "cooking": "👩‍🍳 готовится", "on_way": "🚗 в пути",
            "ready": "📦 готов к выдаче", "done": "🎉 выполнен", "cancelled": "❌ отменён"}
records = Records(DB_PATH)
router = Router(name="shop")


class Checkout(StatesGroup):
    phone = State()
    address = State()


def rub(value: int) -> str:
    return f"{value:,} ₽".replace(",", " ")


def start_text() -> str:
    return f"{CFG.get('title', 'Каталог')}\n{CFG.get('intro', '')}".strip()


def start_markup():
    return kb([[("🛍 Каталог", "sh:menu")], [("🧺 Корзина", "sh:cart")]])


async def start(message: Message) -> None:
    await message.answer(start_text(), reply_markup=start_markup())


async def _cart(state: FSMContext) -> dict[str, int]:
    return (await state.get_data()).get("cart", {})


def cart_total(cart: dict[str, int]) -> int:
    return sum(ITEMS[i]["price"] * n for i, n in cart.items() if i in ITEMS)


def delivery_price(total: int, delivery: bool) -> int:
    if not delivery:
        return 0
    free_from = DELIVERY.get("free_from")
    return 0 if free_from and total >= free_from else DELIVERY.get("price", 0)


def cart_lines(cart: dict[str, int]) -> str:
    return "\n".join(f"• {ITEMS[i]['title']} × {n} = {rub(ITEMS[i]['price'] * n)}" for i, n in cart.items() if i in ITEMS)


@router.callback_query(F.data == "sh:menu")
async def menu(call: CallbackQuery) -> None:
    rows = [[(c["title"], f"sh:cat:{c['id']}")] for c in CATEGORIES] + [[("🧺 Корзина", "sh:cart")]]
    await call.message.edit_text("Выберите раздел:", reply_markup=kb(rows))


@router.callback_query(F.data.startswith("sh:cat:"))
async def category(call: CallbackQuery) -> None:
    cat = next((c for c in CATEGORIES if c["id"] == call.data.split(":")[2]), None)
    if not cat:
        await call.answer()
        return
    rows = [[(f"{i['title']} · {rub(i['price'])}", f"sh:item:{i['id']}")] for i in cat["items"]]
    rows.append([("← Разделы", "sh:menu"), ("🧺 Корзина", "sh:cart")])
    await call.message.edit_text(cat["title"], reply_markup=kb(rows))


def _cat_of(item_id: str) -> str:
    return next(c["id"] for c in CATEGORIES if any(i["id"] == item_id for i in c["items"]))


@router.callback_query(F.data.startswith("sh:item:"))
async def item(call: CallbackQuery, state: FSMContext) -> None:
    item_id = call.data.split(":")[2]
    it = ITEMS.get(item_id)
    if not it:
        await call.answer()
        return
    n = (await _cart(state)).get(item_id, 0)
    text = f"<b>{it['title']}</b> — {rub(it['price'])}\n{it.get('desc', '')}".strip()
    if n:
        text += f"\n\nВ корзине: {n} шт."
    rows = [[("➕ В корзину", f"sh:add:{item_id}")] if not n else
            [("➖", f"sh:dec:{item_id}"), (f"{n} шт.", "sh:noop"), ("➕", f"sh:add:{item_id}")],
            [("← Назад", f"sh:cat:{_cat_of(item_id)}"), ("🧺 Корзина", "sh:cart")]]
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb(rows))


@router.callback_query(F.data == "sh:noop")
async def noop(call: CallbackQuery) -> None:
    await call.answer()


async def _change(call: CallbackQuery, state: FSMContext, delta: int) -> str:
    item_id = call.data.split(":")[2]
    cart = dict(await _cart(state))
    if item_id in ITEMS:
        cart[item_id] = max(0, cart.get(item_id, 0) + delta)
        if not cart[item_id]:
            cart.pop(item_id)
        await state.update_data(cart=cart)
        await call.answer("Добавлено" if delta > 0 else "Убрано")
    return item_id


@router.callback_query(F.data.startswith("sh:add:"))
async def add(call: CallbackQuery, state: FSMContext) -> None:
    await _change(call, state, +1)
    await item(call, state)


@router.callback_query(F.data.startswith("sh:dec:"))
async def dec(call: CallbackQuery, state: FSMContext) -> None:
    await _change(call, state, -1)
    await item(call, state)


@router.callback_query(F.data.startswith("sh:cinc:") | F.data.startswith("sh:cdec:"))
async def cart_change(call: CallbackQuery, state: FSMContext) -> None:
    await _change(call, state, +1 if call.data.startswith("sh:cinc:") else -1)
    await cart(call, state)


@router.callback_query(F.data == "sh:cart")
async def cart(call: CallbackQuery, state: FSMContext) -> None:
    items = await _cart(state)
    if not items:
        await call.message.edit_text("Корзина пуста.", reply_markup=kb([[("🛍 Каталог", "sh:menu")]]))
        return
    rows = [[("➖", f"sh:cdec:{i}"), (f"{ITEMS[i]['title']} × {n}", "sh:noop"), ("➕", f"sh:cinc:{i}")]
            for i, n in items.items() if i in ITEMS]
    minimum = CFG.get("min_order", 0)
    total = cart_total(items)
    rows.append([("🛍 Добавить ещё", "sh:menu")])
    if total >= minimum:
        rows.append([("✅ Оформить заказ", "sh:checkout")])
    note = f"\n\nМинимальная сумма заказа — {rub(minimum)}" if total < minimum else ""
    await call.message.edit_text(f"Ваша корзина:\n{cart_lines(items)}\n\nИтого: {rub(total)}{note}",
                                 reply_markup=kb(rows))


@router.callback_query(F.data == "sh:checkout")
async def checkout(call: CallbackQuery, state: FSMContext) -> None:
    rows = []
    if DELIVERY.get("enabled", True):
        free = f", бесплатно от {rub(DELIVERY['free_from'])}" if DELIVERY.get("free_from") else ""
        rows.append([(f"🚗 Доставка ({rub(DELIVERY.get('price', 0))}{free})", "sh:dlv:1")])
    if CFG.get("pickup_address"):
        rows.append([("🏃 Самовывоз", "sh:dlv:0")])
    rows.append([("← Корзина", "sh:cart")])
    await call.message.edit_text("Как получить заказ?", reply_markup=kb(rows))


@router.callback_query(F.data.startswith("sh:dlv:"))
async def choose_delivery(call: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(delivery=call.data.endswith(":1"))
    await state.set_state(Checkout.phone)
    await call.answer()
    markup = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📱 Отправить номер", request_contact=True)]],
                                 resize_keyboard=True, one_time_keyboard=True)
    await call.message.answer("Оставьте телефон для связи (кнопкой или сообщением):", reply_markup=markup)


@router.message(Checkout.phone)
async def got_phone(message: Message, state: FSMContext) -> None:
    phone = message.contact.phone_number if message.contact else (message.text or "").strip()
    if len([c for c in phone if c.isdigit()]) < 10:
        await message.answer("Похоже, это не номер. Например: +7 900 123-45-67")
        return
    await state.update_data(phone=phone)
    if (await state.get_data()).get("delivery"):
        await state.set_state(Checkout.address)
        await message.answer("Адрес доставки (улица, дом, квартира, подъезд):", reply_markup=ReplyKeyboardRemove())
    else:
        await state.set_state(None)
        await message.answer("Спасибо!", reply_markup=ReplyKeyboardRemove())
        await _summary(message, state)


@router.message(Checkout.address)
async def got_address(message: Message, state: FSMContext) -> None:
    if not message.text or len(message.text.strip()) < 5:
        await message.answer("Напишите адрес текстом, пожалуйста.")
        return
    await state.update_data(address=message.text.strip()[:300])
    await state.set_state(None)
    await _summary(message, state)


def _order_text(data: dict) -> str:
    items = data["cart"]
    total = cart_total(items)
    dp = delivery_price(total, data.get("delivery", False))
    how = f"🚗 Доставка: {data.get('address')}" if data.get("delivery") else f"🏃 Самовывоз: {CFG.get('pickup_address', '')}"
    lines = [cart_lines(items), "", how, f"📱 {data.get('phone')}"]
    if dp:
        lines.append(f"Доставка: {rub(dp)}")
    lines.append(f"<b>Итого: {rub(total + dp)}</b>")
    return "\n".join(lines)


async def _summary(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    if not data.get("cart"):
        await message.answer("Корзина пуста.", reply_markup=kb([[("🛍 Каталог", "sh:menu")]]))
        return
    await message.answer("Проверьте заказ:\n\n" + _order_text(data), parse_mode="HTML",
                         reply_markup=kb([[("✅ Подтвердить", "sh:confirm")], [("← Корзина", "sh:cart")]]))


@router.callback_query(F.data == "sh:confirm")
async def confirm(call: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    if not data.get("cart") or not data.get("phone"):
        await call.answer("Корзина пуста", show_alert=True)
        return
    order = {k: data.get(k) for k in ("cart", "delivery", "address", "phone")}
    order["total"] = cart_total(order["cart"]) + delivery_price(cart_total(order["cart"]), order["delivery"])
    order_id = records.add("order", call.from_user.id, user_label(call.from_user), order, now())
    await state.update_data(cart={})
    await call.message.edit_text(f"Заказ #{order_id} принят! Мы скоро свяжемся с вами для подтверждения.",
                                 reply_markup=kb([[("🛍 Каталог", "sh:menu")]]))
    buttons = kb([[("✅ Принят", f"sh:st:{order_id}:accepted"), ("👩‍🍳 Готовится", f"sh:st:{order_id}:cooking")],
                  [("🚗 В пути", f"sh:st:{order_id}:on_way"), ("📦 Готов", f"sh:st:{order_id}:ready")],
                  [("🎉 Выполнен", f"sh:st:{order_id}:done"), ("❌ Отменить", f"sh:st:{order_id}:cancelled")]])
    await push_to_sheet("Заказы", {"№": order_id, "Статус": "новый", "Клиент": user_label(call.from_user),
                                   "Телефон": order["phone"], "Состав": cart_lines(order["cart"]).replace("• ", ""),
                                   "Получение": order.get("address") or "самовывоз", "Сумма, ₽": order["total"]})
    await notify_admins(bot, f"🛒 Новый заказ #{order_id}\nОт: {user_label(call.from_user)}\n\n{_order_text(order)}",
                        parse_mode="HTML", reply_markup=buttons)


@router.callback_query(F.data.startswith("sh:st:"))
async def set_status(call: CallbackQuery, bot: Bot) -> None:
    if call.from_user.id not in ADMIN_IDS:
        await call.answer()
        return
    _, _, order_id, status = call.data.split(":")
    rec = records.get(int(order_id))
    if not rec or status not in STATUSES:
        await call.answer("Заказ не найден", show_alert=True)
        return
    records.set_status(rec["id"], status)
    await push_to_sheet("Заказы", {"№": rec["id"], "Статус": STATUSES[status], "Клиент": rec["user_name"]})
    await call.answer(f"Статус: {STATUSES[status]}")
    try:
        await bot.send_message(rec["user_id"], f"Ваш заказ #{rec['id']}: {STATUSES[status]}")
    except Exception:
        await call.answer("Клиенту не удалось отправить уведомление", show_alert=True)


@router.message(Command("orders"))
async def latest(message: Message) -> None:
    if not is_admin(message):
        return
    items = records.latest("order")
    if not items:
        await message.answer("Заказов пока нет.")
        return
    await message.answer("\n".join(
        f"#{r['id']} {r['created_at'][:16].replace('T', ' ')} — {rub(r['data']['total'])} — "
        f"{STATUSES.get(r['status'], 'новый')} — {r['user_name']}" for r in items))
