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
import re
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


_RAPID_ENGINE: Any = None


def _rapid_engine_get() -> Any:
    global _RAPID_ENGINE
    if _RAPID_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _RAPID_ENGINE = RapidOCR()
    return _RAPID_ENGINE


def ocr_extract(image_bytes: bytes) -> str | None:
    """Best-effort OCR of a payment screenshot; ``None`` when unavailable.

    Tries tesseract (needs the system binary + pytesseract/PIL), then
    RapidOCR (onnxruntime, bundled models, CPU-only). When neither works
    the administrator decides by looking at the forwarded image itself.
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
    try:
        import cv2  # type: ignore[import-not-found]
        import numpy as np  # type: ignore[import-not-found]

        array = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if array is None:
            return None
        result, _elapsed = _rapid_engine_get()(array)
        if result:
            text = "\n".join(str(item[1]) for item in result).strip()
            return text or None
    except Exception:  # noqa: BLE001 - OCR is optional
        return None
    return None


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

    text = ocr_extract(image_bytes)
    found = amount_found(text, int(amount))

    db.mark_payment_submitted(path, int(booking["id"]), stage, proof_hash, file_id)
    return {
        "status": "ok",
        "booking_id": int(booking["id"]),
        "stage": stage,
        "amount": int(amount),
        "ocr_found": found,
        "ocr_text_len": len(text or ""),
    }
