import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { detail, localId, stamp } from "@/lib/knowledge";
import { get, type AccountDetail } from "@/lib/api";
import {
  jobStates,
  offerStates,
  type Advice,
  type Run,
  type Observed,
} from "@/lib/finance";
import { DecisionResult } from "@/components/finance/result";
import { reviewOffer } from "../../actions";
import { money } from "@/lib/view";
import { Submit, Refresh } from "@/components/import-controls";
export const metadata = { title: "Сохранённое решение" };
export default async function Saved({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const id = localId((await params).id),
    run = await detail<Run>("/decisions/" + id);
  const [account, observed, advice] = await Promise.all([
    get<AccountDetail>("/accounts/" + run.account_id),
    run.result?.quote?.expansion
      ? get<Observed>("/decisions/" + id + "/billing-change")
      : Promise.resolve(undefined),
    run.result?.advice_id
      ? get<Advice>("/decisions/" + id + "/advice")
      : Promise.resolve(undefined),
  ]);
  return (
    <>
      <Link className="back-link" href="/finance">
        <ArrowLeft size={15} />
        Финансовая модель
      </Link>
      <div className="page-intro">
        <div>
          <h1>Сохранённое решение</h1>
          <p>
            <Link className="text-link" href={"/accounts/" + account.id}>
              {account.name}
            </Link>{" "}
            · {jobStates[run.state]} · {run.id.slice(0, 8)}
          </p>
        </div>
      </div>
      {run.offer_state && (
        <section className="panel sync-panel">
          <div className="card-title">
            <h2>Предложение</h2>
            <span className="sync-state">{offerStates[run.offer_state]}</span>
          </div>
          {run.result?.quote && (
            <p>
              Скидка за весь срок ·{" "}
              {money(run.reservation_minor ?? "0", run.result.quote.currency)} ·{" "}
              {{
                reserved: "в резерве",
                released: "резерв освобождён",
                spent: "израсходовано",
              }[run.reservation_state ?? ""] ?? "без резерва"}
            </p>
          )}
          {run.linked_order_ref && (
            <p>Связанный заказ · {run.linked_order_ref}</p>
          )}
          {run.resumed_at && (
            <p>Подписка возобновлена {stamp(run.resumed_at)}</p>
          )}
          {run.settlement_issue && <p role="alert">{run.settlement_issue}</p>}
          {run.offer_state === "needs_review" && (
            <p>
              Проверьте основания и срок действия факта.{" "}
              <Link
                className="text-link"
                href={
                  "/finance?account=" + run.account_id + "&as_of=&known_at="
                }
              >
                Пересчитать на текущих данных
              </Link>
            </p>
          )}
          <div className="proof-links">
            {(run.offer_state === "awaiting_approval"
              ? [
                  ["approve", "Подтвердить"],
                  ["reject", "Отклонить"],
                ]
              : run.offer_state === "ready" ||
                  run.offer_state === "needs_review"
                ? [["cancel", "Отменить"]]
                : []
            )
              .concat([["reconcile", "Сверить с биллингом"]])
              .map(([action, label]) => (
                <form action={reviewOffer} key={action}>
                  <input type="hidden" name="id" value={run.id} />
                  <input type="hidden" name="action" value={action} />
                  <Submit>{label}</Submit>
                </form>
              ))}
          </div>
        </section>
      )}
      {advice && (
        <section className="panel sync-panel">
          <details>
            <summary>Основания выбора модели</summary>
            <p>
              {advice.model ?? "Модель не подключена"} ·{" "}
              {{
                accepted: "Выбор проверен",
                invalid: "Ответ не прошёл проверку",
                unavailable: "Сервис недоступен",
                unconfigured: "Действует правило компании",
              }[advice.status] ?? advice.status}
            </p>
            <pre className="edition-json">
              {JSON.stringify(
                { input: advice.context, choice: advice.choice },
                null,
                2,
              )}
            </pre>
          </details>
        </section>
      )}
      {run.result ? (
        <DecisionResult result={run.result} observed={observed} />
      ) : (
        <section className="panel sync-panel">
          {run.error ? (
            <p role="alert">{run.error}</p>
          ) : (
            <>
              <p role="status">Расчёт ожидает обработки воркером.</p>
              <Refresh queued={1} />
            </>
          )}
        </section>
      )}
    </>
  );
}
