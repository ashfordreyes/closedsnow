import {
  CHAT_ENDPOINT,
  CHAT_MESSAGE_LIMIT,
  CHAT_MODEL,
  FEEDBACK_ENDPOINT,
  type ChatErrorBody,
  type ChatMessage,
  type ChatRequest,
  type FeedbackRequest,
  type GuideExtension,
  parseExtension,
  type Rating,
} from "./contract";

export class ChatError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
    this.name = "ChatError";
  }
}

function errorMessage(value: unknown): string | undefined {
  const error = (value as Partial<ChatErrorBody> | null)?.error;
  return typeof error?.message === "string" ? error.message : undefined;
}

export async function* streamChat(
  messages: readonly ChatMessage[],
  token: string | null,
  signal: AbortSignal,
  onExtension?: (extension: GuideExtension) => void,
): AsyncGenerator<string> {
  const body: ChatRequest = {
    model: CHAT_MODEL,
    stream: true,
    messages: messages.slice(-CHAT_MESSAGE_LIMIT).map(({ role, content }) => ({ role, content })),
  };
  const headers = new Headers({
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  });
  if (token) headers.set("Authorization", `Bearer ${token}`);

  try {
    signal.throwIfAborted();
    const response = await fetch(CHAT_ENDPOINT, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      signal,
    });
    if (!response.ok) {
      const error: unknown = await response.json().catch(() => null);
      signal.throwIfAborted();
      throw new ChatError(response.status, errorMessage(error) ?? "The guide could not answer.");
    }
    if (!response.body) throw new ChatError(502, "The guide returned an empty stream.");

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    try {
      for (;;) {
        const { value, done } = await reader.read();
        signal.throwIfAborted();
        buffer += decoder.decode(value, { stream: !done });
        const lines = buffer.split(/\r?\n/);
        buffer = done ? "" : (lines.pop() ?? "");
        for (const line of lines) {
          if (!line.startsWith("data:")) continue;
          const data = line.slice(5).trim();
          if (data === "[DONE]") return;
          if (!data) continue;

          let event;
          try {
            event = JSON.parse(data);
          } catch {
            throw new ChatError(502, "The guide returned an invalid event.");
          }
          const message = errorMessage(event);
          if (message !== undefined) throw new ChatError(502, message);
          if (event?.closedsnow) onExtension?.(parseExtension(event.closedsnow));
          const delta = event?.choices?.[0]?.delta?.content;
          if (typeof delta === "string") yield delta;
        }
        if (done) throw new ChatError(502, "The guide stream ended before the reply finished.");
      }
    } finally {
      await reader.cancel().catch(() => undefined);
      reader.releaseLock();
    }
  } catch (error) {
    signal.throwIfAborted();
    if (error instanceof ChatError) throw error;
    throw new ChatError(0, "Could not connect to the guide.");
  }
}

/** Sends a rating of one answer. Throws ChatError if the guide does not accept it. */
export async function sendRating(turnId: string, rating: Rating, token: string | null): Promise<void> {
  const body: FeedbackRequest = { turn_id: turnId, rating };
  const headers = new Headers({ "Content-Type": "application/json" });
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let response: Response;
  try {
    response = await fetch(FEEDBACK_ENDPOINT, { method: "POST", headers, body: JSON.stringify(body) });
  } catch {
    throw new ChatError(0, "Could not connect to the guide.");
  }
  if (!response.ok) {
    const error: unknown = await response.json().catch(() => null);
    throw new ChatError(response.status, errorMessage(error) ?? "The rating was not saved.");
  }
}
