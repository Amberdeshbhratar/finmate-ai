"use client";

import clsx from "clsx";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { AlertTriangle, CheckCircle2, Info } from "lucide-react";
import type { Block } from "@/lib/api";
import { inr, inrCompact } from "@/lib/format";

const COLORS = ["--c1", "--c2", "--c3", "--c4", "--c5", "--c6", "--c7", "--c8"].map((v) => `var(${v})`);
const axis = { fontSize: 11, fill: "var(--muted)" };
const tooltipFor = (plain: boolean) => ({
  contentStyle: { background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 },
  itemStyle: { color: "var(--text)" },
  formatter: (v: unknown) => (plain ? String(v) : inr(Number(v))),
});
const BASIS = { actual: "From records", assumption: "Your input", projection: "Projection", measured: "Measured" };

export function BlockView({ block }: { block: Block }) {
  switch (block.type) {
    case "stats":
      return (
        <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
          {block.items.map((s) => (
            <div key={s.label} className="min-w-0 rounded-lg border border-line bg-surface p-2.5 md:p-3">
              <p className="text-xs text-muted">{s.label}</p>
              <p className={clsx("tabular mt-1 break-words text-base font-semibold md:text-lg",
                s.tone === "income" ? "text-income" : s.tone === "expense" ? "text-expense" : "text-ink")}>{s.value}</p>
              <p className="mt-1 text-[11px] text-muted">{BASIS[s.basis]}{s.note ? ` · ${s.note}` : ""}</p>
            </div>
          ))}
        </div>
      );
    case "table":
      return (
        <Panel title={block.title}>
          <div className="overflow-x-auto">
            <table className="tabular w-full text-left text-xs">
              <thead>
                <tr className="text-muted">{block.columns.map((c) => <th key={c} className="px-2 py-1.5 font-medium">{c}</th>)}</tr>
              </thead>
              <tbody>
                {block.rows.map((r, i) => (
                  <tr key={i} className="border-t border-line">{r.map((c, j) => <td key={j} className="px-2 py-1.5">{c}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      );
    case "chart":
      return <Panel title={block.title}><Chart block={block} /></Panel>;
    case "progress":
      return (
        <Panel title={block.title}>
          <ul className="space-y-3">
            {block.items.map((p) => (
              <li key={p.label}>
                <div className="flex flex-wrap justify-between gap-2 text-xs">
                  <span>{p.label}</span><span className="tabular text-muted">{p.note} · {Math.round(p.pct)}%</span>
                </div>
                <div className="mt-1 h-2 overflow-hidden rounded-full bg-surface-2" role="progressbar"
                     aria-valuenow={Math.round(p.pct)} aria-valuemin={0} aria-valuemax={100} aria-label={p.label}>
                  <div className="h-full rounded-full bg-brand" style={{ width: `${Math.min(p.pct, 100)}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </Panel>
      );
    case "insights":
      return (
        <Panel title={block.title}>
          <ul className="list-disc space-y-1 pl-4 text-sm">{block.items.map((t) => <li key={t}>{t}</li>)}</ul>
        </Panel>
      );
    case "notice": {
      const Icon = block.tone === "warn" ? AlertTriangle : block.tone === "good" ? CheckCircle2 : Info;
      return (
        <p className={clsx("flex items-start gap-2 rounded-lg p-3 text-xs",
          block.tone === "warn" ? "bg-warn-soft" : block.tone === "good" ? "bg-brand-soft" : "bg-surface-2")}>
          <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />{block.text}
        </p>
      );
    }
  }
}

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-line bg-surface p-3">
      <h4 className="mb-2 text-xs font-semibold">{title}</h4>
      {children}
    </div>
  );
}

function Chart({ block }: { block: Extract<Block, { type: "chart" }> }) {
  const { data, series, kind } = block;
  const plain = block.unit === "number";      // counts and milliseconds, not rupees
  const tooltip = tooltipFor(plain);
  const legend = <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11 }} />;
  const frame = [
    <CartesianGrid key="g" vertical={false} stroke="var(--border)" />,
    <XAxis key="x" dataKey="x" tick={axis} axisLine={false} tickLine={false} />,
    <YAxis key="y" tick={axis} axisLine={false} tickLine={false} tickFormatter={plain ? undefined : inrCompact} width={56} />,
    <Tooltip key="t" {...tooltip} />,
  ];
  return (
    <ResponsiveContainer width="100%" height={230}>
      {kind === "donut" ? (
        <PieChart>
          <Pie data={data} dataKey={series[0]} nameKey="x" innerRadius="55%" outerRadius="85%" isAnimationActive={false}>
            {data.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
          </Pie>
          <Tooltip {...tooltip} />{legend}
        </PieChart>
      ) : kind === "line" ? (
        <LineChart data={data}>
          {frame}{legend}
          {series.map((s, i) => <Line key={s} dataKey={s} stroke={COLORS[i % 8]} strokeWidth={2} dot={false} isAnimationActive={false} />)}
        </LineChart>
      ) : (
        <BarChart data={data}>
          {frame}{legend}
          {series.map((s, i) => <Bar key={s} dataKey={s} fill={COLORS[i % 8]} radius={[3, 3, 0, 0]} isAnimationActive={false} />)}
        </BarChart>
      )}
    </ResponsiveContainer>
  );
}
