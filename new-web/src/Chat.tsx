import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { onAuthStateChanged, signOut, type User } from "firebase/auth";
import { auth } from "./firebase";

type Message = { role: "user" | "assistant"; text: string };

const examples = [
  "Going Saturday, intermediate, want park then bumps. Massanutten or Wintergreen?",
  "Which side of the mountain holds snow best in the morning?",
  "Can they make snow at Massanutten tonight?",
];

// Placeholder until the agent harness in api/ exists. Replace the body with a fetch to the
// OpenAI-style endpoint (ADR-0028); the page only needs the conversation in and one reply out.
async function askGuide(_conversation: Message[]): Promise<string> {
  await new Promise((resolve) => setTimeout(resolve, 600));
  return "The ClosedSnow Guide isn't connected yet. This chat page is ready, and answers will appear here once the guide is wired in.";
}

export default function Chat() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [waiting, setWaiting] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(
    () =>
      onAuthStateChanged(auth, (u) => {
        if (!u) window.location.replace("/login");
        else setUser(u);
      }),
    [],
  );

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, waiting]);

  const send = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || waiting) return;
    const next: Message[] = [...messages, { role: "user", text: trimmed }];
    setMessages(next);
    setDraft("");
    setWaiting(true);
    try {
      const reply = await askGuide(next);
      setMessages([...next, { role: "assistant", text: reply }]);
    } catch {
      setMessages([...next, { role: "assistant", text: "Something went wrong. Please try again." }]);
    } finally {
      setWaiting(false);
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    send(draft);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send(draft);
    }
  };

  if (!user) {
    return <p className="flex h-screen items-center justify-center text-slate-600">Loading…</p>;
  }

  return (
    <div className="flex h-screen flex-col">
      <header className="border-b border-slate-200">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-4 py-3">
          <a href="/" className="text-xl font-bold tracking-tight">
            Closed<span className="text-glacier">Snow</span>
          </a>
          <div className="flex items-center gap-4 text-sm">
            <span className="hidden max-w-48 truncate text-slate-600 sm:inline">{user.email}</span>
            <button
              onClick={() => signOut(auth).then(() => window.location.assign("/"))}
              className="font-medium text-glacier hover:underline"
            >
              Sign out
            </button>
          </div>
        </div>
      </header>

      <main className="flex-1 overflow-y-auto">
        <div className="mx-auto flex min-h-full max-w-3xl flex-col px-4 py-6">
          {messages.length === 0 ? (
            <div className="my-auto text-center">
              <h1 className="text-3xl font-bold tracking-tight">Where should you ski today?</h1>
              <p className="mt-2 text-slate-600">Tell me how you like to ski and which day.</p>
              <div className="mt-8 grid gap-3 text-left sm:grid-cols-3">
                {examples.map((example) => (
                  <button
                    key={example}
                    onClick={() => send(example)}
                    className="rounded-lg border border-slate-200 p-3 text-sm hover:border-glacier hover:bg-frost"
                  >
                    {example}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <ol className="space-y-6" aria-live="polite">
              {messages.map((m, i) => (
                <li key={i} className={m.role === "user" ? "flex justify-end" : "flex justify-start"}>
                  <p
                    className={
                      m.role === "user"
                        ? "max-w-[85%] whitespace-pre-wrap rounded-2xl bg-glacier px-4 py-2.5 text-white"
                        : "max-w-[85%] whitespace-pre-wrap rounded-2xl bg-frost px-4 py-2.5"
                    }
                  >
                    {m.text}
                  </p>
                </li>
              ))}
              {waiting && (
                <li className="flex justify-start">
                  <p className="rounded-2xl bg-frost px-4 py-2.5 text-slate-500" role="status">
                    Thinking…
                  </p>
                </li>
              )}
            </ol>
          )}
          <div ref={bottom} />
        </div>
      </main>

      <footer className="border-t border-slate-200 bg-white">
        <form onSubmit={onSubmit} className="mx-auto flex max-w-3xl items-end gap-2 px-4 py-3">
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onKeyDown}
            rows={1}
            placeholder="Ask about conditions, forecasts or where to ski"
            aria-label="Message"
            className="max-h-40 min-h-11 flex-1 resize-none rounded-xl border border-slate-300 px-3 py-2.5 [field-sizing:content]"
          />
          <button
            type="submit"
            disabled={waiting || !draft.trim()}
            className="h-11 rounded-xl bg-glacier px-4 font-semibold text-white hover:bg-glacier-dark disabled:opacity-50"
          >
            Send
          </button>
        </form>
        <p className="pb-3 text-center text-xs text-slate-500">
          Answers can be wrong. Check conditions on the mountain before you go.
        </p>
      </footer>
    </div>
  );
}
