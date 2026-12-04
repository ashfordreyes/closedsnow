import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useUser } from "./auth";
import { PROMPT_LIMIT, useChat } from "./chat/useChat";
import type { StoredMessage } from "./chat/storage";

const prompts = [
  "Massanutten or Wintergreen this Saturday? Intermediate, want groomers.",
  "Is it cold enough to make snow at Massanutten tonight?",
  "Which trails hold up best on a sunny afternoon?",
];

const loginPath = "/login?next=/";
const primary = "inline-flex items-center justify-center rounded-lg bg-glacier-dark px-4 py-2.5 text-sm font-semibold text-white hover:bg-ink disabled:opacity-50";
const outline = "inline-flex items-center justify-center rounded-lg border border-glacier-dark px-4 py-2.5 text-sm font-semibold text-glacier-dark hover:bg-frost";

function RadarIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <circle cx="12" cy="12" r="9" />
      <path d="M15.5 8.5a5 5 0 1 1-7 7 5 5 0 0 1 0-7m3.5 3.5 7-7" strokeLinecap="round" />
      <circle cx="12" cy="12" r="1" fill="currentColor" />
    </svg>
  );
}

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

function Markdown({ content }: { content: string }) {
  return (
    <div className="min-w-0 space-y-3 wrap-anywhere [&_blockquote]:border-l-2 [&_blockquote]:border-glacier [&_blockquote]:pl-3 [&_h1]:font-bold [&_h2]:font-bold [&_h3]:font-semibold [&_li]:mt-1 [&_ol]:list-decimal [&_ol]:pl-6 [&_ul]:list-disc [&_ul]:pl-6 [&_pre]:overflow-auto [&_th]:text-left [&_th]:bg-frost [&_th]:p-2 [&_td]:border-b [&_td]:border-slate-200 [&_td]:p-2">
      <ReactMarkdown
        skipHtml
        remarkPlugins={[remarkGfm]}
        urlTransform={safeUrl}
        components={{
          a: ({ node, href, children }) => href && !node?.children.some((child) => child.type === "element" && child.tagName === "img") ? (
            <a href={href} target="_blank" rel="noopener noreferrer" className="text-glacier-dark underline">{children}</a>
          ) : <>{children}</>,
          img: ({ src, alt }) => src ? (
            <a href={src} target="_blank" rel="noopener noreferrer" className="inline-block max-w-full rounded-lg">
              <img src={src} alt={alt ?? ""} className="max-w-full rounded-lg" />
            </a>
          ) : <>{alt}</>,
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
    <span className="inline-flex items-center gap-2 text-sm text-slate-600">
      <span aria-hidden="true" className="size-2 rounded-full bg-glacier motion-safe:animate-pulse" />
      Thinking…
    </span>
  );
}

function Message({ message, retry, busy }: { message: StoredMessage; retry: () => void; busy: boolean }) {
  if (message.role === "user") {
    return (
      <article aria-label="You" className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm bg-frost px-4 py-3 leading-relaxed wrap-anywhere whitespace-pre-wrap">
        {message.content}
      </article>
    );
  }
  return (
    <article aria-label="ClosedSnow Guide" className="mr-auto max-w-full leading-relaxed">
      {message.content && <Markdown content={message.content} />}
      {message.error && (
        <div className="mt-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          {message.error.status === 401 ? (
            <p>Your session expired. <a className="font-semibold underline" href={loginPath}>Log in again.</a></p>
          ) : <p>{message.error.message}</p>}
          <button type="button" className="mt-2 rounded font-semibold underline disabled:opacity-50" disabled={busy} onClick={retry}>Retry</button>
        </div>
      )}
    </article>
  );
}

type User = NonNullable<ReturnType<typeof useUser>>;

function ChatHeader({ user, menuOpen, toggleMenu }: { user: User | null | undefined; menuOpen?: boolean; toggleMenu?: () => void }) {
  const [signOutError, setSignOutError] = useState(false);
  return (
    <header className="relative z-20 flex min-h-16 shrink-0 items-center gap-3 border-b border-slate-200 bg-white px-3 sm:px-6">
      {toggleMenu && (
        <button
          type="button"
          aria-label="Conversation history"
          aria-expanded={menuOpen}
          aria-controls="chat-history"
          onClick={toggleMenu}
          className="rounded-lg border border-slate-300 p-2 text-ink lg:hidden"
        >
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M3 5h18M3 12h18M3 19h18" />
          </svg>
        </button>
      )}
      <a href="/about" className="mr-auto rounded text-lg font-bold tracking-tight sm:text-xl">
        Closed<span className="text-glacier-dark">Snow</span>
      </a>
      <a href="/map" className={`${outline} gap-1.5 px-2.5 whitespace-nowrap sm:gap-2 sm:px-4`}>
        <RadarIcon /> Storm Watch
      </a>
      {user && (
        <details className="relative">
          <summary
            aria-label={`Account, ${user.email ?? "signed in"}`}
            className="flex size-9 cursor-pointer list-none items-center justify-center rounded-full bg-frost text-sm font-bold text-glacier-dark hover:bg-slate-200 [&::-webkit-details-marker]:hidden"
          >
            {(user.email?.[0] ?? "A").toUpperCase()}
          </summary>
          <div className="absolute right-0 top-full mt-2 w-56 rounded-xl border border-slate-200 bg-white p-3 shadow-lg">
            <p className="mb-2 break-all px-2 text-sm text-slate-700">{user.email}</p>
            <button
              type="button"
              className="w-full rounded-lg px-2 py-2 text-left text-sm font-semibold hover:bg-frost"
              onClick={() => { void user.signOut().catch(() => setSignOutError(true)); }}
            >
              Sign out
            </button>
            {signOutError && <p role="status" className="px-2 pt-2 text-sm text-red-800">Could not sign out. Try again.</p>}
          </div>
        </details>
      )}
    </header>
  );
}

function ChatWorkspace({ user }: { user: User }) {
  const chat = useChat(user);
  const [menuOpen, setMenuOpen] = useState(false);
  const scrollArea = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const stopButton = useRef<HTMLButtonElement>(null);
  const follow = useRef(true);
  const returnFocus = useRef(false);

  useLayoutEffect(() => {
    if (scrollArea.current && follow.current) {
      scrollArea.current.scrollTop = scrollArea.current.scrollHeight;
    }
  }, [chat.conversation, chat.pending]);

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
    chat.send(prompt);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    send();
  }

  const empty = !chat.conversation?.messages.length;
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
      <ChatHeader user={user} menuOpen={menuOpen} toggleMenu={() => setMenuOpen(!menuOpen)} />
      <div className="relative flex min-h-0 flex-1">
        <aside
          id="chat-history"
          aria-label="Conversation history"
          className={`${menuOpen ? "flex" : "hidden"} absolute inset-y-0 left-0 z-10 w-64 max-w-[85vw] shrink-0 flex-col border-r border-slate-200 bg-frost p-4 shadow-lg lg:static lg:flex lg:shadow-none`}
        >
          <button
            type="button"
            className="flex items-center justify-between rounded-lg border border-glacier-dark bg-white px-3 py-2.5 text-left text-sm font-semibold text-glacier-dark hover:bg-slate-50"
            onClick={() => {
              chat.newChat();
              setMenuOpen(false);
              composer.current?.focus();
            }}
          >
            New chat <span aria-hidden="true" className="text-lg leading-none">+</span>
          </button>
          {chat.conversations.length > 0 && (
            <ul className="mt-5 space-y-1 overflow-y-auto">
              {chat.conversations.map((conversation) => (
                <li key={conversation.id} className="flex min-w-0 rounded-lg hover:bg-white has-aria-current:bg-white">
                  <button
                    type="button"
                    aria-current={chat.conversation?.id === conversation.id ? "true" : undefined}
                    title={conversation.title}
                    className="min-w-0 flex-1 truncate rounded-l-lg py-2 pl-2.5 text-left text-sm"
                    onClick={() => {
                      follow.current = true;
                      chat.select(conversation.id);
                      setMenuOpen(false);
                    }}
                  >
                    {conversation.title}
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete chat: ${conversation.title}`}
                    className="rounded-r-lg px-2.5 text-slate-600 hover:bg-red-50 hover:text-red-900"
                    onClick={() => { if (window.confirm("Delete this chat?")) chat.remove(conversation.id); }}
                  >
                    <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
                      <path d="M3 6h18M9 6V3h6v3m4 0-1 15H6L5 6m5 3v8m4-8v8" />
                    </svg>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <main className="flex min-w-0 flex-1 flex-col">
          <div
            className="min-h-0 flex-1 overflow-y-auto px-4 sm:px-8"
            ref={scrollArea}
            onScroll={(event) => {
              const element = event.currentTarget;
              follow.current = element.scrollHeight - element.scrollTop - element.clientHeight < 60;
            }}
          >
            {empty ? (
              <section className="mx-auto flex min-h-full max-w-2xl flex-col justify-center py-9">
                <h1 className="text-3xl font-bold tracking-tight sm:text-5xl">ClosedSnow Guide</h1>
                <p className="mt-3 max-w-xl text-base leading-relaxed text-slate-700 sm:text-lg">
                  Find out where to ski at Massanutten or Wintergreen, with conditions and webcam photos.
                </p>
                <div className="mt-6 grid gap-2.5 sm:mt-8">
                  {prompts.map((prompt) => (
                    <button key={prompt} type="button" disabled={chat.busy} onClick={() => send(prompt)} className="rounded-xl border border-slate-300 px-4 py-3 text-left text-sm text-glacier-dark hover:border-glacier hover:bg-frost disabled:opacity-50">
                      {prompt}
                    </button>
                  ))}
                </div>
              </section>
            ) : (
              <section role="log" aria-label="Chat messages" aria-live="polite" className="mx-auto flex max-w-2xl flex-col gap-5 py-5 sm:py-8">
                {messages.map((message, index) => chat.pending?.index === index ? (
                  <div key={index}>{liveReply()}</div>
                ) : (
                  <Message
                    key={index}
                    message={message}
                    retry={() => {
                      returnFocus.current = true;
                      chat.retry(index);
                    }}
                    busy={chat.busy}
                  />
                ))}
                {chat.pending?.index === messages.length && liveReply()}
              </section>
            )}
            <p role="status" className="sr-only">{chat.pending ? "The guide is responding." : ""}</p>
          </div>

          <div className="border-t border-slate-200 bg-white px-4 py-3 sm:px-8">
            <form className="mx-auto max-w-2xl" onSubmit={submit}>
              {chat.storageNotice && (
                <p role="status" className="mb-2 rounded-lg bg-frost px-3 py-2 text-sm text-slate-800">
                  This browser could not save chat history. Your conversation is available while this page stays open.
                </p>
              )}
              <div className="flex items-end gap-2 rounded-xl border border-slate-400 bg-white p-2 focus-within:border-glacier-dark">
                <textarea
                  ref={composer}
                  aria-label="Message the ClosedSnow Guide"
                  aria-describedby={chat.draft.length >= 1800 ? "chat-character-count" : undefined}
                  className="min-h-10 max-h-[25dvh] min-w-0 flex-1 resize-none rounded-lg px-2 py-2 text-base leading-6"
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
                  <button ref={stopButton} type="button" className={outline} onClick={chat.stop}>Stop</button>
                ) : (
                  <button type="submit" className={primary} disabled={!chat.draft.trim()}>Send</button>
                )}
              </div>
              {chat.draft.length >= 1800 && (
                <p id="chat-character-count" className="mt-1 text-right text-xs text-slate-600">{chat.draft.length} / {PROMPT_LIMIT}</p>
              )}
              <p className="mt-2 text-center text-xs text-slate-600">
                Answers cite live station, forecast and webcam data. Check conditions before you go.
              </p>
            </form>
          </div>
        </main>
      </div>
    </>
  );
}

export default function Chat() {
  const user = useUser();
  useEffect(() => { document.title = "ClosedSnow Guide · ClosedSnow"; }, []);

  return (
    <div className="flex h-dvh flex-col bg-white text-ink [&_:is(a,button,textarea,summary):focus-visible]:outline-2 [&_:is(a,button,textarea,summary):focus-visible]:outline-offset-2 [&_:is(a,button,textarea,summary):focus-visible]:outline-glacier-dark">
      {user ? <ChatWorkspace key={user.uid} user={user} /> : (
        <>
          <ChatHeader user={user} />
          <main className="grid flex-1 place-items-center overflow-y-auto bg-frost px-5 py-8">
            {user === undefined ? <p role="status">Loading…</p> : (
              <section className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-7 sm:p-10">
                <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">ClosedSnow Guide</h1>
                <p className="mt-3 text-slate-700">Find out where to ski at Massanutten or Wintergreen today.</p>
                <div className="mt-6 flex flex-wrap gap-2">
                  <a className={primary} href={loginPath}>Log in</a>
                  <a className={outline} href="/login?signup&next=/">Create free account</a>
                </div>
              </section>
            )}
          </main>
        </>
      )}
    </div>
  );
}
