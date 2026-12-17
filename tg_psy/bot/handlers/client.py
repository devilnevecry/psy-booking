"""Payment screenshot handler."""

import logging

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot import db, keyboards
from bot.config import ADMIN_IDS, DB_PATH
from bot.slots import format_date_label

router = Router(name="client")


@router.message(F.photo)
async def payment_photo(message: Message, bot: Bot) -> None:
    """Payment screenshot: forward to admin for manual review."""
    if message.from_user is None or not message.photo:
        return
    user = message.from_user
    db.upsert_user(DB_PATH, user.id, user.full_name)

    booking = db.latest_awaiting_payment(DB_PATH, "telegram", str(message.from_user.id))
    if not booking:
        await message.answer(
            "Сейчас нет записи, ожидающей оплаты. Скриншот можно будет отправить после записи."
        )
        return

    stage_label = "Предоплата" if booking.get("payment_state") == "awaiting_prepay" else "Остаток оплаты"
    caption = (
        "💳 <b>Скриншот оплаты</b>\n\n"
        f"Клиент: {message.from_user.full_name}\n"
        f"Запись #{booking['id']}, {format_date_label(booking['date'])} {booking['time']}\n"
        f"Этап: {stage_label}\n"
        f"Сумма: {booking.get('payment_prepay_amount') or 0} ₽\n"
    )
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_photo(
                admin_id,
                message.photo[-1].file_id,
                caption=caption,
                parse_mode="HTML",
                reply_markup=keyboards.payment_review_keyboard(
                    booking["id"], "prepay" if booking.get("payment_state") == "awaiting_prepay" else "final"
                ),
            )
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning(
                "payment photo to admin failed: %s", exc.__class__.__name__
            )
    await message.answer("Скриншот отправлен администратору на проверку. Ожидайте подтверждения.")