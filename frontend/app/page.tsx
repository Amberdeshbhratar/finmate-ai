"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, Lightbulb, Sparkles } from "lucide-react";
import { CashflowChart, CategoryDonut } from "@/components/charts";
import { TxnRow } from "@/components/TxnRow";
import { Badge, Card, ErrorBox, PageHeader, Skeleton, Stat } from "@/components/ui";
import type { CashflowRow, Dashboard } from "@/lib/api";
import { greeting, inr, inrCompact, monthLabel, pct } from "@/lib/format";
import { useApi, useUser } from "@/lib/user";

const SUGGESTIONS = [
  "Can I buy a house in 10 years?",
  "Where am I spending the most?",
  "Why did my expenses increase?",
  "What if I invest ₹60,000 monthly?",
];

export default function DashboardPage() {
  const { name } = useUser();
  const [month, setMonth] = useState<string | null>(null);
  const [hello, setHello] = useState("Hello");
  useEffect(() => setHello(greeting()), []);   // client clock, after hydration

  const cash = useApi<CashflowRow[]>("/api/analytics/cashflow?months=6");
  const dash = useApi<Dashboard>(`/api/dashboard${month ? `?month=${month}` : ""}`);
  const months = (cash.data ?? []).filter((r) => r.transaction_count > 0).map((r) => r.month).reverse();

  // Reset the month picker when switching users.
  useEffect(() => setMonth(null), [name]);

  if (dash.error) return <><PageHeader title={`${hello}, ${name}`} /><ErrorBox message={dash.error} onRetry={dash.reload} /></>;
  const d = dash.data;

  return (
    <>
      <PageHeader
        title={`${hello}, ${d?.profile.display_name ?? name}`}
        subtitle={d ? `Here's your financial overview for ${monthLabel(d.month, true)}` : "Loading your overview…"}
        action={months.length > 0 && (
          <select
            aria-label="Month"
            value={month ?? d?.month ?? ""}
            onChange={(e) => setMonth(e.target.value)}
            className="rounded-lg border border-line bg-surface px-3 py-2 text-sm"
          >
            {months.map((m) => <option key={m} value={m}>{monthLabel(m, true)}</option>)}
          </select>
        )}
      />

      {!d ? <DashboardSkeleton /> : (
        <div className="space-y-5">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Monthly income" tone="income" value={inr(d.summary.income)} sub={`${d.transaction_count} transactions`} />
            <Stat label="Monthly expenses" tone="expense" value={inr(d.summary.expenses)}
                  sub="Excludes SIPs and transfers" />
            <Stat label="Monthly savings" tone="brand" value={inr(d.summary.savings)}
                  sub={<>Savings rate <b className="text-ink">{pct(d.summary.savings_rate)}</b></>} />
            <Stat label="Net worth" tone="invest" value={inr(d.net_worth)}
                  sub={`Investments ${inrCompact(d.investment_value)}`} />
          </div>

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
            <Card title="Cash flow" className="lg:col-span-2"
                  action={<span className="text-xs text-muted">Up to 6 months</span>}>
              {cash.data ? <CashflowChart rows={cash.data} /> : <Skeleton className="h-64" />}
            </Card>
            <Card title={`Spending · ${monthLabel(d.month)}`}>
              <CategoryDonut byCategory={d.summary.by_category} />
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
            <Card title={<span className="flex items-center gap-2"><Sparkles className="h-4 w-4 text-brand" aria-hidden />AI Copilot</span>}>
              {d.insights.length > 0 ? (
                <ul className="space-y-3">
                  {d.insights.map((t) => (
                    <li key={t} className="flex gap-2.5 rounded-lg bg-brand-soft p-3 text-sm text-ink">
                      <Lightbulb className="mt-0.5 h-4 w-4 shrink-0 text-brand" aria-hidden />{t}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted">No notable changes between your last two months.</p>
              )}
              <p className="mb-2 mt-5 text-xs font-medium text-muted">Ask about your finances</p>
              <div className="flex flex-wrap gap-2">
                {SUGGESTIONS.map((q) => (
                  <Link key={q} href={`/copilot?q=${encodeURIComponent(q)}`}
                        className="rounded-full border border-line px-3 py-1.5 text-xs text-ink transition hover:border-brand hover:text-brand">
                    {q}
                  </Link>
                ))}
              </div>
            </Card>

            <Card title="Goals" action={<Link href="/goals" className="text-xs font-medium text-brand">Plan →</Link>}>
              {d.goals.length === 0 ? <p className="text-sm text-muted">No goals yet.</p> : (
                <ul className="space-y-5">
                  {d.goals.map(({ goal, plan }) => {
                    const progress = Math.min(100, (Number(plan.projected_corpus) / Number(plan.future_cost)) * 100);
                    return (
                      <li key={goal.id}>
                        <div className="flex items-baseline justify-between gap-2">
                          <span className="text-sm font-medium">{goal.name}</span>
                          {plan.on_track ? <Badge tone="income">On track</Badge> : <Badge tone="warn">Gap {inrCompact(plan.funding_gap)}</Badge>}
                        </div>
                        <div className="mt-2 h-2 overflow-hidden rounded-full bg-surface-2"
                             role="progressbar" aria-valuenow={Math.round(progress)} aria-valuemin={0} aria-valuemax={100}
                             aria-label={`${goal.name} projected funding`}>
                          <div className="h-full rounded-full bg-brand" style={{ width: `${progress}%` }} />
                        </div>
                        <p className="mt-1.5 text-xs text-muted">
                          {inrCompact(plan.projected_corpus)} projected of {inrCompact(plan.future_cost)} in {goal.years} yrs
                        </p>
                      </li>
                    );
                  })}
                </ul>
              )}
            </Card>

            <Card title="Recent transactions"
                  action={<Link href="/transactions" className="inline-flex items-center gap-1 text-xs font-medium text-brand">All <ArrowRight className="h-3 w-3" aria-hidden /></Link>}>
              {d.recent_transactions.length === 0
                ? <p className="text-sm text-muted">No transactions yet.</p>
                : <ul className="-my-2 divide-y divide-line">{d.recent_transactions.map((t) => <TxnRow key={t.id} t={t} compact />)}</ul>}
            </Card>
          </div>
        </div>
      )}
    </>
  );
}

function DashboardSkeleton() {
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-28" />)}
      </div>
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <Skeleton className="h-80 lg:col-span-2" /><Skeleton className="h-80" />
      </div>
    </div>
  );
}
