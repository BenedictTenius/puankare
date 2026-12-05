"""Follow two real UI campaigns through the local email/SMS adapter."""
import os
import re
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def main():
    origin=os.environ["REGISTR_WEB_URL"]
    with sync_playwright() as pw, pw.chromium.launch(channel=os.environ.get("REGISTR_BROWSER_CHANNEL") or None) as browser:
        page=browser.new_page(locale="ru-RU",viewport={"width":1360,"height":920})
        page.set_default_timeout(20000)
        problems=[]
        page.on("pageerror",lambda e:problems.append(str(e)))
        page.goto(origin+"/campaigns")
        page.get_by_role("button",name="Открыть демо кампаний").click()
        expect(page.get_by_role("button",name="Вернуться в основной кабинет")).to_be_visible()
        for account,track,channel in [("Бюро Сфера","A","email"),("Студия Маяк","B","sms")]:
            page.goto(origin+"/campaigns")
            name="Кампания "+channel+" "+uuid4().hex[:6]
            page.get_by_label("Название кампании").fill(name)
            page.get_by_label("Коммерческий трек").select_option(track)
            page.get_by_label("Канал связи").select_option(channel)
            page.get_by_label("Аккаунты аудитории").select_option(label=account)
            page.get_by_label("Подтверждать каждую отправку вручную").check()
            page.get_by_role("button",name="Рассчитать аудиторию").click()
            expect(page.get_by_role("heading",name=name,exact=True)).to_be_visible()
            page.get_by_role("button",name="Запустить кампанию").wait_for()
            preview=page.locator(".campaign-member")
            preview.get_by_text("Решение предпросмотра").click()
            expect(preview.locator(".customer-copy")).to_contain_text("Предложение действует до")
            quoted=preview.locator("p b").inner_text()
            page.get_by_role("button",name="Запустить кампанию").click()
            page.get_by_role("link",name="Открыть предложение").click()
            expect(page.get_by_role("heading",name="Предложение для "+account)).to_be_visible()
            expect(page.locator(".quote-price")).to_contain_text(quoted)
            page.get_by_role("button",name="Подтвердить отправку").click()
            delivery=page.locator("section").filter(has=page.get_by_role("heading",name="Доставка и результат"))
            received=delivery.locator("dt",has_text=re.compile("^Доставлено$")).locator("..").locator("dd")
            expect(received).not_to_have_text("События пока нет",timeout=30000)
            offer_url=page.url
            page.get_by_role("link",name="Открыть ссылку клиента").click()
            expect(page.get_by_role("button",name="Перейти к предложению")).to_be_visible()
            page.get_by_role("button",name="Перейти к предложению").click()
            expect(page.get_by_role("heading",name="Условия предложения")).to_be_visible()
            page.goto(offer_url)
            expect(page.locator("dt",has_text=re.compile("^Переход$")).locator("..").locator("dd")).not_to_have_text("События пока нет")
            expect(page.locator("dt",has_text="Связанная оплата").locator("..").locator("dd")).to_have_text("События пока нет")
            page.get_by_label("Ответ клиента").select_option("expensive")
            page.get_by_role("button",name="Сохранить ответ").click()
            expect(page.locator(".campaign-history")).to_contain_text("Дорого")
            page.set_viewport_size({"width":390,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.get_by_role("link",name="Карточка клиента",exact=True).click()
            expect(page.get_by_text("Клиент отметил высокую цену",exact=True)).to_be_visible()
            page.set_viewport_size({"width":1360,"height":920})
        assert not problems,problems
    print("Кампании, предпросмотр, подтверждение email и SMS, доставка, checkout, переход и ответ клиента — OK.")


if __name__=="__main__":
    main()
