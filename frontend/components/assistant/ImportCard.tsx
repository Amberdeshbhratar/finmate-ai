"use client";

import { useState } from "react";
import { Button } from "@/components/ui";
import { api, type ImportPreview, type ImportResult } from "@/lib/api";
import { inr } from "@/lib/format";

/** An attached CSV statement, reviewed in the chat before anything is saved. */
export function ImportCard({ preview, token }: { preview: ImportPreview; token: string }) {
  const [picked, setPicked] = useState(() => new Set(preview.rows.filter((r) => r.selected).map((r) => r.row_id)));
  const [result, setResult] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function finish(action: "commit" | "cancel") {
    setBusy(true);
    try {
      const r = await api<ImportResult>(`/api/imports/${preview.import_id}/${action}`, token, {
        method: "POST",
        body: action === "commit" ? JSON.stringify({ rows: preview.rows.map((x) => ({ row_id: x.row_id, include: picked.has(x.row_id) })) }) : undefined,
      });
      setResult(r.status === "cancelled" ? "Import cancelled. Nothing was saved." : `Imported ${r.imported} ${r.imported === 1 ? "transaction" : "transactions"}.`);
    } catch (e) {
      setResult((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-3 space-y-3 rounded-xl border border-line bg-surface p-3">
      <h3 className="text-sm font-semibold">{preview.filename}</h3>
      <div className="max-h-64 overflow-auto">
        <table className="tabular w-full text-left text-xs">
          <thead><tr className="text-muted"><th className="p-1.5">Save</th><th>Date</th><th>Description</th><th>Category</th><th>Amount</th><th>Check</th></tr></thead>
          <tbody>
            {preview.rows.map((r) => (
              <tr key={r.row_id} className="border-t border-line">
                <td className="p-1.5">
                  <input type="checkbox" aria-label={`Include ${r.description}`} checked={picked.has(r.row_id)} disabled={result !== null || r.status === "error"}
                         onChange={(e) => setPicked((old) => { const next = new Set(old); if (e.target.checked) next.add(r.row_id); else next.delete(r.row_id); return next; })} />
                </td>
                <td>{r.on ?? "—"}</td><td>{r.description}</td><td>{r.category ?? "—"}</td>
                <td>{r.amount ? inr(r.amount) : "—"}</td><td>{r.status.replace("_", " ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {result ? <p role="status" className="text-sm">{result}</p> : (
        <div className="flex gap-2">
          <Button onClick={() => finish("commit")} disabled={busy || picked.size === 0}>Import {picked.size} {picked.size === 1 ? "row" : "rows"}</Button>
          <Button variant="outline" onClick={() => finish("cancel")} disabled={busy}>Cancel</Button>
        </div>
      )}
    </div>
  );
}
