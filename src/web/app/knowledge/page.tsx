import Link from "next/link";
import { BookOpenText, ChevronRight, LibraryBig } from "lucide-react";
import { get } from "@/lib/api";
import {
  type Doc,
  type Source,
  type Feature,
  type Page,
  pageNumber,
} from "@/lib/knowledge";
import { value, type PageParams } from "@/lib/view";
import { Submit } from "@/components/import-controls";
import { Notice, Pager, VersionFields } from "@/components/knowledge/forms";
import { addSource, addFeature, importDocument } from "./actions";
export const metadata = { title: "База знаний" };
export default async function Knowledge({
  searchParams,
}: {
  searchParams: Promise<PageParams>;
}) {
  const query = await searchParams,
    page = pageNumber(query),
    sourcesPage = pageNumber(query, "sourcesPage"),
    featuresPage = pageNumber(query, "featuresPage"),
    q = value(query, "q");
  const [docs, sources, features] = await Promise.all([
    get<Page<Doc>>("/knowledge/documents", {
      q,
      page: String(page),
      page_size: "20",
    }),
    get<Page<Source>>("/knowledge/sources", {
      page: String(sourcesPage),
      page_size: "50",
    }),
    get<Page<Feature>>("/knowledge/features", {
      page: String(featuresPage),
      page_size: "50",
    }),
  ]);
  return (
    <>
      <div className="page-intro">
        <div>
          <h1>База знаний</h1>
          <p>Документы компании и факты для персональных предложений</p>
        </div>
      </div>
      <Notice query={query} />
      <div className="workspace-grid sync-grid">
        <div className="sync-stack">
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Документы</h2>
              <BookOpenText size={18} />
            </div>
            <form className="knowledge-search" action="/knowledge">
              <input
                type="search"
                aria-label="Поиск по документам"
                name="q"
                defaultValue={q}
                placeholder="Название, код или фрагмент текста"
              />
              <button className="button outline">Найти</button>
            </form>
            {docs.items.map((d) => (
              <Link
                className="source-row"
                key={d.id}
                href={"/knowledge/" + d.id}
              >
                <div>
                  <strong>{d.title}</strong>
                  <small>
                    {d.source_name} · {d.external_id} · версий {d.version_count}
                  </small>
                </div>
                <span className="sync-state">
                  {d.withdrawn_at
                    ? "Отозван"
                    : d.active_version_id
                      ? "Есть действующая версия"
                      : "На подготовке"}
                </span>
                <ChevronRight size={15} />
              </Link>
            ))}
            {!docs.items.length && (
              <p className="muted knowledge-space">
                {q ? "По запросу ничего не найдено." : "Документов пока нет."}
              </p>
            )}
            <Pager
              path="/knowledge"
              query={query}
              page={page}
              size={20}
              total={docs.total}
            />
          </section>
          <section className="panel sync-panel">
            <details>
              <summary>Загрузить документ</summary>
              {sources.items.length ? (
                <form className="sync-form" action={importDocument}>
                  <label>
                    Источник документа
                    <select name="source">
                      {sources.items.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Внешний код документа
                    <input required maxLength={200} name="external" />
                  </label>
                  <VersionFields />
                  <Submit>Загрузить версию</Submit>
                </form>
              ) : (
                <p className="muted knowledge-space">
                  Сначала добавьте источник документа.
                </p>
              )}
            </details>
          </section>
        </div>
        <aside className="sync-stack">
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Источники</h2>
              <LibraryBig size={17} />
            </div>
            {sources.items.map((s) => (
              <div key={s.id} className="cash-order">
                <strong>{s.name}</strong>
                <small>{s.key}</small>
              </div>
            ))}
            {!sources.total && <p className="muted">Источников пока нет.</p>}
            <Pager
              path="/knowledge"
              query={query}
              name="sourcesPage"
              page={sourcesPage}
              size={50}
              total={sources.total}
            />
            <details className="knowledge-details">
              <summary>Добавить источник</summary>
              <form action={addSource} className="sync-form">
                <label>
                  Название источника
                  <input name="name" required maxLength={160} />
                </label>
                <label>
                  Код источника
                  <input name="key" required maxLength={80} />
                </label>
                <Submit>Сохранить источник</Submit>
              </form>
            </details>
          </section>
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Словарь функций</h2>
            </div>
            {features.items.map((f) => (
              <div key={f.key} className="cash-order">
                <strong>
                  {f.name} · {f.key}
                </strong>
                <small>{f.terms.join(", ")}</small>
              </div>
            ))}
            {!features.total && (
              <p className="muted">
                Добавьте функцию и слова для поиска кандидатов в документах.
              </p>
            )}
            <Pager
              path="/knowledge"
              query={query}
              name="featuresPage"
              page={featuresPage}
              size={50}
              total={features.total}
            />
            <details className="knowledge-details">
              <summary>Добавить функцию</summary>
              <form action={addFeature} className="sync-form">
                <label>
                  Название функции
                  <input name="name" required maxLength={160} />
                </label>
                <label>
                  Код в событиях использования
                  <input name="key" required maxLength={200} />
                </label>
                <label>
                  Слова для извлечения, по одному в строке
                  <textarea name="terms" rows={3} required />
                </label>
                <Submit>Сохранить функцию</Submit>
              </form>
            </details>
          </section>
        </aside>
      </div>
    </>
  );
}
