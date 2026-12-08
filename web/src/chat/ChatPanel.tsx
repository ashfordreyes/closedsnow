import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useUser } from "../auth";
import { RATINGS, type MapAction, type Rating } from "./contract";
import { PROMPT_LIMIT, useChat } from "./useChat";
import type { StoredMessage } from "./storage";
import Icon from "../map/components/Icon";
import { btnFilled, btnOutline, iconBtn } from "../map/ui";

const prompts = [
  "Massanutten or Wintergreen this Saturday? Intermediate, want groomers.",
  "Is it cold enough to make snow at Massanutten tonight?",
  "Which trails hold up best on a sunny afternoon?",
];

const loginPath = "/login?next=/";

function safeUrl(value: string, key: string) {
  try {
    const url = new URL(value, window.location.href);
    if (!["http:", "https:"].includes(url.protocol)) return "";
    if (key === "src" && url.protocol !== "https:" && url.origin !== window.location.origin) return "";
    return url.href;
  } catch {
    return "";
  }
}

/** Webcam frames need the login, which an <img> tag cannot send, so fetch them with the token and show a blob. */
function GuideImage({ src, alt }: { src: string; alt: string }) {
  const user = useUser();
  const guarded = new URL(src, window.location.href).pathname.startsWith("/api/v1/webcam/");
  const [shown, setShown] = useState<string | null>(guarded ? null : src);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!guarded || !user) return;
    let url: string | undefined;
    let cancelled = false;
    user.getIdToken()
      .then((token) => fetch(src, { headers: { Authorization: `Bearer ${token}` } }))
      .then((response) => (response.ok ? response.blob() : Promise.reject(new Error("image"))))
      .then((blob) => { if (!cancelled) { url = URL.createObjectURL(blob); setShown(url); } })
      .catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; if (url) URL.revokeObjectURL(url); };
  }, [guarded, src, user]);

  if (failed) return <span>{alt} (image unavailable)</span>;
  if (!shown) return <span role="status" className="text-storm-sm text-storm-text-muted">Loading image…</span>;
  return (
    <a href={shown} target="_blank" rel="noopener noreferrer" className="block max-w-xl rounded-lg">
      <img src={shown} alt={alt} className="h-auto w-full rounded-lg" />
    </a>
  );
}

function Markdown({ content }: { content: string }) {
  return (
    <div className="min-w-0 space-y-3 wrap-anywhere [&_blockquote]:border-l-2 [&_blockquote]:border-storm-primary [&_blockquote]:pl-3 [&_h1]:font-bold [&_h2]:font-bold [&_h3]:font-semibold [&_li]:mt-1 [&_ol]:list-decimal [&_ol]:pl-6 [&_ul]:list-disc [&_ul]:pl-6 [&_pre]:overflow-auto [&_th]:text-left [&_th]:bg-storm-raised [&_th]:p-2 [&_td]:border-b [&_td]:border-storm-border-subtle [&_td]:p-2">
      <ReactMarkdown
        skipHtml
        remarkPlugins={[remarkGfm]}
        urlTransform={safeUrl}
        components={{
          a: ({ node, href, children }) => href && !node?.children.some((child) => child.type === "element" && child.tagName === "img") ? (
            <a href={href} target="_blank" rel="noopener noreferrer" className="text-storm-primary underline">{children}</a>
          ) : <>{children}</>,
          img: ({ src, alt }) => src ? <GuideImage src={src} alt={alt ?? ""} /> : <>{alt}</>,
          table: ({ children }) => <div className="overflow-x-auto"><table>{children}</table></div>,
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}

function Typing() {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-storm-text-secondary">
      <span aria-hidden="true" className="size-2 rounded-full bg-storm-primary motion-safe:animate-pulse" />
      Thinking…
    </span>
  );
}

const ratingLabels: Record<Rating, string> = { bad: "Bad", fine: "Fine", good: "Good" };

/** "How was this answer?" under a sampled answer (ADR-0049). Only the score and turn id are sent. */
function RatingPrompt({ rate }: { rate: (choice: Rating | "dismissed") => Promise<void> }) {
  const [state, setState] = useState<"idle" | "sending" | "failed">("idle");

  async function choose(choice: Rating | "dismissed") {
    setState("sending");
    try {
      await rate(choice);
    } catch {
      setState("failed");
    }
  }

  return (
    <div role="group" aria-labelledby="rating-question" className="mt-3 flex flex-wrap items-center gap-2 rounded-sm border border-storm-border-subtle px-3 py-2">
      <span id="rating-question" className="mr-auto text-storm-text-secondary">How was this answer?</span>
      {RATINGS.map((rating) => (
        <button key={rating} type="button" className={`${btnOutline} py-1 disabled:opacity-50`} disabled={state === "sending"} onClick={() => void choose(rating)}>
          {ratingLabels[rating]}
        </button>
      ))}
      <button type="button" className={iconBtn} aria-label="Dismiss rating" title="Dismiss" disabled={state === "sending"} onClick={() => void choose("dismissed")}>
        <Icon d="M6 6l12 12M18 6 6 18" />
      </button>
      {state === "failed" && <p role="alert" className="w-full text-xs text-storm-critical">Your rating was not sent. Try again.</p>}
    </div>
  );
}

function Message({ message, retry, busy, rate }: { message: StoredMessage; retry: () => void; busy: boolean; rate: (choice: Rating | "dismissed") => Promise<void> }) {
  if (message.role === "user") {
    return (
      <article aria-label="You" className="ml-auto max-w-[85%] rounded-lg rounded-br-sm bg-storm-raised px-3 py-2 leading-relaxed wrap-anywhere whitespace-pre-wrap">
        {message.content}
      </article>
    );
  }
  return (
    <article aria-label="ClosedSnow Guide" className="mr-auto max-w-full leading-relaxed">
      {message.content && <Markdown content={message.content} />}
      {message.error && (
        <div className="mt-2 rounded-sm border border-storm-critical/50 bg-storm-canvas p-3 text-storm-sm text-storm-critical">
          {message.error.status === 401 ? (
            <p>Your session expired. <a className="font-semibold underline" href={loginPath}>Log in again.</a></p>
          ) : <p>{message.error.message}</p>}
          <button type="button" className="mt-2 rounded font-semibold underline disabled:opacity-50" disabled={busy} onClick={retry}>Retry</button>
        </div>
      )}
      {message.feedback === "ask" && <RatingPrompt rate={rate} />}
      {message.feedback && message.feedback !== "ask" && message.feedback !== "dismissed" && (
        <p className="mt-2 text-xs text-storm-text-muted">Thanks for rating this answer.</p>
      )}
    </article>
  );
}

type User = NonNullable<ReturnType<typeof useUser>>;

function Account({ user }: { user: User }) {
  const [signOutError, setSignOutError] = useState(false);
  return (
    <details className="relative">
      <summary
        aria-label={`Account, ${user.email ?? "signed in"}`}
        className="grid size-9 cursor-pointer list-none place-items-center rounded-full bg-storm-raised text-sm font-bold text-storm-primary hover:bg-storm-border [&::-webkit-details-marker]:hidden"
      >
        {(user.email?.[0] ?? "A").toUpperCase()}
      </summary>
      <div className="absolute right-0 top-full z-10 mt-2 w-56 rounded-sm border border-storm-border bg-storm-panel p-3 shadow-panel">
        <p className="mb-2 break-all px-2 text-storm-sm text-storm-text-secondary">{user.email}</p>
        <button type="button" className="w-full rounded-sm px-2 py-2 text-left text-storm-sm font-semibold hover:bg-storm-raised" onClick={() => { void user.signOut().catch(() => setSignOutError(true)); }}>
          Sign out
        </button>
        {signOutError && <p role="status" className="px-2 pt-2 text-storm-sm text-storm-critical">Could not sign out. Try again.</p>}
      </div>
    </details>
  );
}


function Header({ user, onClose, history }: { user?: User; onClose: () => void; history?: { open: boolean; toggle: () => void; newChat: () => void } }) {
  return (
    <header className="flex h-[var(--masthead-height,56px)] flex-none items-center gap-1 border-b border-storm-border-subtle px-3">
      <h2 className="mr-auto text-base font-bold">Guide</h2>
      {history && (
        <>
          <button type="button" className={iconBtn} aria-label="New chat" title="New chat" onClick={history.newChat}><Icon d="M12 5v14M5 12h14" /></button>
          <button type="button" className={iconBtn} aria-label="Conversation history" aria-pressed={history.open} title="History" onClick={history.toggle}><Icon d="M12 7v5l3 2M3 12a9 9 0 1 0 3-6.7M3 4v4h4" /></button>
        </>
      )}
      {user && <Account user={user} />}
      <button type="button" className={iconBtn} aria-label="Hide chat" title="Hide chat" onClick={onClose}><Icon d="M6 6l12 12M18 6 6 18" /></button>
    </header>
  );
}

function Session({ user, onClose, onMapActions }: { user: User; onClose: () => void; onMapActions: (actions: MapAction[]) => void }) {
  const chat = useChat(user, onMapActions);
  const [historyOpen, setHistoryOpen] = useState(false);
  const scrollArea = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const stopButton = useRef<HTMLButtonElement>(null);
  const follow = useRef(true);
  const returnFocus = useRef(false);

  useLayoutEffect(() => {
    if (scrollArea.current && follow.current) scrollArea.current.scrollTop = scrollArea.current.scrollHeight;
  }, [chat.conversation, chat.pending, historyOpen]);

  useLayoutEffect(() => {
    const input = composer.current;
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${input.scrollHeight}px`;
  }, [chat.draft]);

  useEffect(() => {
    if (!returnFocus.current) return;
    if (chat.busy) stopButton.current?.focus();
    else {
      returnFocus.current = false;
      composer.current?.focus();
    }
  }, [chat.busy]);

  function send(prompt = chat.draft) {
    if (chat.busy || !prompt.trim()) return;
    returnFocus.current = true;
    follow.current = true;
    setHistoryOpen(false);
    chat.send(prompt);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    send();
  }

  const messages = chat.conversation?.messages ?? [];

  function liveReply() {
    return (
      <div inert aria-hidden="true" className="mr-auto max-w-full space-y-2 leading-relaxed">
        {chat.pending?.content && <Markdown content={chat.pending.content} />}
        <Typing />
      </div>
    );
  }

  return (
    <>
      <Header
        user={user}
        onClose={onClose}
        history={{
          open: historyOpen,
          toggle: () => setHistoryOpen(!historyOpen),
          newChat: () => { chat.newChat(); setHistoryOpen(false); composer.current?.focus(); },
        }}
      />
      <div
        className="min-h-0 flex-1 overflow-y-auto px-4"
        ref={scrollArea}
        onScroll={(event) => {
          const element = event.currentTarget;
          follow.current = element.scrollHeight - element.scrollTop - element.clientHeight < 60;
        }}
      >
        {historyOpen ? (
          <section aria-label="Conversation history" className="py-4">
            {chat.conversations.length === 0 ? <p className="text-storm-sm text-storm-text-secondary">No past chats yet.</p> : (
              <ul className="space-y-1">
                {chat.conversations.map((conversation) => (
                  <li key={conversation.id} className="flex min-w-0 rounded-sm hover:bg-storm-raised has-aria-current:bg-storm-raised">
                    <button
                      type="button"
                      aria-current={chat.conversation?.id === conversation.id ? "true" : undefined}
                      title={conversation.title}
                      className="min-w-0 flex-1 truncate rounded-l-sm px-2.5 py-2 text-left text-storm-sm"
                      onClick={() => { follow.current = true; chat.select(conversation.id); setHistoryOpen(false); }}
                    >
                      {conversation.title}
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete chat: ${conversation.title}`}
                      className="rounded-r-sm px-2.5 text-storm-text-muted hover:text-storm-critical"
                      onClick={() => { if (window.confirm("Delete this chat?")) chat.remove(conversation.id); }}
                    >
                      <Icon d="M3 6h18M9 6V3h6v3m4 0-1 15H6L5 6m5 3v8m4-8v8" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        ) : !messages.length ? (
          <section aria-labelledby="guide-suggestions" className="py-5">
            <p className="text-storm-sm leading-relaxed text-storm-text-secondary">
              Conditions, forecasts and webcam photos for Massanutten and Wintergreen.
            </p>
            <h3 id="guide-suggestions" className="mt-5 text-xs font-semibold text-storm-text-secondary">Try asking</h3>
            <div className="mt-2 grid gap-2">
              {prompts.map((prompt) => (
                <button key={prompt} type="button" disabled={chat.busy} onClick={() => send(prompt)} className="cursor-pointer rounded-sm border border-storm-border-control px-3 py-2.5 text-left text-storm-sm text-storm-text hover:border-storm-border-strong hover:bg-storm-raised disabled:opacity-50">
                  {prompt}
                </button>
              ))}
            </div>
          </section>
        ) : (
          <section role="log" aria-label="Chat messages" aria-live="polite" className="flex flex-col gap-5 py-4 text-storm-sm">
            {messages.map((message, index) => chat.pending?.index === index ? (
              <div key={index}>{liveReply()}</div>
            ) : (
              <Message
                key={index}
                message={message}
                busy={chat.busy}
                retry={() => { returnFocus.current = true; chat.retry(index); }}
                // The prompt disappears once answered, so focus goes back to the composer.
                rate={async (choice) => { await chat.rate(index, choice); composer.current?.focus(); }}
              />
            ))}
            {chat.pending?.index === messages.length && liveReply()}
          </section>
        )}
        <p role="status" className="sr-only">{chat.pending ? "The guide is responding." : ""}</p>
      </div>

      <form className="flex-none border-t border-storm-border-subtle px-3 py-3" onSubmit={submit}>
        {chat.storageNotice && (
          <p role="status" className="mb-2 rounded-sm bg-storm-raised px-3 py-2 text-storm-sm">
            This browser could not save chat history. Your conversation is available while this page stays open.
          </p>
        )}
        <div className="flex items-end gap-2 rounded-sm border border-storm-border-control bg-storm-canvas p-2 focus-within:border-storm-primary-strong">
          <textarea
            ref={composer}
            aria-label="Message the ClosedSnow Guide"
            aria-describedby={chat.draft.length >= 1800 ? "chat-character-count" : undefined}
            className="max-h-[25dvh] min-h-9 min-w-0 flex-1 resize-none bg-transparent px-1 py-1.5 text-storm-sm leading-5 text-storm-text placeholder:text-storm-text-muted focus:outline-none"
            rows={1}
            maxLength={PROMPT_LIMIT}
            placeholder="Ask about ski conditions…"
            disabled={chat.busy}
            value={chat.draft}
            onChange={(event) => chat.updateDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
              event.preventDefault();
              send();
            }}
          />
          {chat.busy ? (
            <button ref={stopButton} type="button" className={btnOutline} onClick={chat.stop}>Stop</button>
          ) : (
            <button type="submit" className={`${btnFilled} disabled:opacity-50`} disabled={!chat.draft.trim()}>Send</button>
          )}
        </div>
        {chat.draft.length >= 1800 && (
          <p id="chat-character-count" className="mt-1 text-right text-xs text-storm-text-muted">{chat.draft.length} / {PROMPT_LIMIT}</p>
        )}
        <p className="mt-2 text-center text-xs text-storm-text-muted">Check conditions before you go.</p>
      </form>
    </>
  );
}

/** The guide, docked beside the map. Signing in is required to chat; the map stays public (ADR-0032). */
export default function ChatPanel({ onClose, onMapActions }: { onClose: () => void; onMapActions: (actions: MapAction[]) => void }) {
  const user = useUser();
  if (user) return <Session key={user.uid} user={user} onClose={onClose} onMapActions={onMapActions} />;
  return (
    <>
      <Header onClose={onClose} />
      <div className="flex-1 px-4 py-5">
        {user === undefined ? <p role="status">Loading…</p> : (
          <section>
            <p className="text-storm-sm leading-relaxed text-storm-text-secondary">Log in to ask where to ski at Massanutten or Wintergreen today.</p>
            <div className="mt-5 flex flex-wrap gap-2">
              <a className={btnFilled} href={loginPath}>Log in</a>
              <a className={btnOutline} href="/login?signup&next=/">Create free account</a>
            </div>
          </section>
        )}
      </div>
    </>
  );
}
