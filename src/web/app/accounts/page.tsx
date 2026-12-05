import Link from "next/link";
import {
  ArrowRight,
  BookOpenText,
  ChevronLeft,
  ChevronRight,
  ContactRound,
  ListTree,
  SearchX,
  UsersRound,
} from "lucide-react";
import { DirectoryFilters } from "@/components/filters";
import { AccountAvatar } from "@/components/identity";
import { ActivityCard, RecentEvents } from "@/components/event-views";
import {
  get,
  workspace,
  type AccountPage,
  type ActivityWeek,
  type DirectorySummary,
  type EventPage,
} from "@/lib/api";
import { date, link, type PageParams, value } from "@/lib/view";

export const metadata = { title: "Клиенты" };

export default async function Accounts({
  searchParams,
}: {
  searchParams: Promise<PageParams>;
}) {
  const params = await searchParams;
  const q = value(params, "q").slice(0, 160);
  const segment = value(params, "segment").slice(0, 100);
  const contactFilter = value(params, "with_primary_contact");
  const with_primary_contact = ["true", "false"].includes(contactFilter)
    ? contactFilter
    : "";
  const requested = Number(value(params, "page") || 1);
  const page =
    Number.isSafeInteger(requested) && requested > 0 && requested <= 1000000
      ? requested
      : 1;
  const filters = { q, segment, with_primary_contact };
  const [company, stats, accounts, activity, recent] = await Promise.all([
    workspace(),
    get<DirectorySummary>("/accounts/summary"),
    get<AccountPage>("/accounts", {
      ...filters,
      page: String(page),
      page_size: "7",
    }),
    get<ActivityWeek>("/events/activity"),
    get<EventPage>("/events", { limit: "3" }),
  ]);
  const pages = Math.ceil(accounts.total / accounts.page_size);
  return (
    <>
      <div className="page-intro">
        <div>
          <h1>Клиенты</h1>
          <p>Аккаунты и история взаимодействий</p>
        </div>
        <Link href="/events" className="button outline">
          <ListTree size={16} />
          Журнал событий <ArrowRight size={14} />
        </Link>
      </div>
      <div className="metrics">
        {[
          {
            name: "Всего клиентов",
            n: stats.accounts,
            icon: UsersRound,
            href: "/accounts",
            style: "blue",
          },
          {
            name: "С ответственным",
            n: stats.with_primary_contact,
            icon: ContactRound,
            href: "/accounts?with_primary_contact=true",
            style: "mint",
          },
          {
            name: "Событий в журнале",
            n: stats.events,
            icon: BookOpenText,
            href: "/events",
            style: "amber",
          },
        ].map(({ name, n, icon: Icon, href, style }) => (
          <Link key={name} href={href} className="metric">
            <div className="metric-top">
              <span className={`metric-icon ${style}`}>
                <Icon size={18} />
              </span>
            </div>
            <strong>{n}</strong>
            <span>{name}</span>
          </Link>
        ))}
      </div>
      <div className="workspace-grid">
        <section className="panel directory">
          <div className="section-heading">
            <h2>Список клиентов</h2>
            <span className="count-chip">{accounts.total}</span>
          </div>
          <DirectoryFilters
            key={JSON.stringify(filters)}
            q={q}
            segment={segment}
            responsible={with_primary_contact}
            segments={stats.segments}
          />
          {accounts.items.length ? (
            <div className="table-scroll">
              <table className="accounts-table">
                <thead>
                  <tr>
                    <th>Клиент</th>
                    <th>Ответственный</th>
                    <th colSpan={2}>Последнее событие</th>
                  </tr>
                </thead>
                <tbody>
                  {accounts.items.map((a) => (
                    <tr key={a.id}>
                      <td>
                        <Link
                          className="account-link"
                          href={`/accounts/${a.id}`}
                        >
                          <AccountAvatar name={a.name} />
                          <span>
                            <strong>{a.name}</strong>
                            <small>{a.segment ?? "Без сегмента"}</small>
                          </span>
                        </Link>
                      </td>
                      <td className={a.primary_contact_name ? "" : "muted"}>
                        {a.primary_contact_name ?? "Не назначен"}
                      </td>
                      <td className="table-date">
                        {a.last_event_at
                          ? date(a.last_event_at, company.timezone, {
                              day: "numeric",
                              month: "short",
                            })
                          : "Нет событий"}
                      </td>
                      <td className="row-arrow">
                        <Link
                          href={`/accounts/${a.id}`}
                          aria-label={`Открыть карточку ${a.name}`}
                        >
                          <ChevronRight size={16} />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty">
              <SearchX />
              <h3>Клиенты не найдены</h3>
              <p>
                {stats.accounts
                  ? "Попробуйте другое название или снимите фильтры."
                  : "В компании пока нет аккаунтов."}
              </p>
              {stats.accounts > 0 && (
                <Link className="text-link" href="/accounts">
                  Ко всем клиентам <ArrowRight size={14} />
                </Link>
              )}
            </div>
          )}
          {accounts.total > 0 && (
            <footer className="pager">
              <span>
                {accounts.items.length
                  ? `${(page - 1) * accounts.page_size + 1}–${(page - 1) * accounts.page_size + accounts.items.length} из ${accounts.total}`
                  : `Всего: ${accounts.total}`}
              </span>
              <div className="page-buttons">
                {page > 1 ? (
                  <Link
                    aria-label="Предыдущая страница"
                    href={link("/accounts", {
                      ...filters,
                      page: Math.min(page - 1, pages),
                    })}
                  >
                    <ChevronLeft size={15} />
                  </Link>
                ) : (
                  <button disabled aria-label="Предыдущая страница">
                    <ChevronLeft size={15} />
                  </button>
                )}
                {page < pages ? (
                  <Link
                    aria-label="Следующая страница"
                    href={link("/accounts", { ...filters, page: page + 1 })}
                  >
                    <ChevronRight size={15} />
                  </Link>
                ) : (
                  <button disabled aria-label="Следующая страница">
                    <ChevronRight size={15} />
                  </button>
                )}
              </div>
            </footer>
          )}
        </section>
        <aside className="right-stack">
          <ActivityCard activity={activity} />
          <RecentEvents events={recent.items} zone={company.timezone} />
        </aside>
      </div>
    </>
  );
}
