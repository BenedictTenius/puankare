"""Exercise the local demo in an isolated Chromium profile using the public UI."""

import os
import re
from datetime import datetime

from playwright.sync_api import expect, sync_playwright


def main():
    origin = os.environ.get("REGISTR_WEB_URL", "http://127.0.0.1:3410").rstrip("/")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel=os.environ.get("REGISTR_BROWSER_CHANNEL") or None
        )
        with browser:
            page = browser.new_page(
                viewport={"width": 1440, "height": 900}, locale="ru-RU"
            )
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(origin)
            expect(page).to_have_url(origin + "/accounts")
            directory = page.get_by_role("table")
            expect(directory.get_by_role("row")).to_have_count(8)

            page.get_by_role("link", name="Следующая страница").click()
            expect(directory.get_by_role("row")).to_have_count(6)
            page.get_by_role("link", name="Предыдущая страница").click()
            expect(directory.get_by_role("row")).to_have_count(8)

            search = page.get_by_role("searchbox", name="Поиск клиентов")
            search.fill("CRM-1041")
            search.press("Enter")
            expect(directory.get_by_role("row")).to_have_count(2)
            page.get_by_role("link", name="Открыть карточку Атлас Бюро").click()
            expect(
                page.get_by_role("heading", name="Атлас Бюро", exact=True)
            ).to_be_visible()
            expect(
                page.get_by_text("Ответственный контакт", exact=True)
            ).to_be_visible()

            page.get_by_role("link", name="Биллинг", exact=True).click()
            event_title = page.locator("summary").filter(has_text="Получена оплата")
            expect(event_title).to_have_count(1)
            event_title.click()
            times = page.locator("details[open] .facts time").evaluate_all(
                "(items) => items.map(item => item.dateTime)"
            )
            assert len(times) == 2 and datetime.fromisoformat(
                times[1]
            ) > datetime.fromisoformat(times[0])

            page.get_by_role("link", name="Все клиенты", exact=True).click()
            page.get_by_role("button", name="Фильтры").click()
            page.get_by_role(
                "combobox", name="Ответственный", exact=True
            ).select_option("false")
            page.get_by_role("button", name="Применить").click()
            expect(directory.get_by_role("row")).to_have_count(4)
            search.fill("несуществующий-клиент")
            search.press("Enter")
            expect(
                page.get_by_role("heading", name="Клиенты не найдены")
            ).to_be_visible()
            page.get_by_role("link", name="Ко всем клиентам").click()

            page.get_by_role("link", name=re.compile("5 декабря · событий")).click()
            expect(
                page.get_by_role("heading", name="Журнал событий", exact=True)
            ).to_be_visible()
            expect(page.locator("details.event-detail")).to_have_count(5)
            page.get_by_role("link", name="К клиентам", exact=True).click()
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("link", name="Открыть карточку Бюро Ветер").click()
            expect(
                page.get_by_role("heading", name="Бюро Ветер", exact=True)
            ).to_be_visible()
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            assert not errors, errors
    print(
        "Браузер: каталог, поиск, фильтры, страницы, контакты, позднее событие, журнал и мобильная карточка — OK."
    )


if __name__ == "__main__":
    main()
