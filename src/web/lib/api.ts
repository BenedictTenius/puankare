import "server-only";
import { cache } from "react";
import { workspaceCredential } from "./demo-workspace";

export interface Workspace {
  tenant_id: string;
  tenant_name: string;
  timezone: string;
  operator_name: string;
}
export interface DirectorySummary {
  accounts: number;
  with_primary_contact: number;
  events: number;
  segments: string[];
}
export interface AccountRow {
  id: string;
  name: string;
  segment: string | null;
  primary_contact_name: string | null;
  last_event_at: string | null;
}
export interface AccountPage {
  items: AccountRow[];
  total: number;
  page: number;
  page_size: number;
}
export interface AccountDetail {
  id: string;
  name: string;
  segment: string | null;
  created_at: string;
  contacts: {
    id: string;
    name: string;
    position: string | null;
    email: string | null;
    phone: string | null;
    is_primary: boolean;
  }[];
  references: { source: string; external_id: string }[];
}
export interface EventItem {
  import_batch_id: string | null;
  available_at: string;
  id: string;
  account_id: string | null;
  account_ref: string | null;
  account_name: string | null;
  source: string;
  external_id: string;
  event_type: string;
  category: string;
  schema_version: number;
  title: string;
  description: string;
  occurred_at: string;
  received_at: string;
  payload: Record<string, unknown>;
}
export interface EventPage {
  items: EventItem[];
  next_cursor: string | null;
}
export interface ActivityWeek {
  days: { day: string; count: number }[];
  total: number;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly requestId: string | null,
    message?: string,
  ) {
    super(
      message ?? `Ошибка API ${status} (${requestId ?? "без идентификатора"})`,
    );
  }
}

// The browser has no access to the bearer token. Only this server module talks
// to the internal API. The local demo opens as the operator selected at startup.
async function request<T>(
  path: string,
  params: Record<string, string>,
  body?: unknown,
): Promise<T> {
  const url = new URL(`/api/v1${path}`, process.env.REGISTR_API_URL);
  for (const [key, value] of Object.entries(params))
    if (value) url.searchParams.set(key, value);
  const response = await fetch(url, {
    method: body === undefined ? "GET" : "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${await workspaceCredential()}`,
    },
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) {
    const failure = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      response.headers.get("x-request-id"),
      failure?.error?.message,
    );
  }
  return response.json();
}

export function get<T>(path: string, params: Record<string, string> = {}) {
  return request<T>(path, params);
}
export function post<T>(path: string, body: unknown) {
  return request<T>(path, {}, body);
}

export const workspace = cache(() => get<Workspace>("/workspace"));
