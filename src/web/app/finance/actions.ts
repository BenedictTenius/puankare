"use server";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { revalidatePath } from "next/cache";
import { post, ApiError } from "@/lib/api";
import { localId } from "@/lib/knowledge";
import type { Run } from "@/lib/finance";
const field = (f: FormData, k: string) => String(f.get(k) ?? "").trim();
async function change<T>(
  path: string,
  body: unknown,
  success: (v: T) => string,
) {
  let to: string;
  try {
    to = success(await post<T>(path, body));
  } catch (e) {
    to =
      "/finance?" +
      new URLSearchParams({
        error:
          e instanceof ApiError ? e.message : "Не удалось связаться с API.",
      });
  }
  redirect(to);
}
export async function switchFinanceDemo(f: FormData) {
  const jar = await cookies();
  if (field(f, "space") === "finance")
    jar.set("registr_demo_space", "finance", {
      httpOnly: true,
      sameSite: "lax",
      path: "/",
    });
  else jar.delete("registr_demo_space");
  revalidatePath("/", "layout");
  redirect(field(f, "return_to") === "/campaigns" ? "/campaigns" : "/finance");
}
export async function publishPolicy(f: FormData) {
  let products, rules, segment;
  try {
    products = JSON.parse(field(f, "products"));
    rules = JSON.parse(field(f, "rules"));
    segment = JSON.parse(field(f, "segments") || "{}");
  } catch {
    redirect(
      "/finance?error=" +
        encodeURIComponent("Проверьте JSON каталога, правил и сегментов."),
    );
  }
  const num = (k: string) => Number(field(f, k));
  const policy = {
    version: field(f, "version"),
    currency: field(f, "currency"),
    min_margin_bps: num("margin"),
    max_discount_bps: num("cap"),
    approval_above_bps: num("approval"),
    approval_intents: f.getAll("intent").map(String),
    selection_mode: field(f, "mode"),
    offer_ttl_days: num("ttl"),
    cooldown_days: num("cooldown"),
    repeat_grace_days: num("grace"),
    repeat_window_days: field(f, "window") ? num("window") : null,
    series_window_minutes: num("series"),
    segment_repeat_days: segment,
    track_order: field(f, "tracks").split(""),
    products,
    rules,
  };
  return change(
    "/finance/policies",
    { expected_version: field(f, "previous") || null, policy },
    () => "/finance?ok=" + encodeURIComponent("Редакция опубликована"),
  );
}
export async function addBudget(f: FormData) {
  return change(
    "/finance/budgets",
    {
      id: field(f, "id"),
      name: field(f, "name"),
      currency: field(f, "currency"),
      limit_minor: field(f, "limit"),
    },
    () => "/finance?ok=" + encodeURIComponent("Бюджет создан"),
  );
}
export async function queueDecision(f: FormData) {
  return change<Run>(
    "/decisions",
    {
      request_id: localId(field(f, "id")),
      account_id: localId(field(f, "account")),
      channel: field(f, "channel"),
      as_of: field(f, "as_of"),
      known_at: field(f, "known_at"),
      budget_id: field(f, "budget") || null,
    },
    (r) => "/finance/decisions/" + r.id,
  );
}

export async function reviewOffer(f: FormData) {
  const id = localId(field(f, "id")),
    action = field(f, "action");
  if (!["approve", "reject", "cancel", "reconcile"].includes(action))
    redirect("/finance");
  return change<Run>(
    "/decisions/" + id + "/actions/" + action,
    {},
    () => "/finance/decisions/" + id,
  );
}
