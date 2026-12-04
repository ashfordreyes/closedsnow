import type { ChatMessage } from "./contract";

export type StoredMessage = ChatMessage & {
  error?: { status: number; message: string };
};

export type Conversation = {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  messages: StoredMessage[];
};

type ChatStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

const MAX_CONVERSATIONS = 50;

export function storageKey(uid: string) {
  return `closedsnow:chats:v1:${uid}`;
}

function newestConversations(conversations: readonly Conversation[]) {
  return [...conversations].sort((a, b) => b.updatedAt - a.updatedAt).slice(0, MAX_CONVERSATIONS);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isStoredMessage(value: unknown): value is StoredMessage {
  if (!isRecord(value)) return false;
  const { role, content, error } = value;
  return (role === "assistant" || role === "user") &&
    typeof content === "string" &&
    (error === undefined ||
      (isRecord(error) && typeof error.status === "number" && typeof error.message === "string"));
}

function isConversation(value: unknown): value is Conversation {
  if (!isRecord(value)) return false;
  return typeof value.id === "string" &&
    typeof value.title === "string" &&
    typeof value.createdAt === "number" &&
    typeof value.updatedAt === "number" &&
    Array.isArray(value.messages) &&
    value.messages.every(isStoredMessage);
}

export function loadConversations(uid: string, storage?: ChatStorage): Conversation[] {
  const key = storageKey(uid);
  try {
    const target = storage ?? window.localStorage;
    const raw = target.getItem(key);
    if (raw === null) return [];

    try {
      const parsed: unknown = JSON.parse(raw);
      if (!Array.isArray(parsed) || !parsed.every(isConversation)) throw new Error("Invalid chat history");
      return newestConversations(parsed);
    } catch {
      // Keep the original in place if the browser cannot back it up.
      target.setItem(`${key}.corrupt`, raw);
      target.removeItem(key);
    }
  } catch {
    // Storage can be disabled or unavailable.
  }
  return [];
}

export function saveConversations(uid: string, items: readonly Conversation[], storage?: ChatStorage) {
  const key = storageKey(uid);
  const conversations = newestConversations(items);
  try {
    (storage ?? window.localStorage).setItem(key, JSON.stringify(conversations));
    return { conversations, persisted: true };
  } catch (error) {
    if (error instanceof Error && error.name === "QuotaExceededError" && conversations.length > 1) {
      const trimmed = conversations.slice(0, -1);
      try {
        (storage ?? window.localStorage).setItem(key, JSON.stringify(trimmed));
        return { conversations: trimmed, persisted: true };
      } catch {
        // Retain all conversations in memory when the fallback cannot be saved.
      }
    }
    return { conversations, persisted: false };
  }
}
