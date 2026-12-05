import type { Decision, Run, Track } from "./finance";
export const campaignStates = {
  previewing: "Расчёт аудитории",
  ready: "Предпросмотр готов",
  running: "Запущена",
  finished: "Завершена",
};
export const stages = {
  pending: "В расчёте",
  eligible: "Готовы к предложению",
  control: "Контрольная группа",
  skipped: "Пропущены",
  fixed: "Предложения зафиксированы",
};
export const deliveryStates = {
  awaiting_confirmation: "Ожидает подтверждения",
  queued: "В очереди",
  sending: "Идёт отправка",
  retry: "Ожидает повтора",
  uncertain: "Требуется сверка",
  accepted: "Принято провайдером",
  failed: "Ошибка отправки",
  suppressed: "Отправка остановлена",
};
export const eventLabels: Record<string, string> = {
  accepted: "Принято провайдером",
  delivered: "Доставлено",
  clicked: "Переход",
  bounced: "Недоставка",
  expensive: "Дорого",
  other_reply:"Ответ клиента",
  not_accepted:"Провайдер подтвердил отсутствие отправки",
  pause: "Напишите через месяц",
  unsubscribe: "Отказ всего аккаунта",
};
export const channels = { email: "Email", sms: "SMS" };
export interface Campaign {
  id: string;
  name: string;
  state: keyof typeof campaignStates;
  starts_at: string;
  ends_at: string;
  cut_at: string;
  launched_at: string | null;
  counts: Partial<Record<keyof typeof stages, number>>;
  config: {
    track: Track;
    channel: keyof typeof channels;
    control_bps: number;
    budget_id: string;
    transport: string;
    priority: number;
    cadence: string;
    review_all: boolean;
    segment: string | null;
    account_ids: string[];
  };
}
export interface Member {
  account_id: string;
  account_name: string;
  stage: keyof typeof stages;
  reason: string | null;
  preview: Decision | null;
  example: string | null;
  offer_id: string | null;
}
export interface Offer {
  offer_id: string;
  campaign_id: string;
  campaign_name: string;
  account_id: string;
  account_name: string;
  channel: keyof typeof channels;
  transport: string;
  state: keyof typeof deliveryStates;
  offer_state: NonNullable<Run["offer_state"]>;
  reason: string | null;
  accepted_at: string | null;
  delivered_at: string | null;
  clicked_at: string | null;
  bounced_at: string | null;
  due_at: string;
}
export interface OfferDetail extends Offer {
  subject: string;
  body: string;
  link: string;
  copy_source: string;
  run: Run;
  provider_ref: string | null;
  attempts: {
    number: number;
    state: string;
    started_at: string;
    ended_at: string | null;
    detail: string | null;
  }[];
  events: {
    external_id: string;
    source: string;
    kind: string;
    occurred_at: string;
    resume_at: string | null;
  }[];
}
export type Page<T> = { items: T[]; total: number };
export function outcome(o: Offer) {
  return o.offer_state === "paid"
    ? "Оплачено"
    : o.bounced_at
      ? "Недоставка"
      : o.clicked_at
        ? "Переход"
        : o.delivered_at
          ? "Доставлено"
          : deliveryStates[o.state];
}
