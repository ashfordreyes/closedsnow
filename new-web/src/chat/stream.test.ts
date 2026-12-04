import { afterEach, describe, expect, it, vi } from "vitest";
import { CHAT_ENDPOINT, type ChatMessage } from "./contract";
import { streamChat } from "./stream";

const userMessage: ChatMessage = { role: "user", content: "Where should I ski?" };
const event = (content: string) => `data: ${JSON.stringify({ choices: [{ delta: { content } }] })}`;
const done = "data: [DONE]";

function sendChunks(chunks: (string | Uint8Array)[]) {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(typeof chunk === "string" ? encoder.encode(chunk) : chunk);
      controller.close();
    },
  });
  return vi.fn<typeof fetch>().mockResolvedValue(new Response(body, {
    headers: { "Content-Type": "text/event-stream" },
  }));
}

async function collect(stream: AsyncIterable<string>) {
  const deltas = [];
  for await (const delta of stream) deltas.push(delta);
  return deltas;
}

afterEach(() => vi.unstubAllGlobals());

describe("streamChat", () => {
  it("reads split lines and UTF-8 bytes, skips keep-alives, and stops at DONE", async () => {
    const data = new TextEncoder().encode(`${event("28°F")}\r\n`);
    const degree = data.indexOf(194);
    const fetch = sendChunks([
      ": heartbeat\r\n\r\n",
      data.slice(0, 2),
      data.slice(2, degree + 1),
      data.slice(degree + 1),
      `\n${event(" at the summit.")}\n\n${done.slice(0, 10)}`,
      `${done.slice(10)}\n\n${event("ignored")}\n\n`,
    ]);
    vi.stubGlobal("fetch", fetch);
    const signal = new AbortController().signal;

    await expect(collect(streamChat([userMessage], "id-token", signal))).resolves.toEqual([
      "28°F", " at the summit.",
    ]);
    const [url, request] = fetch.mock.calls[0];
    expect(url).toBe(CHAT_ENDPOINT);
    expect(request?.method).toBe("POST");
    expect(request?.signal).toBe(signal);
    expect(new Headers(request?.headers).get("Authorization")).toBe("Bearer id-token");
    expect(new Headers(request?.headers).get("Accept")).toBe("text/event-stream");
    expect(JSON.parse(request?.body as string)).toEqual({
      model: "closedsnow-guide",
      stream: true,
      messages: [userMessage],
    });
  });

  it("sends the newest twenty messages and no Authorization header for an anonymous request", async () => {
    const fetch = sendChunks([done]);
    vi.stubGlobal("fetch", fetch);
    const messages = Array.from({ length: 21 }, (_, index): ChatMessage => ({
      role: "user",
      content: String(index),
    }));

    await collect(streamChat(messages, null, new AbortController().signal));
    const request = fetch.mock.calls[0][1];
    expect(new Headers(request?.headers).has("Authorization")).toBe(false);
    expect(JSON.parse(request?.body as string).messages).toEqual(messages.slice(1));
  });

  it("reports a JSON HTTP error as a ChatError with the HTTP status", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(
      { error: { message: "Try again later." } },
      { status: 429 },
    )));

    await expect(collect(streamChat([userMessage], null, new AbortController().signal))).rejects.toMatchObject({
      name: "ChatError",
      status: 429,
      message: "Try again later.",
    });
  });

  it("reports an error event after yielding preceding deltas", async () => {
    vi.stubGlobal("fetch", sendChunks([
      `${event("partial")}\n\ndata: {"error":{"message":"Interrupted."}}\n\n`,
    ]));
    const stream = streamChat([userMessage], null, new AbortController().signal);

    await expect(stream.next()).resolves.toEqual({ value: "partial", done: false });
    await expect(stream.next()).rejects.toMatchObject({ name: "ChatError", status: 502, message: "Interrupted." });
  });

  it("reports a truncated stream as a failure", async () => {
    vi.stubGlobal("fetch", sendChunks([`${event("partial")}\n\n`]));

    await expect(collect(streamChat([userMessage], null, new AbortController().signal))).rejects.toMatchObject({
      name: "ChatError",
      status: 502,
    });
  });

  it("propagates an abort while a response is being read", async () => {
    const abort = new AbortController();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(`${event("partial")}\n\n`));
        abort.signal.addEventListener("abort", () => controller.error(abort.signal.reason));
      },
    });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body)));
    const stream = streamChat([userMessage], null, abort.signal);

    await expect(stream.next()).resolves.toEqual({ value: "partial", done: false });
    const next = stream.next();
    abort.abort();
    await expect(next).rejects.toMatchObject({ name: "AbortError" });
  });
});
