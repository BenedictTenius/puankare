import { get, ApiError } from "./api";
import { notFound } from "next/navigation";
import { date, value, type PageParams } from "./view";
export interface Page<T> {
  items: T[];
  total: number;
}
export interface Source {
  id: string;
  key: string;
  name: string;
}
export interface Feature {
  key: string;
  name: string;
  terms: string[];
}
export interface Scope {
  product_refs: string[];
  plan_refs: string[];
  versions: string[];
  modes: string[];
}
export const scopeLabels: Record<keyof Scope, string> = {
  product_refs: "Продукты",
  plan_refs: "Тарифы",
  versions: "Версии продукта",
  modes: "Режимы работы",
};
export interface Doc {
  id: string;
  source_id: string;
  source_name: string;
  external_id: string;
  title: string;
  version_count: number;
  latest_version_id: string;
  active_version_id: string | null;
  withdrawn_at: string | null;
}
export interface Version {
  id: string;
  document_id: string;
  key: string;
  title: string;
  ordinal: number;
  source_url: string | null;
  source_published_at: string;
  activated_at: string | null;
  ended_at: string | null;
  imported_at: string;
  default_scope: Scope;
}
export interface Fact {
  id: string;
  version_id: string;
  fragment_no: number;
  feature_ref: string;
  candidate_text: string;
  approved_text: string | null;
  scope: Scope;
  valid_from: string;
  valid_until: string | null;
  approved_at: string | null;
  withdrawn_at: string | null;
}
export interface VersionDetail extends Version {
  total_facts: number;
  facts: Fact[];
  fragments: { number: number; text: string }[];
}
export interface DocDetail extends Doc {
  versions: Version[];
}
export interface Evidence {
  fact_id: string;
  text: string;
  feature_ref: string;
  usage: {
    event_id: string;
    external_id: string;
    source: string;
    occurred_at: string;
    result: string;
  };
  scope: Scope;
  scope_proof: {
    kind: "environment" | "subscription" | "order";
    reference: string;
    product_ref: string;
    plan_ref: string | null;
    product_version: string | null;
    mode: string | null;
    event_ids: string[];
  } | null;
  valid_from: string;
  valid_until: string | null;
  approved_at: string;
  document_id: string;
  document_title: string;
  version_id: string;
  version_key: string;
  source_name: string;
  source_published_at: string;
  fragment_no: number;
  fragment_text: string;
}
export interface EvidencePage extends Page<Evidence> {
  as_of: string;
  known_at: string;
}
export interface Draft {
  id: string;
  account_id: string;
  account_name: string;
  revision: number;
  linked_revision: number | null;
  status: "prepared" | "needs_review" | "sent";
  review_reason: string | null;
}
export interface DraftView extends Draft {
  viewed_revision: number;
  captured_at: string;
  items: Evidence[];
}
export const draftStatus = {
  prepared: "Основания готовы",
  needs_review: "Требует пересмотра",
  sent: "Отправлен",
};
export const reviewReasons: Record<string, string> = {
  document_withdrawn: "Документ отозван",
  version_replaced: "Опубликована новая редакция",
  fact_withdrawn: "Факт отозван",
  applicability_changed: "Изменились условия применимости",
};
export function versionStatus(v: Version) {
  return v.ended_at ? "Закрыта" : v.activated_at ? "Действует" : "Подготовлена";
}
export function stamp(t: string) {
  return date(t, "UTC", { dateStyle: "medium", timeStyle: "short" }) + " UTC";
}
export function pageNumber(params: PageParams, key = "page") {
  const n = Number(value(params, key));
  return Number.isSafeInteger(n) && n >= 1 && n <= 1000000 ? n : 1;
}
export function localId(v: string) {
  if (!/^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i.test(v)) notFound();
  return v;
}
export async function detail<T>(
  path: string,
  params: Record<string, string> = {},
) {
  try {
    return await get<T>(path, params);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    throw e;
  }
}

export function selectedFacts(params: PageParams, initial: string[]) {
  const picked = params.picked;
  if (typeof picked !== "string") return initial;
  return [
    ...new Set(
      picked
        .split(",")
        .filter((id) => /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i.test(id)),
    ),
  ].slice(0, 50);
}
export function knowledgeCut(params: PageParams) {
  const raw = value(params, "knowledgeAt");
  return /^\d{4}-\d{2}-\d{2}T[\d:.]+(?:Z|[+-]\d{2}:\d{2})$/.test(raw)
    ? raw
    : "";
}
