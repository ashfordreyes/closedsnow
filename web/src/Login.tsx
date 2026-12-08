import { useEffect, useState, type FormEvent } from "react";
import {
  GoogleAuthProvider,
  createUserWithEmailAndPassword,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signInWithPopup,
} from "firebase/auth";
import { FirebaseError } from "firebase/app";
import { auth } from "./firebase";
import { useUser } from "./auth";
import { safeNext } from "./redirect";
import { field } from "./ui";

const messages: Record<string, string> = {
  "auth/invalid-credential": "Wrong email or password.",
  "auth/email-already-in-use": "An account with this email already exists. Log in instead.",
  "auth/weak-password": "Use a password of at least 6 characters.",
  "auth/invalid-email": "Enter a valid email address.",
  "auth/too-many-requests": "Too many attempts. Wait a minute and try again.",
  "auth/popup-closed-by-user": "Google sign-in was closed before it finished.",
  "auth/network-request-failed": "Network error. Check your connection.",
};
// Full-width buttons for the login card; 44px tall on touch like every control (ADR-0048).
const wideBtn = "flex w-full cursor-pointer items-center justify-center gap-3 rounded-sm px-4 py-2.5 font-semibold disabled:cursor-progress disabled:opacity-60 max-[680px]:min-h-11";
const primaryBtn = `${wideBtn} bg-storm-primary-fill text-white hover:bg-storm-primary-fill-hover`;
const outlineBtn = `${wideBtn} text-storm-text shadow-[inset_0_0_0_1px_var(--color-storm-border-control)] hover:bg-storm-raised hover:shadow-[inset_0_0_0_1px_var(--color-storm-border-strong)]`;
const textBtn = "cursor-pointer rounded-sm text-storm-primary hover:underline";
const label = "block text-storm-sm font-semibold text-storm-text-secondary";

const explain = (e: unknown) =>
  e instanceof FirebaseError ? (messages[e.code] ?? `Sign-in failed (${e.code}).`) : "Something went wrong.";

export default function Login() {
  const user = useUser();
  const next = safeNext(new URLSearchParams(window.location.search).get("next"));
  const [mode, setMode] = useState<"login" | "signup">(new URLSearchParams(window.location.search).has("signup") ? "signup" : "login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => { document.title = "Log in · ClosedSnow"; }, []);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    run(async () => {
      await (mode === "login"
        ? signInWithEmailAndPassword(auth, email, password)
        : createUserWithEmailAndPassword(auth, email, password));
      window.location.assign(next);
    });
  };

  const reset = () =>
    run(async () => {
      if (!email) throw new FirebaseError("auth/invalid-email", "");
      await sendPasswordResetEmail(auth, email);
      setNotice("If that email has an account, a reset link is on its way.");
    });

  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm rounded-sm border border-storm-border bg-storm-panel p-8 shadow-panel">
        <a href="/" className="block text-center text-xl font-bold tracking-tight text-storm-text">
          ClosedSnow
        </a>

        {user === undefined ? (
          <p role="status" className="mt-8 text-center text-storm-text-secondary">Loading…</p>
        ) : user ? (
          <div className="mt-8 text-center">
            <p className="text-storm-text-secondary">Signed in as</p>
            <p className="font-semibold break-all">{user.email}</p>
            <a href={next} className={`mt-6 ${primaryBtn}`}>
              Continue
            </a>
            <button onClick={() => { void user.signOut(); }} className={`mt-3 text-sm ${textBtn}`}>
              Sign out
            </button>
          </div>
        ) : (
          <>
            <h1 className="mt-6 text-center text-2xl font-bold">
              {mode === "login" ? "Log in" : "Create your free account"}
            </h1>

            <button
              type="button"
              disabled={busy}
              onClick={() => run(async () => { await signInWithPopup(auth, new GoogleAuthProvider()); window.location.assign(next); })}
              className={`mt-6 ${outlineBtn}`}
            >
              <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
                <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.6 17.7 9.5 24 9.5z" />
                <path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.3 5.5-4.8 7.2l7.5 5.8c4.4-4.1 7.1-10.1 7.1-17.5z" />
                <path fill="#FBBC05" d="M10.5 28.7a14.5 14.5 0 0 1 0-9.4l-7.9-6.1a24 24 0 0 0 0 21.6l7.9-6.1z" />
                <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.5-5.8c-2.1 1.4-4.9 2.3-8.4 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.1C6.5 42.6 14.6 48 24 48z" />
              </svg>
              Continue with Google
            </button>

            <p className="my-5 text-center text-xs uppercase tracking-wide text-storm-text-muted">or with email</p>

            <form onSubmit={submit} className="space-y-4">
              <label className={label}>
                Email
                <input
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className={`${field} font-normal`}
                />
              </label>
              <label className={label}>
                Password
                <input
                  type="password"
                  required
                  minLength={6}
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className={`${field} font-normal`}
                />
              </label>
              <p role="alert" className="min-h-5 text-sm text-storm-critical">{error}</p>
              {notice && <p role="status" className="text-sm text-storm-positive">{notice}</p>}
              <button
                type="submit"
                disabled={busy}
                className={primaryBtn}
              >
                {mode === "login" ? "Log in" : "Create account"}
              </button>
            </form>

            <div className="mt-5 flex justify-between text-sm">
              <button
                type="button"
                onClick={() => { setMode(mode === "login" ? "signup" : "login"); setError(""); setNotice(""); }}
                className={textBtn}
              >
                {mode === "login" ? "Create an account" : "I have an account"}
              </button>
              {mode === "login" && (
                <button type="button" onClick={reset} className={textBtn}>
                  Forgot password?
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </main>
  );
}
