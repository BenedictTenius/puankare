"use server";
import { redirect } from "next/navigation";
import { ApiError, post } from "@/lib/api";
import { type Version, type Draft, type Scope, localId } from "@/lib/knowledge";
const field = (f: FormData, k: string) => String(f.get(k) ?? "").trim();
const list = (f: FormData, k: string) =>
  field(f, k)
    .split("\n")
    .map((v) => v.trim())
    .filter(Boolean);
const utc = (f: FormData, k: string) => {
  const s = field(f, k);
  return s ? s + "Z" : null;
};
function scope(f: FormData): Scope {
  return {
    product_refs: list(f, "product_refs"),
    plan_refs: list(f, "plan_refs"),
    versions: list(f, "versions"),
    modes: list(f, "modes"),
  };
}
function version(f: FormData) {
  return {
    key: field(f, "key"),
    title: field(f, "title"),
    body: String(f.get("body") ?? ""),
    source_url: field(f, "url") || null,
    source_published_at: utc(f, "published"),
    default_scope: scope(f),
  };
}
function location(doc: string, v: string) {
  return "/knowledge/" + localId(doc) + "?version=" + localId(v);
}
async function mutate<T>(
  path: string,
  body: unknown,
  back: string,
  destination: (r: T) => string,
  message: string,
) {
  let to = back,
    flag = "ok";
  try {
    const row = await post<T>(path, body);
    to = destination(row);
  } catch (e) {
    flag = "error";
    message =
      e instanceof ApiError
        ? e.message
        : "Не удалось связаться с API. Повторите действие.";
  }
  redirect(
    to +
      (to.includes("?") ? "&" : "?") +
      new URLSearchParams({ [flag]: message }).toString(),
  );
}
export async function addSource(f: FormData) {
  return mutate(
    "/knowledge/sources",
    { key: field(f, "key"), name: field(f, "name") },
    "/knowledge",
    () => "/knowledge",
    "Источник добавлен",
  );
}
export async function addFeature(f: FormData) {
  return mutate(
    "/knowledge/features",
    { key: field(f, "key"), name: field(f, "name"), terms: list(f, "terms") },
    "/knowledge",
    () => "/knowledge",
    "Функция добавлена",
  );
}
export async function importDocument(f: FormData) {
  return mutate<Version>(
    "/knowledge/documents",
    {
      source_id: field(f, "source"),
      external_id: field(f, "external"),
      version: version(f),
    },
    "/knowledge",
    (v) => location(v.document_id, v.id),
    "Версия загружена",
  );
}
export async function importVersion(doc: string, f: FormData) {
  return mutate<Version>(
    "/knowledge/documents/" + localId(doc) + "/versions",
    version(f),
    "/knowledge/" + doc,
    (v) => location(doc, v.id),
    "Версия загружена",
  );
}
export async function activate(
  doc: string,
  v: string,
  expected: string | null,
) {
  const to = location(doc, v);
  return mutate(
    "/knowledge/versions/" + v + "/activate",
    { expected_active_id: expected },
    to,
    () => to,
    "Версия введена в действие",
  );
}
export async function withdrawDocument(
  doc: string,
  v: string,
  expected: string | null,
) {
  const to = location(doc, v);
  return mutate(
    "/knowledge/documents/" + doc + "/withdraw",
    { expected_active_id: expected },
    to,
    () => to,
    "Документ отозван",
  );
}
export async function candidate(doc: string, v: string, f: FormData) {
  const to = location(doc, v);
  return mutate(
    "/knowledge/versions/" + v + "/facts",
    {
      draft_id: field(f, "id"),
      fragment_no: Number(field(f, "fragment")),
      feature_ref: field(f, "feature"),
      text: field(f, "text"),
    },
    to,
    () => to,
    "Кандидат добавлен",
  );
}
export async function publish(
  doc: string,
  v: string,
  fact: string,
  f: FormData,
) {
  const to = location(doc, v);
  return mutate(
    "/knowledge/facts/" + localId(fact) + "/publish",
    {
      text: field(f, "text"),
      scope: scope(f),
      valid_from: utc(f, "from"),
      valid_until: utc(f, "until"),
    },
    to,
    () => to,
    "Факт подтверждён",
  );
}
export async function withdrawFact(doc: string, v: string, fact: string) {
  const to = location(doc, v);
  return mutate(
    "/knowledge/facts/" + localId(fact) + "/withdraw",
    {},
    to,
    () => to,
    "Факт отозван",
  );
}
export async function saveDraft(account: string, f: FormData) {
  const path = "/accounts/" + localId(account);
  return mutate<Draft>(
    path + "/offer-drafts",
    { draft_id: field(f, "id"), fact_ids: f.getAll("fact") },
    path,
    (d) => "/knowledge/drafts/" + d.id,
    "Основания сохранены",
  );
}
export async function reviewDraft(
  draft: string,
  revision: number,
  f: FormData,
) {
  const to = "/knowledge/drafts/" + localId(draft);
  return mutate(
    "/knowledge/offer-drafts/" + draft + "/review",
    { base_revision: revision, fact_ids: f.getAll("fact") },
    to,
    () => to,
    "Новая редакция сохранена",
  );
}

export async function browseEvidence(
  account: string,
  draft: string | null,
  page: number,
  knownAt: string,
  form: FormData,
) {
  const path = draft
    ? "/knowledge/drafts/" + localId(draft)
    : "/accounts/" + localId(account);
  const picked = [...new Set(form.getAll("fact").map(String))].map(localId);
  if (picked.length > 50)
    redirect(
      path +
        "?error=" +
        encodeURIComponent("В одном черновике допускается до 50 фактов."),
    );
  const parameters = new URLSearchParams({
    [draft ? "page" : "factsPage"]: String(page),
    picked: picked.join(","),
    knowledgeAt: knownAt,
  });
  redirect(path + "?" + parameters.toString() + (draft ? "" : "#knowledge"));
}
