import Link from "next/link";
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  BookUser,
  Boxes,
  ChevronDown,
  Clock3,
  ListFilter,
  ReceiptText,
  Send,
} from "lucide-react";
import type { ActivityWeek, EventItem, EventPage } from "@/lib/api";
import { date, dayLabel, link } from "@/lib/view";

const categories = [
  { key: "usage", name: "Продукт", icon: Boxes },
  { key: "billing", name: "Биллинг", icon: ReceiptText },
  { key: "commercial", name: "Предложения", icon: Send },
  { key: "crm", name: "CRM", icon: BookUser },
];
function eventStyle(key: string) {
  return (
    categories.find((item) => item.key === key) ?? {
      key: "other",
      name: key,
      icon: Activity,
    }
  );
}
function Glyph({ category }: { category: string }) {
  const { key, icon: Icon } = eventStyle(category);
  return (
    <span className={`event-glyph kind-${key}`} aria-hidden="true">
      <Icon size={16} />
    </span>
  );
}

function eventCountLabel(n: number) {
  const form = new Intl.PluralRules("ru-RU").select(n);
  return form === "one" ? "событие" : form === "few" ? "события" : "событий";
}

export function ActivityCard({ activity }: { activity: ActivityWeek }) {
  const days = activity.days;
  const max = Math.max(1, ...days.map((d) => d.count));
  return (
    <section className="activity-card" aria-label="Активность за неделю">
      <div className="card-title">
        <h2>Активность за неделю</h2>
        <Activity size={17} />
      </div>
      {days.length === 0 ? (
        <p>Появится с первым событием.</p>
      ) : (
        <>
          <div className="chart-stat">
            <strong>{activity.total}</strong>
            <span>{eventCountLabel(activity.total)}</span>
          </div>
          <p className="chart-period">
            {dayLabel(days[0].day, { day: "numeric", month: "short" })} —{" "}
            {dayLabel(days[6].day, {
              day: "numeric",
              month: "short",
              year: "numeric",
            })}
          </p>
          <div className="bar-chart">
            {days.map(({ day, count }) => {
              const label = `${dayLabel(day, { day: "numeric", month: "long" })} · событий: ${count}`;
              return (
                <Link
                  key={day}
                  href={link("/events", { day })}
                  aria-label={label}
                  title={label}
                >
                  <span className="bar-space">
                    <i style={{ height: `${(count / max) * 100}%` }} />
                  </span>
                  <span className="day-key">
                    {dayLabel(day, { weekday: "short" })}
                  </span>
                </Link>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}

export function RecentEvents({
  events,
  zone,
}: {
  events: EventItem[];
  zone: string;
}) {
  return (
    <section className="panel recent">
      <div className="card-title">
        <h2>Последние события</h2>
        <Clock3 size={16} />
      </div>
      {!events.length && <p className="muted">Журнал пока пуст.</p>}
      <ul>
        {events.map((e) => (
          <li key={e.id}>
            <Glyph category={e.category} />
            <div>
              <Link
                href={
                  e.account_id
                    ? `/accounts/${e.account_id}#event-${e.id}`
                    : "/events"
                }
              >
                {e.title}
              </Link>
              <p>{e.account_name ?? "Без привязки"}</p>
              <small>
                {date(e.occurred_at, zone, {
                  day: "numeric",
                  month: "short",
                  hour: "2-digit",
                  minute: "2-digit",
                })}
              </small>
            </div>
          </li>
        ))}
      </ul>
      <Link href="/events" className="text-link">
        Весь журнал <ArrowRight size={14} />
      </Link>
    </section>
  );
}

function Stamp({ timestamp, zone }: { timestamp: string; zone: string }) {
  return (
    <time dateTime={timestamp}>
      {date(timestamp, zone, {
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })}
    </time>
  );
}

export function EventList({
  page,
  path,
  category,
  day,
  cursor,
  zone,
  global = false,
  focused,
}: {
  page: EventPage;
  path: string;
  category: string;
  day?: string;
  cursor: string;
  zone: string;
  global?: boolean;
  focused?: string;
}) {
  let previousDate = "";
  return (
    <section className="panel timeline-panel" aria-label="Хронология событий">
      <div className="section-heading">
        <h2>{global ? "Все события" : "Хронология"}</h2>
        <span className="zone">{zone}</span>
      </div>
      <nav className="category-nav" aria-label="Категории событий">
        {[{ key: "", name: "Все" }, ...categories].map((c) => (
          <Link
            key={c.key}
            href={link(path, { category: c.key, day })}
            className={category === c.key ? "current" : ""}
            aria-current={category === c.key ? "page" : undefined}
          >
            {c.name}
          </Link>
        ))}
      </nav>
      {page.items.length === 0 && (
        <div className="empty">
          <ListFilter />
          <h3>Событий пока нет</h3>
          <p>
            {category || day || cursor
              ? "По этим условиям журнал пуст."
              : "Здесь появятся записи из подключённых источников."}
          </p>
          {(category || day || cursor) && (
            <Link href={path} className="text-link">
              Снять фильтры <ArrowRight size={14} />
            </Link>
          )}
        </div>
      )}
      <div className="timeline">
        {page.items.map((e) => {
          const currentDate = date(e.occurred_at, zone, {
            day: "numeric",
            month: "long",
            year: "numeric",
          });
          const newDay = currentDate !== previousDate;
          previousDate = currentDate;
          return (
            <div key={e.id} id={`event-${e.id}`}>
              {newDay && <h3 className="date-rule">{currentDate}</h3>}
              <details
                className="event-detail"
                open={focused === e.id || undefined}
              >
                <summary>
                  <Glyph category={e.category} />
                  <span className="event-heading">
                    <strong>{e.title}</strong>
                    <small>
                      {global
                        ? (e.account_name ?? "Аккаунт ещё не сопоставлен")
                        : eventStyle(e.category).name}
                    </small>
                  </span>
                  <time dateTime={e.occurred_at}>
                    {date(e.occurred_at, zone, {
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </time>
                  <ChevronDown size={14} className="disclose" />
                </summary>
                <div className="event-body">
                  <p>{e.description}</p>
                  <dl className="facts">
                    <dt>Время события</dt>
                    <dd>
                      <Stamp timestamp={e.occurred_at} zone={zone} />
                    </dd>
                    <dt>Получено платформой</dt>
                    <dd>
                      <Stamp timestamp={e.received_at} zone={zone} />
                    </dd>
                    <dt>Источник</dt>
                    <dd>
                      {e.source} · {e.external_id}
                    </dd>
                    {e.account_ref && (
                      <>
                        <dt>Аккаунт в источнике</dt>
                        <dd>{e.account_ref}</dd>
                      </>
                    )}
                    {e.import_batch_id && (
                      <>
                        <dt>Доступно для расчёта</dt>
                        <dd>
                          <Stamp timestamp={e.available_at} zone={zone} />
                        </dd>
                        <dt>Импорт</dt>
                        <dd>
                          <Link
                            className="text-link"
                            href={link(
                              "/integrations/" + encodeURIComponent(e.source),
                              { job: e.import_batch_id },
                            )}
                          >
                            Открыть исходный пакет
                          </Link>
                        </dd>
                      </>
                    )}
                    {e.source === "_campaigns" &&
                      typeof e.payload.offer_id === "string" && (
                        <>
                          <dt>Предложение</dt>
                          <dd>
                            <Link
                              className="text-link"
                              href={"/offers/" + e.payload.offer_id}
                            >
                              Открыть предложение
                            </Link>
                          </dd>
                        </>
                      )}
                    <dt>Тип события</dt>
                    <dd>
                      {e.event_type} · v{e.schema_version}
                    </dd>
                  </dl>
                  {(e.import_batch_id || focused === e.id) && (
                    <details className="payload">
                      <summary>Данные события</summary>
                      <pre>{JSON.stringify(e.payload, null, 2)}</pre>
                    </details>
                  )}
                  {global && e.account_id && (
                    <Link
                      href={`/accounts/${e.account_id}`}
                      className="text-link"
                    >
                      Карточка клиента <ArrowRight size={13} />
                    </Link>
                  )}
                </div>
              </details>
            </div>
          );
        })}
      </div>
      {(cursor || page.next_cursor) && (
        <footer className="pager">
          {cursor && (
            <Link href={link(path, { category, day })}>
              <ArrowLeft size={14} />К первым событиям
            </Link>
          )}
          {page.next_cursor && (
            <Link
              className="right"
              href={link(path, { category, day, cursor: page.next_cursor })}
            >
              Ранее <ArrowRight size={14} />
            </Link>
          )}
        </footer>
      )}
    </section>
  );
}
