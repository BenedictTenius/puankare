import Link from "next/link";
import { randomUUID } from "node:crypto";
import { detail, localId, stamp } from "@/lib/knowledge";
import {
  channels,
  deliveryStates,
  eventLabels,
  type OfferDetail,
} from "@/lib/campaigns";
import { offerStates } from "@/lib/finance";
import { type PageParams } from "@/lib/view";
import { Refresh, Submit } from "@/components/import-controls";
import { Notice } from "@/components/knowledge/forms";
import { DecisionResult } from "@/components/finance/result";
import {
  closeUnaccepted,
  actOnOffer,
  reconcileProvider,
  replyToOffer,
} from "../../campaigns/actions";
export default async function OfferCard({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<PageParams>;
}) {
  const id = localId((await params).id),
    query = await searchParams,
    o = await detail<OfferDetail>("/offers/" + id);
  const waiting = o.state === "awaiting_confirmation",
    sending = ["queued", "sending", "retry"].includes(o.state);
  const status = (at: string | null) => (at ? stamp(at) : "События пока нет");
  return (
    <>
      <Link className="back-link" href={"/campaigns/" + o.campaign_id}>
        ← {o.campaign_name}
      </Link>
      <div className="page-intro">
        <div>
          <h1>Предложение для {o.account_name}</h1>
          <p>
            <Link className="text-link" href={"/accounts/" + o.account_id}>
              Карточка клиента
            </Link>{" "}
            · {channels[o.channel]} ·{" "}
            {o.transport === "local" ? "Тестовая доставка" : o.transport}
          </p>
        </div>
        <Refresh
          queued={Number(
            sending ||
              (o.transport === "local" &&
                o.state === "accepted" &&
                !o.delivered_at),
          )}
        />
      </div>
      <Notice query={query} />
      <div className="campaign-layout">
        <div className="sync-stack">
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Сообщение клиенту</h2>
              <span>{o.copy_source === "model" ? "Модель" : "Шаблон"}</span>
            </div>
            <h3>{o.subject}</h3>
            <p className="customer-copy">{o.body}</p>
            {o.accepted_at && (
              <a className="text-link" rel="noreferrer" href={o.link}>
                Открыть ссылку клиента →
              </a>
            )}
          </section>
          <section className="panel sync-panel">
            <h2>Доставка и результат</h2>
            <p>
              <strong>{deliveryStates[o.state]}</strong> ·{" "}
              {offerStates[o.offer_state]}
            </p>
            {o.reason && <p role="status">{o.reason}</p>}
            <dl className="campaign-facts">
              <div>
                <dt>Принято провайдером</dt>
                <dd>{status(o.accepted_at)}</dd>
              </div>
              <div>
                <dt>Доставлено</dt>
                <dd>{status(o.delivered_at)}</dd>
              </div>
              <div>
                <dt>Переход</dt>
                <dd>{status(o.clicked_at)}</dd>
              </div>
              <div>
                <dt>Связанная оплата</dt>
                <dd>
                  {o.run.payment_event_id ? (
                    <Link
                      href={
                        "/accounts/" +
                        o.account_id +
                        "?event=" +
                        o.run.payment_event_id
                      }
                    >
                      Открыть событие биллинга
                    </Link>
                  ) : (
                    "События пока нет"
                  )}
                </dd>
              </div>
              {o.bounced_at && (
                <div>
                  <dt>Недоставка</dt>
                  <dd>{stamp(o.bounced_at)}</dd>
                </div>
              )}
            </dl>
            {(waiting || o.state === "queued" || o.state === "retry") && (
              <form className="campaign-actions" action={actOnOffer}>
                <input type="hidden" name="id" value={id} />
                {waiting && (
                  <button className="button" name="action" value="approve">
                    Подтвердить отправку
                  </button>
                )}
                <button
                  className="button outline"
                  name="action"
                  value={waiting ? "reject" : "cancel"}
                >
                  {waiting ? "Отклонить" : "Отменить отправку"}
                </button>
              </form>
            )}
            {o.state === "uncertain" && (
              <form className="sync-form" action={reconcileProvider}>
                <h3>Сверка с провайдером</h3>
                <input type="hidden" name="id" value={id} />
                <input type="hidden" name="request_id" value={randomUUID()} />
                <label>
                  ID сообщения, принятого провайдером
                  <input name="provider_ref" required />
                </label>
                <label>
                  Время приёма (UTC)
                  <input
                    type="datetime-local"
                    step="1"
                    name="accepted_at"
                    required
                  />
                </label>
                <Submit>Зафиксировать квитанцию</Submit>
              </form>
            )}
            {o.state==="uncertain"&&<details className="knowledge-details"><summary>Провайдер подтвердил, что отправки не было</summary><form className="sync-form" action={closeUnaccepted}><input type="hidden" name="id" value={id}/><input type="hidden" name="request_id" value={randomUUID()}/><label>Номер проверки у провайдера<input required name="reference" maxLength={160}/></label><Submit>Закрыть отправку и освободить резерв</Submit></form></details>}
            <details className="knowledge-details">
              <summary>Попытки отправки · {o.attempts.length}</summary>
              {o.attempts.map((a) => (
                <p key={a.number}>
                  #{a.number} ·{" "}
                  {deliveryStates[a.state as keyof typeof deliveryStates] ??
                    a.state}{" "}
                  · {stamp(a.started_at)} {a.detail}
                </p>
              ))}
            </details>
            <Link className="text-link" href={"/finance/decisions/" + id}>
              Цена, резерв и сверка биллинга →
            </Link>
          </section>
          <section className="panel sync-panel">
            <h2>Обратная связь</h2>
            <form action={replyToOffer} className="sync-form">
              <input type="hidden" name="id" value={id} />
              <input type="hidden" name="request_id" value={randomUUID()} />
              <label>
                Ответ клиента
                <select name="kind">
                  <option value="expensive">Дорого</option>
                  <option value="pause">Напишите через месяц</option>
                  <option value="unsubscribe">
                    Не присылайте предложения всему аккаунту
                  </option>
                </select>
              </label>
              <Submit>Сохранить ответ</Submit>
            </form>
            {o.events.length > 0 && (
              <ul className="campaign-history">
                {o.events.map((e) => (
                  <li key={e.source + "/" + e.external_id}>
                    {eventLabels[e.kind] ?? e.kind} · {stamp(e.occurred_at)}
                    {e.resume_at && " · пауза до " + stamp(e.resume_at)}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
        {o.run.result && <DecisionResult result={o.run.result} />}
      </div>
    </>
  );
}
