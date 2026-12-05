import { randomUUID } from "node:crypto";
import { addBudget, publishPolicy } from "@/app/finance/actions";
import { Submit } from "@/components/import-controls";
import {
  intents,
  percent,
  type Edition,
  type Budget,
  type Intent,
} from "@/lib/finance";
import { money } from "@/lib/view";
import { stamp } from "@/lib/knowledge";

const templateProduct = {
  key: "product",
  name: "Продукт",
  price_minor: "10000",
  variable_cost_minor: "3000",
  interval_months: 0,
  repeat_after_days: null,
};
const templateRule = {
  key: "first-use",
  track: "C",
  intent: "first",
  product_ref: "product",
  feature_refs: ["feature"],
  discount_bps: [0],
};

export function PolicyPanel({ edition }: { edition?: Edition }) {
  const p = edition?.policy;
  return (
    <section className="panel sync-panel">
      <div className="card-title">
        <h2>Каталог и условия</h2>
        {p && <span className="sync-state">{p.version}</span>}
      </div>
      {p && edition ? (
        <>
          <p className="proof-line">
            Действует с {stamp(edition.effective_from)} · Минимальная маржа{" "}
            {percent(p.min_margin_bps)} · Предельная скидка{" "}
            {percent(p.max_discount_bps)} · Подтверждение выше{" "}
            {percent(p.approval_above_bps)}
          </p>
          <div className="finance-table">
            <table>
              <thead>
                <tr>
                  <th>Продукт</th>
                  <th>Прайс</th>
                  <th>Затраты за единицу</th>
                  <th>Списание</th>
                </tr>
              </thead>
              <tbody>
                {p.products.map((item) => (
                  <tr key={item.key}>
                    <td>
                      <strong>{item.name}</strong>
                      <small>{item.key}</small>
                    </td>
                    <td>{money(item.price_minor, p.currency)}</td>
                    <td>{money(item.variable_cost_minor, p.currency)}</td>
                    <td>
                      {item.interval_months
                        ? "Каждые " + item.interval_months + " мес."
                        : "Разовое"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <details className="knowledge-details">
            <summary>Правила выбора цены</summary>
            {p.rules.map((r) => (
              <div className="cash-order" key={r.key}>
                <strong>
                  {r.track} · {intents[r.intent]} · {r.product_ref}
                </strong>
                <small>
                  {r.key} · {r.feature_refs.join(", ")} · ставки по порядку{" "}
                  {r.discount_bps.map(percent).join(" → ")}
                </small>
              </div>
            ))}
          </details>
        </>
      ) : (
        <p className="muted">У компании пока нет опубликованного каталога.</p>
      )}
      <details className="knowledge-details">
        <summary>Опубликовать редакцию</summary>
        <form action={publishPolicy} className="sync-form">
          <input type="hidden" name="previous" value={p?.version ?? ""} />
          <div className="form-pair">
            <label>
              Новая версия
              <input required name="version" maxLength={160} />
            </label>
            <label>
              Валюта ISO
              <input
                required
                name="currency"
                defaultValue={p?.currency ?? "RUB"}
                pattern="[A-Z]{3}"
              />
            </label>
          </div>
          <div className="form-pair">
            <label>
              Порог маржи, базисные пункты
              <input
                required
                name="margin"
                type="number"
                min={0}
                max={10000}
                defaultValue={p?.min_margin_bps}
              />
            </label>
            <label>
              Срок предложения, дни
              <input
                required
                name="ttl"
                type="number"
                min={1}
                max={365}
                defaultValue={p?.offer_ttl_days}
              />
            </label>
          </div>
          <div className="form-pair">
            <label>
              Предельная скидка, базисные пункты
              <input
                required
                name="cap"
                type="number"
                min={0}
                max={10000}
                defaultValue={p?.max_discount_bps ?? 0}
              />
            </label>
            <label>
              Ручное подтверждение выше, базисные пункты
              <input
                required
                name="approval"
                type="number"
                min={0}
                max={10000}
                defaultValue={p?.approval_above_bps ?? 0}
              />
            </label>
          </div>
          <label>
            Выбор аудитории и цены
            <select name="mode" defaultValue={p?.selection_mode ?? "policy"}>
              <option value="policy">По порядку правил</option>
              <option value="model">Модель в пределах политики</option>
            </select>
          </label>
          <fieldset>
            <legend>Всегда подтверждать вручную</legend>
            {(Object.keys(intents) as Intent[]).map((k) => (
              <label className="check-label" key={k}>
                <input
                  type="checkbox"
                  name="intent"
                  value={k}
                  defaultChecked={p?.approval_intents.includes(k)}
                />
                {intents[k]}
              </label>
            ))}
          </fieldset>
          <div className="form-pair">
            <label>
              Интервал контактов, дни
              <input
                required
                name="cooldown"
                type="number"
                min={0}
                defaultValue={p?.cooldown_days}
              />
            </label>
            <label>
              Окно серии действий, минуты
              <input
                required
                name="series"
                type="number"
                min={1}
                max={1440}
                defaultValue={p?.series_window_minutes}
              />
            </label>
          </div>
          <div className="form-pair">
            <label>
              Ожидание после срока покупки, дни
              <input
                required
                name="grace"
                type="number"
                min={0}
                defaultValue={p?.repeat_grace_days}
              />
            </label>
            <label>
              Длительность окна контакта, дни
              <input
                name="window"
                type="number"
                min={1}
                defaultValue={p?.repeat_window_days ?? ""}
              />
            </label>
          </div>
          <label>
            Приоритет пересекающихся треков
            <select
              name="tracks"
              required
              defaultValue={p?.track_order.join("") ?? ""}
            >
              <option value="" disabled>
                Выберите порядок
              </option>
              {["ABC", "ACB", "BAC", "BCA", "CAB", "CBA"].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
          <label>
            Каталог в JSON · цены в минимальных единицах
            <textarea
              required
              name="products"
              rows={8}
              defaultValue={JSON.stringify(
                p?.products ?? [templateProduct],
                null,
                2,
              )}
            />
          </label>
          <label>
            Правила по приоритету в JSON · 100 базисных пунктов = 1 %
            <textarea
              required
              name="rules"
              rows={8}
              defaultValue={JSON.stringify(p?.rules ?? [templateRule], null, 2)}
            />
          </label>
          <label>
            Цикл повторения по сегментам в днях, JSON
            <textarea
              name="segments"
              defaultValue={JSON.stringify(
                p?.segment_repeat_days ?? {},
                null,
                2,
              )}
            />
          </label>
          <Submit>Опубликовать финансовую политику</Submit>
        </form>
      </details>
    </section>
  );
}
export function BudgetPanel({
  items,
  currency,
}: {
  items: Budget[];
  currency?: string;
}) {
  return (
    <section className="panel sync-panel">
      <div className="card-title">
        <h2>Бюджеты кампаний</h2>
      </div>
      {items.map((b) => (
        <div key={b.id} className="cash-order">
          <strong>{b.name}</strong>
          <small>
            Свободно {money(b.available_minor, b.currency)} из{" "}
            {money(b.limit_minor, b.currency)}
          </small>
          <small>
            В резерве {money(b.reserved_minor, b.currency)} · Израсходовано{" "}
            {money(b.spent_minor, b.currency)}
          </small>
          {b.available_minor === "0" && (
            <span className="sync-state attention">Бюджет исчерпан</span>
          )}
        </div>
      ))}
      {!items.length && <p className="muted">Бюджетов пока нет.</p>}
      <details className="knowledge-details">
        <summary>Создать бюджет</summary>
        <form action={addBudget} className="sync-form">
          <input type="hidden" name="id" value={randomUUID()} />
          <label>
            Название бюджета
            <input required name="name" />
          </label>
          <label>
            Валюта бюджета
            <input
              name="currency"
              required
              pattern="[A-Z]{3}"
              defaultValue={currency ?? "RUB"}
            />
          </label>
          <label>
            Лимит в минимальных единицах
            <input name="limit" inputMode="numeric" pattern="[0-9]+" required />
          </label>
          <Submit>Сохранить бюджет</Submit>
        </form>
      </details>
    </section>
  );
}
