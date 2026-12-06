"use client";

import clsx from "clsx";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { ArrowLeftRight, LayoutDashboard, LogOut, Sparkles, Target, Wallet } from "lucide-react";
import { SECTION_SUGGESTIONS } from "@/lib/suggestions";
import { UserProvider, useUser } from "@/lib/user";

const NAV = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/transactions", label: "Transactions", icon: ArrowLeftRight },
  { href: "/goals", label: "Goals", icon: Target },
  { href: "/copilot", label: "AI Copilot", icon: Sparkles },
];

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  if (path === "/login") return <UserProvider>{children}</UserProvider>;
  return (
    <UserProvider>
      <div className="min-h-screen md:flex">
        <Sidebar />
        <main className="min-w-0 flex-1 px-3 py-3 md:px-8 md:py-8">
          <div className="mx-auto max-w-6xl">{children}<SectionSuggestions /></div>
        </main>
      </div>
    </UserProvider>
  );
}

/** Questions that fit the section being viewed; each opens the Copilot with it. */
function SectionSuggestions() {
  const path = usePathname();
  const questions = path === "/copilot" ? undefined : SECTION_SUGGESTIONS[path];
  if (!questions) return null;
  return (
    <div className="mt-8 rounded-xl border border-line bg-surface p-4">
      <p className="flex items-center gap-2 text-sm font-semibold"><Sparkles className="h-4 w-4 text-brand" aria-hidden />Ask FinMate</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {questions.map((q) => (
          <Link key={q} href={`/copilot?q=${encodeURIComponent(q)}`} className="rounded-full border border-line px-3 py-1.5 text-xs transition hover:border-brand hover:text-brand">{q}</Link>
        ))}
      </div>
    </div>
  );
}

function Sidebar() {
  const path = usePathname();
  const { name, signOut } = useUser();
  return (
    <aside className="sticky top-0 z-10 border-b border-line bg-surface md:h-screen md:w-60 md:shrink-0 md:border-b-0 md:border-r">
      <div className="flex items-center h-14 justify-between gap-3 px-4 md:block md:h-auto md:px-5 md:py-6">
        <Link href="/" className="flex items-center gap-2 font-semibold text-ink">
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-brand text-on-brand">
            <Wallet className="h-4 w-4" aria-hidden />
          </span>
          FinMate AI
        </Link>
        <button onClick={signOut} className="flex items-center gap-1.5 text-sm text-muted md:hidden">
          <LogOut className="h-4 w-4" aria-hidden />Sign out
        </button>
      </div>
      <nav className="grid h-14 grid-cols-4 gap-1 px-2 pb-1.5 md:flex md:h-auto md:flex-col md:px-3 md:pb-0">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = href === "/" ? path === "/" : path.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              aria-current={active ? "page" : undefined}
              className={clsx(
                "flex min-w-0 flex-col items-center justify-center gap-0.5 rounded-lg text-[11px] font-medium transition md:flex-row md:justify-start md:gap-2.5 md:px-3 md:py-2 md:text-sm",
                active ? "bg-brand-soft text-brand" : "text-muted hover:bg-surface-2 hover:text-ink",
              )}
            >
              <Icon className="h-4 w-4" aria-hidden />
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="absolute bottom-0 hidden w-full border-t border-line p-4 md:block">
        <p className="text-xs text-muted">Signed in as</p>
        <p className="truncate text-sm font-medium text-ink">{name}</p>
        <button onClick={signOut} className="mt-2 flex items-center gap-1.5 text-sm text-muted hover:text-ink">
          <LogOut className="h-4 w-4" aria-hidden />Sign out
        </button>
      </div>
    </aside>
  );
}
