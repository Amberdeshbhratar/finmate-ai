"use client";

import {
  Area, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Legend, Line, Pie, PieChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import type { CashflowRow, ProjectionRow } from "@/lib/api";
import { inr, inrCompact, monthLabel } from "@/lib/format";

const axis = { fontSize: 12, fill: "var(--muted)" };
const tooltipStyle = {
  contentStyle: { background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 },
  labelStyle: { color: "var(--text)", fontWeight: 600 },
  itemStyle: { color: "var(--text)" },
  cursor: { fill: "var(--surface-2)" },
};
const money = (v: unknown) => inr(Number(v));

export function CashflowChart({ rows }: { rows: CashflowRow[] }) {
  // Skip empty months before the user's first transaction.
  const first = rows.findIndex((r) => r.transaction_count > 0);
  const data = (first > 0 ? rows.slice(first) : rows).map((r) => ({
    month: monthLabel(r.month).split(" ")[0],
    Income: Number(r.income), Expenses: Number(r.expenses), Invested: Number(r.invested),
  }));
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={data} barGap={4} margin={{ top: 4, right: 4, left: 4, bottom: 0 }}>
        <CartesianGrid vertical={false} stroke="var(--border)" />
        <XAxis dataKey="month" tick={axis} axisLine={false} tickLine={false} />
        <YAxis tick={axis} axisLine={false} tickLine={false} tickFormatter={inrCompact} width={56} />
        <Tooltip {...tooltipStyle} formatter={money} />
        <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="Income" fill="var(--income)" radius={[4, 4, 0, 0]} maxBarSize={28} />
        <Bar dataKey="Expenses" fill="var(--expense)" radius={[4, 4, 0, 0]} maxBarSize={28} />
        <Bar dataKey="Invested" fill="var(--invest)" radius={[4, 4, 0, 0]} maxBarSize={28} />
      </BarChart>
    </ResponsiveContainer>
  );
}

const CAT_COLORS = ["--c1", "--c2", "--c3", "--c4", "--c5", "--c6", "--c7", "--c8"].map((v) => `var(${v})`);

export function CategoryDonut({ byCategory }: { byCategory: Record<string, string> }) {
  const sorted = Object.entries(byCategory)
    .map(([name, v]) => ({ name, value: Number(v) }))
    .filter((d) => d.value > 0)
    .sort((a, b) => b.value - a.value);
  // Keep the legend readable: top 6, the rest grouped.
  const data = sorted.length > 7
    ? [...sorted.slice(0, 6), { name: "Other", value: sorted.slice(6).reduce((s, d) => s + d.value, 0) }]
    : sorted;
  const total = data.reduce((s, d) => s + d.value, 0);
  if (!total) return <p className="py-16 text-center text-sm text-muted">No spending recorded this month.</p>;
  return (
    <div className="flex flex-col items-center gap-4">
      <div className="relative h-44 w-44">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie data={data} dataKey="value" nameKey="name" innerRadius="66%" outerRadius="100%"
                 paddingAngle={1.5} stroke="none" isAnimationActive={false}>
              {data.map((d, i) => <Cell key={d.name} fill={CAT_COLORS[i % CAT_COLORS.length]} />)}
            </Pie>
            <Tooltip {...tooltipStyle} formatter={money} />
          </PieChart>
        </ResponsiveContainer>
        <div className="pointer-events-none absolute inset-0 grid place-items-center text-center">
          <div>
            <div className="text-xs text-muted">Spent</div>
            <div className="tabular text-lg font-semibold">{inrCompact(total)}</div>
          </div>
        </div>
      </div>
      <ul className="w-full space-y-1.5 text-sm">
        {data.map((d, i) => (
          <li key={d.name} className="flex items-center gap-2">
            <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: CAT_COLORS[i % CAT_COLORS.length] }} />
            <span className="min-w-0 flex-1 truncate text-muted">{d.name}</span>
            <span className="tabular font-medium">{inr(d.value)}</span>
            <span className="tabular w-10 text-right text-xs text-muted">{Math.round((d.value / total) * 100)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ProjectionChart({ rows }: { rows: ProjectionRow[] }) {
  const data = rows.map((r) => ({
    year: r.year, "Projected corpus": Number(r.projected_corpus), "Target cost": Number(r.target_cost),
  }));
  return (
    <ResponsiveContainer width="100%" height={300}>
      <ComposedChart data={data} margin={{ top: 8, right: 8, left: 4, bottom: 0 }}>
        <defs>
          <linearGradient id="corpusFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--brand)" stopOpacity={0.28} />
            <stop offset="100%" stopColor="var(--brand)" stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid vertical={false} stroke="var(--border)" />
        <XAxis dataKey="year" tick={axis} axisLine={false} tickLine={false} tickFormatter={(y) => `Y${y}`} />
        <YAxis tick={axis} axisLine={false} tickLine={false} tickFormatter={inrCompact} width={64} />
        <Tooltip {...tooltipStyle} cursor={{ stroke: "var(--border)" }} formatter={money} labelFormatter={(y) => `Year ${y}`} />
        <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12 }} />
        {/* No animation: the chart redraws on every slider move. */}
        <Area type="monotone" dataKey="Projected corpus" stroke="var(--brand)" strokeWidth={2} fill="url(#corpusFill)" isAnimationActive={false} />
        <Line type="monotone" dataKey="Target cost" stroke="var(--expense)" strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}
