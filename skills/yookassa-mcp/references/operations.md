# Операции MCP хакатона

Проверено 05.12.2026. Схемы получены от `https://mcp.yookassa.ru/hackathon` через `tools/list`; инструкции для расширений — из `/home/den/Downloads/documentation.html`. Для новой сессии обновить схему командой `schema` либо через нативный MCP-клиент.

## Параметры и результаты

| Операция | Обязательные поля | Дополнительные поля |
| --- | --- | --- |
| `create_payment` | `amount` | `description` до 128 символов, `gateway_id`, `receipt`, `save_payment_method`, `payment_method_id` |
| `get_payment` | `id` (36 символов) | — |
| `get_payments` | — | `created_at_gte`, `created_at_lte`, `cursor`, `limit`, `payment_method`, `status` |
| `create_invoice` | `amount`, `cart`, `expires_at` | `description` до 128 символов, `gateway_id`, `receipt` |
| `get_invoice` | `id` (39 символов) | — |
| `create_refund` | `amount`, `payment_id` (36 символов) | `description` до 250 символов, `receipt` |
| `get_refund` | `id` (36 символов) | — |
| `get_refunds` | — | `payment_id`, `created_at_gte`, `created_at_lte`, `cursor`, `limit`, `status` |
| `get_receipts` | — | `payment_id` **или** `refund_id`, `created_at_gte`, `created_at_lte`, `cursor`, `limit`, `status` |

`amount` везде имеет форму `{"value":"2500.00","currency":"RUB"}`. Суммы считать через `Decimal` или целые копейки. ID сохранять строкой без попытки преобразовать invoice/receipt ID к UUID.

`create_payment` и `get_payment` возвращают `id`, `status`, `amount`, `created_at`, а при наличии — `description`, `confirmation_url`, `payment_method`, `payment_method_id`. Счёт возвращает `id`, `status`, `amount`, опционально `url`, `expires_at`, `description`, `payment_details` с `id` и `status` платежа. Возврат содержит собственный `id`, `payment_id`, `amount`, `status`, `created_at` и опциональное описание.

Ответ `tools/call` обёрнут в MCP CallToolResult. Результат брать из `structuredContent`, а при его отсутствии разбирать JSON из `content[].text`. Перед этим проверять JSON-RPC `error` и `result.isError`. Клиент сохраняет эту обёртку в выводе, чтобы ошибки не терялись.

Списки возвращают `items` и опциональный `next_cursor`. Для следующей страницы передавать его как `cursor` с прежними фильтрами. Размер страницы — 1–100, по умолчанию 10. У списков нет поиска по произвольной строке описания и фильтров по сумме: при необходимости отбирать локально после получения всех страниц нужного периода.

Для отчёта за календарный день в Москве использовать начало `T00:00:00+03:00` и конец `T23:59:59.999+03:00`. Фильтры `created_at_gte/lte` включительные. При последовательных периодах исключать дубли по ID. Определить, означает ли выручка успешные платежи периода или сумму за вычетом возвратов, созданных в этом периоде: это разные показатели.

## Чек

В магазине `1548719` проверка чеков включена. Хотя `receipt` не находится в верхнем `required` схемы `create_payment`, `create_invoice` и `create_refund`, настройка магазина делает его обязательным.

| Поле | Правило хакатона |
| --- | --- |
| `customer` | Как минимум `email` либо `phone`; телефон в формате, описанном сервисом, например `79000000000` |
| `customer.full_name`, `customer.inn` | Опциональные данные покупателя, не подставлять из профиля магазина |
| `internet` | Для интернет-платежа `true` |
| `tax_system_code` | Обязательное целое 1–6, выбранное по данным магазина/пользователя |
| `items` | 1–100 позиций; итог совпадает с суммой операции |
| `items[].description` | 1–128 символов |
| `items[].amount` | Цена единицы: строковая сумма и валюта |
| `items[].quantity` | Положительное **целое число** в запросе хакатона; тип JSON number |
| `items[].vat_code` | Код НДС 1–12, выбранный по данным товара |
| `items[].measure` | `piece` |
| `items[].payment_subject` | Например `commodity` для товара или `service` для услуги |
| `items[].payment_mode` | Например `full_payment`, только если соответствует расчёту |

Пример формы `receipt` для явно согласованных тестовых данных: одна услуга за 2500 RUB, полный расчёт, без НДС, ОСН. Контакт в примере демонстрационный; для операции брать контакт из её задачи.

```json
{
  "customer": {"email": "buyer@example.com"},
  "internet": true,
  "tax_system_code": 1,
  "items": [
    {
      "description": "Онлайн-консультация",
      "amount": {"value": "2500.00", "currency": "RUB"},
      "quantity": 1,
      "vat_code": 1,
      "measure": "piece",
      "payment_subject": "service",
      "payment_mode": "full_payment"
    }
  ]
}
```

Маркированные товары дополнительно требуют `mark_code_info.gs_1m` (рекомендуется Base64), `mark_mode: "0"`, `timezone` 1–11. При поштучной продаже упаковки с общим кодом нужен `mark_quantity` с целыми `numerator` и `denominator`: `1 <= numerator < denominator`. Несмотря на менее строгую фразу в живой схеме, последнее правило задано документацией хакатона. Для товара и его маркировки нужны реальные данные соответствующего тестового сценария.

Ставки и налоговый режим не определять по сумме или названию товара. Код `vat_code: 1` означает «без НДС», `2` — «НДС 0%»; это разные значения. Актуальные ставки, включая коды 11/12 для 22%/22÷122, сверять с [официальным справочником](https://yookassa.ru/developers/payment-acceptance/receipts/54fz/other-services/parameters-values#vat-codes). Это техническое соответствие параметров, а не выбор налогового режима для бизнеса.

MCP хакатона не поддерживает акцизную сумму, таможенную декларацию, данные агента и поставщика агентского чека. Отдельно создать/переотправить чек через MCP нельзя. Возвращаемый чек включает `id`, `type` (`payment`/`refund`), `status`, позиции и при наличии `payment_id`, `refund_id`, `tax_system_code`, `fiscal_document_number`, `fiscal_storage_number`, `fiscal_attribute`, `registered_at`. Не показывать тестовые реквизиты как доказательство настоящей фискализации.

## Счета

`cart` — массив объектов с обязательными `description`, `price` и `quantity`; `discount_price` опционален. `price` и `discount_price` имеют форму `amount`; количество в корзине допускает дробь до трёх десятичных знаков, в отличие от позиций чека хакатона. Если нужен чек и дробная корзина, сначала согласовать поддерживаемое представление позиций, не округлять количество молча.

Сумма корзины с учётом `discount_price`, если она есть, должна совпасть с `amount` и суммой `receipt`. `expires_at` — согласованный срок в формате ISO 8601 с часовым поясом, в будущем. Не использовать устаревающую дату из примера. Пример одной позиции:

```json
{
  "description": "Онлайн-консультация",
  "price": {"value": "2500.00", "currency": "RUB"},
  "quantity": 1
}
```

Сохранение способа оплаты при создании счёта в MCP хакатона недоступно. После оплаты `payment_details.id` использовать для проверки платежа и поиска чека.

## Автоплатежи и возвраты

Сохранение метода задаётся `save_payment_method` в `create_payment`:

- `required`: сохранить обязательно; если невозможно, платёж не проводится.
- `optional`: решение принимает покупатель на странице оплаты.
- `none`: без сохранения.

Без запроса на сохранение поле опускать. После `succeeded` получить `payment_method_id` из ответа сервера. Для повторного списания передать его в новом `create_payment`; новый чек обязателен при текущих настройках. Метод должен принадлежать этому плательщику, а списание — соответствовать согласованным условиям. Отдельного инструмента автоплатежа и расписания в MCP нет.

Для возврата сначала получить `get_payment` и все страницы `get_refunds` с `payment_id`. Успешные возвраты уменьшают доступный остаток; ожидающие также учитывать при проверке риска повторного возврата. Затем передать `create_refund` с исходным `payment_id`, возвращаемой суммой и чеком возвращаемых позиций. Проверить возврат по его собственному `id`, чеки — по `refund_id`.

## Использование клиента

От корня `/home/den/ykassa`:

```bash
python3 skills/yookassa-mcp/scripts/mcp_client.py tools
python3 skills/yookassa-mcp/scripts/mcp_client.py schema create_invoice
python3 skills/yookassa-mcp/scripts/mcp_client.py call get_payments --args '{"limit":10,"status":"succeeded"}'
```

Для вызовов с конкретным ID передавать JSON с реальным ID, например через `--args-file`. Для создания сохранить согласованный полный payload в локальный JSON-файл и передать:

```bash
python3 skills/yookassa-mcp/scripts/mcp_client.py call create_payment --args-file /tmp/yookassa-payment.json --execute
```

Команду создания выполнять только в рамках соответствующего поручения. Аналогично работают `create_invoice` и `create_refund`. Клиент делает один вызов и не повторяет его после ошибки. Он проверяет структуру, обязательные поля, базовые типы и диапазоны по живой схеме; он не является полным JSON Schema-валидатором и не проверяет согласие, арифметику чека, налоговый режим или доступный остаток — эти условия проверяет вызывающий агент.
