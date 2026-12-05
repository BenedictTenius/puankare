"""Use the finance calculator and commit a funded quote through the web cabinet."""

import os
import re

from playwright.sync_api import expect, sync_playwright


def main():
    origin = os.environ["REGISTR_WEB_URL"]
    with (
        sync_playwright() as pw,
        pw.chromium.launch(
            channel=os.environ.get("REGISTR_BROWSER_CHANNEL") or None
        ) as browser,
    ):
        page = browser.new_page(locale="ru-RU", viewport={"width": 1340, "height": 920})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(origin + "/finance")
        page.get_by_role("button", name="Открыть демо трёх треков").click()

        expect(
            page.get_by_role("button", name="Вернуться в основной кабинет")
        ).to_be_visible()

        def calculate(name, budget=None):
            page.goto(origin + "/finance")
            page.get_by_role("combobox", name="Клиент", exact=True).select_option(
                label=name
            )
            if budget:
                page.get_by_role(
                    "combobox", name="Бюджет кампании", exact=True
                ).select_option(label=budget)
            page.get_by_role("button", name="Рассчитать цену").click()
            panel = page.locator("#calculation")
            expect(panel).to_be_visible()
            return panel

        for name, expected in [
            ("Студия Маяк", "Цена по прайсу · Вторая покупка"),
            ("Артель Форма", "Персональная скидка · Первая оплата"),
            ("Архив Луч", "Персональная скидка · Возобновление подписки"),
            ("Дом Сетки", "Пропустить"),
        ]:
            panel = calculate(name)
            expect(
                panel.get_by_role("heading", name=expected, exact=True)
            ).to_be_visible()
        panel = calculate("Бюро Сфера", "Декабрь")
        price = panel.locator(".quote-price").inner_text()
        assert "1440" in re.sub(r"\s", "", price)
        expect(
            panel.get_by_text("Дополнительная выручка за первые 12 месяцев")
        ).to_be_visible()
        evidence = panel.get_by_role("link", name=re.compile("Заголовки в таблицах"))
        expect(evidence).to_be_visible()
        source_href = evidence.get_attribute("href")
        page.get_by_role("button", name="Зафиксировать предложение и бюджет").click()
        expect(page.get_by_role("heading", name="Сохранённое решение")).to_be_visible()
        expect(page.locator(".quote-price")).to_have_text(price, timeout=15000)
        expect(page.get_by_text("Ожидает подтверждения", exact=True)).to_be_visible()
        expect(page.get_by_text(re.compile("480.*в резерве"))).to_be_visible()
        page.get_by_role("button", name="Подтвердить", exact=True).click()
        expect(page.get_by_text("Подтверждено", exact=True)).to_be_visible()
        page.get_by_role("button", name="Отменить", exact=True).click()
        expect(page.get_by_text("Отменено", exact=True)).to_be_visible()
        expect(page.get_by_text(re.compile("резерв освобождён"))).to_be_visible()
        page.goto(origin + source_href)
        expect(page.locator(source_href[source_href.index("#") :])).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        panel = calculate("Архив Луч")
        assert page.evaluate(
            "document.documentElement.scrollWidth <= window.innerWidth"
        )
        page.locator("summary").filter(has_text="Создать бюджет").click()
        page.get_by_label("Название бюджета").fill("Проверка лимита")
        page.get_by_label("Лимит в минимальных единицах").fill("100")
        page.get_by_role("button", name="Сохранить бюджет").click()
        expect(page.get_by_role("status")).to_have_text("Бюджет создан")
        panel = calculate("Артель Форма", "Проверка лимита")
        expect(
            panel.get_by_role("heading", name="Цена по прайсу · Первая оплата")
        ).to_be_visible()
        expect(panel.get_by_text(re.compile("не хватает бюджета"))).to_be_visible()
        page.locator("summary").filter(has_text="Опубликовать редакцию").click()
        page.get_by_label("Новая версия").fill("smoke-margin")
        page.get_by_label("Предельная скидка, базисные пункты").fill("500")
        page.get_by_label("Ручное подтверждение выше, базисные пункты").fill("500")
        page.get_by_role("button", name="Опубликовать финансовую политику").click()
        expect(page.get_by_role("status")).to_have_text("Редакция опубликована")
        panel = calculate("Бюро Сфера")
        expect(
            panel.get_by_role("heading", name="Цена по прайсу · Расширение договора")
        ).to_be_visible()
        expect(panel.get_by_text(re.compile("выше предельной скидки"))).to_be_visible()
        page.get_by_role("button", name="Вернуться в основной кабинет").click()
        expect(
            page.get_by_role("button", name="Открыть демо трёх треков")
        ).to_be_visible()
        assert not errors, errors
    print(
        "Калькулятор, пять аккаунтов, источник, резерв, подтверждение, отмена и мобильный кабинет — OK."
    )


if __name__ == "__main__":
    main()
