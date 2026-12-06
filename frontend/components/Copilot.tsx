"use client";

import clsx from "clsx";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  ArrowUp, CheckCircle2, Copy, History, Loader2, MessageSquarePlus, Paperclip, RotateCcw, Search, ShieldAlert, ShieldCheck,
  PieChart as PieIcon, Plus, Sparkles, Target, ThumbsDown, ThumbsUp, Trash2, XCircle,
} from "lucide-react";
import { FlowCard } from "@/components/assistant/FlowCard";
import { ImportCard } from "@/components/assistant/ImportCard";
import { RichText } from "@/components/RichText";
import { Badge, Button, inputCls } from "@/components/ui";
import { api, MAX_IMPORT_BYTES, streamChat, type FlowValue, type FlowView, type ImportPreview, type StreamEvent } from "@/lib/api";
import { QUICK_ACTIONS, SECTION_SUGGESTIONS } from "@/lib/suggestions";
import { useUser } from "@/lib/user";

interface Step { kind: "intent" | "tool"; label: string; status: "running" | "success" | "error"; name?: string }
interface Msg {
  id: string;
  role: "user" | "assistant";
  text: string;
  steps?: Step[];
  grounded?: boolean | null;
  mode?: "llm" | "offline";
  pending?: boolean;
  error?: string;
  ui?: FlowView;
  upload?: ImportPreview;
}
interface Chat { id: string; title: string; updated: number }

const INTENT_LABEL: Record<string, string> = {
  add_transaction: "Add a transaction", create_goal: "Financial goal", purchase: "Trip or purchase plan", investments: "Portfolio analysis",
  sip: "SIP scenarios", budget: "Budget planning", expenses: "Expense analysis", health: "Financial health", plan: "Plan summary", loan: "Loan and EMI", report: "Financial report",
  expense: "Expense analysis", goal_planning: "Goal planning", general: "Finance education",
  advice_request: "Investment-advice guardrail", unsupported: "Not supported yet",
};
const TOOL_LABEL: Record<string, string> = {
  ...Object.fromEntries(Object.keys(INTENT_LABEL).map((k) => [k, "Calculated from your inputs and records"])),
  get_monthly_summary: "Read monthly summary", compare_months: "Compared months",
  top_spending_categories: "Ranked spending categories", get_category_spending: "Totalled category spending",
  list_recurring_expenses: "Found recurring expenses", get_financial_snapshot: "Read net worth snapshot",
  list_goals: "Read saved goals", plan_goal_scenario: "Ran goal projection",
};
const newId = () => Math.random().toString(36).slice(2, 10);
const convKey = (token: string) => `finmate.conversation.${token}`;
const listKey = (token: string) => `finmate.chats.${token}`;

function readChats(token: string): Chat[] {
  try { return JSON.parse(localStorage.getItem(listKey(token)) ?? "[]"); } catch { return []; }
}
function writeChats(token: string, chats: Chat[]) {
  try { localStorage.setItem(listKey(token), JSON.stringify(chats.slice(0, 50))); } catch { /* ignore */ }
}

export function Copilot() {
  const { token, userId, name } = useUser();
  const router = useRouter();
  const params = useSearchParams();
  const [conversation, setConversation] = useState<string | null>(null);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const autoSent = useRef(false);
  const scroller = useRef<HTMLDivElement>(null);
  const abort = useRef<AbortController | null>(null);
  const [chats, setChats] = useState<Chat[]>([]);
  const [search, setSearch] = useState("");
  const [showList, setShowList] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const selections = useRef(new Map<string, { values: Record<string, FlowValue>; saved: boolean }>());
  const messagesRef = useRef<Msg[]>([]);
  messagesRef.current = messages;
  const remember = useCallback((id: string, values: Record<string, FlowValue>, saved: boolean) => {
    selections.current.set(id, { values, saved });
  }, []);

  // Restore this user's conversation (server-side checkpoint) on load / user switch.
  useEffect(() => {
    abort.current?.abort();
    let id = "default";
    try { id = localStorage.getItem(convKey(userId)) ?? newId(); localStorage.setItem(convKey(userId), id); } catch { /* ignore */ }
    setChats(readChats(userId));
    setConversation(id);
  }, [userId]);

  useEffect(() => {
    if (!conversation) return;
    setLoadError(null);
    setHistoryLoaded(false);
    let alive = true;
    api<{ role: "user" | "assistant"; content: string; ui?: FlowView }[]>(`/api/copilot/history?conversation_id=${conversation}`, token)
      // Keep what is already on screen if the user started typing before history arrived.
      .then((h) => alive && setMessages((cur) => cur.length ? cur : h.map((m) => ({ id: newId(), role: m.role, text: m.content, ui: m.ui }))))
      .catch((e: Error) => alive && setLoadError(e.message))
      .finally(() => alive && setHistoryLoaded(true));
    return () => { alive = false; };
  }, [conversation, token]);

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: "smooth" });
  }, [messages]);

  const patch = (id: string, fn: (m: Msg) => Msg) => setMessages((ms) => ms.map((m) => (m.id === id ? fn(m) : m)));

  const send = useCallback(async (text: string) => {
    const q = text.trim();
    if (!q || busy || !conversation) return;
    const aid = newId();
    // The latest card and what is selected on it now. A saved transaction is finished.
    const last = [...messagesRef.current].reverse().find((m) => m.ui)?.ui;
    const picked = last && selections.current.get(last.request_id);
    const card = last && !(picked?.saved && last.flow === "add_transaction")
      ? { flow: last.flow, values: picked?.values ?? last.values } : undefined;
    setMessages((ms) => [...ms, { id: newId(), role: "user", text: q }, { id: aid, role: "assistant", text: "", steps: [], pending: true }]);
    setInput("");
    setBusy(true);
    const known = readChats(userId);
    const title = known.find((x) => x.id === conversation)?.title ?? (q.length > 48 ? `${q.slice(0, 48)}…` : q);
    const list = [{ id: conversation, title, updated: Date.now() }, ...known.filter((x) => x.id !== conversation)];
    writeChats(userId, list);
    setChats(list);
    const ctrl = new AbortController();
    abort.current = ctrl;

    const onEvent = (e: StreamEvent) => {
      switch (e.type) {
        case "intent":
          patch(aid, (m) => ({ ...m, steps: [...(m.steps ?? []), { kind: "intent", label: INTENT_LABEL[e.intent] ?? e.intent, status: "success" }] }));
          break;
        case "tool_call":
          patch(aid, (m) => ({ ...m, steps: [...(m.steps ?? []), { kind: "tool", name: e.name, label: TOOL_LABEL[e.name] ?? e.name, status: "running" }] }));
          break;
        case "tool_result":
          patch(aid, (m) => {
            const steps = [...(m.steps ?? [])];
            const i = steps.findIndex((s) => s.name === e.name && s.status === "running");
            if (i >= 0) steps[i] = { ...steps[i], status: e.status === "error" ? "error" : "success" };
            return { ...m, steps };
          });
          break;
        case "token":
          patch(aid, (m) => ({ ...m, text: m.text + e.text }));
          break;
        case "answer":
          patch(aid, (m) => ({ ...m, text: e.answer, grounded: e.grounded, mode: e.mode, ui: e.ui, pending: false }));
          break;
        case "error":
          patch(aid, (m) => ({ ...m, error: e.message, pending: false }));
          break;
      }
    };

    try {
      await streamChat(token, { message: q, conversation_id: conversation, card }, onEvent, ctrl.signal);
    } catch (err) {
      patch(aid, (m) => ({ ...m, error: (err as Error).message }));
    } finally {
      patch(aid, (m) => ({ ...m, pending: false }));
      setBusy(false);
    }
  }, [busy, conversation, token, userId]);

  // Questions linked from the dashboard or goals page (?q=...).
  useEffect(() => {
    const q = params.get("q");
    if (q && conversation && historyLoaded && !autoSent.current) {
      autoSent.current = true;
      router.replace("/copilot");
      void send(q);
    }
  }, [params, conversation, historyLoaded, send, router]);

  function openChat(id: string) {
    abort.current?.abort();
    try { localStorage.setItem(convKey(userId), id); } catch { /* ignore */ }
    setShowList(false);
    if (id === conversation) return;
    setMessages([]);
    setConversation(id);
  }
  const newChat = () => openChat(newId());

  function removeChat(id: string) {
    const list = chats.filter((x) => x.id !== id);
    writeChats(userId, list);
    setChats(list);
    if (id === conversation) newChat();
  }

  async function attach(file: File | undefined) {
    if (!file) return;
    const say = (m: Partial<Msg>) => setMessages((ms) => [...ms, { id: newId(), role: "assistant", text: "", ...m }]);
    if (!file.name.toLowerCase().endsWith(".csv")) return say({ error: "Only CSV bank statements can be attached for now." });
    if (file.size > MAX_IMPORT_BYTES) return say({ error: "That file is over 2 MB." });
    setBusy(true);
    try {
      const upload = await api<ImportPreview>("/api/imports", token, {
        method: "POST", body: JSON.stringify({ filename: file.name, content: await file.text() }),
      });
      say({ text: "Review these rows. Nothing is saved until you confirm.", upload });
    } catch (e) {
      say({ error: (e as Error).message });
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void send(input);
  }

  return (
    <div className="flex h-[calc(100dvh-8.6rem)] min-h-[420px] flex-col md:h-[calc(100dvh-4rem)]">
      <div className="mb-2 flex items-center justify-between gap-2 md:mb-4 md:gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-semibold tracking-tight md:text-2xl">
            <Sparkles className="h-5 w-5 text-brand" aria-hidden />AI Copilot
          </h1>
          <p className="mt-1 hidden text-sm text-muted md:block">Your records, your assumptions and projections are labelled separately.</p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setShowList((v) => !v)} aria-expanded={showList} aria-label="History"><History className="h-4 w-4" aria-hidden /><span className="hidden sm:inline">History</span></Button>
          <Button variant="outline" onClick={newChat} disabled={busy} aria-label="New chat"><MessageSquarePlus className="h-4 w-4" aria-hidden /><span className="hidden sm:inline">New chat</span></Button>
        </div>
      </div>

      {showList && (
        <div className="mb-3 rounded-xl border border-line bg-surface p-3">
          <label className="flex items-center gap-2">
            <Search className="h-4 w-4 text-muted" aria-hidden />
            <input className={inputCls} placeholder="Search conversations" aria-label="Search conversations" value={search} onChange={(e) => setSearch(e.target.value)} />
          </label>
          <ul className="mt-2 max-h-48 overflow-y-auto">
            {chats.filter((x) => x.title.toLowerCase().includes(search.toLowerCase())).map((x) => (
              <li key={x.id} className="flex items-center gap-2">
                <button onClick={() => openChat(x.id)} disabled={busy}
                        className={clsx("min-w-0 flex-1 truncate rounded-lg px-2 py-1.5 text-left text-sm hover:bg-surface-2", x.id === conversation && "bg-brand-soft text-brand")}>
                  {x.title} <span className="text-xs text-muted">· {new Date(x.updated).toLocaleDateString("en-IN")}</span>
                </button>
                <Button variant="ghost" className="p-1.5" aria-label={`Remove ${x.title} from list`} onClick={() => removeChat(x.id)}><Trash2 className="h-3.5 w-3.5" aria-hidden /></Button>
              </li>
            ))}
            {chats.length === 0 && <li className="px-2 py-1.5 text-sm text-muted">No conversations yet.</li>}
          </ul>
        </div>
      )}

      <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border border-line bg-surface">
        <div ref={scroller} className="flex-1 space-y-4 overflow-y-auto overflow-x-hidden p-3 md:space-y-5 md:p-6" aria-live="polite">
          {loadError && <p className="rounded-lg bg-warn-soft p-3 text-sm">{loadError}</p>}
          {messages.length === 0 && !loadError && (
            <div className="mx-auto max-w-2xl text-center md:py-4">
              <div className="mx-auto mb-3 h-11 w-11 place-items-center md:grid rounded-xl bg-brand-soft">
                <Sparkles className="h-5 w-5 text-brand" aria-hidden />
              </div>
              <p className="text-lg font-semibold">What would you like to do today?</p>
              <p className="mt-1 text-sm text-muted">Hi {name}, pick one or just type.</p>
              <div className="mt-3 grid grid-cols-2 gap-2 text-left md:mt-5">
                {QUICK_ACTIONS.map(({ label, hint, prompt, icon: Icon }) => (
                  <button key={label} onClick={() => send(prompt)} disabled={busy}
                          className="flex flex-col items-start gap-2 rounded-xl border border-line p-2.5 text-left sm:flex-row sm:items-center sm:gap-3 sm:p-3 transition hover:border-brand hover:bg-brand-soft">
                    <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-brand-soft text-brand"><Icon className="h-4 w-4" aria-hidden /></span>
                    <span><span className="block text-sm font-medium">{label}</span><span className="hidden text-xs text-muted sm:block">{hint}</span></span>
                  </button>
                ))}
              </div>
              <div className="mt-5 flex flex-wrap justify-center gap-2">
                {SECTION_SUGGESTIONS["/copilot"].map((q) => (
                  <button key={q} onClick={() => send(q)} className="rounded-full border border-line px-3 py-1.5 text-xs transition hover:border-brand hover:text-brand">{q}</button>
                ))}
              </div>
            </div>
          )}
          {messages.map((m, i) => m.role === "user" ? (
            <div key={m.id} className="flex justify-end">
              <p className="max-w-[85%] break-words rounded-2xl rounded-br-md bg-brand px-4 py-2.5 text-sm text-on-brand">{m.text}</p>
            </div>
          ) : <AssistantMessage key={m.id} m={m} token={token} busy={busy} remember={remember}
                 onAgain={messages[i - 1]?.role === "user" ? () => send(messages[i - 1].text) : undefined} />)}
        </div>

        <div className="no-scrollbar flex shrink-0 gap-2 overflow-x-auto border-t border-line px-2 pt-2 md:px-3 md:pt-3">
          {([["Add expense", "Add an expense", Plus], ["Add goal", "Create a goal", Target],
             ["Plan summary", "Summarise my plan", PieIcon]] as const).map(([label, prompt, Icon]) => (
            <Button key={label} type="button" variant="outline" className="shrink-0 whitespace-nowrap !rounded-full !px-3 !py-1.5 text-xs" disabled={busy} onClick={() => send(prompt)}>
              <Icon className="h-3.5 w-3.5" aria-hidden />{label}
            </Button>
          ))}
        </div>

        <form onSubmit={submit} className="flex items-end gap-1.5 p-2 md:gap-2 md:p-3">
          <input ref={fileInput} type="file" accept=".csv" className="hidden"
                 onChange={(e) => { void attach(e.target.files?.[0]); e.target.value = ""; }} />
          <Button type="button" variant="ghost" className="h-10 w-9 shrink-0 !p-0 md:w-10" disabled={busy} aria-label="Attach CSV statement"
                  onClick={() => fileInput.current?.click()}><Paperclip className="h-4 w-4" aria-hidden /></Button>
          <label htmlFor="copilot-input" className="sr-only">Ask FinMate</label>
          <textarea
            id="copilot-input"
            rows={1}
            value={input}
            maxLength={2000}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(input); } }}
            placeholder="Ask FinMate…"
            className="max-h-32 min-h-10 min-w-0 flex-1 resize-none rounded-lg bg-surface-2 px-3 py-2.5 text-sm placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-brand/30"
          />
          <Button type="submit" disabled={busy || !input.trim()} aria-label="Send" className="h-10 w-10 shrink-0 !p-0">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : <ArrowUp className="h-4 w-4" aria-hidden />}
          </Button>
        </form>
      </div>
    </div>
  );
}

function AssistantMessage({ m, token, busy, onAgain, remember }: {
  m: Msg; token: string; busy: boolean; onAgain?: () => void;
  remember: (id: string, values: Record<string, FlowValue>, saved: boolean) => void;
}) {
  const requestId = m.ui?.request_id;
  const onValues = useCallback((values: Record<string, FlowValue>, saved: boolean) => {
    if (requestId) remember(requestId, values, saved);
  }, [requestId, remember]);
  const [copied, setCopied] = useState(false);
  const [vote, setVote] = useState<"up" | "down" | null>(null);

  async function copy() {
    // For cards, copy the figures too, not just the one-line summary.
    const details = (m.ui?.blocks ?? []).flatMap((b) =>
      b.type === "stats" ? b.items.map((s) => `${s.label}: ${s.value}`)
        : b.type === "table" ? [b.title, ...b.rows.map((r) => r.join(" | "))]
        : b.type === "insights" ? b.items : b.type === "notice" ? [b.text] : []);
    try { await navigator.clipboard.writeText([m.text, ...details].join("\n")); setCopied(true); } catch { /* clipboard blocked */ }
  }

  return (
    <div className="flex gap-3">
      <div className="mt-0.5 hidden h-7 w-7 shrink-0 place-items-center rounded-lg bg-brand-soft sm:grid">
        <Sparkles className="h-3.5 w-3.5 text-brand" aria-hidden />
      </div>
      <div className={clsx("min-w-0 flex-1", !m.ui && "max-w-[90%]")}>
        {m.steps && m.steps.length > 0 && (
          <ol className="mb-2 space-y-1">
            {m.steps.map((s, i) => (
              <li key={i} className="flex items-center gap-1.5 text-xs text-muted">
                {s.status === "running" ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
                  : s.status === "error" ? <XCircle className="h-3.5 w-3.5 text-expense" aria-hidden />
                  : <CheckCircle2 className={clsx("h-3.5 w-3.5", s.kind === "intent" ? "text-brand" : "text-income")} aria-hidden />}
                {s.kind === "intent" ? <>Understood as <b className="font-medium text-ink">{s.label}</b></> : s.label}
              </li>
            ))}
          </ol>
        )}
        {m.pending && !m.text && (!m.steps || m.steps.length === 0) && (
          <p className="flex items-center gap-2 text-sm text-muted"><Loader2 className="h-4 w-4 animate-spin" aria-hidden />Thinking…</p>
        )}
        {m.text && <div className="text-sm leading-relaxed text-ink"><RichText text={m.text} /></div>}
        {m.ui && <FlowCard key={m.ui.request_id} initial={m.ui} token={token} onValues={onValues} />}
        {m.upload && <ImportCard preview={m.upload} token={token} />}
        {m.error && <p className="mt-2 text-sm text-expense">{m.error}</p>}
        {!m.pending && (m.grounded !== undefined || m.mode) && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {m.grounded === true && <Badge tone="income"><ShieldCheck className="h-3 w-3" aria-hidden />Verified against your records</Badge>}
            {m.grounded === false && <Badge tone="warn"><ShieldAlert className="h-3 w-3" aria-hidden />Not verified</Badge>}
            {m.mode === "offline" && <Badge>Offline mode · no LLM configured</Badge>}
          </div>
        )}
        {!m.pending && m.text && (
          <div className="mt-1 flex flex-wrap items-center gap-1">
            <Button variant="ghost" className="p-1.5" aria-label="Copy response" onClick={copy}><Copy className="h-3.5 w-3.5" aria-hidden />{copied && <span className="text-xs">Copied</span>}</Button>
            {onAgain && <Button variant="ghost" className="p-1.5" aria-label="Ask again" disabled={busy} onClick={onAgain}><RotateCcw className="h-3.5 w-3.5" aria-hidden /></Button>}
            <Button variant="ghost" className={clsx("p-1.5", vote === "up" && "!text-brand")} aria-label="Helpful" aria-pressed={vote === "up"} onClick={() => setVote("up")}><ThumbsUp className="h-3.5 w-3.5" aria-hidden /></Button>
            <Button variant="ghost" className={clsx("p-1.5", vote === "down" && "!text-expense")} aria-label="Not helpful" aria-pressed={vote === "down"} onClick={() => setVote("down")}><ThumbsDown className="h-3.5 w-3.5" aria-hidden /></Button>
          </div>
        )}
      </div>
    </div>
  );
}
