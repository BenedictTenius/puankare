"use server";
import { redirect } from "next/navigation";
import { ApiError, post } from "@/lib/api";

const field = (form: FormData, key: string) =>
  String(form.get(key) ?? "").trim();
function sourcePath(form: FormData) {
  const name = field(form, "source");
  if (
    !/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$/.test(name) ||
    name === "." ||
    name === ".."
  )
    throw new Error("Проверьте код источника.");
  return "/integrations/" + encodeURIComponent(name);
}
async function send(
  path: string,
  body: unknown,
  back: string,
  success: string,
) {
  let query: string;
  try {
    await post(path, body);
    query = "ok=" + encodeURIComponent(success);
  } catch (error) {
    const message =
      error instanceof ApiError
        ? error.message
        : "API временно недоступен. Повторите запрос.";
    query = "error=" + encodeURIComponent(message);
  }
  redirect(back + "?" + query);
}

export async function createSource(form: FormData) {
  const dest = sourcePath(form);
  return send(
    "/integrations",
    {
      source: field(form, "source"),
      label: field(form, "label"),
      kind: field(form, "kind"),
      adapter: field(form, "adapter"),
      integration_key: field(form, "key") || null,
      stale_after_hours: Number(field(form, "fresh")),
    },
    "/integrations",
    "Источник " + dest.split("/").pop() + " подключён",
  );
}

export async function submitBatch(form: FormData) {
  const dest = sourcePath(form);
  let events: unknown;
  try {
    events = JSON.parse(field(form, "events"));
  } catch {
    redirect(dest + "?error=" + encodeURIComponent("Проверьте JSON событий."));
  }
  const action = field(form, "mode"),
    history = action !== "update";
  return send(
    dest + "/batches",
    {
      batch_id: field(form, "batch"),
      events,
      mode: history ? "history" : "update",
      generation: history ? Number(field(form, "generation")) : null,
      cursor: history ? field(form, "cursor") || null : null,
      final: action === "final",
      next_cursor: action === "page" ? field(form, "next") : null,
      attests_full_history: action === "final" && form.has("attest"),
      replaces_batch_id: field(form, "replaces") || null,
    },
    dest,
    "Пакет принят",
  );
}
export async function retryBatch(form: FormData) {
  const dest = sourcePath(form);
  return send(
    dest + "/batches/" + encodeURIComponent(field(form, "job")) + "/retry",
    {},
    dest,
    "Повтор запрошен",
  );
}
export async function bindIdentity(form: FormData) {
  const dest = sourcePath(form);
  const payment = field(form, "mapping") === "payment";
  const order = field(form, "mapping") === "order";
  const data = order
    ? { order_ref: field(form, "external"), account_id: field(form, "account") }
    : payment
      ? {
          payment_ref: field(form, "external"),
          order_ref: field(form, "order"),
          account_id: field(form, "account") || null,
        }
      : {
          external_id: field(form, "external"),
          account_id: field(form, "account"),
        };
  return send(
    dest +
      (order ? "/order-links" : payment ? "/payment-links" : "/account-links"),
    data,
    dest,
    "Связь сохранена",
  );
}

export async function saveMcpKey(form: FormData) {
  const dest = sourcePath(form);
  return send(
    dest + "/mcp-credential",
    { token: field(form, "token") },
    dest,
    "Токен источника сохранён",
  );
}
export async function requestScan(form: FormData) {
  const dest = sourcePath(form),
    generation = Number(field(form, "generation"));
  if (form.has("retry"))
    return send(
      dest + "/scans/" + generation + "/retry",
      {},
      dest,
      "Обход поставлен на повтор",
    );
  return send(
    dest + "/scans",
    { generation, attests_full_history: form.has("attest") },
    dest,
    "Начато чтение платежей и возвратов",
  );
}

export async function connectDelivery(f: FormData) {
  const provider = String(f.get("provider"));
  if (!["twilio", "resend"].includes(provider)) redirect("/integrations");
  const fields =
    provider === "resend"
      ? ["sender", "api_key", "webhook_secret"]
      : ["sender", "account_sid", "auth_token"];
  const body = Object.fromEntries(
    fields.map((k) => [k, String(f.get(k) || "").trim()]),
  );
  if(provider==="resend"&&field(f,"reply_domain")) body.reply_domain=field(f,"reply_domain");
  return send(
    "/delivery/providers/" + provider,
    body,
    "/integrations",
    "Подключение канала сохранено",
  );
}
