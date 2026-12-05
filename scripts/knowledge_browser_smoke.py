"""Exercise the editorial workflow and immutable snapshots in the disposable demo."""

import os
import re

from playwright.sync_api import expect, sync_playwright


def main():
    origin = os.environ["REGISTR_WEB_URL"]
    quote = "Экспорт таблиц включает идентификаторы строк."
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
            page.goto(origin + "/knowledge")

            def disclose(name):
                page.locator("summary").filter(
                    has_text=re.compile("^" + re.escape(name) + "$")
                ).click()

            def account(name):
                page.get_by_role("navigation", name="Основная навигация").get_by_role(
                    "link", name="Клиенты", exact=True
                ).click()
                search = page.get_by_role("searchbox", name="Поиск клиентов")
                search.fill(name)
                search.press("Enter")
                page.get_by_role(
                    "link", name="Открыть карточку " + name, exact=True
                ).click()
                expect(
                    page.get_by_role("heading", name=name, exact=True)
                ).to_be_visible()

            disclose("Добавить источник")
            page.get_by_label("Название источника").fill("Журнал для проверки")
            page.get_by_label("Код источника").fill("smoke-release")
            page.get_by_role("button", name="Сохранить источник").click()
            expect(page.get_by_role("status")).to_have_text("Источник добавлен")

            def upload_document(title, code, body):
                disclose("Загрузить документ")
                page.get_by_role("combobox", name="Источник документа").select_option(
                    label="Журнал для проверки"
                )
                page.get_by_label("Внешний код документа").fill(code)
                page.get_by_label("Название документа").fill(title)
                page.get_by_label("Код версии").fill("1.0")
                page.get_by_label("Опубликовано источником, UTC").fill(
                    "2026-03-01T10:00:00"
                )
                page.get_by_label("Текст документа").fill(body)
                page.get_by_role("button", name="Загрузить версию").click()
                expect(page.get_by_role("heading", name=title)).to_be_visible()

            upload_document(
                "Идентификаторы строк",
                "rows",
                "Изменения табличного модуля\n\n" + quote,
            )
            expect(page.locator(".fact-card")).to_contain_text("Кандидат")
            doc_url = page.url.split("?")[0]
            account("Атлас Бюро")
            expect(
                page.locator("#knowledge").get_by_text(quote, exact=True)
            ).to_have_count(0)
            page.goto(doc_url)
            page.get_by_role("button", name="Ввести версию в действие").click()
            expect(page.get_by_role("status")).to_have_text("Версия введена в действие")
            disclose("Проверить и подтвердить")
            page.get_by_role("button", name="Подтвердить факт").click()
            expect(page.get_by_role("status")).to_have_text("Факт подтверждён")
            account("Мастерская Нота")
            expect(
                page.locator("#knowledge").get_by_text(quote, exact=True)
            ).to_have_count(0)
            account("Атлас Бюро")
            proof = page.locator(".evidence-card").filter(has_text=quote)
            proof.get_by_role("link", name="analytics /", exact=False).click()
            expect(page.locator("details.event-detail[open]")).to_contain_text(
                "Экспорт"
            )
            page.go_back()
            proof.get_by_role("checkbox").check()
            page.get_by_role("button", name="Сохранить основания в черновик").click()
            expect(
                page.get_by_role("heading", name="Основания черновика")
            ).to_be_visible()
            draft_url = page.url.split("?")[0]
            snap = page.locator("section").filter(
                has=page.get_by_role("heading", name="Сохранённая редакция 1")
            )
            snap.get_by_role(
                "link", name=re.compile("Идентификаторы строк · версия")
            ).click()
            expect(page).to_have_url(re.compile(r"#fragment-2$"))
            expect(page.locator(":target")).to_contain_text(quote)
            expect(
                page.get_by_role("link", name=re.compile("Атлас Бюро.*Черновик"))
            ).to_be_visible()
            page.get_by_role("link", name="Черновики с этим фактом").click()
            expect(page.locator("#dependents")).to_contain_text("По выбранному факту")
            expect(page.locator("#dependents")).to_contain_text("Атлас Бюро")
            disclose("Отозвать документ")
            page.get_by_role("button", name="Подтвердить отзыв документа").click()
            expect(page.get_by_role("status")).to_have_text("Документ отозван")
            account("Атлас Бюро")
            expect(
                page.locator("#knowledge .evidence-card").filter(has_text=quote)
            ).to_have_count(0)
            page.goto(draft_url)
            expect(page.locator(".page-intro")).to_contain_text("Требует пересмотра")
            expect(snap).to_contain_text(quote)
            page.set_viewport_size({"width": 390, "height": 844})
            expect(snap).to_be_visible()
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            page.get_by_role(
                "checkbox", name=re.compile("Экспорт таблиц сохраняет названия")
            ).check()
            page.get_by_role("button", name="Сохранить новую редакцию").click()
            expect(
                page.get_by_role("heading", name="Сохранённая редакция 2")
            ).to_be_visible()
            page.get_by_role("link", name="Предыдущая редакция").click()
            expect(snap).to_contain_text(quote)
            # The selection from the first page must survive moving to a second page.
            page.set_viewport_size({"width": 1360, "height": 920})
            page.goto(origin + "/knowledge")
            examples = [f"Экспорт содержит столбец №{n}." for n in range(1, 12)]
            upload_document("Поля выгрузки", "columns", "\n\n".join(examples))
            page.get_by_role("button", name="Ввести версию в действие").click()
            for claim in examples:
                card = page.locator(".fact-card").filter(
                    has=page.get_by_text(claim, exact=True)
                )
                card.locator("summary").filter(
                    has_text="Проверить и подтвердить"
                ).click()
                card.get_by_role("button", name="Подтвердить факт").click()
                expect(card.locator(".sync-state")).to_have_text("Подтверждён")
            account("Атлас Бюро")
            choices = page.locator("#knowledge .evidence-card")
            first = choices.first.locator("strong").inner_text()
            choices.first.get_by_role("checkbox").check()
            page.get_by_role("button", name="Ещё основания").click()
            expect(page.locator("#knowledge")).to_contain_text(
                "На других страницах выбрано 1"
            )
            second = choices.last.locator("strong").inner_text()
            assert first != second
            choices.last.get_by_role("checkbox").check()
            page.get_by_role("button", name="Сохранить основания в черновик").click()
            expect(snap.locator(".evidence-card")).to_have_count(2)
            expect(snap).to_contain_text(first)
            expect(snap).to_contain_text(second)
            assert not errors, errors
    print(
        "Браузер знаний: импорт, подтверждение, выбор клиента, первоисточники, отзыв, пересмотр и сохранённая редакция — OK."
    )


if __name__ == "__main__":
    main()
