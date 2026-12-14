#!/usr/bin/env python3
"""Enable multiple Telegram admins in the Julia Turbasova bot and website API.
Run from the tg_psy project directory. Creates backups before modifying anything.

Historical one-off migration script (multi-admin support is already in the
codebase: ADMIN_ID accepts a comma-separated list). Kept for reference only.
"""
from datetime import datetime
from pathlib import Path
import shutil

BASE = Path.cwd()
if not (BASE / "bot" / "config.py").is_file() or not (BASE / "bot" / "handlers" / "admin.py").is_file():
    raise SystemExit("Ошибка: запусти скрипт из каталога проекта tg_psy, где есть bot/config.py")

TARGETS = {
    "bot/config.py": BASE / "bot/config.py",
    "bot/handlers/__init__.py": BASE / "bot/handlers/__init__.py",
    "bot/handlers/admin.py": BASE / "bot/handlers/admin.py",
    "bot/handlers/client.py": BASE / "bot/handlers/client.py",
    "bot/main.py": BASE / "bot/main.py",
    "juliaturbasova.ru/api/book.php": BASE.parent / "juliaturbasova.ru" / "api" / "book.php",
}
for label, path in TARGETS.items():
    if not path.is_file():
        raise SystemExit(f"Ошибка: не найден файл {label}: {path}\nИзменения не внесены.")

contents = {label: path.read_text(encoding="utf-8") for label, path in TARGETS.items()}

def replace(label: str, old: str, new: str, expected: int = 1) -> None:
    current = contents[label]
    actual = current.count(old)
    if actual != expected:
        raise SystemExit(
            f"Остановка без изменений: {label}: ожидалось совпадений {expected}, найдено {actual}. "
            "Возможно, файл отличается от ожидаемой версии."
        )
    contents[label] = current.replace(old, new, expected)

# Parse ADMIN_ID as a comma-separated list while keeping a one-ID compatibility alias.
replace(
    "bot/config.py",
    'ADMIN_ID: int = _get_int("ADMIN_ID", 0)',
    '''def _get_int_list(name: str, default: tuple[int, ...] = ()) -> tuple[int, ...]:
    """Read a comma-separated list of integer IDs from an environment variable."""
    raw_value = os.getenv(name)
    if raw_value is None or not raw_value.strip():
        return default
    parts = [part.strip() for part in raw_value.split(",")]
    if any(not part for part in parts):
        raise ValueError(f"{name} must be a comma-separated list of integers")
    try:
        values = tuple(dict.fromkeys(int(part) for part in parts))
    except ValueError as exc:
        raise ValueError(f"{name} must be a comma-separated list of integers") from exc
    if any(value <= 0 for value in values):
        raise ValueError(f"{name} IDs must be positive integers")
    return values


ADMIN_IDS: tuple[int, ...] = _get_int_list("ADMIN_ID", ())
# Backward-compatible alias for any external code expecting one admin ID.
ADMIN_ID: int = ADMIN_IDS[0] if ADMIN_IDS else 0''',
)

replace(
    "bot/handlers/__init__.py",
    "\ndef web_contact(booking: dict) -> str:\n",
    '''
async def safe_send_many(
    bot: Bot,
    chat_ids: tuple[int, ...],
    text: str,
    parse_mode: str | None = None,
) -> None:
    """Send a notification to every configured admin without failing the main flow."""
    for chat_id in chat_ids:
        await safe_send(bot, chat_id, text, parse_mode=parse_mode)


def web_contact(booking: dict) -> str:
''',
)

replace(
    "bot/handlers/admin.py",
    "from bot.config import ADMIN_ID, DAYS_AHEAD, DB_PATH, WORK_END, WORK_START",
    "from bot.config import ADMIN_IDS, DAYS_AHEAD, DB_PATH, WORK_END, WORK_START",
)
replace(
    "bot/handlers/admin.py",
    "from bot.handlers import client_label, safe_send, web_contact",
    "from bot.handlers import client_label, safe_send, safe_send_many, web_contact",
)
replace(
    "bot/handlers/admin.py",
    "return event.from_user is not None and event.from_user.id == ADMIN_ID",
    "return event.from_user is not None and event.from_user.id in ADMIN_IDS",
)
replace(
    "bot/handlers/admin.py",
    '''        await safe_send(
            bot,
            ADMIN_ID,
            f"⚠️ Отменена запись с сайта ({label}, {booking['time']}). "
            "Бот не может написать этому клиенту — сообщите ему об отмене сами:\\n"
            f"{web_contact(booking)}",
            parse_mode="HTML",
        )''',
    '''        await safe_send_many(
            bot,
            ADMIN_IDS,
            f"⚠️ Отменена запись с сайта ({label}, {booking['time']}). "
            "Бот не может написать этому клиенту — сообщите ему об отмене сами:\\n"
            f"{web_contact(booking)}",
            parse_mode="HTML",
        )''',
)

replace(
    "bot/handlers/client.py",
    "from bot.config import ADMIN_ID, DAYS_AHEAD, DB_PATH",
    "from bot.config import ADMIN_IDS, DAYS_AHEAD, DB_PATH",
)
replace(
    "bot/handlers/client.py",
    "from bot.handlers import safe_send, user_link",
    "from bot.handlers import safe_send, safe_send_many, user_link",
)
replace(
    "bot/handlers/client.py",
    "await safe_send(\n        bot,\n        ADMIN_ID,",
    "await safe_send_many(\n        bot,\n        ADMIN_IDS,",
    expected=2,
)

replace(
    "bot/main.py",
    "if not config.ADMIN_ID:",
    "if not config.ADMIN_IDS:",
)

# Website bookings are queued for every configured admin, not just the first.
replace(
    "juliaturbasova.ru/api/book.php",
    "$chat = cfg('ADMIN_ID');",
    "$chats = array_values(array_unique(array_filter(array_map('trim', explode(',', cfg('ADMIN_ID'))), static fn(string $id): bool => preg_match('/^[1-9]\\d*$/', $id) === 1)));",
)
replace(
    "juliaturbasova.ru/api/book.php",
    "if ($chat !== '') $pdo->prepare('INSERT INTO outbox(booking_id,chat_id,created_at,next_attempt_at) VALUES(?,?,?,?)')->execute([$bid, $chat, time(), time()]);",
    '''if ($chats) {
            $notify = $pdo->prepare('INSERT INTO outbox(booking_id,chat_id,created_at,next_attempt_at) VALUES(?,?,?,?)');
            foreach ($chats as $chat) {
                $notify->execute([$bid, $chat, time(), time()]);
            }
        }''',
)

# Save private backups outside the web roots, then update all files.
stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
backup_root = Path.home() / "multiadmin-backups" / stamp
for label, path in TARGETS.items():
    relative = Path(label)
    backup = backup_root / relative
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup)
for label, path in TARGETS.items():
    path.write_text(contents[label], encoding="utf-8")

print("OK: поддержка двух и более администраторов включена в коде.")
print(f"Резервные копии исходных файлов: {backup_root}")
print("Изменены файлы:")
for label in TARGETS:
    print(f" - {label}")
print("Следующий шаг: в обоих .env укажи ADMIN_ID=ID1,ID2, затем проверь тесты и перезапусти бота.")
