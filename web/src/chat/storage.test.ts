import { describe, expect, it } from "vitest";
import { loadConversations, saveConversations, storageKey, type Conversation } from "./storage";

class FakeStorage {
  data = new Map<string, string>();
  /** Throw QuotaExceededError whenever the total stored size would pass this many characters. */
  limit = Infinity;
  getItem(k: string) { return this.data.get(k) ?? null; }
  removeItem(k: string) { this.data.delete(k); }
  setItem(k: string, v: string) {
    const others = [...this.data].filter(([key]) => key !== k).reduce((n, [, val]) => n + val.length, 0);
    if (others + v.length > this.limit) throw new DOMException("full", "QuotaExceededError");
    this.data.set(k, v);
  }
}

const convo = (n: number, size = 1): Conversation => ({
  id: `c${n}`, title: `t${n}`, createdAt: n, updatedAt: n,
  messages: [{ role: "user", content: "x".repeat(size) }],
});

describe("chat storage", () => {
  it("scopes the key to the user", () => {
    expect(storageKey("alice")).toBe("closedsnow:chats:v1:alice");
    const store = new FakeStorage();
    saveConversations("alice", [convo(1)], store);
    expect(loadConversations("alice", store)).toHaveLength(1);
    expect(loadConversations("bob", store)).toEqual([]);
    expect([...store.data.keys()]).toEqual(["closedsnow:chats:v1:alice"]);
  });

  it("round-trips messages including error fields", () => {
    const store = new FakeStorage();
    const c: Conversation = { ...convo(1), messages: [{ role: "user", content: "hi" }, { role: "assistant", content: "", error: { status: 500, message: "bad" } }] };
    saveConversations("u", [c], store);
    expect(loadConversations("u", store)).toEqual([c]);
  });

  it("round-trips the turn id and rating state, and treats an unknown rating as corrupt", () => {
    const store = new FakeStorage();
    const c: Conversation = { ...convo(1), messages: [{ role: "assistant", content: "a", turnId: "f".repeat(32), feedback: "good" }, { role: "assistant", content: "b", feedback: "ask" }] };
    saveConversations("u", [c], store);
    expect(loadConversations("u", store)).toEqual([c]);
    store.setItem(storageKey("u"), JSON.stringify([{ ...c, messages: [{ role: "assistant", content: "a", feedback: "great" }] }]));
    expect(loadConversations("u", store)).toEqual([]);
  });

  it("keeps at most 50 conversations, dropping the oldest", () => {
    const store = new FakeStorage();
    const result = saveConversations("u", Array.from({ length: 60 }, (_, i) => convo(i)), store);
    expect(result.conversations).toHaveLength(50);
    const stored = loadConversations("u", store);
    expect(stored).toHaveLength(50);
    expect(stored[0].id).toBe("c59"); // newest first
    expect(stored.some((c) => c.id === "c0")).toBe(false);
    expect(stored.some((c) => c.id === "c9")).toBe(false);
    expect(stored.some((c) => c.id === "c10")).toBe(true);
  });

  it("drops the oldest conversation and retries once when storage is full", () => {
    const store = new FakeStorage();
    const items = [convo(3, 400), convo(2, 400), convo(1, 400)];
    store.limit = 2 * 400 + 600; // fits two, not three
    const result = saveConversations("u", items, store);
    expect(result.persisted).toBe(true);
    expect(result.conversations.map((c) => c.id)).toEqual(["c3", "c2"]);
    expect(loadConversations("u", store).map((c) => c.id)).toEqual(["c3", "c2"]);
  });

  it("keeps everything in memory and reports persisted:false if the retry also fails", () => {
    const store = new FakeStorage();
    store.limit = 10;
    const result = saveConversations("u", [convo(2, 400), convo(1, 400)], store);
    expect(result.persisted).toBe(false);
    expect(result.conversations).toHaveLength(2);
    expect(store.data.size).toBe(0);
  });

  it("reports persisted:false for a lone conversation that cannot fit", () => {
    const store = new FakeStorage();
    store.limit = 10;
    expect(saveConversations("u", [convo(1, 400)], store).persisted).toBe(false);
  });

  it("ignores corrupt data, does not crash, and keeps a copy under .corrupt", () => {
    for (const raw of ["{not json", '{"a":1}', '[{"id":1}]', '[{"id":"a","title":"t","createdAt":1,"updatedAt":1,"messages":[{"role":"system","content":"x"}]}]']) {
      const store = new FakeStorage();
      store.setItem(storageKey("u"), raw);
      expect(loadConversations("u", store)).toEqual([]);
      expect(store.getItem(`${storageKey("u")}.corrupt`)).toBe(raw);
    }
  });

  it("returns [] when storage is unavailable", () => {
    const broken = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() {} };
    expect(loadConversations("u", broken)).toEqual([]);
    expect(saveConversations("u", [convo(1)], broken).persisted).toBe(false);
  });

  it("removes corrupt data from the active key after backing it up", () => {
    const store = new FakeStorage();
    store.setItem(storageKey("u"), "{broken");
    expect(loadConversations("u", store)).toEqual([]);
    expect(store.getItem(storageKey("u"))).toBeNull();
    expect(store.getItem(`${storageKey("u")}.corrupt`)).toBe("{broken");
  });

  it("preserves the original if the corruption backup cannot be written", () => {
    const store = new FakeStorage();
    const key = storageKey("u");
    store.setItem(key, "{broken");
    const actualSet = store.setItem.bind(store);
    store.setItem = (k, v) => {
      if (k.endsWith(".corrupt")) throw new DOMException("full", "QuotaExceededError");
      actualSet(k, v);
    };
    expect(loadConversations("u", store)).toEqual([]);
    expect(saveConversations("u", [convo(1)], store).persisted).toBe(false);
    expect(store.getItem(key)).toBe("{broken");
  });
});
