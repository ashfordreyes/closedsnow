import { useEffect, useRef, useState } from "react";
import { loadConversations, saveConversations, storageKey, type Conversation, type StoredMessage } from "./storage";
import type { MapAction, Rating } from "./contract";
import { ChatError, sendRating, streamChat } from "./stream";

export const PROMPT_LIMIT = 2000;
/** Share of finished answers that ask "How was this answer?", at most once per conversation (ADR-0049). */
export const RATING_SAMPLE = 0.2;
export const SESSION_EXPIRED = "Your session expired. Log in again.";

type ChatUser = {
  uid: string;
  getIdToken: () => Promise<string | null>;
};

type PendingReply = {
  conversationId: string;
  index: number;
  content: string;
};

function errorForDisplay(error: unknown): NonNullable<StoredMessage["error"]> {
  const status = error instanceof ChatError ? error.status : 0;
  if (status === 401) return { status, message: SESSION_EXPIRED };
  // Limit refusals (ADR-0054) carry a message that says which limit and when to try again.
  if (status === 413 || status === 429 || status === 503 || status === 504) {
    return { status, message: error instanceof ChatError && error.message ? error.message : "The guide is busy. Wait a moment and try again." };
  }
  if (status === 0) return { status, message: "Could not connect to the guide. Check your connection and try again." };
  return { status, message: "The guide could not finish its reply. Try again." };
}

function asksForRating(messages: readonly StoredMessage[]) {
  return !messages.some((message) => message.feedback) && Math.random() < RATING_SAMPLE;
}

function titleFor(prompt: string) {
  const chars = Array.from(prompt.trim().replace(/\s+/g, " "));
  return chars.length > 40 ? `${chars.slice(0, 39).join("")}…` : chars.join("");
}

export function useChat(user: ChatUser, onMapActions?: (actions: MapAction[]) => void) {
  const mapActions = useRef(onMapActions);
  mapActions.current = onMapActions;
  const draftKey = `${storageKey(user.uid)}.draft`;
  const selectionKey = `${storageKey(user.uid)}.selected`;
  const [draft, setDraft] = useState(() => {
    try {
      return (sessionStorage.getItem(draftKey) ?? "").slice(0, PROMPT_LIMIT);
    } catch {
      return "";
    }
  });
  const [conversations, setConversations] = useState(() => loadConversations(user.uid));
  const [selectedId, setSelectedId] = useState<string | null>(() => {
    try {
      const saved = sessionStorage.getItem(selectionKey);
      if (saved === "") return null;
      if (saved && conversations.some((conversation) => conversation.id === saved)) return saved;
    } catch {
      // The newest conversation is still available when session storage is disabled.
    }
    return conversations[0]?.id ?? null;
  });
  const [pending, setPending] = useState<PendingReply | null>(null);
  const [storageNotice, setStorageNotice] = useState(false);
  const current = useRef(conversations);
  const selected = useRef(selectedId);
  const request = useRef<AbortController | null>(null);
  const finishRequest = useRef<(() => void) | null>(null);

  useEffect(() => {
    function finishOnNavigation() {
      request.current?.abort();
      finishRequest.current?.();
    }

    window.addEventListener("pagehide", finishOnNavigation);
    return () => {
      window.removeEventListener("pagehide", finishOnNavigation);
      const active = request.current;
      request.current = null;
      active?.abort();
    };
  }, []);

  function save(next: Conversation[]) {
    const result = saveConversations(user.uid, next);
    current.current = result.conversations;
    setConversations(result.conversations);
    if (!result.persisted) setStorageNotice(true);
  }

  function select(id: string | null) {
    selected.current = id;
    setSelectedId(id);
    try {
      sessionStorage.setItem(selectionKey, id ?? "");
    } catch {
      // The current selection is still available in memory.
    }
  }

  function updateDraft(value: string, preserve?: boolean) {
    const trimmed = value.slice(0, PROMPT_LIMIT);
    setDraft(trimmed);
    try {
      if (!trimmed || preserve === false) sessionStorage.removeItem(draftKey);
      else if (preserve || sessionStorage.getItem(draftKey) !== null) sessionStorage.setItem(draftKey, trimmed);
    } catch {
      // The draft is still available in the composer.
    }
  }

  async function reply(conversation: Conversation, index: number) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;

    const { id, messages } = conversation;
    const history = messages.slice(0, index).filter((message) => !message.error);
    const prompt = history.at(-1)?.content ?? "";
    let content = "";
    let turnId: string | undefined;

    /** `complete` is true only when the stream reached [DONE], so a stopped answer is never rated. */
    function finish(error?: StoredMessage["error"], complete = false) {
      if (request.current !== controller) return;
      request.current = null;
      finishRequest.current = null;

      const latest = current.current.find((item) => item.id === id);
      if (latest) {
        const updated = [...latest.messages];
        if (content || error) {
          const rateable = complete && content !== "" && turnId !== undefined;
          updated[index] = {
            role: "assistant",
            content,
            ...(error && { error }),
            ...(rateable && { turnId, ...(asksForRating(latest.messages) && { feedback: "ask" as const }) }),
          };
        } else if (index < updated.length) {
          updated.splice(index, 1);
        }
        save([
          { ...latest, updatedAt: Date.now(), messages: updated },
          ...current.current.filter((item) => item.id !== id),
        ]);
        if (error?.status === 401 && selected.current === id) updateDraft(prompt, true);
      }
      setPending(null);
    }

    finishRequest.current = () => finish();
    setPending({ conversationId: id, index, content });

    try {
      const token = await user.getIdToken();
      const onExtension = (extension: { mapActions: MapAction[]; turnId?: string }) => {
        if (request.current !== controller) return;
        turnId = extension.turnId ?? turnId;
        if (extension.mapActions.length) mapActions.current?.(extension.mapActions);
      };
      for await (const delta of streamChat(history, token, controller.signal, onExtension)) {
        if (request.current !== controller) return;
        content += delta;
        setPending({ conversationId: id, index, content });
      }
      finish(undefined, true);
    } catch (error) {
      if (controller.signal.aborted) finish();
      else finish(errorForDisplay(error));
    }
  }

  function stop() {
    request.current?.abort();
    finishRequest.current?.();
  }

  function send(prompt = draft) {
    const content = prompt.slice(0, PROMPT_LIMIT);
    if (!content.trim() || request.current) return;
    const now = Date.now();
    const previous = current.current.find((item) => item.id === selected.current);
    const last = previous?.messages.at(-1);
    if (previous && last?.error?.status === 401 && previous.messages.at(-2)?.content === content) {
      updateDraft("");
      void reply(previous, previous.messages.length - 1);
      return;
    }

    const conversation = previous ?? {
      id: crypto.randomUUID(),
      title: titleFor(content),
      createdAt: now,
      updatedAt: now,
      messages: [],
    };
    const updated: Conversation = {
      ...conversation,
      updatedAt: now,
      messages: [...conversation.messages, { role: "user", content }],
    };

    current.current = [updated, ...current.current.filter((item) => item.id !== updated.id)].slice(0, 50);
    setConversations(current.current);
    select(updated.id);
    updateDraft("");
    void reply(updated, updated.messages.length);
  }

  function retry(index: number) {
    const conversation = current.current.find((item) => item.id === selected.current);
    if (conversation?.messages[index]?.error) {
      if (conversation.messages[index].error.status === 401 && draft === conversation.messages[index - 1]?.content) {
        updateDraft("");
      }
      void reply(conversation, index);
    }
  }

  /** Answers the rating prompt under message `index`. A rating is sent first; it throws if the guide refuses it. */
  async function rate(index: number, choice: Rating | "dismissed") {
    const id = selected.current;
    const message = current.current.find((item) => item.id === id)?.messages[index];
    if (!id || message?.feedback !== "ask") return;
    if (choice !== "dismissed" && message.turnId) await sendRating(message.turnId, choice, await user.getIdToken());
    save(current.current.map((item) => item.id !== id ? item : {
      ...item,
      messages: item.messages.map((m, i) => (i === index ? { ...m, feedback: choice } : m)),
    }));
  }

  function newChat() {
    select(null);
    updateDraft("");
  }

  function remove(id: string) {
    const remaining = current.current.filter((item) => item.id !== id);
    if (selected.current === id) {
      select(remaining[0]?.id ?? null);
      updateDraft("");
    }
    save(remaining);
  }

  return {
    conversations,
    conversation: conversations.find((item) => item.id === selectedId),
    pending: pending?.conversationId === selectedId ? pending : null,
    busy: pending !== null,
    draft,
    updateDraft,
    storageNotice,
    send,
    retry,
    rate,
    stop,
    select,
    newChat,
    remove,
  };
}
