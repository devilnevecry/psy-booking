"""Run against the local PHP smoke server with Playwright and Chromium."""
import os
from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("BASE_URL", "http://127.0.0.1:8765")
DAY = "2030-12-19"
OTHER = "2030-12-20"


def main():
    data = {
        "serverTime": "2030-12-18T12:00:00+03:00", "rev": 1, "tz": "Europe/Moscow",
        "days": {day: [{"t": "10:00", "free": True}] for day in (DAY, OTHER)},
        "extended": {DAY: ["10:00"]},
    }
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page(locale="ru-RU", reduced_motion="reduce")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("window.BOOKING_CONFIG = {pollMs: 200, staleHardMs: 1500}")
        page.route("**/api/availability.php", lambda route: route.fulfill(json=data))
        page.goto(BASE)
        page.get_by_text("Отклонить", exact=True).click()
        expect(page.locator("#nextSlot")).to_contain_text("19 декабря")
        for lang in ("ru", "en"):
            page.locator(f"[data-lang={lang}]").evaluate("el => el.click()")
            for width in (320, 375, 761, 768, 820, 900, 901, 1024, 1440):
                page.set_viewport_size({"width": width, "height": 850})
                if page.locator(".nav-toggle").is_visible():
                    page.locator(".nav-toggle").click()
                button = page.locator(".nav .btn")
                expect(button).to_be_visible()
                bounds = button.bounding_box()
                assert 0 <= bounds["x"] <= width - bounds["width"] + 1, (width, lang, bounds)
                page.keyboard.press("Escape")
        expect(page.locator("#nextSlot")).to_contain_text("19 December")
        page.locator("#quizStep button").first.press("Enter")
        expect(page.locator("#quizStep h3")).to_be_focused()
        page.locator(".day.has").first.click()
        page.locator(".slot").first.click()
        page.locator("[data-format=extended]").click()
        assert page.locator("#botTg").get_attribute("href").endswith("_extended")
        page.locator("#formatChip").click()
        page.locator(".day.has").last.click()
        expect(page.locator("#channelPick")).to_be_hidden()
        page.locator(".slot").first.click()
        page.route("**/api/availability.php", lambda route: route.abort())
        expect(page.locator("#channelPick")).to_be_hidden()
        expect(page.locator("#nextSlot")).to_be_hidden()
        for slots in data["days"].values():
            slots[0]["free"] = False
        page.route("**/api/availability.php", lambda route: route.fulfill(json=data))
        page.evaluate("window.dispatchEvent(new Event('online'))")
        expect(page.locator("#slotsTitle")).to_contain_text("No free", timeout=10000)
        assert not errors, errors
        browser.close()
    print("Browser smoke OK")


if __name__ == "__main__":
    main()
