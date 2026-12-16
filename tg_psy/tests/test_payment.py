"""Prepayment: amounts, instructions, proof submission, OCR fallback."""

import pytest

from bot import config, db, payment


@pytest.fixture()
def path(tmp_path):
    p = str(tmp_path / "pay.db")
    db.init_db(p)
    return p


def test_prepay_amounts():
    assert payment.prepay_amount("diag") == 500
    assert payment.prepay_amount("regular") == 750
    assert payment.prepay_amount("extended") == 1000
    assert payment.prepay_amount(None) == 750
    assert payment.prepay_amount("unknown") == 750


def test_instructions_without_details(monkeypatch):
    monkeypatch.setattr(config, "PAYMENT_DETAILS", "", raising=False)
    text = payment.payment_instructions("regular")
    assert "750 ₽" in text
    assert "реквизиты уточнит администратор" in text
    assert "скриншот" in text


def test_instructions_with_details(monkeypatch):
    monkeypatch.setattr(config, "PAYMENT_DETAILS", "Сбербанк 1234", raising=False)
    assert "Сбербанк 1234" in payment.payment_instructions("diag")
    final = payment.final_instructions("diag")
    assert "500 ₽" in final  # остаток: 1000 - 500 предоплата


def test_amount_found_variants():
    assert payment.amount_found("Оплата 500,00 руб", 500) is True
    assert payment.amount_found("500.00", 500) is True
    assert payment.amount_found("500 ₽", 500) is True
    assert payment.amount_found("1500", 500) is False
    assert payment.amount_found("", 500) is None
    assert payment.amount_found(None, 500) is None


def test_ocr_extract_unavailable_never_raises():
    # Local/CI env usually lacks pytesseract: result must be None, not an error.
    assert payment.ocr_extract(b"not an image") is None


def _awaiting(path, channel="vk", user="42", fmt="regular"):
    booking_id = db.create_channel_booking(
        path,
        channel,
        user,
        "2030-03-12",
        "10:00",
        name="Тест",
        format=fmt,
        payment_state="awaiting_prepay",
        payment_prepay_amount=payment.prepay_amount(fmt),
    )
    assert booking_id
    return booking_id


def test_submit_prepay_then_final_flow(path):
    booking_id = _awaiting(path)

    first = payment.submit_payment_proof(path, "vk", "42", b"screenshot-1")
    assert first["status"] == "ok"
    assert first["booking_id"] == booking_id
    assert first["stage"] == "prepay"
    assert first["amount"] == 750
    assert first["ocr_found"] is None
    full = db.get_booking_full(path, booking_id)
    assert full["payment_state"] == "prepay_submitted"
    assert full["proof_hash"]

    duplicate = payment.submit_payment_proof(path, "vk", "42", b"screenshot-1")
    assert duplicate["status"] == "duplicate"

    db.mark_payment_verified(path, booking_id, "prepay")
    assert db.get_booking_full(path, booking_id)["payment_state"] == "awaiting_final"

    second = payment.submit_payment_proof(path, "vk", "42", b"screenshot-2")
    assert second["stage"] == "final"
    assert second["amount"] == 750

    db.mark_payment_verified(path, booking_id, "final")
    assert db.get_booking_full(path, booking_id)["payment_state"] == "paid"

    third = payment.submit_payment_proof(path, "vk", "42", b"screenshot-3")
    assert third["status"] == "no_booking"


def test_submit_no_booking(path):
    result = payment.submit_payment_proof(path, "max", "nobody", b"img")
    assert result["status"] == "no_booking"
    assert result["booking_id"] is None


def test_rejected_returns_to_awaiting_and_receipt_mark(path):
    booking_id = _awaiting(path)
    payment.submit_payment_proof(path, "vk", "42", b"img-x")
    db.mark_payment_rejected(path, booking_id, "prepay")
    assert db.get_booking_full(path, booking_id)["payment_state"] == "awaiting_prepay"

    db.mark_receipt_issued(path, booking_id)
    assert db.get_booking_full(path, booking_id)["receipt_issued_at"]


def test_ocr_extract_reads_amount_from_generated_receipt():
    import io

    import pytest
    from PIL import Image, ImageDraw

    pytest.importorskip("rapidocr_onnxruntime")
    pytest.importorskip("cv2")
    image = Image.new("RGB", (900, 400), "white")
    draw = ImageDraw.Draw(image)
    draw.text((30, 30), "SBП Perevod 750.00 RUB", fill="black")
    draw.text((30, 90), "16.12.2026 12:00", fill="black")
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    text = payment.ocr_extract(buffer.getvalue())
    assert text
    assert payment.amount_found(text, 750) is True
