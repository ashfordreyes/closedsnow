import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatError, sendRating, streamChat } from "./stream";

const enc = new TextEncoder();

function sse(chunks: string[], init: ResponseInit = { status: 200 }) {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(enc.encode(chunk));
      controller.close();
    },
  });
  return new Response(body, { headers: { "Content-Type": "text/event-stream" }, ...init });
}

function mockFetch(response: Response | (() => Response)) {
  const fn = vi.fn(async () => (typeof response === "function" ? response() : response));
  vi.stubGlobal("fetch", fn);
  return fn;
}

async function collect(messages: { role: "user" | "assistant"; content: string }[] = [{ role: "user", content: "hi" }], token: string | null = "tok", signal = new AbortController().signal) {
  const out: string[] = [];
  for await (const delta of streamChat(messages, token, signal)) out.push(delta);
  return out;
}

const delta = (text: string) => `data: ${JSON.stringify({ choices: [{ delta: { content: text } }] })}\n\n`;

afterEach(() => vi.unstubAllGlobals());

describe("streamChat", () => {
  it("yields deltas and stops at [DONE]", async () => {
    mockFetch(sse([delta("Hello "), delta("world"), "data: [DONE]\n\n"]));
    expect(await collect()).toEqual(["Hello ", "world"]);
  });

  it("handles data lines split across network chunks, even mid-JSON and mid-CRLF", async () => {
    const line = delta("split text");
    mockFetch(sse([line.slice(0, 7), line.slice(7, 30), line.slice(30), delta("!").replace("\n\n", "\r\n\r\n"), "data: [DONE]\n\n"]));
    expect(await collect()).toEqual(["split text", "!"]);
  });

  it("ignores blank keep-alive lines and comments", async () => {
    mockFetch(sse(["\n\n", ": keep-alive\n\n", delta("a"), "\n", delta("b"), "data: [DONE]\n\n"]));
    expect(await collect()).toEqual(["a", "b"]);
  });

  it("passes the turn id and valid map actions to the callback and ignores bad ones", async () => {
    const event = (closedsnow: unknown) => `data: ${JSON.stringify({ choices: [{ delta: {} }], closedsnow })}\n\n`;
    const turnId = "a".repeat(32);
    mockFetch(sse([event({ turn_id: turnId, map_actions: [{ type: "focus", resort: "wintergreen" }, { type: "nope" }] }), delta("ok"), "data: [DONE]\n\n"]));
    const seen: unknown[] = [];
    const out: string[] = [];
    for await (const d of streamChat([{ role: "user", content: "x" }], "t", new AbortController().signal, (e) => seen.push(e))) out.push(d);
    expect(out).toEqual(["ok"]);
    expect(seen).toEqual([{ turnId, mapActions: [{ type: "focus", resort: "wintergreen" }] }]);
  });

  it("drops a malformed turn id", async () => {
    mockFetch(sse([`data: ${JSON.stringify({ choices: [{ delta: {} }], closedsnow: { turn_id: "../x" } })}\n\n`, "data: [DONE]\n\n"]));
    const seen: unknown[] = [];
    for await (const _ of streamChat([{ role: "user", content: "x" }], "t", new AbortController().signal, (e) => seen.push(e))) void _;
    expect(seen).toEqual([{ mapActions: [] }]);
  });

  it("does not edit numbers or whitespace", async () => {
    mockFetch(sse([delta("Summit 27.0°F, "), delta("wind  12.50 mph"), "data: [DONE]\n\n"]));
    expect((await collect()).join("")).toBe("Summit 27.0°F, wind  12.50 mph");
  });

  it("sends the contract body, caps history at 20, and adds the Bearer header", async () => {
    const fetchMock = mockFetch(sse(["data: [DONE]\n\n"]));
    const many = Array.from({ length: 25 }, (_, i) => ({ role: i % 2 ? ("assistant" as const) : ("user" as const), content: `m${i}` }));
    await collect(many, "abc");
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/v1/chat/completions");
    const body = JSON.parse(init.body as string);
    expect(body.model).toBe("closedsnow-guide");
    expect(body.stream).toBe(true);
    expect(body.messages).toHaveLength(20);
    expect(body.messages[0].content).toBe("m5");
    expect(Object.keys(body).sort()).toEqual(["messages", "model", "stream"]);
    expect(body.messages.some((m: { role: string }) => m.role === "system")).toBe(false);
    const headers = init.headers as Headers;
    expect(headers.get("Authorization")).toBe("Bearer abc");
    expect(headers.get("Accept")).toBe("text/event-stream");
  });

  it("sends no Authorization header without a token", async () => {
    const fetchMock = mockFetch(sse(["data: [DONE]\n\n"]));
    await collect(undefined, null);
    const init = (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect((init.headers as Headers).has("Authorization")).toBe(false);
  });

  it.each([401, 429, 500])("throws ChatError with status %i and the JSON message", async (status) => {
    mockFetch(new Response(JSON.stringify({ error: { message: `nope ${status}` } }), { status }));
    await expect(collect()).rejects.toMatchObject({ name: "ChatError", status, message: `nope ${status}` });
  });

  it("does not leak raw HTML from a non-JSON error response", async () => {
    mockFetch(new Response("<html>Bad Gateway</html>", { status: 502 }));
    const error = await collect().catch((e) => e);
    expect(error).toBeInstanceOf(ChatError);
    expect(error.status).toBe(502);
    expect(error.message).not.toContain("<html>");
  });

  it("throws ChatError for an error JSON inside the stream, after earlier deltas", async () => {
    mockFetch(sse([delta("partial"), `data: ${JSON.stringify({ error: { message: "mid-stream failure" } })}\n\n`]));
    const out: string[] = [];
    const run = (async () => { for await (const d of streamChat([{ role: "user", content: "x" }], "t", new AbortController().signal)) out.push(d); })();
    await expect(run).rejects.toMatchObject({ name: "ChatError", message: "mid-stream failure" });
    expect(out).toEqual(["partial"]);
  });

  it("throws when the stream ends without [DONE]", async () => {
    mockFetch(sse([delta("cut off")]));
    await expect(collect()).rejects.toBeInstanceOf(ChatError);
  });

  it("throws a status-0 ChatError when the network fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    await expect(collect()).rejects.toMatchObject({ name: "ChatError", status: 0 });
  });

  it("rethrows the abort reason instead of a ChatError when aborted mid-stream", async () => {
    const controller = new AbortController();
    // Like a real fetch body: aborting the request errors the stream.
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => new Response(new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(enc.encode(delta("one")));
        init.signal?.addEventListener("abort", () => c.error(init.signal?.reason));
      },
    }), { status: 200 })));
    const out: string[] = [];
    const run = (async () => {
      for await (const d of streamChat([{ role: "user", content: "x" }], "t", controller.signal)) {
        out.push(d);
        controller.abort();
      }
    })();
    const error = await run.catch((e) => e);
    expect(out).toEqual(["one"]);
    expect(error).not.toBeInstanceOf(ChatError);
    expect((error as Error).name).toBe("AbortError");
  });

  it("does not call fetch when already aborted", async () => {
    const fetchMock = mockFetch(sse(["data: [DONE]\n\n"]));
    const controller = new AbortController();
    controller.abort();
    await expect(collect(undefined, "t", controller.signal)).rejects.not.toBeInstanceOf(ChatError);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("decodes a UTF-8 character split across chunks and ignores events after [DONE]", async () => {
    const bytes = enc.encode(delta("28°F"));
    const degree = bytes.indexOf(194);
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(bytes.slice(0, degree + 1));
        c.enqueue(bytes.slice(degree + 1));
        c.enqueue(enc.encode(`data: [DONE]\n\n${delta("ignored")}`));
        c.close();
      },
    });
    const fetchMock = mockFetch(new Response(body, { status: 200 }));
    const signal = new AbortController().signal;
    expect(await collect(undefined, "t", signal)).toEqual(["28°F"]);
    expect((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].signal).toBe(signal);
  });
});

describe("sendRating", () => {
  it("posts only the turn id and rating with the Bearer header", async () => {
    const fetchMock = mockFetch(new Response(null, { status: 204 }));
    await sendRating("b".repeat(32), "good", "tok");
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/v1/feedback");
    expect(JSON.parse(init.body as string)).toEqual({ turn_id: "b".repeat(32), rating: "good" });
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer tok");
  });

  it("throws a ChatError with the guide's status when it is refused", async () => {
    mockFetch(new Response(JSON.stringify({ error: { message: "That answer is not in the guide log." } }), { status: 404 }));
    await expect(sendRating("b".repeat(32), "bad", "tok")).rejects.toMatchObject({ status: 404, message: "That answer is not in the guide log." });
  });

  it("reports a network failure as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("offline"); }));
    await expect(sendRating("b".repeat(32), "fine", null)).rejects.toBeInstanceOf(ChatError);
  });
});
