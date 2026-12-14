from booking_bot import faq, leads, shop


def test_faq_finds_similar_question():
    assert faq.find_answer("сколько стоит обучение у вас?")["q"] == "Сколько стоит обучение?"
    assert faq.find_answer("а есть пробное занятие")["q"] == "Есть пробный урок?"
    assert faq.find_answer("где припарковаться") is None


def test_leads_estimate_sums_option_prices():
    assert leads.estimate({"object": "1–2 комнаты", "kind": "Капитальный"}) == 450000
    assert leads.estimate({"kind": "Капитальный"}) is None


def test_shop_totals_and_free_delivery():
    cart = {"napoleon": 1, "eclair": 2}
    assert shop.cart_total(cart) == 1900 + 2 * 190
    assert shop.delivery_price(2280, delivery=True) == 300
    assert shop.delivery_price(3000, delivery=True) == 0
    assert shop.delivery_price(500, delivery=False) == 0
