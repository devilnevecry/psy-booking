"""Semi-automated prepayment: 50% upfront, screenshot proof, admin approval.

The "Мой налог" (NLK) API is not available, so receipts are issued manually
by the administrator after full payment: the bot sends a ready-made package
(text) and the admin marks the receipt as issued in the bot.

No real payment provider is involved here: this module only stores the
proof hash, runs optional OCR on the screenshot, and tracks payment states
on the booking row (payment_state).
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import subprocess
import sys
import tempfile
from typing import Any

from bot import config, db

FORMAT_PRICES: dict[str, int] = {"diag": 1000, "regular": 1500, "extended": 2000}


def prepay_amount(fmt: str | None) -> int:
    """50% prepayment for a format code (unknown/None counts as "regular")."""
    return FORMAT_PRICES.get(fmt or "", FORMAT_PRICES["regular"]) // 2


def _details_text() -> str:
    details = (config.PAYMENT_DETAILS or "").strip()
    return details if details else "реквизиты уточнит администратор"


def payment_instructions(fmt: str | None) -> str:
    """Text with the prepayment amount and where to send the screenshot."""
    return (
        f"💳 Предоплата 50%: {prepay_amount(fmt)} ₽\n"
        "Время в резерве 15 минут. Пришлите скриншот до истечения срока. Во время проверки бронь сохранится.\n"
        f"Реквизиты: {_details_text()}\n"
        "Пришлите скриншот оплаты сюда, мы проверим и подтвердим запись."
    )


def final_instructions(fmt: str | None) -> str:
    """Text for the remaining balance after the prepayment is verified."""
    total = FORMAT_PRICES.get(fmt or "", FORMAT_PRICES["regular"])
    prepay = total // 2
    return (
        f"💳 Предоплата подтверждена. Остаток к оплате: {total - prepay} ₽ "
        f"(полная стоимость {total} ₽, предоплата {prepay} ₽).\n"
        f"Реквизиты: {_details_text()}\n"
        "Пришлите скриншот оплаты остатка сюда."
    )


_OCR_SCRIPT = """
import sys

import cv2

try:
    cv2.setNumThreads(1)
except Exception:
    pass
img = cv2.imread(sys.argv[1])
if img is None:
    raise SystemExit(2)
h, w = img.shape[:2]
scale = min(1.0, 1600 / max(h, w))
if scale < 1.0:
    img = cv2.resize(img, (int(w * scale), int(h * scale)))
from rapidocr_onnxruntime import RapidOCR

result, _elapsed = RapidOCR()(img)
if result:
    print("\\n".join(str(item[1]) for item in result))
"""


def ocr_extract(image_bytes: bytes) -> str | None:
    """Best-effort OCR of a payment screenshot; ``None`` when unavailable.

    Tries tesseract (needs the system binary + pytesseract/PIL), then
    RapidOCR in a SUBPROCESS (30 s timeout, single-threaded BLAS, image
    downscaled to 1600 px): OCR libraries can abort the whole process on
    memory pressure (observed OpenBLAS OOM on a phone screenshot), and the
    bot must survive that. When OCR is unavailable the administrator
    decides by looking at the forwarded image itself.
    """
    try:
        import pytesseract  # type: ignore[import-not-found]
        from PIL import Image  # type: ignore[import-not-found]

        text = pytesseract.image_to_string(Image.open(io.BytesIO(image_bytes)))
        text = (text or "").strip()
        if text:
            return text
    except Exception:  # noqa: BLE001 - fall through to RapidOCR
        pass
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as tmp:
            tmp.write(image_bytes)
            tmp_path = tmp.name
        env = dict(
            os.environ,
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
            MKL_NUM_THREADS="1",
        )
        proc = subprocess.run(
            [sys.executable, "-c", _OCR_SCRIPT, tmp_path],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )
        text = (proc.stdout or "").strip()
        return text or None
    except Exception:  # noqa: BLE001 - OCR is optional (timeout, crash, missing deps)
        return None
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def amount_found(text: str | None, expected: int) -> bool | None:
    """True/False when OCR text is present, ``None`` when there is no text."""
    if not text:
        return None
    variants = {
        str(expected),
        f"{expected},00",
        f"{expected}.00",
        f"{expected} ₽",
        f"{expected} руб",
        f"{expected} руб.",
    }
    # Word-ish boundaries so "1500" does not match inside "11500".
    for variant in variants:
        if re.search(r"(?<!\d)" + re.escape(variant) + r"(?!\d)", text):
            return True
    return False


def submit_payment_proof(
    path: str,
    channel: str,
    user_id: str,
    image_bytes: bytes,
    file_id: str | None = None,
) -> dict[str, Any]:
    """Register a payment screenshot for the client's nearest unpaid booking.

    Returns ``status`` in {ok, no_booking, duplicate} plus booking/stage/
    amount/OCR details for the admin review message.
    """
    proof_hash = hashlib.sha256(image_bytes or b"").hexdigest()
    if db.payment_proof_exists(path, proof_hash):
        return {
            "status": "duplicate",
            "booking_id": None,
            "stage": None,
            "amount": None,
            "ocr_found": None,
            "ocr_text_len": 0,
        }

    booking = db.latest_awaiting_payment(path, channel, user_id)
    if booking is None:
        return {
            "status": "no_booking",
            "booking_id": None,
            "stage": None,
            "amount": None,
            "ocr_found": None,
            "ocr_text_len": 0,
        }

    stage = "prepay" if booking.get("payment_state") == "awaiting_prepay" else "final"
    fmt = booking.get("format")
    if stage == "prepay":
        amount = booking.get("payment_prepay_amount") or prepay_amount(fmt)
    else:
        total = FORMAT_PRICES.get(fmt or "", FORMAT_PRICES["regular"])
        amount = total - (booking.get("payment_prepay_amount") or prepay_amount(fmt))

    if not db.mark_payment_submitted(path, int(booking["id"]), stage, proof_hash, file_id):
        return {"status": "no_booking"}
    text = ocr_extract(image_bytes)
    found = amount_found(text, int(amount))

    return {
        "status": "ok",
        "booking_id": int(booking["id"]),
        "stage": stage,
        "amount": int(amount),
        "ocr_found": found,
        "ocr_text_len": len(text or ""),
    }


async def forward_proof(channel, result, image_bytes):
    """Forward proof in memory. Reopen submission if no admin received it."""
    from aiogram import Bot
    from aiogram.types import BufferedInputFile
    from bot.keyboards import payment_review_keyboard

    booking_id, stage = result["booking_id"], result["stage"]
    if config.ADMIN_IDS and config.BOT_TOKEN:
        async with Bot(config.BOT_TOKEN).context() as bot:
            delivered = False
            for admin in config.ADMIN_IDS:
                try:
                    await bot.send_photo(
                        admin, BufferedInputFile(image_bytes, filename="payment.jpg"),
                        caption=f"{channel.upper()} · Запись №{booking_id} · {result['amount']} ₽ · "
                                + ("Предоплата" if stage == "prepay" else "Остаток"),
                        reply_markup=payment_review_keyboard(booking_id, stage),
                    )
                    delivered = True
                except Exception:
                    continue
            if delivered:
                return "Скриншот передан администратору. Дождитесь проверки."
    booking = db.payment_booking(config.DB_PATH, booking_id)
    if booking and booking["payment_state"] == stage + "_submitted":
        db.mark_payment_rejected(config.DB_PATH, booking["id"], stage)
    return "Не удалось доставить скриншот. Попробуйте ещё раз или напишите администратору."
