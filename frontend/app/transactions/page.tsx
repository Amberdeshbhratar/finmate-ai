"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Plus, Trash2, Upload, X } from "lucide-react";
import { KIND_LABEL, TxnRow } from "@/components/TxnRow";
import { Button, Card, ErrorBox, PageHeader, Skeleton, inputCls } from "@/components/ui";
import { api, type CashflowRow, type Txn, type TxnKind } from "@/lib/api";
import { monthLabel } from "@/lib/format";
import { useApi, useUser } from "@/lib/user";

const KINDS = Object.keys(KIND_LABEL) as TxnKind[];
const CATEGORIES = ["Food & Dining", "Groceries", "Rent", "Bills", "Transport", "Shopping",
  "Subscriptions", "Health", "Entertainment", "Salary", "Investments", "Transfer", "Other"];

export default function TransactionsPage() {
  const { token } = useUser();
  const [month, setMonth] = useState("");
  const [kind, setKind] = useState("");
  const [adding, setAdding] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const cash = useApi<CashflowRow[]>("/api/analytics/cashflow?months=12");
  const qs = new URLSearchParams({ limit: "500", ...(month && { month }), ...(kind && { kind }) });
  const txns = useApi<Txn[]>(`/api/transactions?${qs}`);
  const months = (cash.data ?? []).filter((r) => r.transaction_count > 0).map((r) => r.month).reverse();

  async function remove(t: Txn) {
    if (!confirm(`Delete "${t.description}"?`)) return;
    try {
      await api(`/api/transactions/${t.id}`, token, { method: "DELETE" });
      txns.reload(); cash.reload();
    } catch (e) { setActionError((e as Error).message); }
  }

  // Group by month for scannability.
  const groups = new Map<string, Txn[]>();
  for (const t of txns.data ?? []) {
    const m = t.on.slice(0, 7);
    groups.set(m, [...(groups.get(m) ?? []), t]);
  }

  return (
    <>
      <PageHeader
        title="Transactions"
        subtitle="SIPs count as investments and transfers between your own accounts are ignored, so nothing is double-counted."
        action={
          <div className="flex gap-2">
            <Link href="/transactions/import"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3.5 py-2 text-sm font-medium hover:bg-surface-2">
              <Upload className="h-4 w-4" aria-hidden />Import CSV
            </Link>
            <Button onClick={() => setAdding((a) => !a)}>{adding ? <X className="h-4 w-4" aria-hidden /> : <Plus className="h-4 w-4" aria-hidden />}{adding ? "Close" : "Add transaction"}</Button>
          </div>
        }
      />

      {adding && <AddForm onSaved={() => { setAdding(false); txns.reload(); cash.reload(); }} />}
      {actionError && <div className="mb-4"><ErrorBox message={actionError} /></div>}

      <div className="mb-4 flex flex-wrap gap-3">
        <select aria-label="Filter by month" value={month} onChange={(e) => setMonth(e.target.value)} className={`${inputCls} sm:w-56`}>
          <option value="">All months</option>
          {months.map((m) => <option key={m} value={m}>{monthLabel(m, true)}</option>)}
        </select>
        <select aria-label="Filter by type" value={kind} onChange={(e) => setKind(e.target.value)} className={`${inputCls} sm:w-44`}>
          <option value="">All types</option>
          {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
        </select>
        {txns.data && <span className="self-center text-sm text-muted">{txns.data.length} transactions</span>}
      </div>

      {txns.error ? <ErrorBox message={txns.error} onRetry={txns.reload} /> : !txns.data ? <Skeleton className="h-96" /> : (
        txns.data.length === 0 ? (
          <Card><p className="py-10 text-center text-sm text-muted">No transactions match these filters.</p></Card>
        ) : (
          <div className="space-y-5">
            {[...groups].map(([m, list]) => (
              <Card key={m} title={monthLabel(m, true)}>
                <ul className="-my-2 divide-y divide-line">
                  {list.map((t) => (
                    <TxnRow key={t.id} t={t} action={
                      <button onClick={() => remove(t)} aria-label={`Delete ${t.description}`}
                              className="rounded-md p-1.5 text-muted transition hover:bg-surface-2 hover:text-expense">
                        <Trash2 className="h-4 w-4" aria-hidden />
                      </button>
                    } />
                  ))}
                </ul>
              </Card>
            ))}
          </div>
        )
      )}
    </>
  );
}

function AddForm({ onSaved }: { onSaved: () => void }) {
  const { token } = useUser();
  const [form, setForm] = useState({
    on: new Date().toISOString().slice(0, 10), description: "", category: "Food & Dining",
    kind: "expense" as TxnKind, amount: "",
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setSaving(true); setError(null);
    try {
      await api("/api/transactions", token, { method: "POST", body: JSON.stringify(form) });
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card className="mb-5">
      <form onSubmit={submit} className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
        <label className="text-xs font-medium text-muted lg:col-span-2">Description
          <input required maxLength={200} value={form.description} onChange={set("description")} className={`${inputCls} mt-1`} placeholder="e.g. Grocery store" />
        </label>
        <label className="text-xs font-medium text-muted">Date
          <input required type="date" value={form.on} onChange={set("on")} className={`${inputCls} mt-1`} />
        </label>
        <label className="text-xs font-medium text-muted">Type
          <select value={form.kind} onChange={set("kind")} className={`${inputCls} mt-1`}>
            {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </select>
        </label>
        <label className="text-xs font-medium text-muted">Category
          <select value={form.category} onChange={set("category")} className={`${inputCls} mt-1`}>
            {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
          </select>
        </label>
        <label className="text-xs font-medium text-muted">Amount (₹)
          <input required type="number" inputMode="decimal" min="0.01" step="0.01" value={form.amount} onChange={set("amount")} className={`${inputCls} mt-1`} placeholder="2500" />
        </label>
        <div className="flex items-center gap-3 sm:col-span-2 lg:col-span-6">
          <Button type="submit" disabled={saving}>{saving ? "Saving…" : "Save transaction"}</Button>
          {error && <span className="text-sm text-expense">{error}</span>}
        </div>
      </form>
    </Card>
  );
}
