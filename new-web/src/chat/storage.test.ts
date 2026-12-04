import { describe, expect, it, vi } from "vitest";
import { loadConversations, saveConversations, storageKey, type Conversation } from "./storage";

function memoryStorage() {
  const data = new Map<string, string>();
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => { data.set(key, value); },
    removeItem: (key: string) => { data.delete(key); },
  };
}

function conversation(id: number): Conversation {
  return {
    id: String(id),
    title: `Chat ${id}`,
    createdAt: id,
    updatedAt: id,
    messages: [{ role: "user", content: "Where should I ski?" }],
  };
}

describe("chat history", () => {
  it("stores and reads each account under its own key", () => {
    const storage = memoryStorage();
    saveConversations("alice", [conversation(1)], storage);
    saveConversations("bob", [conversation(2)], storage);

    expect(storage.getItem("closedsnow:chats:v1:alice")).not.toBeNull();
    expect(loadConversations("alice", storage)).toEqual([conversation(1)]);
    expect(loadConversations("bob", storage)).toEqual([conversation(2)]);
    expect(loadConversations("charlie", storage)).toEqual([]);
  });

  it("keeps the fifty most recently updated conversations", () => {
    const storage = memoryStorage();
    const items = Array.from({ length: 52 }, (_, id) => conversation(id));
    saveConversations("user", items, storage);
    const saved = loadConversations("user", storage);

    expect(saved).toHaveLength(50);
    expect(saved[0].id).toBe("51");
    expect(saved.at(-1)?.id).toBe("2");
    expect(items).toHaveLength(52);
  });

  it("drops the oldest conversation and retries one time when storage is full", () => {
    const storage = memoryStorage();
    const actualSet = storage.setItem;
    storage.setItem = vi.fn(actualSet).mockImplementationOnce(() => {
      throw new DOMException("Quota exceeded", "QuotaExceededError");
    });

    expect(saveConversations("user", [conversation(1), conversation(2)], storage)).toEqual({
      conversations: [conversation(2)],
      persisted: true,
    });
    expect(storage.setItem).toHaveBeenCalledTimes(2);
    expect(loadConversations("user", storage)).toEqual([conversation(2)]);
  });

  it("returns the in-memory history when both quota writes fail", () => {
    const storage = memoryStorage();
    storage.setItem = vi.fn(() => { throw new DOMException("Quota exceeded", "QuotaExceededError"); });
    const items = [conversation(2), conversation(1)];

    expect(saveConversations("user", items, storage)).toEqual({ conversations: items, persisted: false });
    expect(storage.setItem).toHaveBeenCalledTimes(2);
  });

  it("preserves the original if the corruption backup cannot be written", () => {
    const storage = memoryStorage();
    const key = storageKey("user");
    const raw = "{broken";
    storage.setItem(key, raw);
    const actualSet = storage.setItem;
    storage.setItem = (key, value) => {
      if (key.endsWith(".corrupt")) throw new DOMException("Quota exceeded", "QuotaExceededError");
      actualSet(key, value);
    };

    expect(loadConversations("user", storage)).toEqual([]);
    expect(saveConversations("user", [conversation(1)], storage).persisted).toBe(false);
    expect(storage.getItem(key)).toBe(raw);
  });

  it.each(["{broken", '[{"messages":42}]'])("backs up corrupt history before resetting the active key (%s)", (raw) => {
    const storage = memoryStorage();
    const key = storageKey("user");
    storage.setItem(key, raw);

    expect(loadConversations("user", storage)).toEqual([]);
    expect(storage.getItem(key)).toBeNull();
    expect(storage.getItem(`${key}.corrupt`)).toBe(raw);
  });
});
