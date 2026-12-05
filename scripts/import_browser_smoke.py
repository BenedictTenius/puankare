"""Run against the isolated Compose project created by make test-ui."""

import json
import os

from playwright.sync_api import expect, sync_playwright


def main():
    origin = os.environ["REGISTR_WEB_URL"]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel=os.environ.get("REGISTR_BROWSER_CHANNEL") or None
        )
        with browser:
            page = browser.new_page(
                locale="ru-RU", viewport={"width": 1360, "height": 920}
            )
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(origin + "/integrations")
            page.get_by_label("Название", exact=True).fill("Проверка импорта")
            page.get_by_label("Код источника").fill("acceptance-orders")
            page.get_by_role("button", name="Подключить", exact=True).click()
            src = page.get_by_role("link", name="Проверка импорта", exact=False)
            expect(src).to_be_visible(timeout=12000)
            src.click()
            expect(page).to_have_url(origin + "/integrations/acceptance-orders")
            path = page.url.split("?")[0]

            def submit(key, mode, events, cursor=None):
                page.get_by_role("combobox", name="Режим", exact=True).select_option(
                    mode
                )
                page.get_by_label("ID пакета", exact=True).fill(key)
                if cursor:
                    page.get_by_label("Курсор следующей страницы").fill(cursor)
                page.get_by_label("Массив событий в JSON").fill(json.dumps(events))
                page.get_by_role("button", name="Принять пакет").click()
                row = page.locator(".job-row").filter(
                    has=page.get_by_text(key, exact=True)
                )
                return row

            paid = {
                "external_id": "bank-success",
                "schema_version": 1,
                "occurred_at": "2026-01-01T10:00:00Z",
                "event_type": "billing.payment",
                "payload": {
                    "payment_ref": "external-payment",
                    "status": "succeeded",
                    "amount_minor": 14900,
                    "currency": "RUB",
                },
            }
            row = submit("first", "page", [paid], "remaining")
            expect(row).to_contain_text("Обработан", timeout=17000)
            expect(page.locator(".cursor-line")).to_contain_text("remaining")
            # An identical receipt with an older cursor must still be safe to repeat.
            expect(row).to_contain_text("Добавлено 1")
            row = submit("last", "final", [paid])
            expect(row).to_contain_text("Повторов 1", timeout=17000)
            expect(page.locator(".sync-overview")).to_contain_text(
                "Требует подтверждения"
            )
            page.get_by_role("link", name="Сопоставить", exact=True).click()
            form = page.locator("form").filter(
                has=page.get_by_role("button", name="Сохранить связь")
            )
            expect(form.get_by_label("ID аккаунта, платежа или заказа")).to_have_value(
                "external-payment"
            )
            form.get_by_label("Внутренний ID заказа для связи с платежом").fill(
                "UI-ORDER"
            )
            form.get_by_role("combobox", name="Клиент", exact=True).select_option(
                label="Атлас Бюро"
            )
            form.get_by_role("button", name="Сохранить связь").click()
            expect(page.get_by_text("Связь сохранена", exact=True)).to_be_visible(
                timeout=12000
            )
            expect(
                page.get_by_text("На этой странице все события сопоставлены.")
            ).to_be_visible()

            page.get_by_role("link", name="Клиенты", exact=True).first.click()
            page.get_by_role("link", name="Открыть карточку Атлас Бюро").click()
            cash = page.locator(".cash-order").filter(has_text="UI-ORDER")
            expect(cash).to_contain_text("149,00")
            page.get_by_role("link", name="Биллинг", exact=True).click()
            page.locator("summary").filter(has_text="Состояние платежа").click()
            page.get_by_role("link", name="Открыть исходный пакет").click()
            expect(page.get_by_text("Исходный пакет · first")).to_be_visible()
            page.goto(path)
            conflict = paid | {"payload": dict(paid["payload"], amount_minor=16000)}
            row = submit("conflict", "update", [conflict])
            expect(row).to_contain_text("Противоречащие данные", timeout=17000)
            row.get_by_role("button", name="Повторить обработку").click()
            expect(page.get_by_text("Повтор запрошен", exact=True)).to_be_visible(
                timeout=12000
            )
            expect(row).to_contain_text("Противоречащие данные", timeout=17000)
            expect(row.get_by_text("Ошибка", exact=True)).to_be_visible(timeout=17000)
            page.get_by_label("ID исправляемого пакета").fill("conflict")
            row = submit("corrected", "update", [paid])
            expect(row).to_contain_text("Обработан", timeout=17000)
            expect(
                page.locator(".job-row").filter(
                    has=page.get_by_text("conflict", exact=True)
                )
            ).to_contain_text("Исправлен другим пакетом")
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.get_by_role("heading", name="Импорт данных")).to_be_visible()
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            assert not errors, errors
    print(
        "Chrome: источник, две страницы, повтор, связь платежа, заказ, исходный пакет, конфликт, исправление и мобильный экран — OK."
    )


if __name__ == "__main__":
    main()
