import os
import json
import threading
import time
from pathlib import Path
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv


def _parse_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
        if value <= 0:
            raise ValueError
        return value
    except ValueError:
        print(f"[WARN] Некорректное значение {name}={raw!r}, используется {default}")
        return default


def fetch_exchangers(url: str, timeout_seconds: int) -> set[str]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    }
    response = requests.get(url, headers=headers, timeout=timeout_seconds)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    table = soup.select_one("#content_table")
    if table is None:
        raise RuntimeError("Не удалось найти таблицу #content_table на странице")

    names: set[str] = set()
    for name_cell in table.select("tbody tr td.bj .ca"):
        name = name_cell.get_text(strip=True)
        if name:
            names.add(name)

    if not names:
        raise RuntimeError("Список обменников пустой — возможно изменилась структура страницы")

    return names


def format_ts() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _log(message: str) -> None:
    print(f"[{format_ts()}] {message}")


def load_subscribers(path: Path) -> set[int]:
    if not path.exists():
        return set()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return set()
        return {int(x) for x in raw}
    except Exception:
        _log(f"[WARN] Не удалось прочитать {path.name}, используется пустой список")
        return set()


def save_subscribers(path: Path, subscribers: set[int]) -> None:
    path.write_text(
        json.dumps(sorted(subscribers), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def telegram_api_request(
    token: str,
    method: str,
    payload: dict,
    timeout_seconds: int,
) -> dict:
    response = requests.post(
        f"https://api.telegram.org/bot{token}/{method}",
        json=payload,
        timeout=timeout_seconds,
    )
    response.raise_for_status()
    return response.json()


def send_telegram_message(
    token: str,
    chat_id: int,
    text: str,
    timeout_seconds: int,
) -> tuple[bool, str]:
    try:
        data = telegram_api_request(
            token=token,
            method="sendMessage",
            payload={"chat_id": chat_id, "text": text},
            timeout_seconds=timeout_seconds,
        )
        if not data.get("ok", False):
            return False, str(data.get("description", "unknown error"))
        return True, ""
    except Exception as exc:
        return False, str(exc)


def _normalize_command(text: str) -> str:
    cmd = text.strip().split()[0].lower()
    return cmd.split("@", 1)[0]


def _help_text() -> str:
    return (
        "Команды:\n"
        "/subscribe — подписать этот чат на уведомления\n"
        "/unsubscribe — отписать этот чат\n"
        "/help — показать помощь"
    )


def process_command(
    token: str,
    chat_id: int,
    text: str,
    subscribers: set[int],
    subscribers_path: Path,
    subscribers_lock: threading.Lock,
    timeout_seconds: int,
) -> None:
    if not text.startswith("/"):
        return

    command = _normalize_command(text)

    if command in {"/start", "/help"}:
        send_telegram_message(token, chat_id, _help_text(), timeout_seconds)
        return

    if command == "/subscribe":
        with subscribers_lock:
            added = chat_id not in subscribers
            subscribers.add(chat_id)
            save_subscribers(subscribers_path, subscribers)
        message = (
            "✅ Чат подписан на уведомления об изменениях обменников."
            if added
            else "ℹ️ Чат уже подписан."
        )
        send_telegram_message(token, chat_id, message, timeout_seconds)
        _log(f"Подписка чата {chat_id}")
        return

    if command == "/unsubscribe":
        with subscribers_lock:
            removed = chat_id in subscribers
            subscribers.discard(chat_id)
            save_subscribers(subscribers_path, subscribers)
        message = "✅ Чат отписан." if removed else "ℹ️ Чат не был подписан."
        send_telegram_message(token, chat_id, message, timeout_seconds)
        _log(f"Отписка чата {chat_id}")
        return

    send_telegram_message(token, chat_id, "Неизвестная команда.\n\n" + _help_text(), timeout_seconds)


def poll_telegram_updates(
    token: str,
    subscribers: set[int],
    subscribers_path: Path,
    subscribers_lock: threading.Lock,
    timeout_seconds: int,
) -> None:
    offset: int | None = None

    while True:
        try:
            payload: dict[str, object] = {
                "timeout": 30,
                "allowed_updates": ["message"],
            }
            if offset is not None:
                payload["offset"] = offset

            data = telegram_api_request(
                token=token,
                method="getUpdates",
                payload=payload,
                timeout_seconds=timeout_seconds + 35,
            )

            for update in data.get("result", []):
                if not isinstance(update, dict):
                    continue
                if "update_id" in update:
                    offset = int(update["update_id"]) + 1

                message = update.get("message")
                if not isinstance(message, dict):
                    continue
                chat = message.get("chat")
                if not isinstance(chat, dict) or "id" not in chat:
                    continue

                chat_id = int(chat["id"])
                text = str(message.get("text", ""))
                process_command(
                    token=token,
                    chat_id=chat_id,
                    text=text,
                    subscribers=subscribers,
                    subscribers_path=subscribers_path,
                    subscribers_lock=subscribers_lock,
                    timeout_seconds=timeout_seconds,
                )
        except Exception as exc:
            _log(f"Ошибка polling Telegram: {exc}")
            time.sleep(5)


def build_change_message(appeared: list[str], disappeared: list[str], total_count: int) -> str:
    lines = [
        "🔔 Изменения на BestChange",
        f"Всего обменников сейчас: {total_count}",
        "",
    ]

    if appeared:
        lines.append(f"Появились ({len(appeared)}):")
        lines.extend(f"+ {name}" for name in appeared)
        lines.append("")

    if disappeared:
        lines.append(f"Пропали ({len(disappeared)}):")
        lines.extend(f"- {name}" for name in disappeared)

    return "\n".join(lines).strip()


def chunk_lines(lines: list[str], max_len: int = 3500) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for line in lines:
        add_len = len(line) + (1 if current else 0)
        if current and current_len + add_len > max_len:
            chunks.append("\n".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += add_len

    if current:
        chunks.append("\n".join(current))
    return chunks


def build_change_messages(appeared: list[str], disappeared: list[str], total_count: int) -> list[str]:
    messages: list[str] = [build_change_message(appeared, disappeared, total_count)]

    if appeared:
        appeared_lines = [f"Появились ({len(appeared)}):", *[f"+ {name}" for name in appeared]]
        messages.extend(chunk_lines(appeared_lines))

    if disappeared:
        disappeared_lines = [
            f"Пропали ({len(disappeared)}):",
            *[f"- {name}" for name in disappeared],
        ]
        messages.extend(chunk_lines(disappeared_lines))

    return messages


def notify_subscribers(
    token: str,
    texts: list[str],
    subscribers: set[int],
    subscribers_path: Path,
    subscribers_lock: threading.Lock,
    timeout_seconds: int,
) -> None:
    with subscribers_lock:
        chat_ids = sorted(subscribers)

    for chat_id in chat_ids:
        ok = True
        error_text = ""
        for text in texts:
            ok, error_text = send_telegram_message(token, chat_id, text, timeout_seconds)
            if not ok:
                break

        if ok:
            continue

        _log(f"Не удалось отправить в чат {chat_id}: {error_text}")
        error_l = error_text.lower()
        should_remove = (
            "chat not found" in error_l
            or "bot was kicked" in error_l
            or "forbidden" in error_l
        )
        if should_remove:
            with subscribers_lock:
                subscribers.discard(chat_id)
                save_subscribers(subscribers_path, subscribers)
            _log(f"Чат {chat_id} удален из подписки")


def main() -> None:
    load_dotenv()

    url = os.getenv("BESTCHANGE_URL", "https://www.bestchange.ru/list.html")
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    interval_seconds = _parse_int_env("SCAN_INTERVAL_SECONDS", 60)
    timeout_seconds = _parse_int_env("REQUEST_TIMEOUT_SECONDS", 30)

    if not token:
        raise RuntimeError("Не задан TELEGRAM_BOT_TOKEN в .env")

    subscribers_path = Path(os.getenv("SUBSCRIBERS_FILE", "subscribers.json"))
    subscribers_lock = threading.Lock()
    subscribers = load_subscribers(subscribers_path)

    polling_thread = threading.Thread(
        target=poll_telegram_updates,
        kwargs={
            "token": token,
            "subscribers": subscribers,
            "subscribers_path": subscribers_path,
            "subscribers_lock": subscribers_lock,
            "timeout_seconds": timeout_seconds,
        },
        daemon=True,
    )
    polling_thread.start()

    _log(f"Запуск мониторинга: {url}")
    _log(f"Интервал: {interval_seconds} сек")
    _log(f"Подписанных чатов: {len(subscribers)}")
    _log("Бот запущен. Добавь его в чат и отправь /subscribe")

    previous: set[str] | None = None

    while True:
        try:
            current = fetch_exchangers(url=url, timeout_seconds=timeout_seconds)
            if previous is None:
                _log(f"Первый снимок: найдено {len(current)} обменников")
            else:
                appeared = sorted(current - previous)
                disappeared = sorted(previous - current)

                if not appeared and not disappeared:
                    _log(f"Изменений нет. Всего: {len(current)}")
                else:
                    _log("Изменения списка обменников:")
                    if appeared:
                        print(f"Появились ({len(appeared)}):")
                        for name in appeared:
                            print(f"    + {name}")
                    if disappeared:
                        print(f"Пропали ({len(disappeared)}):")
                        for name in disappeared:
                            print(f"    - {name}")

                    notify_subscribers(
                        token=token,
                        texts=build_change_messages(
                            appeared=appeared,
                            disappeared=disappeared,
                            total_count=len(current),
                        ),
                        subscribers=subscribers,
                        subscribers_path=subscribers_path,
                        subscribers_lock=subscribers_lock,
                        timeout_seconds=timeout_seconds,
                    )

            previous = current
        except requests.RequestException as exc:
            _log(f"Ошибка запроса: {exc}")
        except Exception as exc:
            _log(f"Ошибка обработки: {exc}")

        time.sleep(interval_seconds)


if __name__ == "__main__":
    main()
