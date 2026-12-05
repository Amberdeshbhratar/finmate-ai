"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, SIGNED_OUT_EVENT } from "./api";

export interface Session { token: string; user_id: string; name: string }

const KEY = "finmate.session";

interface UserCtx {
  token: string;
  userId: string;
  name: string;
  signIn: (s: Session) => void;
  signOut: () => void;
}

const Ctx = createContext<UserCtx | null>(null);

export function UserProvider({ children }: { children: ReactNode }) {
  // undefined: not read from storage yet. null: signed out.
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const path = usePathname();
  const router = useRouter();

  const signIn = useCallback((s: Session) => {
    setSession(s);
    try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* ignore */ }
  }, []);
  const signOut = useCallback(() => {
    setSession(null);
    try { localStorage.removeItem(KEY); } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    try { setSession(JSON.parse(localStorage.getItem(KEY) ?? "null")); } catch { setSession(null); }
    window.addEventListener(SIGNED_OUT_EVENT, signOut);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, signOut);
  }, [signOut]);

  useEffect(() => {
    if (session === null && path !== "/login") router.replace("/login");
  }, [session, path, router]);

  const ready = path === "/login" || !!session;
  return (
    <Ctx.Provider value={{ token: session?.token ?? "", userId: session?.user_id ?? "", name: session?.name ?? "there", signIn, signOut }}>
      {ready ? children : null}
    </Ctx.Provider>
  );
}

export function useUser(): UserCtx {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useUser must be used inside <UserProvider>");
  return ctx;
}

/** Fetch `path` for the current user; refetches when the user or path changes. */
export function useApi<T>(path: string | null) {
  const { token } = useUser();
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: !!path });
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    if (!path) return;
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: undefined }));
    api<T>(path, token)
      .then((data) => alive && setState({ data, loading: false }))
      .catch((e: Error) => alive && setState({ error: e.message, loading: false }));
    return () => { alive = false; };
  }, [path, token, nonce]);

  return { ...state, reload: () => setNonce((n) => n + 1) };
}
