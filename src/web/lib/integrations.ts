export interface Source {
  source: string;
  label: string;
  kind: string;
  adapter: string;
  cursor: string | null;
  generation: number;
  history_complete_at: string | null;
  coverage_confirmed_at: string | null;
  last_success_at: string | null;
  stale: boolean;
  credential_set: boolean;
  scan: {
    state: string;
    generation: number;
    attests_full_history: boolean;
    error: string | null;
  } | null;
  queued: number;
  failed: number;
}
export interface Batch {
  id: string;
  batch_id: string;
  state: string;
  received_at: string;
  applied_at: string | null;
  error: string | null;
  added: number;
  duplicates: number;
}
export interface Unmapped {
  external_id: string;
  account_ref: string | null;
  order_ref: string | null;
  payment_ref: string | null;
}
export interface Billing {
  ever_paid_orders: number;
  retained_orders: number;
  first_payment_status: string;
  history_issues: string[];
  subscriptions: {
    source: string;
    subscription_ref: string;
    product_ref: string;
    status: string;
    recurring_amount_minor: string;
    currency: string;
    interval_count: number;
    interval_unit: string;
  }[];
  total_orders: number;
  page: number;
  orders: {
    order_ref: string;
    order_status: string | null;
    retained_purchase: boolean | null;
    amounts: {
      currency: string;
      paid_minor: string;
      refunded_minor: string;
      net_minor: string;
    }[];
  }[];
}
export const kindLabels: Record<string, string> = {
  billing: "Биллинг",
  crm: "CRM",
  usage: "Использование",
  combined: "Несколько типов",
};
export const batchLabels: Record<string, string> = {
  queued: "В очереди",
  applied: "Обработан",
  failed: "Ошибка",
  superseded: "Исправлен другим пакетом",
};
export const historyLabels: Record<string, string> = {
  paid_before: "Есть подтверждённая оплата",
  unknown: "Платёжная история требует проверки",
  no_prior_payment: "Предыдущих оплат не найдено",
};
export function stateLabel(source: Source) {
  if (source.scan?.state === "failed") return "Ошибка чтения MCP";
  if (source.scan && ["reading", "queued"].includes(source.scan.state))
    return "Чтение MCP";
  if (source.failed) return "Ошибка импорта";
  if (source.queued) return "Обработка";
  if (source.stale) return "Данные устарели";
  if (source.cursor) return "Загрузка истории";
  if (!source.history_complete_at) return "Ожидает истории";
  return "История загружена";
}
