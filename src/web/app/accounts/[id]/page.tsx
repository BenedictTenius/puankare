import Link from "next/link";
import { notFound } from "next/navigation";
import {
  ArrowLeft,
  CalendarDays,
  ContactRound,
  Link2,
  Mail,
  Phone,
} from "lucide-react";
import { AccountKnowledge } from "@/components/knowledge/evidence";
import { Notice } from "@/components/knowledge/forms";
import {
  pageNumber,
  localId,
  type EvidencePage,
  knowledgeCut,
  type Draft,
  type Page,
} from "@/lib/knowledge";
import { EventList } from "@/components/event-views";
import { AccountAvatar } from "@/components/identity";
import {
  ApiError,
  get,
  workspace,
  type AccountDetail,
  type EventPage,
} from "@/lib/api";
import { historyLabels, type Billing } from "@/lib/integrations";
import {
  date,
  initials,
  link,
  money,
  type PageParams,
  value,
} from "@/lib/view";

export const metadata = { title: "Карточка клиента" };

export default async function Account({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<PageParams>;
}) {
  const { id } = await params;
  if (!/^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i.test(id)) notFound();
  const search = await searchParams;
  const category = value(search, "category");
  const cursor = value(search, "cursor");
  const billingPage = Math.max(1, Number(value(search, "billingPage")) || 1);
  const focus = value(search, "event") ? localId(value(search, "event")) : "";
  const factsPage = pageNumber(search, "factsPage"),
    draftsPage = pageNumber(search, "draftsPage");
  const path = `/accounts/${id}`;
  const load = () =>
    Promise.all([
      workspace(),
      get<AccountDetail>(path),
      get<Billing>(path + "/billing", {
        page: String(billingPage),
        page_size: "5",
      }),
      get<EventPage>(path + "/events", {
        category,
        cursor,
        limit: "8",
        event_id: focus,
      }),
      get<EvidencePage>(path + "/knowledge", {
        known_at: knowledgeCut(search),
        page: String(factsPage),
        page_size: "10",
      }),
      get<Page<Draft>>(path + "/offer-drafts", {
        page: String(draftsPage),
        page_size: "10",
      }),
    ]);
  const [company, account, billing, events, facts, drafts] = await load().catch(
    (error) => {
      if (error instanceof ApiError && error.status === 404) notFound();
      throw error;
    },
  );
  return (
    <>
      <Link href="/accounts" className="back-link">
        <ArrowLeft size={15} />
        Все клиенты
      </Link>
      <div className="detail-intro">
        <AccountAvatar large name={account.name} />
        <div>
          <h1>{account.name}</h1>
          <p>
            {account.segment && (
              <span className="segment">{account.segment}</span>
            )}
            <span>
              <CalendarDays size={14} /> В базе с{" "}
              {date(account.created_at, company.timezone, {
                day: "numeric",
                month: "long",
                year: "numeric",
              })}
            </span>
            <Link href={"/finance?account=" + id} className="text-link">
              Рассчитать предложение
            </Link>
            <a href="#knowledge" className="text-link">
              Основания для предложения
            </a>
          </p>
        </div>
      </div>
      <Notice query={search} />
      <div className="workspace-grid detail-grid">
        <div className="sync-stack">
          <EventList
            focused={focus}
            page={events}
            path={path}
            category={category}
            cursor={cursor}
            zone={company.timezone}
          />
          <AccountKnowledge
            account={id}
            facts={facts}
            drafts={drafts}
            query={search}
            factsPage={factsPage}
            draftsPage={draftsPage}
          />
        </div>
        <aside className="right-stack">
          <section className="panel detail-side">
            <div className="card-title">
              <h2>Контакты</h2>
              <ContactRound size={17} />
            </div>
            {account.contacts.length ? (
              account.contacts.map((c) => (
                <div key={c.id} className="person">
                  <div className="person-head">
                    <span className="contact-avatar">{initials(c.name)}</span>
                    <div>
                      <strong>{c.name}</strong>
                      <small>{c.position}</small>
                    </div>
                  </div>
                  {c.is_primary && (
                    <span className="primary-label">Ответственный контакт</span>
                  )}
                  {c.phone && (
                    <div className="email">
                      <Phone size={14} />
                      {c.phone}
                    </div>
                  )}
                  {c.email && (
                    <div className="email">
                      <Mail size={14} />
                      {c.email}
                    </div>
                  )}
                </div>
              ))
            ) : (
              <p className="muted">Контакты ещё не добавлены.</p>
            )}
          </section>
          <section className="panel detail-side" id="billing">
            <div className="card-title">
              <h2>Платёжная история</h2>
            </div>
            <strong>{historyLabels[billing.first_payment_status]}</strong>
            <dl className="references">
              <div>
                <dt>Оплаченные заказы за всё время</dt>
                <dd>{billing.ever_paid_orders}</dd>
              </div>
              <div>
                <dt>Заказы с остатком после возвратов и без отмены</dt>
                <dd>{billing.retained_orders}</dd>
              </div>
            </dl>
            {billing.history_issues.length > 0 && (
              <ul className="billing-issues">
                {billing.history_issues.map((i) => (
                  <li key={i}>{i}</li>
                ))}
              </ul>
            )}
            {billing.subscriptions.map((s) => (
              <div
                className="cash-order"
                key={s.source + ":" + s.subscription_ref}
              >
                <strong>Подписка · {s.product_ref}</strong>
                <small>
                  {s.subscription_ref} · {s.status} ·{" "}
                  {money(s.recurring_amount_minor, s.currency)} за{" "}
                  {s.interval_count}{" "}
                  {
                    (
                      {
                        day: "дн.",
                        week: "нед.",
                        month: "мес.",
                        year: "г.",
                      } as Record<string, string>
                    )[s.interval_unit]
                  }
                </small>
              </div>
            ))}
            {billing.orders.map((o) => (
              <div className="cash-order" key={o.order_ref}>
                <strong>{o.order_ref}</strong>
                {o.retained_purchase === null && (
                  <small>Суммы заказа требуют уточнения</small>
                )}
                {o.amounts.map((a) => (
                  <small key={a.currency}>
                    Оплачено {money(a.paid_minor, a.currency)} · Возврат{" "}
                    {money(a.refunded_minor, a.currency)} · Остаток{" "}
                    {money(a.net_minor, a.currency)}
                  </small>
                ))}
              </div>
            ))}
            <div className="pager">
              {billingPage > 1 && (
                <Link
                  href={
                    link(path, { category, billingPage: billingPage - 1 }) +
                    "#billing"
                  }
                >
                  Назад
                </Link>
              )}
              {billingPage * 5 < billing.total_orders && (
                <Link
                  href={
                    link(path, { category, billingPage: billingPage + 1 }) +
                    "#billing"
                  }
                >
                  Ещё заказы
                </Link>
              )}
            </div>
          </section>
          <section className="panel detail-side">
            <div className="card-title">
              <h2>Идентификаторы</h2>
              <Link2 size={16} />
            </div>
            <dl className="references">
              {account.references.map((ref) => (
                <div key={ref.source + ref.external_id}>
                  <dt>{ref.source}</dt>
                  <dd>{ref.external_id}</dd>
                </div>
              ))}
            </dl>
            {!account.references.length && (
              <p className="muted">Источники ещё не сопоставлены.</p>
            )}
          </section>
        </aside>
      </div>
    </>
  );
}
