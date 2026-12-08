import { RATINGS, type ChatMessage, type Rating } from "./contract";

/** "ask" shows the rating buttons under the answer; a rating or "dismissed" means they were answered. */
export type Feedback = "ask" | Rating | "dismissed";

export type StoredMessage = ChatMessage & {
  error?: { status: number; message: string };
  turnId?: string;
  feedback?: Feedback;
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
  const { role, content, error, turnId, feedback } = value;
  return (role === "assistant" || role === "user") &&
    typeof content === "string" &&
    (error === undefined ||
      (isRecord(error) && typeof error.status === "number" && typeof error.message === "string")) &&
    (turnId === undefined || typeof turnId === "string") &&
    (feedback === undefined || feedback === "ask" || feedback === "dismissed" || RATINGS.includes(feedback as Rating));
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

function readConversations(key: string, storage: ChatStorage): Conversation[] {
  const raw = storage.getItem(key);
  if (raw === null) return [];

  try {
    const parsed: unknown = JSON.parse(raw);
    if (Array.isArray(parsed) && parsed.every(isConversation)) return parsed;
  } catch {
    // A failed parse follows the same recovery path as invalid data.
  }

  storage.setItem(`${key}.corrupt`, raw);
  storage.removeItem(key);
  return [];
}

export function loadConversations(uid: string, storage?: ChatStorage): Conversation[] {
  try {
    return newestConversations(readConversations(storageKey(uid), storage ?? window.localStorage));
  } catch {
    // A browser may disable storage or lack space to make a corruption backup.
    return [];
  }
}

export function saveConversations(uid: string, items: readonly Conversation[], storage?: ChatStorage) {
  const key = storageKey(uid);
  const conversations = newestConversations(items);
  let target: ChatStorage;
  try {
    target = storage ?? window.localStorage;
    // A later write must also preserve the original if loading could not back it up.
    readConversations(key, target);
  } catch {
    return { conversations, persisted: false };
  }

  try {
    target.setItem(key, JSON.stringify(conversations));
    return { conversations, persisted: true };
  } catch (error) {
    if (error instanceof Error && error.name === "QuotaExceededError" && conversations.length > 1) {
      const trimmed = conversations.slice(0, -1);
      try {
        target.setItem(key, JSON.stringify(trimmed));
        return { conversations: trimmed, persisted: true };
      } catch {
        // Retain all conversations in memory when the fallback cannot be saved.
      }
    }
    return { conversations, persisted: false };
  }
}
