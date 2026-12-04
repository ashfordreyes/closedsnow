import { useEffect, useRef, useState } from "react";
import { loadConversations, saveConversations, storageKey, type Conversation, type StoredMessage } from "./storage";
import { ChatError, streamChat } from "./stream";

export const PROMPT_LIMIT = 2000;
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
  if (status === 429) return { status, message: "The guide is busy. Wait a moment and try again." };
  if (status === 0) return { status, message: "Could not connect to the guide. Check your connection and try again." };
  return { status, message: "The guide could not finish its reply. Try again." };
}

function titleFor(prompt: string) {
  const chars = Array.from(prompt.replace(/\s+/g, " "));
  return chars.length > 40 ? `${chars.slice(0, 39).join("")}…` : chars.join("");
}

export function useChat(user: ChatUser) {
  const draftKey = `${storageKey(user.uid)}.draft`;
  const [draft, setDraft] = useState(() => {
    try {
      return (sessionStorage.getItem(draftKey) ?? "").slice(0, PROMPT_LIMIT);
    } catch {
      return "";
    }
  });
  const [conversations, setConversations] = useState(() => loadConversations(user.uid));
  const [selectedId, setSelectedId] = useState<string | null>(() => conversations[0]?.id ?? null);
  const [pending, setPending] = useState<PendingReply | null>(null);
  const [storageNotice, setStorageNotice] = useState(false);
  const current = useRef(conversations);
  const selected = useRef(selectedId);
  const request = useRef<AbortController | null>(null);
  const finishRequest = useRef<(() => void) | null>(null);

  useEffect(() => () => {
    const active = request.current;
    request.current = null;
    active?.abort();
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
  }

  function updateDraft(value: string, preserve = false) {
    setDraft(value.slice(0, PROMPT_LIMIT));
    try {
      if (preserve) sessionStorage.setItem(draftKey, value);
      else sessionStorage.removeItem(draftKey);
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

    function finish(error?: StoredMessage["error"]) {
      if (request.current !== controller) return;
      request.current = null;
      finishRequest.current = null;

      const latest = current.current.find((item) => item.id === id);
      if (latest) {
        const updated = [...latest.messages];
        if (content || error) {
          updated[index] = { role: "assistant", content, ...(error && { error }) };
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
      for await (const delta of streamChat(history, token, controller.signal)) {
        content += delta;
        setPending({ conversationId: id, index, content });
      }
      finish();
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
    const content = prompt.trim();
    if (!content || request.current) return;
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
    stop,
    select,
    newChat,
    remove,
  };
}
