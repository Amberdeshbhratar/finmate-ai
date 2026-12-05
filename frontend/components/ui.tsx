import clsx from "clsx";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { AlertTriangle } from "lucide-react";

export function Card({ title, action, className, children }: {
  title?: ReactNode; action?: ReactNode; className?: string; children: ReactNode;
}) {
  return (
    <section className={clsx("rounded-xl border border-line bg-surface p-5", className)}>
      {(title || action) && (
        <header className="mb-4 flex items-center justify-between gap-3">
          {title && <h2 className="text-sm font-semibold text-ink">{title}</h2>}
          {action}
        </header>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, sub, tone }: {
  label: string; value: ReactNode; sub?: ReactNode; tone?: "income" | "expense" | "invest" | "brand";
}) {
  return (
    <div className="rounded-xl border border-line bg-surface p-5">
      <div className="flex items-center gap-2 text-xs font-medium text-muted">
        {tone && <span className={clsx("h-2 w-2 rounded-full", {
          "bg-income": tone === "income", "bg-expense": tone === "expense",
          "bg-invest": tone === "invest", "bg-brand": tone === "brand",
        })} />}
        {label}
      </div>
      <div className="tabular mt-2 text-2xl font-semibold tracking-tight text-ink">{value}</div>
      {sub && <div className="mt-1 text-xs text-muted">{sub}</div>}
    </div>
  );
}

export function Button({ variant = "primary", className, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "ghost" | "outline";
}) {
  return (
    <button
      {...props}
      className={clsx(
        "inline-flex items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium transition",
        "disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand",
        variant === "primary" && "bg-brand text-on-brand hover:opacity-90",
        variant === "outline" && "border border-line bg-surface text-ink hover:bg-surface-2",
        variant === "ghost" && "text-muted hover:bg-surface-2 hover:text-ink",
        className,
      )}
    />
  );
}

export function Badge({ children, tone = "neutral" }: {
  children: ReactNode; tone?: "neutral" | "brand" | "income" | "expense" | "invest" | "warn";
}) {
  return (
    <span className={clsx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium", {
      "bg-surface-2 text-muted": tone === "neutral",
      "bg-brand-soft text-brand": tone === "brand",
      "bg-surface-2 text-income": tone === "income",
      "bg-surface-2 text-expense": tone === "expense",
      "bg-surface-2 text-invest": tone === "invest",
      "bg-warn-soft text-warn": tone === "warn",
    })}>
      {children}
    </span>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx("animate-pulse rounded-lg bg-surface-2", className)} />;
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flex flex-wrap items-start gap-3 rounded-xl border border-line bg-warn-soft p-4 text-sm text-ink">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{message}</p>
        <p className="mt-1 text-muted">
          Start it from <code className="rounded bg-surface px-1">finmate-ai/backend</code> with{" "}
          <code className="rounded bg-surface px-1">uvicorn finmate.api:app --reload</code>.
        </p>
      </div>
      {onRetry && <Button variant="outline" onClick={onRetry}>Retry</Button>}
    </div>
  );
}

export function PageHeader({ title, subtitle, action }: { title: string; subtitle?: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted">{subtitle}</p>}
      </div>
      {action}
    </div>
  );
}

export const inputCls =
  "w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-muted " +
  "focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20";
