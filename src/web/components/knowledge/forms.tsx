import { scopeLabels, type Scope } from "@/lib/knowledge";
import { value, link, type PageParams } from "@/lib/view";
import Link from "next/link";
export function Notice({ query }: { query: PageParams }) {
  const error = value(query, "error"),
    ok = value(query, "ok");
  if (error)
    return (
      <p role="alert" className="sync-notice warn">
        {error}
      </p>
    );
  if (ok)
    return (
      <p role="status" className="sync-notice">
        {ok}
      </p>
    );
  return null;
}
export function Pager({
  path,
  query,
  name = "page",
  page,
  size,
  total,
}: {
  path: string;
  query: PageParams;
  name?: string;
  page: number;
  size: number;
  total: number;
}) {
  if (page === 1 && total <= size) return null;
  const params = Object.fromEntries(
    Object.entries(query).filter(
      ([k, v]) => typeof v === "string" && k !== "error" && k !== "ok",
    ),
  ) as Record<string, string>;
  return (
    <div className="pager">
      {page > 1 && (
        <Link href={link(path, { ...params, [name]: page - 1 })}>Назад</Link>
      )}
      <span>Страница {page}</span>
      {page * size < total && (
        <Link href={link(path, { ...params, [name]: page + 1 })}>Далее</Link>
      )}
    </div>
  );
}
export function ScopeFields({ initial }: { initial?: Scope }) {
  return (
    <details className="knowledge-details">
      <summary>Ограничения применимости</summary>
      <p className="muted">
        Укажите коды, по одному в строке. Пустое поле допускает любое значение.
      </p>
      <div className="form-pair">
        {(Object.keys(scopeLabels) as (keyof Scope)[]).map((k) => (
          <label key={k}>
            {scopeLabels[k]}
            <textarea
              name={k}
              rows={2}
              defaultValue={initial?.[k].join("\n")}
            />
          </label>
        ))}
      </div>
    </details>
  );
}
export function ScopeText({ scope }: { scope: Scope }) {
  const dimensions = (Object.keys(scopeLabels) as (keyof Scope)[]).filter(
    (k) => scope[k].length,
  );
  return (
    <span>
      {dimensions.length
        ? dimensions
            .map((k) => scopeLabels[k] + " · " + scope[k].join(", "))
            .join(" / ")
        : "Все продукты, тарифы, версии и режимы"}
    </span>
  );
}
export function VersionFields() {
  return (
    <>
      <label>
        Название документа
        <input name="title" maxLength={240} required />
      </label>
      <div className="form-pair">
        <label>
          Код версии
          <input name="key" maxLength={120} required placeholder="1.0" />
        </label>
        <label>
          Опубликовано источником, UTC
          <input
            name="published"
            type="datetime-local"
            step="1"
            defaultValue={new Date().toISOString().slice(0, 19)}
            required
          />
        </label>
      </div>
      <label>
        Внешняя ссылка
        <input type="url" name="url" placeholder="https://" />
      </label>
      <label>
        Текст документа
        <textarea
          rows={6}
          name="body"
          maxLength={160000}
          required
          placeholder="Разделяйте фрагменты пустой строкой"
        />
      </label>
      <ScopeFields />
    </>
  );
}
