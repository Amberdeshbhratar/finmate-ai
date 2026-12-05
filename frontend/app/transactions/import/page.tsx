"use client";

import clsx from "clsx";
import Link from "next/link";
import { useMemo, useRef, useState, type DragEvent } from "react";
import { AlertTriangle, CheckCircle2, Copy, FileUp, Loader2, ShieldCheck, XCircle } from "lucide-react";
import { KIND_LABEL } from "@/components/TxnRow";
import { Badge, Button, Card, PageHeader, inputCls } from "@/components/ui";
import {
  api, MAX_IMPORT_BYTES, type ImportPreview, type ImportResult, type ImportRow, type ImportStatus, type TxnKind,
} from "@/lib/api";
import { dayLabel, inr } from "@/lib/format";
import { useUser } from "@/lib/user";

const KINDS_FOR = {
  debit: ["expense", "investment", "transfer"] as TxnKind[],
  credit: ["income", "refund", "transfer"] as TxnKind[],
};
const CATEGORY_SUGGESTIONS = ["Food & Dining", "Groceries", "Rent", "Bills", "Transport", "Shopping", "Subscriptions",
  "Health", "Insurance", "Loan EMI", "Cash", "Entertainment", "Salary", "Interest", "Refunds", "Investments", "Transfer", "Other"];

interface Edit { include: boolean; kind: TxnKind | null; category: string }

export default function ImportPage() {
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);

  return (
    <>
      <PageHeader
        title="Import bank statement"
        subtitle={<>Upload a CSV export from your bank. You review every row first: <b className="text-ink">nothing is saved until you approve it</b>.</>}
        action={<Link href="/transactions" className="text-sm font-medium text-brand">← Transactions</Link>}
      />
      {result ? <Done result={result} onAgain={() => { setResult(null); setPreview(null); }} />
        : preview ? <Review preview={preview} onDone={setResult} />
        : <Upload onPreview={setPreview} />}
    </>
  );
}

// ---------------------------------------------------------------------------

function Upload({ onPreview }: { onPreview: (p: ImportPreview) => void }) {
  const { token } = useUser();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  async function send(filename: string, content: string) {
    setBusy(true); setError(null);
    try {
      onPreview(await api<ImportPreview>("/api/imports", token, {
        method: "POST", body: JSON.stringify({ filename, content }),
      }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function handleFile(file: File | undefined) {
    if (!file) return;
    if (!/\.(csv|txt)$/i.test(file.name)) return setError("Please choose a .csv file. Excel users: File → Save As → CSV.");
    if (file.size > MAX_IMPORT_BYTES) return setError("That file is larger than 2 MB. Export a shorter date range.");
    await send(file.name, await file.text());
  }

  async function useSample() {
    const res = await fetch("/sample-statement.csv");
    await send("sample-statement.csv", await res.text());
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    void handleFile(e.dataTransfer.files[0]);
  }

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
      <div className="lg:col-span-2">
        <label
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={clsx(
            "flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed bg-surface px-6 py-14 text-center transition",
            dragging ? "border-brand bg-brand-soft" : "border-line hover:border-brand",
            busy && "pointer-events-none opacity-60",
          )}
        >
          {busy ? <Loader2 className="h-8 w-8 animate-spin text-brand" aria-hidden /> : <FileUp className="h-8 w-8 text-brand" aria-hidden />}
          <span className="mt-3 font-medium">{busy ? "Reading your statement…" : "Drop a CSV here, or click to choose"}</span>
          <span className="mt-1 text-sm text-muted">Up to 2 MB · 5,000 rows</span>
          <input ref={input} type="file" accept=".csv,text/csv" className="sr-only"
                 onChange={(e) => { void handleFile(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
        {error && (
          <p role="alert" className="mt-3 flex items-start gap-2 rounded-lg bg-warn-soft p-3 text-sm">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" aria-hidden />{error}
          </p>
        )}
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <Button variant="outline" onClick={useSample} disabled={busy}>Try the sample statement</Button>
          <a href="/sample-statement.csv" download className="text-brand">Download sample CSV</a>
        </div>
      </div>

      <Card title="What happens">
        <ol className="space-y-3 text-sm text-muted">
          <li><b className="text-ink">1. Read.</b> We find the header row (Date, Narration, Withdrawal/Deposit or Amount) even if your bank adds account details above it.</li>
          <li><b className="text-ink">2. Categorise.</b> Each row gets a type and category. SIPs become investments and transfers to your own accounts are kept out of spending.</li>
          <li><b className="text-ink">3. Check duplicates.</b> Rows that match transactions you already have are flagged and left unticked.</li>
          <li><b className="text-ink">4. You approve.</b> Edit anything, untick what you don&apos;t want, then import.</li>
        </ol>
        <p className="mt-4 flex gap-2 rounded-lg bg-surface-2 p-3 text-xs text-muted">
          <ShieldCheck className="h-4 w-4 shrink-0 text-brand" aria-hidden />
          FinMate never asks for bank passwords or UPI PINs. Statements are parsed as plain data.
        </p>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------------------

const STATUS_BADGE: Record<ImportStatus, { label: string; tone: "neutral" | "warn" | "expense" | "income" }> = {
  ok: { label: "New", tone: "income" },
  duplicate: { label: "Duplicate", tone: "expense" },
  possible_duplicate: { label: "Possible duplicate", tone: "warn" },
  error: { label: "Can't import", tone: "expense" },
};

function Review({ preview, onDone }: { preview: ImportPreview; onDone: (r: ImportResult) => void }) {
  const { token } = useUser();
  const [edits, setEdits] = useState<Record<number, Edit>>(() =>
    Object.fromEntries(preview.rows.map((r) => [r.row_id, { include: r.selected, kind: r.kind, category: r.category ?? "" }])));
  const [filter, setFilter] = useState<"all" | "attention">(
    preview.rows.some((r) => r.status !== "ok") ? "attention" : "all");
  const [busy, setBusy] = useState<"commit" | "cancel" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const importable = preview.rows.filter((r) => r.status !== "error");
  const selected = importable.filter((r) => edits[r.row_id].include);
  const totals = useMemo(() => selected.reduce(
    (acc, r) => (r.direction === "credit" ? { ...acc, in: acc.in + Number(r.amount) } : { ...acc, out: acc.out + Number(r.amount) }),
    { in: 0, out: 0 }), [selected]);
  const shown = filter === "all" ? preview.rows : preview.rows.filter((r) => r.status !== "ok" || r.messages.length > 0);
  const c = preview.meta.counts;

  const set = (id: number, patch: Partial<Edit>) => setEdits((e) => ({ ...e, [id]: { ...e[id], ...patch } }));
  const setAll = (include: boolean) => setEdits((e) => {
    const next = { ...e };
    for (const r of importable) next[r.row_id] = { ...next[r.row_id], include };
    return next;
  });

  async function finish(action: "commit" | "cancel") {
    setBusy(action); setError(null);
    try {
      const body = action === "commit"
        ? JSON.stringify({ rows: importable.map((r) => ({ row_id: r.row_id, ...edits[r.row_id], category: edits[r.row_id].category || null })) })
        : undefined;
      onDone(await api<ImportResult>(`/api/imports/${preview.import_id}/${action}`, token, { method: "POST", body }));
    } catch (e) {
      setError((e as Error).message);
      setBusy(null);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="mr-1 font-medium">{preview.filename}</span>
        <Badge tone="income">{c.ok} new</Badge>
        {c.duplicate > 0 && <Badge tone="expense">{c.duplicate} duplicate</Badge>}
        {c.possible_duplicate > 0 && <Badge tone="warn">{c.possible_duplicate} to check</Badge>}
        {c.error > 0 && <Badge tone="expense">{c.error} can&apos;t import</Badge>}
        {preview.meta.skipped_lines > 0 && <span className="text-xs text-muted">· {preview.meta.skipped_lines} summary line(s) ignored</span>}
      </div>

      <Card className="p-0">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
          <div role="tablist" className="flex gap-1">
            {(["attention", "all"] as const).map((f) => (
              <button key={f} role="tab" aria-selected={filter === f} onClick={() => setFilter(f)}
                      className={clsx("rounded-lg px-3 py-1.5 text-sm font-medium",
                        filter === f ? "bg-brand-soft text-brand" : "text-muted hover:text-ink")}>
                {f === "all" ? `All rows (${preview.rows.length})` : `Needs a look (${preview.rows.filter((r) => r.status !== "ok" || r.messages.length).length})`}
              </button>
            ))}
          </div>
          <div className="flex gap-2 text-xs">
            <button className="text-brand" onClick={() => setAll(true)}>Select all</button>
            <span className="text-muted">·</span>
            <button className="text-brand" onClick={() => setAll(false)}>Select none</button>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-sm">
            <thead className="text-left text-xs text-muted">
              <tr className="border-b border-line">
                <th className="w-10 px-4 py-2 font-medium"><span className="sr-only">Import</span></th>
                <th className="px-2 py-2 font-medium">Date</th>
                <th className="px-2 py-2 font-medium">Description</th>
                <th className="px-2 py-2 font-medium">Type</th>
                <th className="px-2 py-2 font-medium">Category</th>
                <th className="px-4 py-2 text-right font-medium">Amount</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {shown.length === 0 && (
                <tr><td colSpan={6} className="px-4 py-8 text-center text-muted">Nothing needs a look. Every row is new and clean.</td></tr>
              )}
              {shown.map((r) => <ReviewRow key={r.row_id} r={r} edit={edits[r.row_id]} onChange={(p) => set(r.row_id, p)} />)}
            </tbody>
          </table>
        </div>
      </Card>

      <datalist id="import-categories">{CATEGORY_SUGGESTIONS.map((c) => <option key={c} value={c} />)}</datalist>

      <div className="sticky bottom-0 -mx-4 flex flex-wrap items-center gap-3 border-t border-line bg-bg/95 px-4 py-3 backdrop-blur md:mx-0 md:rounded-xl md:border">
        <div className="flex-1 text-sm">
          <b>{selected.length}</b> of {importable.length} rows selected
          <span className="text-muted"> · in {inr(totals.in)} · out {inr(totals.out)}</span>
        </div>
        {error && <span className="text-sm text-expense">{error}</span>}
        <Button variant="ghost" onClick={() => finish("cancel")} disabled={!!busy}>
          {busy === "cancel" && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}Discard
        </Button>
        <Button onClick={() => finish("commit")} disabled={!!busy || selected.length === 0}>
          {busy === "commit" && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}
          Import {selected.length} transaction{selected.length === 1 ? "" : "s"}
        </Button>
      </div>
    </div>
  );
}

function ReviewRow({ r, edit, onChange }: { r: ImportRow; edit: Edit; onChange: (p: Partial<Edit>) => void }) {
  const error = r.status === "error";
  const badge = STATUS_BADGE[r.status];
  return (
    <tr className={clsx("align-top", error && "bg-surface-2/60", !edit.include && !error && "opacity-60")}>
      <td className="px-4 py-3">
        <input type="checkbox" checked={edit.include} disabled={error} onChange={(e) => onChange({ include: e.target.checked })}
               aria-label={`Import ${r.description}`} className="h-4 w-4 accent-[var(--brand)]" />
      </td>
      <td className="whitespace-nowrap px-2 py-3 text-muted">{r.on ? dayLabel(r.on) : `Line ${r.line}`}</td>
      <td className="max-w-[280px] px-2 py-3">
        <div className="truncate font-medium" title={r.description}>{r.description}</div>
        <div className="mt-1 flex flex-wrap items-center gap-1.5">
          {r.status !== "ok" && <Badge tone={badge.tone}>{r.status === "duplicate" ? <Copy className="h-3 w-3" aria-hidden /> : error ? <XCircle className="h-3 w-3" aria-hidden /> : <AlertTriangle className="h-3 w-3" aria-hidden />}{badge.label}</Badge>}
        </div>
        {r.messages.map((m) => <p key={m} className="mt-1 text-xs text-muted">{m}</p>)}
      </td>
      <td className="px-2 py-3">
        {r.direction && edit.kind ? (
          <select value={edit.kind} onChange={(e) => onChange({ kind: e.target.value as TxnKind })}
                  aria-label={`Type for ${r.description}`} className={`${inputCls} py-1.5`} disabled={error}>
            {KINDS_FOR[r.direction].map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </select>
        ) : <span className="text-muted">—</span>}
      </td>
      <td className="px-2 py-3">
        {!error ? (
          <input list="import-categories" value={edit.category} maxLength={50}
                 onChange={(e) => onChange({ category: e.target.value })}
                 aria-label={`Category for ${r.description}`} className={`${inputCls} py-1.5`} />
        ) : <span className="text-muted">—</span>}
      </td>
      <td className={clsx("tabular whitespace-nowrap px-4 py-3 text-right font-medium",
        r.direction === "credit" ? "text-income" : "text-ink")}>
        {r.amount ? `${r.direction === "credit" ? "+" : "−"}${inr(r.amount)}` : "—"}
      </td>
    </tr>
  );
}

// ---------------------------------------------------------------------------

function Done({ result, onAgain }: { result: ImportResult; onAgain: () => void }) {
  const imported = result.status === "imported";
  return (
    <Card className="mx-auto max-w-lg text-center">
      <div className="py-6">
        {imported
          ? <CheckCircle2 className="mx-auto h-10 w-10 text-income" aria-hidden />
          : <XCircle className="mx-auto h-10 w-10 text-muted" aria-hidden />}
        <h2 className="mt-3 text-lg font-semibold">
          {imported ? `Imported ${result.imported} transaction${result.imported === 1 ? "" : "s"}` : "Import discarded"}
        </h2>
        <p className="mt-1 text-sm text-muted">
          {imported ? `${result.skipped ?? 0} row(s) were left out.` : "Nothing was saved."}
        </p>
        {result.problems && result.problems.length > 0 && (
          <ul className="mt-4 space-y-1 rounded-lg bg-warn-soft p-3 text-left text-sm">
            {result.problems.map((p) => <li key={p}>{p}</li>)}
          </ul>
        )}
        <div className="mt-6 flex justify-center gap-3">
          <Button variant="outline" onClick={onAgain}>Import another</Button>
          <Link href="/transactions" className="inline-flex items-center rounded-lg bg-brand px-3.5 py-2 text-sm font-medium text-on-brand">
            View transactions
          </Link>
        </div>
      </div>
    </Card>
  );
}
