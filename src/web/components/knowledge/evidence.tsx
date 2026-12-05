import Link from "next/link";
import { BookOpenText } from "lucide-react";
import { randomUUID } from "node:crypto";
import {
  saveDraft,
  reviewDraft,
  browseEvidence,
} from "@/app/knowledge/actions";
import { Submit } from "@/components/import-controls";
import {
  type Evidence,
  type Draft,
  type Page,
  type EvidencePage,
  selectedFacts,
  draftStatus,
  stamp,
} from "@/lib/knowledge";
import { Pager, ScopeText } from "./forms";
import { type PageParams } from "@/lib/view";
export function EvidenceCard({
  item: e,
  account,
  selectable = false,
  selected = false,
}: {
  item: Evidence;
  account: string;
  selectable?: boolean;
  selected?: boolean;
}) {
  const passage =
    "/knowledge/" +
    e.document_id +
    "?version=" +
    e.version_id +
    "#fragment-" +
    e.fragment_no;
  const eventLink = (id: string) =>
    "/accounts/" + account + "?event=" + id + "#event-" + id;
  const results: Record<string, string> = {
    completed: "завершено",
    interrupted: "прервано",
    failed: "ошибка",
  };
  const proof = e.scope_proof;
  return (
    <article className="evidence-card">
      {selectable ? (
        <label className="check-label">
          <input
            type="checkbox"
            name="fact"
            value={e.fact_id}
            defaultChecked={selected}
          />
          <strong>{e.text}</strong>
        </label>
      ) : (
        <strong>{e.text}</strong>
      )}
      <a className="text-link" href={passage}>
        {e.document_title} · версия {e.version_key} · фрагмент {e.fragment_no}
      </a>
      <p className="proof-line">
        {e.feature_ref} · {results[e.usage.result]} ·{" "}
        {stamp(e.usage.occurred_at)} ·{" "}
        <Link className="text-link" href={eventLink(e.usage.event_id)}>
          {e.usage.source} / {e.usage.external_id}
        </Link>
      </p>
      <p className="proof-line">
        <ScopeText scope={e.scope} />
      </p>
      {proof && (
        <p className="proof-line">
          {
            {
              environment: "Конфигурация",
              order: "Заказ",
              subscription: "Подписка",
            }[proof.kind]
          }{" "}
          ·{" "}
          {[
            proof.reference,
            proof.product_ref,
            proof.plan_ref,
            proof.product_version,
            proof.mode,
          ]
            .filter(Boolean)
            .join(" / ")}{" "}
          ·{" "}
          {proof.event_ids.map((id, i) => (
            <Link className="text-link" key={id} href={eventLink(id)}>
              Запись {i + 1}{" "}
            </Link>
          ))}
        </p>
      )}
      {e.valid_until && (
        <p className="proof-line">Действует до {stamp(e.valid_until)}</p>
      )}
    </article>
  );
}
export function DraftLinks({ items }: { items: Draft[] }) {
  return (
    <>
      {items.map((d) => (
        <Link
          className="source-row"
          key={d.id}
          href={
            "/knowledge/drafts/" +
            d.id +
            (d.linked_revision ? "?revision=" + d.linked_revision : "")
          }
        >
          <div>
            <strong>{d.account_name}</strong>
            <small>
              Черновик {d.id.slice(0, 8)} · редакция{" "}
              {d.linked_revision ?? d.revision}
            </small>
          </div>
          <span
            className={
              "sync-state" + (d.status === "needs_review" ? " attention" : "")
            }
          >
            {draftStatus[d.status]}
          </span>
        </Link>
      ))}
    </>
  );
}
export function ChooseEvidence({
  facts,
  account,
  query,
  page,
  size,
  draft,
}: {
  facts: EvidencePage;
  account: string;
  query: PageParams;
  page: number;
  size: number;
  draft?: { id: string; revision: number; selected: string[] };
}) {
  const selected = selectedFacts(query, draft?.selected ?? []);
  const visible = new Set(facts.items.map((f) => f.fact_id));
  const onOtherPages = selected.filter((id) => !visible.has(id));
  const browse = (destination: number) =>
    browseEvidence.bind(
      null,
      account,
      draft?.id ?? null,
      destination,
      facts.known_at,
    );
  const reset = draft
    ? "/knowledge/drafts/" + draft.id + "?picked="
    : "/accounts/" + account + "#knowledge";
  if (!facts.total && !selected.length)
    return (
      <p className="muted">
        Подтверждённых фактов для использованных функций и условий этого клиента
        пока нет.
      </p>
    );
  return (
    <form
      className="sync-form"
      action={
        draft
          ? reviewDraft.bind(null, draft.id, draft.revision)
          : saveDraft.bind(null, account)
      }
    >
      {!draft && <input type="hidden" name="id" value={randomUUID()} />}
      {onOtherPages.map((id) => (
        <input key={id} type="hidden" name="fact" value={id} />
      ))}
      {onOtherPages.length > 0 && (
        <p className="proof-line">
          На других страницах выбрано {onOtherPages.length}.{" "}
          <Link className="text-link" href={reset}>
            Сбросить выбор
          </Link>
        </p>
      )}
      {facts.items.map((e) => (
        <EvidenceCard
          key={e.fact_id}
          item={e}
          account={account}
          selectable
          selected={selected.includes(e.fact_id)}
        />
      ))}
      {(page > 1 || page * size < facts.total) && (
        <div className="pager">
          {page > 1 && (
            <button
              className="button outline small"
              formAction={browse(page - 1)}
            >
              Предыдущие основания
            </button>
          )}
          <span>Страница {page}</span>
          {page * size < facts.total && (
            <button
              className="button outline small"
              formAction={browse(page + 1)}
            >
              Ещё основания
            </button>
          )}
        </div>
      )}
      <Submit>
        {draft ? "Сохранить новую редакцию" : "Сохранить основания в черновик"}
      </Submit>
    </form>
  );
}
export function AccountKnowledge({
  account,
  facts,
  drafts,
  query,
  factsPage,
  draftsPage,
}: {
  account: string;
  facts: EvidencePage;
  drafts: Page<Draft>;
  query: PageParams;
  factsPage: number;
  draftsPage: number;
}) {
  const path = "/accounts/" + account;
  return (
    <section className="panel sync-panel" id="knowledge">
      <div className="card-title">
        <h2>Основания для предложения</h2>
        <BookOpenText size={17} />
      </div>
      <ChooseEvidence
        key={factsPage + ":" + selectedFacts(query, []).join(",")}
        account={account}
        facts={facts}
        query={query}
        page={factsPage}
        size={10}
      />
      {drafts.total > 0 && (
        <>
          <h3 className="knowledge-space">Сохранённые черновики</h3>
          <DraftLinks items={drafts.items} />
          <Pager
            path={path}
            query={query}
            name="draftsPage"
            page={draftsPage}
            size={10}
            total={drafts.total}
          />
        </>
      )}
    </section>
  );
}
