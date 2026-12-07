// Typed client for the FinMate FastAPI backend.
// Money arrives as decimal strings; the UI only formats it, never computes with it.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Money = string;
export type TxnKind = "income" | "expense" | "investment" | "transfer" | "refund";

export interface Summary {
  income: Money;
  expenses: Money;
  invested: Money;
  savings: Money;
  savings_rate: string | null;
  by_category: Record<string, Money>;
}

export interface Txn {
  id: number;
  on: string;
  description: string;
  category: string;
  kind: TxnKind;
  amount: Money;
}

export interface Goal {
  id: string;
  name: string;
  current_cost: Money;
  years: number;
  monthly_investment: Money;
  current_savings: Money;
  annual_return: string;
  annual_inflation: string;
}

export interface Plan {
  future_cost: Money;
  sip_corpus: Money;
  savings_corpus: Money;
  projected_corpus: Money;
  funding_gap: Money;
  surplus: Money;
  required_monthly_sip: Money;
  on_track: boolean;
  disclaimer: string;
}

export interface ProjectionRow { year: number; projected_corpus: Money; target_cost: Money }
export interface Scenario extends Plan { projection: ProjectionRow[] }

export interface Dashboard {
  profile: { user_id: string; display_name: string };
  month: string;
  summary: Summary;
  transaction_count: number;
  net_worth: Money;
  investment_value: Money;
  recent_transactions: Txn[];
  goals: { goal: Goal; plan: Plan }[];
  insights: string[];
}

export interface CashflowRow {
  month: string;
  income: Money;
  expenses: Money;
  invested: Money;
  savings: Money;
  transaction_count: number;
}

export interface ChatResult {
  answer: string;
  intent: string | null;
  tools_used: string[];
  grounded: boolean | null;
  mode: "llm" | "offline";
  conversation_id: string;
}

export type FlowValue = string | number | string[] | null;

export interface FlowField {
  name: string;
  label: string;
  type: "radio" | "checkbox" | "select" | "slider" | "date" | "currency" | "text";
  required: boolean;
  options?: { value: string; label: string }[];
  min?: number | string;
  max?: number | string;
  step?: number;
  help?: string | null;
  placeholder?: string;
  money?: boolean;
  assumption?: boolean;
}

export type Block =
  | { type: "stats"; items: { label: string; value: string; basis: "actual" | "assumption" | "projection" | "measured"; tone?: string | null; note?: string | null }[] }
  | { type: "table"; title: string; columns: string[]; rows: string[][] }
  | { type: "chart"; title: string; kind: "line" | "bar" | "donut"; unit?: "number"; data: Record<string, string | number>[]; series: string[] }
  | { type: "progress"; title: string; items: { label: string; pct: number; note: string }[] }
  | { type: "insights"; title: string; items: string[] }
  | { type: "notice"; tone: "info" | "warn" | "good"; text: string };

export interface FlowView {
  flow: string;
  request_id: string;
  title: string;
  summary: string;
  ready: boolean;
  values: Record<string, FlowValue>;
  fields: FlowField[];
  blocks: Block[];
  explain: string[];
  confirm: { label: string } | null;
}

export type StreamEvent =
  | { type: "intent"; intent: string }
  | { type: "tool_call"; name: string; args: Record<string, unknown> }
  | { type: "tool_result"; name: string; status: string }
  | { type: "token"; text: string }
  | ({ type: "answer"; ui?: FlowView } & ChatResult)
  | { type: "error"; message: string }
  | { type: "done" };

export type ImportStatus = "ok" | "duplicate" | "possible_duplicate" | "error";

export interface ImportRow {
  row_id: number;
  line: number;
  on: string | null;
  description: string;
  amount: Money | null;
  direction: "debit" | "credit" | null;
  kind: TxnKind | null;
  category: string | null;
  status: ImportStatus;
  messages: string[];
  selected: boolean;
  duplicate_of: number | null;
}

export interface ImportPreview {
  import_id: string;
  status: "pending_review";
  filename: string;
  rows: ImportRow[];
  meta: { columns: Record<string, string>; header_line: number; skipped_lines: number; counts: Record<ImportStatus, number> };
}

export interface ImportResult {
  import_id: string;
  status: "imported" | "cancelled";
  imported: number;
  skipped?: number;
  problems?: string[];
}

export const MAX_IMPORT_BYTES = 2_000_000;

/** Fired when the server rejects the session, so the app can show the login page. */
export const SIGNED_OUT_EVENT = "finmate:signed-out";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, token: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}`, ...init.headers },
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;   // caller cancelled; not a connectivity problem
    throw new ApiError(0, `Can't reach the FinMate API at ${API_URL}. Is the backend running?`);
  }
  if (res.status === 401 && token) window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : body.detail?.[0]?.msg ?? detail;
    } catch { /* not JSON */ }
    throw new ApiError(res.status, detail);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

/** POST /api/copilot/stream and hand each server-sent event to `onEvent`. */
export async function streamChat(
  token: string,
  body: { message: string; conversation_id: string; card?: { flow: string; values: Record<string, FlowValue> } },
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/copilot/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify(body),
      signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") return;
    throw new ApiError(0, `Can't reach the FinMate API at ${API_URL}. Is the backend running?`);
  }
  if (res.status === 401) window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
  if (!res.ok || !res.body) throw new ApiError(res.status, `Copilot request failed (${res.status})`);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) onEvent({ type: event, ...JSON.parse(data) } as StreamEvent);
    }
  }
}
