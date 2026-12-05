import Link from "next/link";
import {
  type Decision,
  type Expansion,
  type Observed,
  actions,
  scenarios,
  intents,
  percent,
} from "@/lib/finance";
import { money } from "@/lib/view";
import { stamp } from "@/lib/knowledge";
const expansionLabels: Record<keyof Expansion, string> = {
  baseline_mrr_minor: "MRR действующего договора",
  displaced_mrr_minor: "Вытесняемый MRR",
  initial_contract_mrr_minor: "MRR в первом периоде",
  ongoing_contract_mrr_minor: "MRR после промопериода",
  initial_increment_mrr_minor: "Прирост MRR в первом периоде",
  ongoing_increment_mrr_minor: "Прирост MRR по окончании скидки",
  first_year_increment_minor: "Дополнительная выручка за первые 12 месяцев",
  ongoing_run_rate_arr_minor: "Годовой эквивалент постоянного прироста",
};
export function DecisionResult({
  result: r,
  observed,
}: {
  result: Decision;
  observed?: Observed;
}) {
  const q = r.quote;
  const eventHref = (id: string) =>
    "/accounts/" + r.account_id + "?event=" + id + "#event-" + id;
  return (
    <section className="panel sync-panel" id="calculation">
      <div className="card-title">
        <h2>Результат расчёта</h2>
        <span className="sync-state">
          {r.track ? "Трек " + r.track : "Без трека"}
        </span>
      </div>
      <h3>
        {actions[r.action]}
        {r.scenario ? " · " + scenarios[r.scenario] : ""}
      </h3>
      <ul className="finance-reasons">
        {r.reasons.map((s, i) => (
          <li key={i}>{s}</li>
        ))}
      </ul>
      {r.prior_contract && (
        <p className="proof-line">
          Завершённый договор {r.prior_contract.join(" / ")} ·{" "}
          {r.prior_contract_ended_at && stamp(r.prior_contract_ended_at)}
        </p>
      )}
      {r.next_contact_at && (
        <p>Следующий контакт с {stamp(r.next_contact_at)}</p>
      )}
      {r.expected_second_purchase_at && (
        <p className="proof-line">
          Ожидаемая вторая покупка {stamp(r.expected_second_purchase_at)}
        </p>
      )}
      {q && (
        <div className="finance-quote">
          <p>
            {intents[q.intent]} · {q.product_name} · {q.quantity} ед.
          </p>
          <strong className="quote-price">
            {money(q.price_minor, q.currency)}
          </strong>
          <small>
            {q.interval_months ? "за " + q.interval_months + " мес." : "разово"}{" "}
            · до {stamp(q.valid_until)}
          </small>
          <dl className="references">
            <div>
              <dt>Прайс</dt>
              <dd>{money(q.public_price_minor, q.currency)}</dd>
            </div>
            <div>
              <dt>Скидка</dt>
              <dd>{percent(q.discount_bps)}</dd>
            </div>
            <div>
              <dt>Переменные затраты</dt>
              <dd>{money(q.variable_cost_minor, q.currency)}</dd>
            </div>
            <div>
              <dt>Маржинальный доход</dt>
              <dd>
                {money(q.margin_minor, q.currency)} · {percent(q.margin_bps)}
              </dd>
            </div>
            <div>
              <dt>Порог маржи</dt>
              <dd>{percent(q.minimum_margin_bps)}</dd>
            </div>
            {q.subsequent_price_minor !== null && (
              <div>
                <dt>Дальнейшие списания</dt>
                <dd>
                  {q.discount_periods
                    ? "После " + q.discount_periods + " пер. · "
                    : ""}
                  {money(q.subsequent_price_minor, q.currency)} за{" "}
                  {q.interval_months} мес.
                </dd>
              </div>
            )}
          </dl>
          <p>
            Скидка за весь срок · {money(q.budget_cost_minor, q.currency)}
            {r.budget_available_minor !== null &&
              " · доступно на момент расчёта " +
                money(r.budget_available_minor, q.currency)}
          </p>
          <p className="proof-line">
            {q.requires_approval
              ? "Требуется подтверждение менеджера"
              : "Разрешено политикой компании"}{" "}
            ·{" "}
            {r.selection_source === "model"
              ? "Выбор модели " + (r.model_name ?? "")
              : r.selection_source === "policy_fallback"
                ? "Резервное правило компании"
                : "По порядку правил"}{" "}
            · {q.rule}
          </p>
          <details className="knowledge-details">
            <summary>Сравнить допустимые цены</summary>
            {q.options.map((o) => (
              <div className="cash-order" key={o.discount_bps}>
                <strong>
                  {money(o.price_minor, q.currency)} · {percent(o.discount_bps)}
                </strong>
                <small>
                  {o.allowed
                    ? "Допустима"
                    : ({
                        no_increment: "Нет прироста MRR",
                        below_margin: "Ниже порога маржи",
                        zero_price: "Нулевая цена",
                        budget_exceeded: "Недостаточно бюджета",
                        discount_cap: "Выше предельной скидки",
                      }[o.reason] ?? o.reason)}{" "}
                  · маржа {money(o.margin_minor, q.currency)}
                </small>
              </div>
            ))}
          </details>
          {q.expansion && (
            <>
              <h3 className="knowledge-space">Предложенное расширение</h3>
              <dl className="references">
                {(Object.keys(expansionLabels) as (keyof Expansion)[]).map(
                  (k) => (
                    <div key={k}>
                      <dt>{expansionLabels[k]}</dt>
                      <dd>{money(q.expansion![k], q.currency)}</dd>
                    </div>
                  ),
                )}
              </dl>
            </>
          )}
        </div>
      )}
      {observed && q?.expansion && (
        <div className="knowledge-space">
          <h3>Фактическое изменение в биллинге</h3>
          {observed.observed_change_mrr_minor !== null && observed.currency && (
            <strong>
              {money(observed.observed_change_mrr_minor, observed.currency)} MRR
              {observed.observed_change_arr_minor !== null &&
                " · " +
                  money(observed.observed_change_arr_minor, observed.currency) +
                  " в год"}
            </strong>
          )}
          <p className="proof-line">
            {observed.reason} Срез {stamp(observed.as_of)}.
          </p>
        </div>
      )}
      {r.facts.map((e) => (
        <article className="evidence-card" key={e.fact_id}>
          <strong>{e.text}</strong>
          <a
            className="text-link"
            href={
              "/knowledge/" +
              e.document_id +
              "?version=" +
              e.version_id +
              "#fragment-" +
              e.fragment_no
            }
          >
            {e.document_title} · фрагмент {e.fragment_no}
          </a>
        </article>
      ))}
      <details className="knowledge-details">
        <summary>Профиль использования и основания</summary>
        {r.profiles.map((p) => (
          <div className="cash-order" key={p.feature}>
            <strong>{p.feature}</strong>
            <small>
              Активных дней {p.active_days} · завершено {p.completed} · прервано{" "}
              {p.interrupted} · ошибок {p.failed}
            </small>
            <small>
              Последнее действие {stamp(p.last_meaningful_at)} · серий{" "}
              {p.series_count} · максимальная серия {p.longest_series}.
            </small>
            <small>
              Медиана интервала {p.typical_interval_seconds ?? "—"} с · медиана
              измеренной длительности {p.median_duration_ms ?? "—"} мс.
            </small>
            {p.rhythm_ratio !== null && (
              <small>
                Текущий перерыв к обычному интервалу · {p.rhythm_ratio}×
              </small>
            )}
          </div>
        ))}
        {r.rejected_rules.map((x) => (
          <p className="proof-line" key={x}>
            {x}
          </p>
        ))}
        <p className="proof-line">
          Ответственный · {r.recipient.contact_ref ?? "не определён"} ·{" "}
          {r.recipient.channel}
        </p>
        <p className="proof-line">
          Заказы ·{" "}
          {r.orders.length === 0
            ? "нет"
            : r.orders.map((o) => (
                <span key={o.order_ref}>
                  <br />
                  {o.order_ref} ·{" "}
                  {o.amounts
                    .map((a) =>
                      [
                        money(a.paid_minor, a.currency) + " оплачено",
                        money(a.refunded_minor, a.currency) + " возвращено",
                        money(a.net_minor, a.currency) + " остаток",
                      ].join(" / "),
                    )
                    .join(", ") || "без подтверждённой оплаты"}
                </span>
              ))}
          <br />
          Договоры ·{" "}
          {r.subscriptions.map((s) => s.subscription_ref).join(", ") || "нет"}
        </p>
        <div className="proof-links">
          {r.event_ids.map((id, i) => (
            <Link className="text-link" key={id} href={eventHref(id)}>
              Событие {i + 1}
            </Link>
          ))}
        </div>
      </details>
      <p className="proof-line knowledge-space">
        Политика {r.policy_version ?? "не опубликована"} · алгоритм{" "}
        {r.algorithm_version}
        <br />
        Время расчёта {stamp(r.as_of)} · известно к {stamp(r.known_at)}
      </p>
    </section>
  );
}
