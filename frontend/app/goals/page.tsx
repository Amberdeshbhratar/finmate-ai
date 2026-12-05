"use client";

import clsx from "clsx";
import Link from "next/link";
import { useEffect, useState } from "react";
import { RotateCcw, Sparkles } from "lucide-react";
import { ProjectionChart } from "@/components/charts";
import { Badge, Button, Card, ErrorBox, PageHeader, Skeleton, Stat } from "@/components/ui";
import { api, type Goal, type Plan, type Scenario } from "@/lib/api";
import { inr, inrCompact } from "@/lib/format";
import { useApi, useUser } from "@/lib/user";

interface Inputs {
  current_cost: number;
  years: number;
  monthly_investment: number;
  current_savings: number;
  annual_return_pct: number;
  annual_inflation_pct: number;
}

const fromGoal = (g: Goal): Inputs => ({
  current_cost: Number(g.current_cost),
  years: g.years,
  monthly_investment: Number(g.monthly_investment),
  current_savings: Number(g.current_savings),
  annual_return_pct: Math.round(Number(g.annual_return) * 1000) / 10,
  annual_inflation_pct: Math.round(Number(g.annual_inflation) * 1000) / 10,
});

export default function GoalsPage() {
  const goals = useApi<{ goal: Goal; plan: Plan }[]>("/api/goals");
  const [selected, setSelected] = useState<string | null>(null);
  const goal = goals.data?.find((g) => g.goal.id === selected)?.goal ?? goals.data?.[0]?.goal;

  if (goals.error) return <><PageHeader title="Financial goals" /><ErrorBox message={goals.error} onRetry={goals.reload} /></>;

  return (
    <>
      <PageHeader title="Financial goals"
                  subtitle="Move the sliders to explore scenarios. Every number is calculated by the FinMate engine, not the AI." />
      {!goals.data ? <Skeleton className="h-[480px]" /> : goals.data.length === 0 || !goal ? (
        <Card><p className="py-10 text-center text-sm text-muted">No goals saved for this user yet.</p></Card>
      ) : (
        <>
          <div role="tablist" className="mb-5 flex flex-wrap gap-2">
            {goals.data.map(({ goal: g }) => (
              <button key={g.id} role="tab" aria-selected={g.id === goal.id} onClick={() => setSelected(g.id)}
                      className={clsx("rounded-full border px-4 py-1.5 text-sm font-medium transition",
                        g.id === goal.id ? "border-brand bg-brand-soft text-brand" : "border-line text-muted hover:text-ink")}>
                {g.name}
              </button>
            ))}
          </div>
          <Planner key={goal.id} goal={goal} />
        </>
      )}
    </>
  );
}

function Planner({ goal }: { goal: Goal }) {
  const { token } = useUser();
  const [inputs, setInputs] = useState<Inputs>(() => fromGoal(goal));
  const [result, setResult] = useState<Scenario | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Debounced recalculation on the backend.
  useEffect(() => {
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      api<Scenario>("/api/goals/plan", token, { method: "POST", body: JSON.stringify(inputs), signal: ctrl.signal })
        .then((r) => { setResult(r); setError(null); })
        .catch((e: Error) => { if (e.name !== "AbortError") setError(e.message); });
    }, 200);
    return () => { clearTimeout(t); ctrl.abort(); };
  }, [inputs, token]);

  const set = (k: keyof Inputs) => (v: number) => setInputs((s) => ({ ...s, [k]: v }));
  const changed = JSON.stringify(inputs) !== JSON.stringify(fromGoal(goal));
  const ask = `With ₹${inputs.monthly_investment.toLocaleString("en-IN")} monthly for ${inputs.years} years, can I reach my ${goal.name.toLowerCase()} goal?`;

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
      <Card title="Assumptions" action={changed && (
        <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setInputs(fromGoal(goal))}>
          <RotateCcw className="h-3.5 w-3.5" aria-hidden />Reset
        </Button>
      )}>
        <div className="space-y-5">
          <Slider label="Target cost (today's money)" value={inputs.current_cost} min={100000} max={100000000} step={100000}
                  format={inrCompact} onChange={set("current_cost")} />
          <Slider label="Monthly SIP" value={inputs.monthly_investment} min={0} max={300000} step={1000}
                  format={inr} onChange={set("monthly_investment")} />
          <Slider label="Already saved" value={inputs.current_savings} min={0} max={20000000} step={50000}
                  format={inrCompact} onChange={set("current_savings")} />
          <Slider label="Years" value={inputs.years} min={1} max={40} step={1}
                  format={(v) => `${v} yrs`} onChange={set("years")} />
          <Slider label="Assumed annual return" value={inputs.annual_return_pct} min={0} max={18} step={0.5}
                  format={(v) => `${v}%`} onChange={set("annual_return_pct")} />
          <Slider label="Assumed inflation" value={inputs.annual_inflation_pct} min={0} max={12} step={0.5}
                  format={(v) => `${v}%`} onChange={set("annual_inflation_pct")} />
        </div>
      </Card>

      <div className="space-y-5 lg:col-span-2">
        {error && <ErrorBox message={error} />}
        {!result ? <Skeleton className="h-[460px]" /> : (
          <>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <Stat label="Projected corpus" tone="brand" value={inrCompact(result.projected_corpus)} sub={inr(result.projected_corpus)} />
              <Stat label={`Cost in ${inputs.years} yrs`} tone="expense" value={inrCompact(result.future_cost)} sub={inr(result.future_cost)} />
              {result.on_track
                ? <Stat label="Projected surplus" tone="income" value={inrCompact(result.surplus)} sub="You're on track" />
                : <Stat label="Funding gap" tone="expense" value={inrCompact(result.funding_gap)}
                        sub={<>Needs <b className="text-ink">{inr(result.required_monthly_sip)}</b>/month</>} />}
            </div>
            <Card title="Corpus vs. target" action={result.on_track ? <Badge tone="income">On track</Badge> : <Badge tone="warn">Short of target</Badge>}>
              <ProjectionChart rows={result.projection} />
              <p className="mt-3 text-xs text-muted">{result.disclaimer} SIP contributions at month end; returns compound monthly, inflation yearly.</p>
            </Card>
            <Link href={`/copilot?q=${encodeURIComponent(ask)}`}
                  className="flex items-center gap-2 rounded-xl border border-line bg-surface p-4 text-sm transition hover:border-brand">
              <Sparkles className="h-4 w-4 text-brand" aria-hidden />
              <span className="flex-1">Ask the copilot to explain this scenario</span>
              <span className="text-brand">→</span>
            </Link>
          </>
        )}
      </div>
    </div>
  );
}

function Slider({ label, value, min, max, step, format, onChange }: {
  label: string; value: number; min: number; max: number; step: number;
  format: (v: number) => string; onChange: (v: number) => void;
}) {
  const id = label.replace(/\W+/g, "-").toLowerCase();
  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between gap-2">
        <label htmlFor={id} className="text-xs font-medium text-muted">{label}</label>
        <span className="tabular text-sm font-semibold">{format(value)}</span>
      </div>
      <input id={id} type="range" className="w-full" min={min} max={max} step={step} value={value}
             onChange={(e) => onChange(Number(e.target.value))} />
    </div>
  );
}
