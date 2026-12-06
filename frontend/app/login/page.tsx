"use client";

import { useRouter } from "next/navigation";
import Script from "next/script";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Wallet } from "lucide-react";
import { Button, inputCls } from "@/components/ui";
import { api } from "@/lib/api";
import { useUser, type Session } from "@/lib/user";

// A public demo account with sample data, so visitors can explore without signing up.
const DEMO = { username: "rahul", password: "rahul@3241" };

type GoogleId = {
  initialize: (o: { client_id: string; callback: (r: { credential: string }) => void }) => void;
  renderButton: (el: HTMLElement, o: Record<string, unknown>) => void;
};
declare global { interface Window { google?: { accounts: { id: GoogleId } } } }

export default function LoginPage() {
  const { signIn } = useUser();
  const router = useRouter();
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [form, setForm] = useState({ name: "", username: "", password: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [clientId, setClientId] = useState<string | null>(null);
  const [scriptReady, setScriptReady] = useState(false);
  const googleBox = useRef<HTMLDivElement>(null);
  const signup = mode === "signup";

  const enter = useCallback(async (path: string, body: object) => {
    setBusy(true);
    setError(null);
    try {
      signIn(await api<Session>(path, "", { method: "POST", body: JSON.stringify(body) }));
      router.replace("/");
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }, [router, signIn]);

  useEffect(() => {
    api<{ google_client_id: string }>("/api/auth/config", "")
      .then((c) => setClientId(c.google_client_id))
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    const google = window.google?.accounts.id;
    if (!clientId || !google || !googleBox.current) return;
    google.initialize({ client_id: clientId, callback: (r) => void enter("/api/auth/google", { credential: r.credential }) });
    google.renderButton(googleBox.current, { theme: "outline", size: "large", // Google needs a pixel width; a fixed 320 overflows narrow phones.
      width: Math.min(320, googleBox.current.clientWidth || 320), text: signup ? "signup_with" : "signin_with" });
  }, [clientId, scriptReady, signup, enter]);

  function submit(e: FormEvent) {
    e.preventDefault();
    void enter(signup ? "/api/auth/signup" : "/api/auth/login",
      signup ? form : { username: form.username, password: form.password });
  }

  const input = (name: keyof typeof form, label: string, placeholder: string, type = "text", autoComplete = "off") => (
    <label className="block text-sm font-medium">
      {label}
      <input className={`${inputCls} mt-1 min-h-11`} type={type} required autoComplete={autoComplete} placeholder={placeholder}
             minLength={signup && name === "password" ? 8 : undefined} maxLength={name === "password" ? 128 : name === "name" ? 80 : 30}
             value={form[name]} onChange={(e) => setForm({ ...form, [name]: e.target.value })} />
    </label>
  );

  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-5 sm:py-10">
      {clientId && <Script src="https://accounts.google.com/gsi/client" onReady={() => setScriptReady(true)} />}
      <div className="w-full min-w-0 max-w-sm">
        <div className="mb-4 text-center sm:mb-6">
          <span className="mx-auto mb-3 grid h-11 w-11 place-items-center rounded-xl bg-brand text-on-brand"><Wallet className="h-5 w-5" aria-hidden /></span>
          <h1 className="text-2xl font-semibold tracking-tight">FinMate AI</h1>
          <p className="mt-1 text-sm text-muted">Your money. Your goals. Your AI financial companion.</p>
        </div>

        <section className="mb-4 rounded-xl border border-brand bg-brand-soft p-4" aria-label="Demo account">
          <p className="text-sm font-semibold">Just exploring? Use the demo account</p>
          <p className="mt-1 text-xs text-muted">Sample transactions and goals are already filled in.</p>
          <p className="mt-2 text-sm">Username <code className="break-all font-semibold">{DEMO.username}</code> · Password <code className="font-semibold">{DEMO.password}</code></p>
          <Button className="mt-3 min-h-11 w-full" disabled={busy} onClick={() => enter("/api/auth/login", DEMO)}>Sign in as Rahul (demo)</Button>
        </section>

        <div className="rounded-xl border border-line bg-surface p-4 sm:p-5">
          <div className="mb-4 grid grid-cols-2 gap-2">
            <Button variant={signup ? "outline" : "primary"} aria-pressed={!signup} onClick={() => { setMode("signin"); setError(null); }}>Sign in</Button>
            <Button variant={signup ? "primary" : "outline"} aria-pressed={signup} onClick={() => { setMode("signup"); setError(null); }}>Sign up</Button>
          </div>
          <form onSubmit={submit} className="space-y-3">
            {signup && input("name", "Your name", "Your full name", "text", "name")}
            {input("username", "Username", signup ? "Choose a username" : DEMO.username, "text", "username")}
            {input("password", "Password", signup ? "At least 8 characters" : DEMO.password, "password", signup ? "new-password" : "current-password")}
            {error && <p role="alert" className="text-sm text-expense">{error}</p>}
            <Button type="submit" className="min-h-11 w-full" disabled={busy}>{busy ? "Please wait…" : signup ? "Create account" : "Sign in"}</Button>
          </form>

          <p className="my-4 text-center text-xs text-muted">or</p>
          {clientId ? <div ref={googleBox} className="flex justify-center" /> : (
            <>
              <Button variant="outline" className="w-full" disabled>{signup ? "Sign up" : "Sign in"} with Google</Button>
              {clientId === "" && <p className="mt-2 text-center text-xs text-muted">Google sign-in isn&apos;t set up on this server yet.</p>}
            </>
          )}
        </div>
        {signup && <p className="mt-3 text-center text-xs text-muted">This is a demo project: don&apos;t use real financial data or a password you use elsewhere.</p>}
      </div>
    </main>
  );
}
