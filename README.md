# ScanEx

Telegram-бот, который периодически сканирует список обменников на BestChange и отправляет в чат уведомления:

- какие обменники появились;
- какие обменники пропали.
- какие обменники стали «Отключен»;
- какие вышли из статуса «Отключен».

## Настройка

1. Создай бота через BotFather и получи `TELEGRAM_BOT_TOKEN`.
2. Создай файл `.env` рядом с `main.py`:

```env
BESTCHANGE_URL=https://www.bestchange.ru/list.html
SCAN_INTERVAL_SECONDS=60
REQUEST_TIMEOUT_SECONDS=30
TELEGRAM_BOT_TOKEN=put_your_bot_token_here
SUBSCRIBERS_FILE=subscribers.json
```

## Запуск

```bash
python main.py
```

Бот работает в бесконечном цикле. Остановка: `Ctrl+C`.

## Запуск в Docker

Собрать образ:

```bash
docker build -t scanex-bot .
```

Запустить контейнер:

```bash
docker run --rm --name scanex-bot --env-file .env -v $(pwd)/data:/app/data scanex-bot
```

## Запуск в Docker Compose

```bash
docker compose up -d --build
```

Логи:

```bash
docker compose logs -f
```

Остановка:

```bash
docker compose down
```

В Compose подписки хранятся в папке `data/` на хосте.

## Как добавить в чат

1. Добавь бота в нужный Telegram-чат (группу).
2. В этом чате отправь команду:

```text
/subscribe
```

После этого уведомления об изменениях будут приходить в чат.

Отписка:

```text
/unsubscribe
```
