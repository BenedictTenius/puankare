"use server";
import { redirect } from "next/navigation";
import { post, ApiError } from "@/lib/api";
import { localId } from "@/lib/knowledge";
import type { Campaign } from "@/lib/campaigns";
const field = (f: FormData, k: string) => String(f.get(k) ?? "").trim();
async function save<T>(
  path: string,
  body: unknown,
  back: string,
  success: (v: T) => string,
) {
  let next;
  try {
    next = success(await post<T>(path, body));
  } catch (e) {
    next =
      back +
      "?" +
      new URLSearchParams({
        error:
          e instanceof ApiError ? e.message : "Не удалось связаться с API.",
      });
  }
  redirect(next);
}
export async function createCampaign(f: FormData) {
  const starts = field(f, "start"),
    ends = field(f, "end");
  return save<Campaign>(
    "/campaigns",
    {
      id: field(f, "id"),
      name: field(f, "name"),
      track: field(f, "track"),
      channel: field(f, "channel"),
      budget_id: field(f, "budget"),
      account_ids: [
        ...f.getAll("account").map(String).filter(Boolean),
        ...field(f, "account_ids")
          .split(/[\s,]+/)
          .filter(Boolean),
      ],
      segment: field(f, "segment") || null,
      starts_at: starts ? starts + "Z" : null,
      ends_at: ends + "Z",
      control_bps: Math.round(Number(field(f, "control")) * 100),
      priority: Number(field(f, "priority")),
      cadence: field(f, "cadence"),
      review_all: f.has("review"),
      transport: field(f, "transport"),
      copy_mode: field(f, "copy_mode"),
      checkout_url: field(f, "checkout") || null,
    },
    "/campaigns",
    (v) => "/campaigns/" + v.id,
  );
}
export async function launchCampaign(f: FormData) {
  const path = "/campaigns/" + localId(field(f, "id"));
  return save(path + "/launch", {}, path, () => path);
}
export async function actOnOffer(f: FormData) {
  const path = "/offers/" + localId(field(f, "id")),
    action = field(f, "action");
  if (!["approve", "reject", "cancel"].includes(action)) redirect("/offers");
  return save(path + "/actions/" + action, {}, path, () => path);
}
export async function replyToOffer(f: FormData) {
  const path = "/offers/" + localId(field(f, "id"));
  return save(
    path + "/feedback",
    { request_id: field(f, "request_id"), kind: field(f, "kind") },
    path,
    () => path + "?ok=" + encodeURIComponent("Ответ клиента сохранён"),
  );
}
export async function reconcileProvider(f: FormData) {
  const path = "/offers/" + localId(field(f, "id"));
  return save(
    path + "/provider-confirmation",
    {
      request_id: field(f, "request_id"),
      provider_ref: field(f, "provider_ref"),
      accepted_at: field(f, "accepted_at") + "Z",
    },
    path,
    () => path,
  );
}
export async function refreshDemoLedger() {
  return save(
    "/campaigns/demo/refresh-billing",
    {},
    "/campaigns",
    () =>
      "/campaigns?ok=" + encodeURIComponent("Сверены платежи демо-компании"),
  );
}

export async function closeUnaccepted(f:FormData){
 const path="/offers/"+localId(field(f,"id"));
 return save(path+"/provider-nonacceptance",{request_id:field(f,"request_id"),reference:field(f,"reference")},path,()=>path);
}
