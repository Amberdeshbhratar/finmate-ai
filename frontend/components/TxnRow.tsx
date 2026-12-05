import clsx from "clsx";
import type { ReactNode } from "react";
import type { Txn, TxnKind } from "@/lib/api";
import { dayLabel, inr } from "@/lib/format";

export const KIND_LABEL: Record<TxnKind, string> = {
  income: "Income", expense: "Expense", investment: "Investment", transfer: "Transfer", refund: "Refund",
};

const SIGN: Record<TxnKind, string> = { income: "+", refund: "+", expense: "−", investment: "", transfer: "" };

export function amountClass(kind: TxnKind) {
  return clsx("tabular font-medium", {
    "text-income": kind === "income" || kind === "refund",
    "text-ink": kind === "expense",
    "text-invest": kind === "investment",
    "text-muted": kind === "transfer",
  });
}

export function signedAmount(t: Txn) {
  return `${SIGN[t.kind]}${inr(t.amount)}`;
}

export function TxnRow({ t, compact, action }: { t: Txn; compact?: boolean; action?: ReactNode }) {
  return (
    <li className="flex items-center gap-3 py-2.5">
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">{t.description}</p>
        <p className="text-xs text-muted">
          {dayLabel(t.on)} · {t.category}{!compact && ` · ${KIND_LABEL[t.kind]}`}
        </p>
      </div>
      <span className={clsx(amountClass(t.kind), "text-sm")}>{signedAmount(t)}</span>
      {action}
    </li>
  );
}
