import Link from "next/link";
import { ArrowLeft, CalendarDays, X } from "lucide-react";
import { EventList } from "@/components/event-views";
import { get, workspace, type EventPage } from "@/lib/api";
import { dayLabel, link, type PageParams, value } from "@/lib/view";

export const metadata = { title: "Журнал событий" };

export default async function Journal({
  searchParams,
}: {
  searchParams: Promise<PageParams>;
}) {
  const search = await searchParams;
  const category = value(search, "category");
  const cursor = value(search, "cursor");
  const dateInput = value(search, "day");
  const day = /^\d{4}-\d{2}-\d{2}$/.test(dateInput) ? dateInput : "";
  const [company, page] = await Promise.all([
    workspace(),
    get<EventPage>("/events", { category, cursor, day, limit: "10" }),
  ]);
  return (
    <>
      <div className="page-intro">
        <div>
          <h1>Журнал событий</h1>
          <p>Хронология по всем аккаунтам компании</p>
        </div>
        <Link className="button outline" href="/accounts">
          <ArrowLeft size={15} />К клиентам
        </Link>
      </div>
      <form className="journal-date" action="/events" method="get">
        <input type="hidden" name="category" value={category} />
        <label>
          <CalendarDays size={16} />
          Дата события
          <input name="day" type="date" defaultValue={day} />
        </label>
        <button className="button outline small">Показать</button>
        {day && (
          <Link
            className="clear-link"
            href={link("/events", { category })}
            title="Снять фильтр по дате"
          >
            {dayLabel(day, { day: "numeric", month: "long" })}
            <X size={14} />
          </Link>
        )}
      </form>
      <EventList
        page={page}
        path="/events"
        category={category}
        day={day}
        cursor={cursor}
        zone={company.timezone}
        global
      />
    </>
  );
}
