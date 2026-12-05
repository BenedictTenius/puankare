import Link from "next/link";
import { Cable, ChevronRight, Plus } from "lucide-react";
import { get, workspace } from "@/lib/api";
import { kindLabels, stateLabel, type Source } from "@/lib/integrations";
import { date, value, type PageParams } from "@/lib/view";
import { Submit } from "@/components/import-controls";
import { createSource, connectDelivery } from "./actions";

export const metadata = { title: "Интеграции" };
export default async function Integrations({
  searchParams,
}: {
  searchParams: Promise<PageParams>;
}) {
  const query = await searchParams;
  const page = Math.max(
    1,
    Math.min(1000000, Number(value(query, "page")) || 1),
  );
  const [sources, company, providers] = await Promise.all([
    get<Source[]>("/integrations", { page: String(page), page_size: "20" }),
    workspace(),
    get<Record<string, boolean>>("/delivery/providers"),
  ]);
  return (
    <>
      <div className="page-intro">
        <div>
          <h1>Интеграции</h1>
          <p>Источники данных и состояние синхронизации</p>
        </div>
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
      <div className="workspace-grid">
        <section className="panel sync-panel">
          <div className="card-title">
            <h2>Источники компании</h2>
            <Cable size={18} />
          </div>
          {sources.map((src) => (
            <Link
              className="source-row"
              key={src.source}
              href={"/integrations/" + encodeURIComponent(src.source)}
            >
              <div>
                <strong>{src.label}</strong>
                <small>
                  {kindLabels[src.kind]} · {src.source}
                </small>
              </div>
              <div>
                <span
                  className={
                    "sync-state" + (src.failed || src.stale ? " attention" : "")
                  }
                >
                  {stateLabel(src)}
                </span>
                {src.last_success_at && (
                  <small>
                    {date(src.last_success_at, company.timezone, {
                      dateStyle: "short",
                      timeStyle: "short",
                    })}
                  </small>
                )}
              </div>
              <ChevronRight size={16} />
            </Link>
          ))}
          {!sources.length && (
            <p className="muted">Источников на этой странице пока нет.</p>
          )}
          <div className="pager">
            {page > 1 && <Link href={"?page=" + (page - 1)}>Назад</Link>}
            {sources.length === 20 && (
              <Link className="right" href={"?page=" + (page + 1)}>
                Далее
              </Link>
            )}
          </div>
        </section>
        <section className="panel sync-panel">
          <div className="card-title">
            <h2>Подключить источник</h2>
            <Plus size={18} />
          </div>
          <form className="sync-form" action={createSource}>
            <label>
              Название
              <input name="label" required maxLength={160} />
            </label>
            <label>
              Код источника
              <input
                name="source"
                pattern="[a-zA-Z0-9][a-zA-Z0-9._\-]{0,79}"
                required
                placeholder="orders"
              />
            </label>
            <label>
              Данные
              <select name="kind">
                {Object.entries(kindLabels).map(([v, n]) => (
                  <option key={v} value={v}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Способ подключения
              <select name="adapter">
                <option value="batch">Пакетный импорт</option>
                <option value="yookassa_mcp">ЮKassa MCP</option>
              </select>
            </label>
            <label>
              Срок актуальности, часы
              <input
                type="number"
                name="fresh"
                min={1}
                max={8760}
                defaultValue={24}
                required
              />
            </label>
            <label>
              Ключ интеграции для внешнего импорта
              <input
                type="password"
                autoComplete="new-password"
                name="key"
                minLength={32}
                placeholder="Необязательно, от 32 символов"
              />
            </label>
            <Submit>Подключить</Submit>
          </form>
        </section>
      </div>
      <section className="panel sync-panel campaign-section">
        <h2>Провайдеры доставки</h2>
        <p>Локальный транспорт готов для тестовых email и SMS.</p>
        {(["resend", "twilio"] as const).map((provider) => (
          <details key={provider} className="knowledge-details">
            <summary>
              {provider === "resend" ? "Email · Resend" : "SMS · Twilio"} ·{" "}
              {providers[provider] ? "подключён" : "подключить"}
            </summary>
            <form className="sync-form" action={connectDelivery}>
              <input type="hidden" name="provider" value={provider} />
              <label>
                Отправитель
                <input
                  required
                  name="sender"
                  placeholder={
                    provider === "resend"
                      ? "mail@company.example"
                      : "+12025550144"
                  }
                />
              </label>
              {provider === "resend" ? (
                <>
                  <label>
                    API key
                    <input
                      required
                      name="api_key"
                      type="password"
                      autoComplete="new-password"
                    />
                  </label>
                  <label>
                    Секрет подписи вебхука
                    <input
                      required
                      name="webhook_secret"
                      type="password"
                      autoComplete="new-password"
                    />
                  </label>
                  <label>Домен входящих ответов Resend (по желанию)<input name="reply_domain" placeholder="reply.company.example"/></label>
                  <p>
                    Путь вебхука: /api/v1/callbacks/resend/{company.tenant_id}
                  </p>
                </>
              ) : (
                <>
                  <label>
                    Account SID
                    <input required name="account_sid" />
                  </label>
                  <label>
                    Auth token
                    <input
                      required
                      name="auth_token"
                      type="password"
                      autoComplete="new-password"
                    />
                  </label>
                  <p>Путь входящих SMS: /api/v1/callbacks/twilio/{company.tenant_id}/inbound</p>
                </>
              )}
              <Submit>Сохранить подключение</Submit>
            </form>
          </details>
        ))}
      </section>
    </>
  );
}
