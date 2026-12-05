import Link from "next/link";
import { randomUUID } from "node:crypto";
import { get, type AccountPage, type DirectorySummary } from "@/lib/api";
import { financeDemo } from "@/lib/demo-workspace";
import {
  campaignStates,
  channels,
  type Campaign,
  type Page,
} from "@/lib/campaigns";
import { tracks, type Budget } from "@/lib/finance";
import { pageNumber, stamp } from "@/lib/knowledge";
import { type PageParams, money } from "@/lib/view";
import { Notice, Pager } from "@/components/knowledge/forms";
import { Submit } from "@/components/import-controls";
import { createCampaign, refreshDemoLedger } from "./actions";
import { switchFinanceDemo } from "../finance/actions";
export const metadata = { title: "Кампании" };
export default async function Campaigns({
  searchParams,
}: {
  searchParams: Promise<PageParams>;
}) {
  const query = await searchParams,
    page = pageNumber(query);
  const [data, budgets, accounts, summary, demo, providers] = await Promise.all(
    [
      get<Page<Campaign>>("/campaigns", {
        page: String(page),
        page_size: "15",
      }),
      get<Page<Budget>>("/finance/budgets", { page_size: "100" }),
      get<AccountPage>("/accounts", { page_size: "100" }),
      get<DirectorySummary>("/accounts/summary"),
      financeDemo(),
      get<Record<string, boolean>>("/delivery/providers"),
    ],
  );
  const deadline = new Date(Date.now() + 7 * 86400000)
    .toISOString()
    .slice(0, 16);
  return (
    <>
      <div className="page-intro">
        <div>
          <h1>Кампании</h1>
          <p>Аудитория, расписание и результаты коммерческих предложений</p>
        </div>
      </div>
      <Notice query={query} />
      <div className="campaign-layout">
        <div className="sync-stack">
          <section className="panel sync-panel">
            <h2>Кампании компании</h2>
            {data.items.length ? (
              <div className="campaign-rows">
                {data.items.map((c) => (
                  <Link
                    className="campaign-row"
                    key={c.id}
                    href={"/campaigns/" + c.id}
                  >
                    <strong>{c.name}</strong>
                    <span>
                      Трек {c.config.track} · {channels[c.config.channel]} ·{" "}
                      {campaignStates[c.state]}
                    </span>
                    <small>До {stamp(c.ends_at)}</small>
                  </Link>
                ))}
              </div>
            ) : (
              <p className="muted">
                Кампаний пока нет. Создайте первую и проверьте примеры клиентов
                перед запуском.
              </p>
            )}
            <Pager
              path="/campaigns"
              query={query}
              page={page}
              size={15}
              total={data.total}
            />
          </section>
          <section className="panel sync-panel">
            <h2>Демонстрационная компания</h2>
            <form action={switchFinanceDemo}>
              <input
                type="hidden"
                name="space"
                value={demo ? "primary" : "finance"}
              />
              <input type="hidden" name="return_to" value="/campaigns" />
              <Submit>
                {demo
                  ? "Вернуться в основной кабинет"
                  : "Открыть демо кампаний"}
              </Submit>
            </form>
            {demo && (
              <form action={refreshDemoLedger}>
                <p>
                  Сверьте фиктивный биллинг, если финансовый кабинет сообщает об
                  устаревшей истории.
                </p>
                <Submit>Сверить демо-платежи</Submit>
              </form>
            )}
          </section>
        </div>
        <section className="panel sync-panel">
          <h2>Новая кампания</h2>
          {!budgets.items.length ? (
            <p>
              Для запуска нужен бюджет.{" "}
              <Link className="text-link" href="/finance">
                Открыть финансовую модель
              </Link>
            </p>
          ) : (
            <form className="sync-form" action={createCampaign}>
              <input type="hidden" name="id" value={randomUUID()} />
              <label>
                Название кампании
                <input
                  name="name"
                  required
                  maxLength={160}
                  placeholder="Например, расширение договора"
                />
              </label>
              <div className="form-pair">
                <label>
                  Коммерческий трек
                  <select name="track">
                    {Object.entries(tracks).map(([v, n]) => (
                      <option key={v} value={v}>
                        {v} · {n}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Канал связи
                  <select name="channel">
                    <option value="email">Email</option>
                    <option value="sms">SMS</option>
                  </select>
                </label>
              </div>
              <label>
                Бюджет кампании
                <select name="budget">
                  {budgets.items.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name} · доступно {money(b.available_minor, b.currency)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Сегмент
                <select name="segment">
                  <option value="">Все сегменты</option>
                  {summary.segments.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
              <label>
                Аккаунты аудитории
                <select
                  name="account"
                  multiple
                  size={Math.min(5, accounts.items.length + 1)}
                >
                  <option value="">Все аккаунты сегмента</option>
                  {accounts.items.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              </label>
              {accounts.total > accounts.items.length && (
                <label>
                  Другие UUID аккаунтов через запятую
                  <input name="account_ids" />
                </label>
              )}
              <div className="form-pair">
                <label>
                  Начало отправки (UTC)
                  <input type="datetime-local" name="start" />
                </label>
                <label>
                  Окончание (UTC)
                  <input
                    type="datetime-local"
                    name="end"
                    defaultValue={deadline}
                    required
                  />
                </label>
              </div>
              <div className="form-pair">
                <label>
                  Контрольная группа, %
                  <input
                    type="number"
                    min="0"
                    max="100"
                    step="0.01"
                    name="control"
                    defaultValue="0"
                    required
                  />
                </label>
                <label>
                  Приоритет, от 0 до 100
                  <input
                    type="number"
                    min="0"
                    max="100"
                    name="priority"
                    defaultValue="0"
                    required
                  />
                </label>
              </div>
              <label>
                Проверять аудиторию
                <select name="cadence">
                  <option value="once">Один раз</option>
                  <option value="daily">Ежедневно до окончания окна</option>
                </select>
              </label>
              <label>
                Транспорт
                <select name="transport">
                  <option value="local">Локальный тестовый</option>
                  {providers.resend && (
                    <option value="resend">Resend · Email</option>
                  )}
                  {providers.twilio && (
                    <option value="twilio">Twilio · SMS</option>
                  )}
                </select>
              </label>
              <label>
                Текст сообщения
                <select name="copy_mode">
                  <option value="template">
                    Шаблон из подтверждённых фактов
                  </option>
                  <option value="model">Модель с резервным шаблоном</option>
                </select>
              </label>
              <label>
                Страница оплаты компании (по желанию)
                <input type="url" name="checkout" placeholder="https://" />
              </label>
              <label className="check-label">
                <input type="checkbox" name="review" />
                Подтверждать каждую отправку вручную
              </label>
              <Submit>Рассчитать аудиторию</Submit>
            </form>
          )}
        </section>
      </div>
    </>
  );
}
