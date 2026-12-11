"use client";

import { createClient, type Session } from "@supabase/supabase-js";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { api, errorText, gamePath, type Allowance } from "@/lib/velvet";

const authUrl = process.env.NEXT_PUBLIC_SUPABASE_URL;
const authKey = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
const supabase = authUrl && authKey ? createClient(authUrl, authKey) : null;

export function useSession() {
  const [session, setSession] = useState<Session | null>(null);
  useEffect(() => {
    const subscription = supabase?.auth.onAuthStateChange((_, next) => setSession(next));
    return () => subscription?.data.subscription.unsubscribe();
  }, []);
  return session;
}

export function Account({ session, gameId }: { session: Session | null; gameId?: string }) {
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const [account, setAccount] = useState<Allowance | null>(null);
  const [accountError, setAccountError] = useState("");
  const checkoutKey = useRef<string | null>(null);
  const token = session?.access_token;

  useEffect(() => {
    if (!open || !token || !gameId) return;
    const controller = new AbortController();
    api<Allowance>(gamePath(gameId, "account"), { token, signal: controller.signal })
      .then((result) => { setAccount(result); setAccountError(""); })
      .catch((error) => { if (!controller.signal.aborted) setAccountError(errorText(error)); });
    return () => controller.abort();
  }, [open, token, gameId]);

  if (!supabase) return null;

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!supabase || pending) return;
    setPending(true);
    setNotice("");
    try {
      const { error } = await supabase.auth.signInWithOtp({
        email: email.trim(),
        options: { emailRedirectTo: window.location.origin },
      });
      if (error) throw error;
      setNotice("Check your email for the sign-in link.");
    } catch (error) {
      setNotice(errorText(error));
    } finally {
      setPending(false);
    }
  }

  async function signOut() {
    if (!supabase || pending) return;
    setPending(true);
    setNotice("");
    try {
      const { error } = await supabase.auth.signOut();
      if (error) throw error;
      setOpen(false);
    } catch (error) {
      setNotice(errorText(error));
    } finally {
      setPending(false);
    }
  }

  async function checkout() {
    if (!gameId || !token || pending) return;
    setPending(true);
    setNotice("");
    try {
      checkoutKey.current ??= crypto.randomUUID();
      const { url } = await api<{ url: string }>(gamePath(gameId, "billing/checkout"), {
        token, body: { request_id: checkoutKey.current },
      });
      const destination = new URL(url);
      if (destination.protocol !== "https:") throw new Error("The checkout link is invalid.");
      window.location.assign(destination);
    } catch (error) {
      setNotice(errorText(error));
      setPending(false);
    }
  }

  return (
    <div className="account">
      <Button aria-expanded={open} aria-controls="account-panel" onClick={() => setOpen(!open)}>
        {session ? "Account" : "Sign in"}
      </Button>
      {open && (
        <section id="account-panel" className="account-panel" aria-label="Account">
          {session ? (
            <>
              <p className="account-email">{session.user.email}</p>
              {account && <p><strong>{account.tier === "pro" ? "Pro" : "Free"}</strong> · {account.remaining} chat requests left today</p>}
              {accountError && <p role="alert" className="error">{accountError}</p>}
              <div className="account-actions">
                {gameId && account?.tier === "free" && (
                  <Button variant="primary" onClick={checkout} disabled={pending}>Upgrade to Pro</Button>
                )}
                <Button onClick={signOut} disabled={pending}>Sign out</Button>
              </div>
            </>
          ) : (
            <form onSubmit={signIn}>
              <label htmlFor="sign-in-email">Email address</label>
              <input id="sign-in-email" type="email" autoComplete="email" required maxLength={254}
                value={email} onChange={(event) => setEmail(event.target.value)} />
              <Button type="submit" variant="primary" disabled={pending}>
                {pending ? "Sending…" : "Send sign-in link"}
              </Button>
            </form>
          )}
          {notice && <p role="status">{notice}</p>}
        </section>
      )}
    </div>
  );
}
