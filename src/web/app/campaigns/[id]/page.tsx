import Link from "next/link";
import { get } from "@/lib/api";
import { detail, localId, pageNumber, stamp } from "@/lib/knowledge";
import { money, link, value, type PageParams } from "@/lib/view";
import {
  campaignStates,
  channels,
  stages,
  type Campaign,
  type Member,
  type Page,
} from "@/lib/campaigns";
import { tracks, percent, type Budget } from "@/lib/finance";
import { Refresh, Submit } from "@/components/import-controls";
import { Notice, Pager } from "@/components/knowledge/forms";
import { launchCampaign } from "../actions";
export default async function CampaignCard({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<PageParams>;
}) {
  const id = localId((await params).id),
    query = await searchParams,
    path = "/campaigns/" + id,
    page = pageNumber(query),
    stage = value(query, "stage");
  const [campaign, members] = await Promise.all([
    detail<Campaign>(path),
    get<Page<Member>>(path + "/members", {
      page: String(page),
      page_size: "10",
      stage,
    }),
  ]);
  const budget = await get<Budget>(
      "/finance/budgets/" + campaign.config.budget_id,
    ),
    counts = campaign.counts,
    total = Object.values(counts).reduce((a, b) => a + b, 0);
  const scheduled=campaign.state==="running" && Date.parse(campaign.starts_at)>Date.now();
  const calculating =
    campaign.state === "previewing" ||
    (campaign.state === "running" && !scheduled &&
      (counts.eligible ?? 0) + (counts.pending ?? 0) > 0);
  return (
    <>
      <Link className="back-link" href="/campaigns">
        ← Кампании
      </Link>
      <div className="page-intro">
        <div>
          <h1>{campaign.name}</h1>
          <p>
            {campaignStates[campaign.state]} · Трек {campaign.config.track} ·{" "}
            {tracks[campaign.config.track]}
          </p>
        </div>
        <Refresh queued={Number(calculating)} />
      </div>
      <Notice query={query} />
      <section className="panel sync-panel">
        <div className="card-title">
          <h2>Параметры запуска</h2>
          {campaign.state === "ready" && (
            <form action={launchCampaign}>
              <input type="hidden" name="id" value={id} />
              <Submit>Запустить кампанию</Submit>
            </form>
          )}
        </div>
        <dl className="campaign-facts">
          <div>
            <dt>Канал</dt>
            <dd>
              {channels[campaign.config.channel]} ·{" "}
              {campaign.config.transport === "local"
                ? "Тестовая доставка"
                : campaign.config.transport}
            </dd>
          </div>
          <div>
            <dt>Окно отправки</dt>
            <dd>
              {stamp(campaign.starts_at)} — {stamp(campaign.ends_at)}
            </dd>
          </div>
          <div>
            <dt>Бюджет</dt>
            <dd>
              {budget.name} · доступно{" "}
              {money(budget.available_minor, budget.currency)}
            </dd>
          </div>
          <div>
            <dt>Контрольная группа</dt>
            <dd>{percent(campaign.config.control_bps)}</dd>
          </div>
          <div>
            <dt>Приоритет</dt>
            <dd>{campaign.config.priority}</dd>
          </div>
          <div>
            <dt>Подтверждение</dt>
            <dd>
              {campaign.config.review_all
                ? "Для каждого сообщения"
                : "По финансовой политике"}
            </dd>
          </div>
        </dl>
        {scheduled && <p>Фиксация цены и отправка начнутся с открытия окна.</p>}
        {campaign.launched_at && (
          <Link
            className="text-link"
            href={link("/offers", { campaign_id: id })}
          >
            Предложения кампании →
          </Link>
        )}
      </section>
      <section className="panel sync-panel campaign-section">
        <h2>Аудитория и примеры решений</h2>
        <p>Срез на {stamp(campaign.cut_at)}</p>
        <nav className="campaign-filters" aria-label="Состав аудитории">
          <Link aria-current={!stage ? "page" : undefined} href={path}>
            Все · {total}
          </Link>
          {Object.entries(counts).map(([k, n]) => (
            <Link
              aria-current={k === stage ? "page" : undefined}
              key={k}
              href={link(path, { stage: k })}
            >
              {stages[k as keyof typeof stages]} · {n}
            </Link>
          ))}
        </nav>
        {members.items.map((m) => (
          <article key={m.account_id} className="campaign-member">
            <div className="card-title">
              <h3>
                <Link className="text-link" href={"/accounts/" + m.account_id}>
                  {m.account_name}
                </Link>
              </h3>
              <span>{stages[m.stage]}</span>
            </div>
            <p>{m.reason ?? "Ожидает расчёта"}</p>
            {m.preview?.quote && (
              <p>
                <b>
                  {money(m.preview.quote.price_minor, m.preview.quote.currency)}
                </b>{" "}
                · {m.preview.quote.product_name}
              </p>
            )}
            {m.offer_id && (
              <Link className="text-link" href={"/offers/" + m.offer_id}>
                Открыть предложение →
              </Link>
            )}
            {m.preview && (
              <details className="knowledge-details">
                <summary>Решение предпросмотра</summary>
                <ul>
                  {m.preview.reasons.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
                {m.example && <p className="customer-copy">{m.example}</p>}
                {m.preview.facts.map((f) => (
                  <Link
                    key={f.fact_id}
                    className="text-link"
                    href={
                      "/knowledge/" +
                      f.document_id +
                      "?version=" +
                      f.version_id +
                      "#fragment-" +
                      f.fragment_no
                    }
                  >
                    {f.text}
                  </Link>
                ))}
              </details>
            )}
          </article>
        ))}
        {!members.items.length && (
          <p>В выбранной аудитории пока нет аккаунтов.</p>
        )}
        <Pager
          path={path}
          query={query}
          page={page}
          size={10}
          total={members.total}
        />
      </section>
    </>
  );
}
