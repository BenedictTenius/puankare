import Link from "next/link";
import { get } from "@/lib/api";
import {
  channels,
  deliveryStates,
  outcome,
  type Offer,
  type Page,
} from "@/lib/campaigns";
import { pageNumber, stamp } from "@/lib/knowledge";
import { value, type PageParams } from "@/lib/view";
import { Pager } from "@/components/knowledge/forms";
import { Refresh } from "@/components/import-controls";
export const metadata = { title: "Предложения" };
export default async function Offers({
  searchParams,
}: {
  searchParams: Promise<PageParams>;
}) {
  const query = await searchParams,
    page = pageNumber(query),
    state = value(query, "state"),
    campaign = value(query, "campaign_id");
  const offers = await get<Page<Offer>>("/offers", {
    page: String(page),
    page_size: "20",
    state,
    campaign_id: campaign,
  });
  return (
    <>
      <div className="page-intro">
        <div>
          <h1>Предложения</h1>
          <p>Согласование, отправка и результаты по клиентам</p>
        </div>
        <Refresh
          queued={Number(
            offers.items.some(
              (o) =>
                ["queued", "sending", "retry"].includes(o.state) ||
                (o.transport === "local" &&
                  o.state === "accepted" &&
                  !o.delivered_at),
            ),
          )}
        />
      </div>
      <section className="panel sync-panel">
        <form className="campaign-filter-form" method="get">
          {campaign && (
            <input type="hidden" name="campaign_id" value={campaign} />
          )}
          <label>
            Состояние отправки{" "}
            <select name="state" defaultValue={state}>
              <option value="">Все состояния</option>
              {Object.entries(deliveryStates).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <button className="button outline">Применить</button>
          {campaign && <Link href="/offers">Все кампании</Link>}
        </form>
        <div className="campaign-rows">
          {offers.items.map((o) => (
            <div key={o.offer_id} className="offer-row">
              <div>
                <Link className="text-link" href={"/offers/" + o.offer_id}>
                  <strong>{o.account_name}</strong>
                </Link>
                <small>
                  {o.campaign_name} · {channels[o.channel]}
                </small>
              </div>
              <div>
                <strong>{outcome(o)}</strong>
                <small>{stamp(o.accepted_at ?? o.due_at)}</small>
              </div>
            </div>
          ))}
        </div>
        {!offers.items.length && (
          <p>
            В этой очереди пока нет предложений.{" "}
            <Link className="text-link" href="/campaigns">
              Открыть кампании
            </Link>
          </p>
        )}
        <Pager
          path="/offers"
          query={query}
          page={page}
          size={20}
          total={offers.total}
        />
      </section>
    </>
  );
}
