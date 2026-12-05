import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { get } from "@/lib/api";
import {
  detail,
  localId,
  stamp,
  draftStatus,
  reviewReasons,
  pageNumber,
  type DraftView,
  type EvidencePage,
  knowledgeCut,
  selectedFacts,
} from "@/lib/knowledge";
import { Notice } from "@/components/knowledge/forms";
import { ChooseEvidence, EvidenceCard } from "@/components/knowledge/evidence";
import { value, type PageParams } from "@/lib/view";
export const metadata = { title: "Основания черновика" };
export default async function Draft({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<PageParams>;
}) {
  const id = localId((await params).id),
    query = await searchParams,
    page = pageNumber(query),
    path = "/knowledge/drafts/" + id;
  const d = await detail<DraftView>("/knowledge/offer-drafts/" + id, {
    revision: value(query, "revision")
      ? String(pageNumber(query, "revision"))
      : "",
  });
  const current = d.viewed_revision === d.revision,
    reviewable = current && d.status !== "sent";
  const facts = reviewable
    ? await get<EvidencePage>("/accounts/" + d.account_id + "/knowledge", {
        page: String(page),
        page_size: "20",
        known_at: knowledgeCut(query),
      })
    : null;
  return (
    <>
      <Link
        className="back-link"
        href={"/accounts/" + d.account_id + "#knowledge"}
      >
        <ArrowLeft size={15} />
        {d.account_name}
      </Link>
      <div className="page-intro">
        <div>
          <h1>Основания черновика</h1>
          <p>
            {d.account_name} · {d.id.slice(0, 8)} · {draftStatus[d.status]}
          </p>
        </div>
      </div>
      <Notice query={query} />
      {d.review_reason && (
        <p role="status" className="sync-notice warn">
          {reviewReasons[d.review_reason]}.
        </p>
      )}
      <div className="workspace-grid sync-grid">
        <section className="panel sync-panel">
          <div className="card-title">
            <h2>Сохранённая редакция {d.viewed_revision}</h2>
          </div>
          <p className="proof-line">Снимок от {stamp(d.captured_at)}</p>
          {d.items.map((e) => (
            <EvidenceCard key={e.fact_id} item={e} account={d.account_id} />
          ))}
          <div className="pager">
            {d.viewed_revision > 1 && (
              <Link href={path + "?revision=" + (d.viewed_revision - 1)}>
                Предыдущая редакция
              </Link>
            )}
            {!current && (
              <Link href={path + "?revision=" + (d.viewed_revision + 1)}>
                Следующая редакция
              </Link>
            )}
          </div>
        </section>
        {facts && (
          <section className="panel sync-panel">
            <div className="card-title">
              <h2>Пересмотреть основания</h2>
            </div>
            <p className="muted">
              Выберите полный набор фактов для новой редакции.
            </p>
            <ChooseEvidence
              key={
                page +
                ":" +
                selectedFacts(query, []).join(",") +
                ":" +
                d.revision
              }
              facts={facts}
              query={query}
              page={page}
              size={20}
              account={d.account_id}
              draft={{
                id,
                revision: d.revision,
                selected:
                  d.status === "prepared" ? d.items.map((e) => e.fact_id) : [],
              }}
            />
          </section>
        )}
      </div>
    </>
  );
}
