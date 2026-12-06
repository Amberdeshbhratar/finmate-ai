"use client";

import { useEffect, useRef, useState } from "react";
import { CheckCircle2, Loader2 } from "lucide-react";
import { BlockView } from "@/components/assistant/Blocks";
import { Button, inputCls } from "@/components/ui";
import { api, type FlowField, type FlowValue, type FlowView } from "@/lib/api";
import { inr } from "@/lib/format";

const empty = (v: FlowValue | undefined) => v === undefined || v === null || v === "" || (Array.isArray(v) && v.length === 0);

/** An interactive answer: asks for what's missing, then recalculates as the user changes things. */
export function FlowCard({ initial, token, onValues }: {
  initial: FlowView; token: string; onValues?: (values: Record<string, FlowValue>, saved: boolean) => void;
}) {
  const [view, setView] = useState(initial);
  const [values, setValues] = useState<Record<string, FlowValue>>(initial.values);
  const [asked] = useState(() => new Set(initial.fields.filter((f) => f.required && empty(initial.values[f.name])).map((f) => f.name)));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const changed = useRef(false);

  // Tell the chat what is selected, so the next message can build on it.
  useEffect(() => { onValues?.(values, saved !== null); }, [values, saved, onValues]);

  useEffect(() => {
    if (!changed.current) return;
    const ctrl = new AbortController();
    setPending(true);
    const timer = setTimeout(() => {
      api<FlowView>("/api/assistant/run", token, {
        method: "POST", body: JSON.stringify({ flow: initial.flow, values }), signal: ctrl.signal,
      })
        .then((v) => { setView(v); setError(null); setPending(false); })
        .catch((e: Error) => { if (e.name !== "AbortError") { setError(e.message); setPending(false); } });
    }, 350);
    return () => { clearTimeout(timer); ctrl.abort(); };
  }, [values, token, initial.flow]);

  function set(name: string, value: FlowValue) {
    changed.current = true;
    setSaved(null);
    setValues((old) => {
      const next = { ...old, [name]: value };
      if (name === "kind") delete next.category;          // categories depend on the type
      return next;
    });
  }

  async function save() {
    setSaving(true);
    try {
      const r = await api<{ message: string }>("/api/assistant/commit", token, {
        method: "POST", body: JSON.stringify({ flow: initial.flow, values, request_id: initial.request_id }),
      });
      setSaved(r.message);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  // Questions still needed come first; everything already known sits under "Change details".
  const questions = view.fields.filter((f) => asked.has(f.name) || (f.required && empty(values[f.name])));
  const rest = view.fields.filter((f) => !questions.includes(f));
  const render = (f: FlowField) => <Control key={f.name} f={f} id={`${initial.request_id}-${f.name}`} value={values[f.name]} onChange={(v) => set(f.name, v)} />;

  return (
    <div className="mt-3 space-y-3 rounded-xl border border-line bg-surface-2/50 p-2.5 md:p-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">{view.title}</h3>
        {pending && <span className="flex items-center gap-1 text-xs text-muted"><Loader2 className="h-3 w-3 animate-spin" aria-hidden />Updating</span>}
      </div>

      <fieldset disabled={saved !== null} className="space-y-3">
        {questions.length > 0 && <div className="grid gap-3 sm:grid-cols-2">{questions.map(render)}</div>}
        {rest.length > 0 && (
          <details open={view.ready && view.flow !== "add_transaction"} className="rounded-lg border border-line bg-surface p-3">
            <summary className="cursor-pointer text-xs font-medium text-brand">Change details and assumptions</summary>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">{rest.map(render)}</div>
          </details>
        )}
      </fieldset>

      {error && <p role="alert" className="text-xs text-expense">{error}</p>}
      {!view.ready && !error && <p className="text-xs text-muted">Fill in the questions above to see results.</p>}
      {view.ready && view.blocks.map((b, i) => <BlockView key={i} block={b} />)}

      {view.ready && view.confirm && (saved ? (
        <p role="status" className="flex items-center gap-2 rounded-lg bg-brand-soft p-3 text-sm">
          <CheckCircle2 className="h-4 w-4 text-brand" aria-hidden />{saved}
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={save} disabled={saving || pending || error !== null}>{view.confirm.label}</Button>
          <span className="text-xs text-muted">Nothing is saved until you confirm.</span>
        </div>
      ))}

      {view.explain.length > 0 && (
        <details className="text-xs text-muted">
          <summary className="cursor-pointer font-medium">How this was worked out</summary>
          <ul className="mt-2 list-disc space-y-1 pl-4">{view.explain.map((e) => <li key={e}>{e}</li>)}</ul>
        </details>
      )}
    </div>
  );
}

function Control({ f, id, value, onChange }: { f: FlowField; id: string; value: FlowValue | undefined; onChange: (v: FlowValue) => void }) {
  const label = (
    <span className="mb-1 block text-xs font-medium">
      {f.label}{!f.required && <span className="font-normal text-muted"> (optional)</span>}
      {f.assumption && <span className="font-normal text-muted"> · assumption</span>}
    </span>
  );
  const text = value === undefined || value === null ? "" : String(value);

  if (f.type === "radio" || f.type === "checkbox") {
    const chosen = Array.isArray(value) ? value : [];
    return (
      <fieldset className="sm:col-span-2">
        <legend>{label}</legend>
        <div className="flex flex-wrap gap-2">
          {f.options!.map((o) => (
            <label key={o.value} className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs has-checked:border-brand has-checked:bg-brand-soft">
              <input type={f.type} name={id} className="accent-[var(--brand)]"
                     checked={f.type === "radio" ? value === o.value : chosen.includes(o.value)}
                     onChange={(e) => onChange(f.type === "radio" ? o.value
                       : e.target.checked ? [...chosen, o.value] : chosen.filter((c) => c !== o.value))} />
              {o.label}
            </label>
          ))}
        </div>
      </fieldset>
    );
  }
  return (
    <div>
      <label htmlFor={id}>{label}</label>
      {f.type === "select" ? (
        <select id={id} className={inputCls} value={text} onChange={(e) => onChange(e.target.value)}>
          <option value="">Choose…</option>
          {f.options!.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      ) : f.type === "slider" ? (
        <div className="flex items-center gap-2">
          <input type="range" aria-label={`${f.label} slider`} className="min-w-0 flex-1" min={f.min} max={f.max} step={f.step}
                 value={text === "" ? Number(f.min) : Number(text)} onChange={(e) => onChange(Number(e.target.value))} />
          <input id={id} type="number" className={`${inputCls} !w-28`} min={f.min} step="any" value={text} placeholder="—"
                 onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />
        </div>
      ) : (
        <input id={id} className={inputCls} value={text}
               type={f.type === "date" ? "date" : "text"} inputMode={f.type === "currency" ? "decimal" : undefined}
               min={f.type === "date" ? (f.min as string | undefined) : undefined}
               max={f.type === "date" ? (f.max as string | undefined) : undefined}
               placeholder={f.type === "currency" ? (f.placeholder ? `Suggested ₹${f.placeholder}` : "₹") : undefined}
               maxLength={200}
               onChange={(e) => onChange(f.type === "currency" ? e.target.value.replace(/[^\d.]/g, "") : e.target.value)} />
      )}
      {(f.type === "currency" || f.money) && text !== "" && Number.isFinite(Number(text)) && <span className="mt-1 block text-[11px] text-muted">{inr(text)}</span>}
      {f.help && <span className="mt-1 block text-[11px] text-muted">{f.help}</span>}
    </div>
  );
}
