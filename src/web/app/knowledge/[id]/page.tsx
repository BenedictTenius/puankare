import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, FileText } from "lucide-react";
import { randomUUID } from "node:crypto";
import {
  detail,
  localId,
  pageNumber,
  stamp,
  versionStatus,
  type DocDetail,
  type VersionDetail,
  type Fact,
  type Draft,
  type Page,
} from "@/lib/knowledge";
import { value, type PageParams } from "@/lib/view";
import { Submit } from "@/components/import-controls";
import { actions, type RunRow } from "@/lib/finance";
import { DraftLinks } from "@/components/knowledge/evidence";
import {
  Notice,
  Pager,
  ScopeFields,
  ScopeText,
  VersionFields,
} from "@/components/knowledge/forms";
import {
  activate,
  candidate,
  importVersion,
  publish,
  withdrawDocument,
  withdrawFact,
} from "../actions";
export const metadata = { title: "Документ базы знаний" };

function FactCard({
  doc,
  v,
  f,
}: {
  doc: DocDetail;
  v: VersionDetail;
  f: Fact;
}) {
  const canEdit = !doc.withdrawn_at && !v.ended_at && !f.withdrawn_at;
  return (
    <article className="fact-card">
      <div className="fact-head">
        <span className="sync-state">
          {f.withdrawn_at
            ? "Отозван"
            : f.approved_at
              ? "Подтверждён"
              : "Кандидат"}
        </span>
        <small>{f.feature_ref}</small>
      </div>
      <p>{f.approved_text ?? f.candidate_text}</p>
      <a className="text-link" href={"#fragment-" + f.fragment_no}>
        Фрагмент {f.fragment_no}
      </a>
      <Link
        className="text-link"
        href={
          "/knowledge/" +
          doc.id +
          "?version=" +
          v.id +
          "&fact=" +
          f.id +
          "#dependents"
        }
      >
        Черновики с этим фактом
      </Link>
      <p className="proof-line">
        <ScopeText scope={f.scope} />
      </p>
      {f.approved_at && (
        <p className="proof-line">
          Подтверждено {stamp(f.approved_at)}. Действует с {stamp(f.valid_from)}
          {f.valid_until && " до " + stamp(f.valid_until)}.
        </p>
      )}
      {canEdit && !f.approved_at && v.activated_at && (
        <details className="knowledge-details">
          <summary>Проверить и подтвердить</summary>
          <form
            action={publish.bind(null, doc.id, v.id, f.id)}
            className="sync-form"
          >
            <label>
              Утверждение для клиента
              <textarea
                required
                name="text"
                maxLength={4000}
                defaultValue={f.candidate_text}
              />
            </label>
            <ScopeFields initial={f.scope} />
            <div className="form-pair">
              <label>
                Действует с, UTC (по умолчанию с публикации источника)
                <input name="from" type="datetime-local" step="1" />
              </label>
              <label>
                Действует до, UTC
                <input name="until" type="datetime-local" step="1" />
              </label>
            </div>
            <Submit>Подтвердить факт</Submit>
          </form>
        </details>
      )}
      {canEdit && (
        <details className="knowledge-details">
          <summary>
            {f.approved_at ? "Отозвать факт" : "Отклонить кандидат"}
          </summary>
          <form
            action={withdrawFact.bind(null, doc.id, v.id, f.id)}
            className="sync-form"
          >
            <p className="muted">
              Черновики с этим фактом потребуют пересмотра.
            </p>
            <Submit>
              {f.approved_at
                ? "Подтвердить отзыв факта"
                : "Подтвердить отклонение"}
            </Submit>
          </form>
        </details>
      )}
    </article>
  );
}
export default async function KnowledgeDocument({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<PageParams>;
}) {
  const docId = localId((await params).id),
    query = await searchParams,
    path = "/knowledge/" + docId;
  const page = pageNumber(query, "versionsPage"),
    factsPage = pageNumber(query, "factsPage"),
    depPage = pageNumber(query, "dependentPage");
  const doc = await detail<DocDetail>("/knowledge/documents/" + docId, {
    page: String(page),
    page_size: "20",
  });
  const vid = localId(value(query, "version") || doc.latest_version_id);
  const factFilter = value(query, "fact") ? localId(value(query, "fact")) : "";
  const decisionsPage = pageNumber(query, "decisionsPage");
  const [v, dependents, decisions] = await Promise.all([
    detail<VersionDetail>("/knowledge/versions/" + vid, {
      page: String(factsPage),
      page_size: "20",
    }),
    detail<Page<Draft>>("/knowledge/versions/" + vid + "/dependents", {
      page: String(depPage),
      fact_id: factFilter,
      page_size: "10",
    }),
    detail<Page<RunRow>>("/decisions", {
      version_id: vid,
      fact_id: factFilter,
      page: String(decisionsPage),
      page_size: "5",
    }),
  ]);
  if (v.document_id !== docId) notFound();
  const canEdit = !doc.withdrawn_at && !v.ended_at;
  return (
    <>
      <Link className="back-link" href="/knowledge">
        <ArrowLeft size={15} />
        Все документы
      </Link>
      <div className="page-intro">
        <div>
          <h1>{v.title}</h1>
          <p>
            {doc.source_name} · {doc.external_id} · версия {v.key}
          </p>
        </div>
      </div>
      <Notice query={query} />
      <div className="workspace-grid sync-grid">
        <div className="sync-stack">
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Исходный документ</h2>
              <FileText size={18} />
            </div>
            <p className="proof-line">
              Опубликовано источником {stamp(v.source_published_at)} · Загружено{" "}
              {stamp(v.imported_at)}
            </p>
            <p className="proof-line">
              <ScopeText scope={v.default_scope} />
            </p>
            {v.source_url && (
              <a
                href={v.source_url}
                className="text-link"
                rel="noreferrer"
                target="_blank"
              >
                Открыть внешний источник ↗
              </a>
            )}
            {v.fragments.map((p) => (
              <div
                key={p.number}
                id={"fragment-" + p.number}
                className="source-fragment"
              >
                <a className="text-link" href={"#fragment-" + p.number}>
                  Фрагмент {p.number}
                </a>
                <p>{p.text}</p>
              </div>
            ))}
          </section>
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Факты версии</h2>
              <span>{v.total_facts}</span>
            </div>
            {!v.facts.length && (
              <p className="muted">Кандидатов на этой странице пока нет.</p>
            )}
            {v.facts.map((f) => (
              <FactCard key={f.id} doc={doc} v={v} f={f} />
            ))}
            <Pager
              path={path}
              query={{ ...query, version: vid }}
              name="factsPage"
              page={factsPage}
              size={20}
              total={v.total_facts}
            />
            {canEdit && (
              <details className="knowledge-details">
                <summary>Добавить кандидат из фрагмента</summary>
                <form
                  action={candidate.bind(null, docId, vid)}
                  className="sync-form"
                >
                  <input type="hidden" name="id" value={randomUUID()} />
                  <label>
                    Номер фрагмента
                    <input
                      required
                      type="number"
                      min={1}
                      max={v.fragments.length}
                      name="fragment"
                    />
                  </label>
                  <label>
                    Код функции из словаря
                    <input required name="feature" maxLength={200} />
                  </label>
                  <label>
                    Дословная цитата
                    <textarea required name="text" maxLength={4000} />
                  </label>
                  <Submit>Добавить кандидат</Submit>
                </form>
              </details>
            )}
          </section>
        </div>
        <aside className="sync-stack">
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Редакции документа</h2>
            </div>
            {doc.versions.map((row) => (
              <Link
                className="source-row"
                key={row.id}
                href={path + "?version=" + row.id}
                aria-current={row.id === vid ? "page" : undefined}
              >
                <div>
                  <strong>Версия {row.key}</strong>
                  <small>{stamp(row.source_published_at)}</small>
                </div>
                <span className="sync-state">
                  {doc.withdrawn_at ? "Документ отозван" : versionStatus(row)}
                </span>
              </Link>
            ))}
            <Pager
              path={path}
              query={{ ...query, version: vid }}
              name="versionsPage"
              page={page}
              size={20}
              total={doc.version_count}
            />
            {canEdit && !v.activated_at && (
              <form
                className="sync-form"
                action={activate.bind(null, docId, vid, doc.active_version_id)}
              >
                <p className="muted">
                  {doc.active_version_id
                    ? "Ввод версии закроет действующую редакцию и отправит зависимые черновики на пересмотр."
                    : "После ввода версии оператор сможет подтвердить факты."}
                </p>
                <Submit>Ввести версию в действие</Submit>
              </form>
            )}
            {!doc.withdrawn_at && (
              <>
                <details className="knowledge-details">
                  <summary>Загрузить новую версию</summary>
                  <form
                    className="sync-form"
                    action={importVersion.bind(null, docId)}
                  >
                    <VersionFields />
                    <Submit>Загрузить новую редакцию</Submit>
                  </form>
                </details>
                <details className="knowledge-details">
                  <summary>Отозвать документ</summary>
                  <form
                    className="sync-form"
                    action={withdrawDocument.bind(
                      null,
                      docId,
                      vid,
                      doc.active_version_id,
                    )}
                  >
                    <p className="muted">
                      Факты документа исчезнут из новых оснований. Связанные
                      черновики потребуют пересмотра.
                    </p>
                    <Submit>Подтвердить отзыв документа</Submit>
                  </form>
                </details>
              </>
            )}
          </section>
          <section className="panel sync-panel" id="dependents">
            <div className="card-title">
              <h2>Зависимые черновики</h2>
              <span>{dependents.total}</span>
            </div>
            {factFilter && (
              <p className="proof-line">
                По выбранному факту ·{" "}
                <Link
                  className="text-link"
                  href={path + "?version=" + vid + "#dependents"}
                >
                  Показать всю версию
                </Link>
              </p>
            )}
            <DraftLinks items={dependents.items} />
            {!dependents.total && (
              <p className="muted">Связанных черновиков пока нет.</p>
            )}
            <Pager
              path={path}
              query={{ ...query, version: vid }}
              name="dependentPage"
              page={depPage}
              size={10}
              total={dependents.total}
            />
          </section>
          {decisions.total > 0 && (
            <section className="panel sync-panel">
              <div className="card-title">
                <h2>Коммерческие решения по источнику</h2>
              </div>
              {decisions.items.map((d) => (
                <Link
                  className="source-row"
                  key={d.id}
                  href={"/finance/decisions/" + d.id}
                >
                  <strong>{d.account_name}</strong>
                  <small>{d.action && actions[d.action]}</small>
                </Link>
              ))}
              <Pager
                path={path}
                query={{ ...query, version: vid }}
                name="decisionsPage"
                page={decisionsPage}
                size={5}
                total={decisions.total}
              />
            </section>
          )}
        </aside>
      </div>
    </>
  );
}
