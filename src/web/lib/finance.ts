import type { Evidence, Page } from "./knowledge";
export interface Product {
  key: string;
  name: string;
  price_minor: string;
  variable_cost_minor: string;
  interval_months: number;
  repeat_after_days: number | null;
}
export type Track = "A" | "B" | "C";
export type Intent =
  | "addon"
  | "replace"
  | "seats"
  | "repeat"
  | "reactivate"
  | "first";
export interface Rule {
  key: string;
  track: Track;
  intent: Intent;
  product_ref: string;
  base_product_ref: string | null;
  feature_refs: string[];
  units: number;
  discount_bps: number[];
  discount_periods: number;
}
export interface Policy {
  version: string;
  currency: string;
  min_margin_bps: number;
  max_discount_bps: number;
  approval_above_bps: number;
  approval_intents: Intent[];
  selection_mode: "model" | "policy";
  offer_ttl_days: number;
  cooldown_days: number;
  repeat_grace_days: number;
  repeat_window_days: number | null;
  segment_repeat_days: Record<string, number>;
  series_window_minutes: number;
  track_order: Track[];
  products: Product[];
  rules: Rule[];
}
export interface Edition {
  id: string;
  published_at: string;
  effective_from: string;
  policy: Policy;
}
export interface Budget {
  id: string;
  name: string;
  currency: string;
  limit_minor: string;
  reserved_minor: string;
  spent_minor: string;
  available_minor: string;
}
export interface Expansion {
  baseline_mrr_minor: string;
  displaced_mrr_minor: string;
  initial_contract_mrr_minor: string;
  ongoing_contract_mrr_minor: string;
  initial_increment_mrr_minor: string;
  ongoing_increment_mrr_minor: string;
  ongoing_run_rate_arr_minor: string;
  first_year_increment_minor: string;
}
export interface Quote {
  product_ref: string;
  product_name: string;
  intent: Intent;
  rule: string;
  quantity: number;
  currency: string;
  public_price_minor: string;
  variable_cost_minor: string;
  price_minor: string;
  margin_minor: string;
  margin_bps: number;
  minimum_margin_bps: number;
  discount_bps: number;
  budget_cost_minor: string;
  requires_approval: boolean;
  interval_months: number;
  discount_periods: number;
  subsequent_price_minor: string | null;
  valid_until: string;
  options: {
    discount_bps: number;
    price_minor: string;
    margin_minor: string;
    allowed: boolean;
    reason: string;
  }[];
  expansion: Expansion | null;
}
export interface Profile {
  feature: string;
  last_meaningful_at: string;
  last_successful_usage_at: string | null;
  active_days: number;
  completed: number;
  interrupted: number;
  failed: number;
  typical_interval_seconds: string | null;
  median_duration_ms: string | null;
  series_count: number;
  longest_series: number;
  rhythm_ratio: string | null;
  event_ids: string[];
}
export type Scenario =
  | "expansion"
  | "second_purchase"
  | "subscription_resumption"
  | "first_payment";
export interface Metric {
  scenario: Scenario;
  offers: number;
  paid: number;
  confirmed_resumptions: number;
}
export interface Decision {
  scenario: Scenario | null;
  selection_source: string;
  advice_id: string | null;
  model_name: string | null;
  target_feature: string | null;
  budget_id: string | null;
  budget_available_minor: string | null;
  prior_contract: [string, string] | null;
  prior_contract_ended_at: string | null;
  account_id: string;
  as_of: string;
  known_at: string;
  policy_version: string | null;
  algorithm_version: string;
  track: Track | null;
  action: "regular" | "discount" | "defer" | "skip";
  reason_codes: string[];
  reasons: string[];
  next_contact_at: string | null;
  expected_second_purchase_at: string | null;
  quote: Quote | null;
  profiles: Profile[];
  event_ids: string[];
  coverage_batch_ids: string[];
  facts: Evidence[];
  rejected_rules: string[];
  orders: {
    order_ref: string;
    ever_paid: boolean;
    retained_purchase: boolean | null;
    amounts: {
      currency: string;
      paid_minor: string;
      refunded_minor: string;
      net_minor: string;
    }[];
  }[];
  subscriptions: {
    subscription_ref: string;
    product_ref: string;
    recurring_amount_minor: string;
    currency: string;
  }[];
  recipient: { channel: string; contact_ref: string | null; consent: boolean };
}
export type OfferState =
  | "awaiting_approval"
  | "needs_review"
  | "ready"
  | "paid"
  | "rejected"
  | "canceled"
  | "expired";
export interface Run {
  offer_state: OfferState | null;
  reservation_minor: string | null;
  reservation_state: string | null;
  payment_event_id: string | null;
  linked_order_ref: string | null;
  resumed_at: string | null;
  settlement_issue: string | null;
  id: string;
  account_id: string;
  state: "queued" | "completed" | "failed";
  created_at: string;
  result: Decision | null;
  error: string | null;
}
export interface RunRow {
  id: string;
  account_name: string;
  account_id: string;
  state: Run["state"];
  action: Decision["action"] | null;
  track: Track | null;
  created_at: string;
}
export interface Observed {
  as_of: string;
  currency: string | null;
  current_mrr_minor: string | null;
  observed_change_mrr_minor: string | null;
  observed_change_arr_minor: string | null;
  reason: string;
}
export const tracks = {
  A: "Расширение договора",
  B: "Возврат клиента",
  C: "Первая оплата",
};
export const actions = {
  regular: "Цена по прайсу",
  discount: "Персональная скидка",
  defer: "Перенести контакт",
  skip: "Пропустить",
};
export const intents = {
  addon: "Дополнение",
  replace: "Замена тарифа",
  seats: "Дополнительные места",
  repeat: "Повторная покупка",
  reactivate: "Возобновление подписки",
  first: "Первая покупка",
};
export const jobStates = {
  queued: "В очереди",
  completed: "Готово",
  failed: "Ошибка",
};
export const percent = (bps: number) =>
  new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(
    bps / 100,
  ) + " %";

export const scenarios: Record<Scenario, string> = {
  expansion: "Расширение договора",
  second_purchase: "Вторая покупка",
  subscription_resumption: "Возобновление подписки",
  first_payment: "Первая оплата",
};
export const offerStates: Record<OfferState, string> = {
  awaiting_approval: "Ожидает подтверждения",
  needs_review: "Основание требует пересмотра",
  ready: "Подтверждено",
  paid: "Оплачено",
  rejected: "Отклонено",
  canceled: "Отменено",
  expired: "Срок истёк",
};

export interface Advice {
  status: string;
  model: string | null;
  input_digest: string;
  context: Record<string, unknown>;
  choice: Record<string, unknown> | null;
}
