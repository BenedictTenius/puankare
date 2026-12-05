import { randomUUID } from "node:crypto";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, Link2, Upload, ListChecks } from "lucide-react";
import { ApiError, get, workspace, type AccountPage } from "@/lib/api";
import {
  kindLabels,
  batchLabels,
  stateLabel,
  type Batch,
  type Source,
  type Unmapped,
} from "@/lib/integrations";
import { date, link, value, type PageParams } from "@/lib/view";
import { ImportForm, Refresh, Submit } from "@/components/import-controls";
import { bindIdentity, retryBatch, saveMcpKey, requestScan } from "../actions";

export const metadata = { title: "Синхронизация источника" };
export default async function Integration({
  params,
  searchParams,
}: {
  params: Promise<{ source: string }>;
  searchParams: Promise<PageParams>;
}) {
  const { source } = await params;
  if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$/.test(source)) notFound();
  const path = "/integrations/" + encodeURIComponent(source);
  const query = await searchParams;
  const page = Math.max(
    1,
    Math.min(1000000, Number(value(query, "page")) || 1),
  );
  const linksPage = Math.max(
    1,
    Math.min(1000000, Number(value(query, "linksPage")) || 1),
  );
  const q = value(query, "q");
  const jobId = value(query, "job");
  const focus = /^[a-f0-9-]{36}$/i.test(jobId)
    ? await get<Batch>(path + "/batches/" + jobId).catch((e) => {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      })
    : null;
  const [src, jobs, unmapped, accounts, company] = await Promise.all([
    get<Source>(path),
    get<Batch[]>(path + "/batches", { page: String(page), page_size: "10" }),
    get<Unmapped[]>(path + "/unmapped", {
      page: String(linksPage),
      page_size: "10",
    }),
    get<AccountPage>("/accounts", { q, page_size: "30" }),
    workspace(),
  ]).catch((e) => {
    if (e instanceof ApiError && e.status === 404) notFound();
    throw e;
  });
  const stamp = (s: string | null) =>
    s
      ? date(s, company.timezone, { dateStyle: "medium", timeStyle: "short" })
      : "—";
  const isBilling = src.kind === "billing" || src.kind === "combined";
  const selected = value(query, "external"),
    mapping = value(query, "map") || "account";
  return (
    <>
      <Link href="/integrations" className="back-link">
        <ArrowLeft size={15} />
        Все интеграции
      </Link>
      <div className="page-intro">
        <div>
          <h1>{src.label}</h1>
          <p>
            {kindLabels[src.kind]} · {src.source} ·{" "}
            {src.adapter === "yookassa_mcp" ? "ЮKassa MCP" : "Пакетный импорт"}
          </p>
        </div>
        <Refresh
          queued={
            src.queued +
            (src.scan && ["queued", "reading"].includes(src.scan.state) ? 1 : 0)
          }
        />
      </div>
      {value(query, "error") && (
        <p role="alert" className="sync-notice warn">
          {value(query, "error")}
        </p>
      )}
      {value(query, "ok") && (
        <p role="status" className="sync-notice">
          {value(query, "ok")}
        </p>
      )}
      <section className="panel sync-overview">
        <div>
          <small>Синхронизация</small>
          <strong>{stateLabel(src)}</strong>
        </div>
        <div>
          <small>Последнее обновление</small>
          <strong>{stamp(src.last_success_at)}</strong>
        </div>
        <div>
          <small>Обход истории</small>
          <strong>{src.generation}</strong>
        </div>
        {isBilling && (
          <div>
            <small>Полнота платежей</small>
            <strong>
              {src.coverage_confirmed_at
                ? "Подтверждена"
                : "Требует подтверждения"}
            </strong>
          </div>
        )}
        {src.cursor && (
          <div className="cursor-line">
            <small>Сохранённый курсор</small>
            <code>{src.cursor}</code>
          </div>
        )}
      </section>
      {src.adapter === "yookassa_mcp" && (
        <section className="panel sync-panel provider-panel">
          <div className="card-title">
            <h2>Подключение ЮKassa MCP</h2>
          </div>
          <details open={!src.credential_set}>
            <summary>
              {src.credential_set
                ? "Заменить токен магазина"
                : "Указать токен магазина"}
            </summary>
            <form className="sync-form" action={saveMcpKey}>
              <input type="hidden" name="source" value={source} />
              <label>
                MCP-токен
                <input
                  type="password"
                  autoComplete="new-password"
                  name="token"
                  required
                  minLength={8}
                />
              </label>
              <Submit>Сохранить токен</Submit>
            </form>
          </details>
          {src.scan?.error && (
            <p role="alert" className="job-error">
              {src.scan.error}
            </p>
          )}
          {src.credential_set && (
            <form className="sync-form" action={requestScan}>
              <input type="hidden" name="source" value={source} />
              <input
                type="hidden"
                name="generation"
                value={
                  src.scan?.state === "failed"
                    ? src.scan.generation
                    : src.generation
                }
              />
              {src.scan?.state === "failed" ? (
                <>
                  <input type="hidden" name="retry" value="1" />
                  <Submit>Продолжить с курсора</Submit>
                </>
              ) : !src.scan || src.scan.state === "complete" ? (
                <>
                  <label className="check-label">
                    <input type="checkbox" name="attest" />
                    Магазин охватывает всю историю этого платёжного источника
                  </label>
                  <Submit>Загрузить платежи и возвраты</Submit>
                </>
              ) : (
                <p className="muted">Воркер читает историю магазина.</p>
              )}
            </form>
          )}
        </section>
      )}
      <div className="workspace-grid sync-grid">
        <div className="sync-stack">
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Пакеты импорта</h2>
              <ListChecks size={17} />
            </div>
            {focus && (
              <div className="sync-notice">
                <strong>Исходный пакет · {focus.batch_id}</strong>
                <p>
                  {batchLabels[focus.state]} · {stamp(focus.received_at)} ·
                  Добавлено {focus.added} · Повторов {focus.duplicates}
                </p>
              </div>
            )}
            {!jobs.length && (
              <p className="muted">Полученные пакеты появятся здесь.</p>
            )}
            {jobs.map((job) => (
              <div className="job-row" key={job.id}>
                <div>
                  <strong>{job.batch_id}</strong>
                  <span
                    className={
                      "sync-state" +
                      (job.state === "failed" ? " attention" : "")
                    }
                  >
                    {batchLabels[job.state]}
                  </span>
                </div>
                <small>
                  {stamp(job.received_at)}
                  {job.state === "applied" &&
                    " · Добавлено " +
                      job.added +
                      " · Повторов " +
                      job.duplicates}
                </small>
                {job.error && <p className="job-error">{job.error}</p>}
                {job.state === "failed" && (
                  <form action={retryBatch}>
                    <input type="hidden" name="source" value={source} />
                    <input type="hidden" name="job" value={job.id} />
                    <Submit>Повторить обработку</Submit>
                  </form>
                )}
              </div>
            ))}
            <div className="pager">
              {page > 1 && (
                <Link href={link(path, { page: page - 1 })}>Назад</Link>
              )}
              {jobs.length === 10 && (
                <Link className="right" href={link(path, { page: page + 1 })}>
                  Далее
                </Link>
              )}
            </div>
          </section>
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Ожидают сопоставления</h2>
              <Link2 size={17} />
            </div>
            {!unmapped.length && (
              <p className="muted">
                На этой странице все события сопоставлены.
              </p>
            )}
            {unmapped.map((u) => {
              const external = u.payment_ref ?? u.account_ref ?? u.order_ref;
              return (
                <div className="source-row" key={u.external_id}>
                  <div>
                    <strong>{u.external_id}</strong>
                    <small>{external ?? "Без внешней ссылки на клиента"}</small>
                  </div>
                  {external && (
                    <Link
                      className="text-link"
                      href={
                        link(path, {
                          external,
                          map: u.payment_ref
                            ? "payment"
                            : u.account_ref
                              ? "account"
                              : "order",
                          order: u.order_ref ?? "",
                        }) + "#mapping"
                      }
                    >
                      Сопоставить
                    </Link>
                  )}
                </div>
              );
            })}
            <div className="pager">
              {linksPage > 1 && (
                <Link href={link(path, { linksPage: linksPage - 1 })}>
                  Назад
                </Link>
              )}
              {unmapped.length === 10 && (
                <Link
                  className="right"
                  href={link(path, { linksPage: linksPage + 1 })}
                >
                  Далее
                </Link>
              )}
            </div>
          </section>
          <section id="mapping" className="panel sync-panel">
            <div className="card-title">
              <h2>Связь с клиентом</h2>
              <Link2 size={17} />
            </div>
            <form className="sync-form" action={path + "#mapping"}>
              <label>
                Найти клиента по имени или коду
                <input type="search" defaultValue={q} name="q" />
              </label>
              <input type="hidden" name="external" value={selected} />
              <input type="hidden" name="map" value={mapping} />
              <input type="hidden" name="order" value={value(query, "order")} />
              <button className="button outline small">Найти</button>
            </form>
            <form
              className="sync-form"
              action={bindIdentity}
              key={selected + mapping + q}
            >
              <input type="hidden" name="source" value={source} />
              <label>
                Тип связи
                <select name="mapping" defaultValue={mapping}>
                  <option value="account">Внешний аккаунт → клиент</option>
                  {isBilling && (
                    <>
                      <option value="payment">Платёж → заказ → клиент</option>
                      <option value="order">Заказ → клиент</option>
                    </>
                  )}
                </select>
              </label>
              <label>
                ID аккаунта, платежа или заказа
                <input
                  name="external"
                  defaultValue={selected}
                  required
                  maxLength={200}
                />
              </label>
              {isBilling && (
                <label>
                  Внутренний ID заказа для связи с платежом
                  <input
                    name="order"
                    defaultValue={value(query, "order")}
                    maxLength={200}
                  />
                </label>
              )}
              <label>
                Клиент
                <select name="account" required defaultValue="">
                  <option value="" disabled>
                    Выберите клиента
                  </option>
                  {accounts.items.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              </label>
              <Submit>Сохранить связь</Submit>
            </form>
          </section>
        </div>
        <section className="panel sync-panel">
          <div className="card-title">
            <h2>Импорт данных</h2>
            <Upload size={17} />
          </div>
          <ImportForm src={src} batchId={randomUUID()} />
        </section>
      </div>
    </>
  );
}
