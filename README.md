# babki — бот онлайн-записи для малого бизнеса

Готовый Telegram-бот, который записывает клиентов на свободное время, напоминает им о визите и шлёт владельцу уведомления. Под нового клиента меняется только `config.json`: название, услуги, цены, часы работы, FAQ.

Мы продаём его на Kwork как готовое решение. Как это устроено, описано в [docs/kwork.md](docs/kwork.md). Анкета, которую заполняет клиент, лежит в [docs/anketa.md](docs/anketa.md).

## Что умеет

**Для клиентов:**
- просмотр услуг и цен;
- запись: услуга → день → время → подтверждение;
- просмотр своих записей, перенос и отмена;
- напоминания за 24 и за 2 часа (настраивается) с кнопками «Перенести» и «Не смогу прийти»;
- ответы на частые вопросы и контакты.

**Для владельца:**
- уведомления о новых записях, переносах и отменах;
- команды `/today` и `/week` показывают расписание;
- `/cancel 12` отменяет запись, клиент получает сообщение;
- `/id` показывает свой Telegram ID.

Бот не даёт записать двух клиентов на одно время.

## Запуск локально

```bash
pip install -r requirements.txt
cp .env.example .env   # вписать BOT_TOKEN и ADMIN_IDS
set -a; . ./.env; set +a
python -m booking_bot.bot
```

Токен выдаёт @BotFather (команда `/newbot`). Чтобы узнать `ADMIN_IDS`, запустите бота, напишите ему `/id`, впишите число и перезапустите.

## Новый клиент за 15 минут

1. Клиент заполняет анкету ([docs/anketa.md](docs/anketa.md)) и создаёт бота у @BotFather.
2. Скопируйте `booking_bot/config.json` в `clients/<имя>/config.json` и поправьте по анкете.
3. Запустите с `CONFIG_PATH=clients/<имя>/config.json DB_PATH=clients/<имя>/bookings.db`.

Папка `clients/` не попадает в git, потому что там данные клиентов.

## Хостинг

Быстрый способ: на чистом сервере Ubuntu выполнить от root

```bash
curl -fsSL https://raw.githubusercontent.com/chupikabrik361/babki/main/deploy/install.sh | bash -s -- demo
```

Скрипт поставит Docker, спросит токен (ввод скрыт) и запустит бота. Для нового клиента замените `demo` на его имя.

Подойдёт любой VPS с 512 МБ памяти (обычно 150–300 ₽ в месяц). На одном сервере можно держать ботов нескольких клиентов, по одному процессу на каждого.

```bash
docker build -t booking-bot .
docker run -d --restart=always --name barber \
  -e BOT_TOKEN=... -e ADMIN_IDS=... \
  -e CONFIG_PATH=/data/config.json -e DB_PATH=/data/bookings.db \
  -v $(pwd)/clients/barber:/data booking-bot
```

## Тесты

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```
