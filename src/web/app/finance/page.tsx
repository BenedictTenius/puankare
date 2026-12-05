import Link from "next/link";
import { randomUUID } from "node:crypto";
import { Calculator } from "lucide-react";
import {
  ApiError,
  get,
  post,
  type AccountPage,
  type AccountDetail,
} from "@/lib/api";
import { financeDemo } from "@/lib/demo-workspace";
import { pageNumber, localId, stamp, type Page } from "@/lib/knowledge";
import {
  jobStates,
  actions,
  scenarios,
  type Metric,
  type Decision,
  type Budget,
  type Edition,
  type RunRow,
} from "@/lib/finance";
import { link, value, type PageParams } from "@/lib/view";
import { Notice, Pager } from "@/components/knowledge/forms";
import { Submit } from "@/components/import-controls";
import { PolicyPanel, BudgetPanel } from "@/components/finance/policy";
import { DecisionResult } from "@/components/finance/result";
import { queueDecision, switchFinanceDemo } from "./actions";

export const metadata = { title: "Финансовая модель" };
export default async function Finance({
  searchParams,
}: {
  searchParams: Promise<PageParams>;
}) {
  const query = await searchParams,
    path = "/finance",
    accountsPage = pageNumber(query, "accountsPage"),
    decisionsPage = pageNumber(query, "decisionsPage"),
    budgetPage = pageNumber(query, "budgetPage"),
    policyPage = pageNumber(query, "policyPage");
  const accountId = value(query, "account")
      ? localId(value(query, "account"))
      : "",
    channel = value(query, "channel") || "email",
    budgetId = value(query, "budget") ? localId(value(query, "budget")) : "",
    q = value(query, "q");
  const [editions, accounts, budgets, runs, demo, metrics] = await Promise.all([
    get<Edition[]>("/finance/policies", { page: "1", page_size: "1" }),
    get<AccountPage>("/accounts", {
      q,
      page: String(accountsPage),
      page_size: "30",
    }),
    get<Page<Budget>>("/finance/budgets", {
      page: String(budgetPage),
      page_size: "20",
    }),
    get<Page<RunRow>>("/decisions", {
      page: String(decisionsPage),
      page_size: "8",
      scenario: value(query, "scenario"),
    }),
    financeDemo(),
    get<Metric[]>("/decisions/metrics"),
  ]);
  const edition = editions[0];
  const seedCut = demo && edition ? edition.published_at : "";
  const at = value(query, "as_of") || (!("as_of" in query) ? seedCut : ""),
    known = value(query, "known_at") || (!("known_at" in query) ? seedCut : "");
  let result: Decision | null = null,
    problem = "";
  if (accountId) {
    try {
      result = await post<Decision>("/decisions/preview", {
        account_id: accountId,
        channel,
        as_of: at || null,
        known_at: known || null,
        budget_id: budgetId || null,
      });
    } catch (e) {
      if (e instanceof ApiError && e.status < 500) problem = e.message;
      else throw e;
    }
  }
  const choices = [...accounts.items];
  if (accountId && !problem && !choices.some((a) => a.id === accountId)) {
    const a = await get<AccountDetail>("/accounts/" + accountId);
    choices.push({
      id: a.id,
      name: a.name,
      segment: a.segment,
      last_event_at: null,
      primary_contact_name: null,
    });
  }
  const budgetChoices = [...budgets.items];
  if (budgetId && !problem && !budgetChoices.some((b) => b.id === budgetId)) {
    try {
      budgetChoices.push(await get<Budget>("/finance/budgets/" + budgetId));
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) problem = e.message;
      else throw e;
    }
  }
  const history = await get<Edition[]>("/finance/policies", {
    page: String(policyPage),
    page_size: "5",
  });
  return (
    <>
      <div className="page-intro">
        <div>
          <h1>Финансовая модель</h1>
          <p>Каталог, экономика предложения и решения по клиентам</p>
        </div>
      </div>
      <Notice query={query} />
      <div className="workspace-grid sync-grid finance-grid">
        <div className="sync-stack">
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Калькулятор предложения</h2>
              <Calculator size={19} />
            </div>
            <form action={path} className="sync-form">
              <label>
                Клиент
                <select name="account" required defaultValue={accountId}>
                  <option value="" disabled>
                    Выберите клиента
                  </option>
                  {choices.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="form-pair">
                <label>
                  Канал связи
                  <select name="channel" defaultValue={channel}>
                    <option value="email">Email</option>
                    <option value="sms">SMS</option>
                  </select>
                </label>
                <label>
                  Бюджет кампании
                  <select name="budget" defaultValue={budgetId}>
                    <option value="">Расчёт вне кампании</option>
                    {budgetChoices.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.name}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <details className="knowledge-details">
                <summary>Время расчёта</summary>
                <div className="form-pair">
                  <label>
                    Бизнес-время с часовым поясом
                    <input
                      name="as_of"
                      defaultValue={at}
                      placeholder="Текущее время"
                    />
                  </label>
                  <label>
                    Известно платформе к
                    <input
                      name="known_at"
                      defaultValue={known}
                      placeholder="Текущее время"
                    />
                  </label>
                </div>
              </details>
              <button className="button">Рассчитать цену</button>
            </form>
            {accounts.total > 30 || q ? (
              <details className="knowledge-details" open={Boolean(q)}>
                <summary>Найти клиента</summary>
                <form action={path} className="knowledge-search">
                  <input
                    type="search"
                    aria-label="Поиск клиента"
                    name="q"
                    defaultValue={q}
                  />
                  <button className="button outline">Найти</button>
                </form>
                <Pager
                  path={path}
                  query={query}
                  name="accountsPage"
                  page={accountsPage}
                  size={30}
                  total={accounts.total}
                />
              </details>
            ) : null}
            {problem && (
              <p role="alert" className="sync-notice warn">
                {problem}
              </p>
            )}
          </section>
          {result && (
            <>
              <DecisionResult result={result} />
              <form
                className="panel sync-panel sync-form"
                action={queueDecision}
              >
                <input type="hidden" name="id" value={randomUUID()} />
                <input type="hidden" name="account" value={result.account_id} />
                <input type="hidden" name="channel" value={channel} />
                <input type="hidden" name="as_of" value={result.as_of} />
                <input type="hidden" name="known_at" value={result.known_at} />
                <input type="hidden" name="budget" value={budgetId} />
                <Submit>
                  {budgetId && result.quote
                    ? "Зафиксировать предложение и бюджет"
                    : "Сохранить фоновый расчёт"}
                </Submit>
              </form>
            </>
          )}
          <PolicyPanel edition={edition} />
          {history.length > 0 && (
            <section className="panel sync-panel">
              <details>
                <summary>История финансовых политик</summary>
                {history.map((e) => (
                  <details key={e.id} className="knowledge-details">
                    <summary>
                      {e.policy.version} · {stamp(e.published_at)}
                    </summary>
                    <pre className="edition-json">
                      {JSON.stringify(e.policy, null, 2)}
                    </pre>
                  </details>
                ))}
                <div className="pager">
                  {policyPage > 1 && (
                    <Link href={link(path, { policyPage: policyPage - 1 })}>
                      Назад
                    </Link>
                  )}
                  {history.length === 5 && (
                    <Link href={link(path, { policyPage: policyPage + 1 })}>
                      Далее
                    </Link>
                  )}
                </div>
              </details>
            </section>
          )}
        </div>
        <aside className="sync-stack">
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Демонстрационный расчёт</h2>
            </div>
            <p className="muted">
              {demo
                ? "Здесь пять вымышленных аккаунтов с разной историей. Калькулятор открывается на дату публикации политики."
                : "В отдельном демопространстве доступны примеры расширения, второй покупки, возобновления подписки, первой оплаты и пропуска."}
            </p>
            <form className="sync-form" action={switchFinanceDemo}>
              <input
                type="hidden"
                name="space"
                value={demo ? "main" : "finance"}
              />
              <button className="button outline">
                {demo
                  ? "Вернуться в основной кабинет"
                  : "Открыть демо трёх треков"}
              </button>
            </form>
          </section>
          <BudgetPanel
            items={budgets.items}
            currency={edition?.policy.currency}
          />
          <Pager
            path={path}
            query={query}
            name="budgetPage"
            page={budgetPage}
            size={20}
            total={budgets.total}
          />
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Результаты по сценариям</h2>
            </div>
            {metrics.map((m) => (
              <div className="cash-order" key={m.scenario}>
                <Link
                  className="text-link"
                  href={
                    link(path, { scenario: m.scenario }) + "#saved-decisions"
                  }
                >
                  {scenarios[m.scenario]}
                </Link>
                <small>
                  Зафиксировано {m.offers} · Оплачено {m.paid}
                </small>
                {m.scenario === "subscription_resumption" && (
                  <small>
                    Подтверждено биллингом {m.confirmed_resumptions}
                  </small>
                )}
              </div>
            ))}
          </section>
          <section id="saved-decisions" className="panel sync-panel">
            <div className="card-title">
              <h2>Сохранённые решения</h2>
            </div>
            {value(query, "scenario") && (
              <Link className="text-link" href={path + "#saved-decisions"}>
                Показать все сценарии
              </Link>
            )}
            {runs.items.map((r) => (
              <Link
                className="source-row"
                key={r.id}
                href={"/finance/decisions/" + r.id}
              >
                <div>
                  <strong>{r.account_name}</strong>
                  <small>{stamp(r.created_at)}</small>
                </div>
                <span className="sync-state">
                  {r.action ? actions[r.action] : jobStates[r.state]}
                </span>
              </Link>
            ))}
            {!runs.total && (
              <p className="muted">Сохранённых расчётов пока нет.</p>
            )}
            <Pager
              path={path}
              query={query}
              name="decisionsPage"
              page={decisionsPage}
              size={8}
              total={runs.total}
            />
          </section>
        </aside>
      </div>
    </>
  );
}
