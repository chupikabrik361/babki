#!/usr/bin/env bash
# Установка бота записи на чистый сервер Ubuntu/Debian одной командой.
# Запуск (от root):
#   curl -fsSL https://raw.githubusercontent.com/chupikabrik361/babki/main/deploy/install.sh | bash -s -- demo
# Первый аргумент — имя клиента (латиницей). Каждый клиент — отдельный контейнер.
set -euo pipefail

NAME="${1:-demo}"
REPO="${REPO:-https://github.com/chupikabrik361/babki.git}"
BRANCH="${BRANCH:-main}"
APP_DIR=/opt/babki
DATA_DIR="$APP_DIR/clients/$NAME"

if ! command -v docker >/dev/null; then
  echo ">> Ставлю Docker..."
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq && apt-get install -y -qq docker.io git >/dev/null
  systemctl enable --now docker
fi
command -v git >/dev/null || apt-get install -y -qq git >/dev/null

if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch -q origin "$BRANCH" && git -C "$APP_DIR" checkout -q "$BRANCH" && git -C "$APP_DIR" pull -q
else
  git clone -q -b "$BRANCH" "$REPO" "$APP_DIR"
fi

mkdir -p "$DATA_DIR"
# SYNC_CONFIG=1 — настройки ведутся в репозитории и перезаписываются при каждом деплое (демо).
if [ "${SYNC_CONFIG:-0}" = 1 ] || [ ! -f "$DATA_DIR/config.json" ]; then
  cp "$APP_DIR/booking_bot/config.json" "$DATA_DIR/config.json"
fi

if [ -n "${ENV_FILE:-}" ]; then
  # Неинтерактивный режим (деплой из GitHub Actions): токен приходит готовым файлом.
  install -m 600 "$ENV_FILE" "$DATA_DIR/.env" && rm -f "$ENV_FILE"
elif [ ! -f "$DATA_DIR/.env" ]; then
  # Токен вводится с клавиатуры и не попадает в историю команд.
  read -rsp "Вставь токен бота от @BotFather и нажми Enter: " TOKEN </dev/tty; echo
  read -rp "Telegram ID администраторов через запятую (Enter — пропустить, узнаешь командой /id): " ADMINS </dev/tty
  umask 077
  printf 'BOT_TOKEN=%s\nADMIN_IDS=%s\n' "$TOKEN" "$ADMINS" > "$DATA_DIR/.env"
fi

docker build -q -t booking-bot "$APP_DIR" >/dev/null
docker rm -f "bot-$NAME" >/dev/null 2>&1 || true
docker run -d --restart=always --name "bot-$NAME" \
  --env-file "$DATA_DIR/.env" \
  -e CONFIG_PATH=/data/config.json -e DB_PATH=/data/bookings.db \
  -v "$DATA_DIR:/data" booking-bot >/dev/null

sleep 3
if docker ps --format '{{.Names}}' | grep -qx "bot-$NAME"; then
  echo ">> Бот bot-$NAME запущен. Напиши ему /start в Telegram."
  echo ">> Настройки: $DATA_DIR/config.json  (после правок: docker restart bot-$NAME)"
  echo ">> Админы: $DATA_DIR/.env, строка ADMIN_IDS (после правок запусти этот скрипт ещё раз)"
else
  echo "!! Бот не запустился. Логи:"; docker logs "bot-$NAME" | tail -20; exit 1
fi
