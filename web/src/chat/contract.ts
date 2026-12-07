export const CHAT_ENDPOINT = "/api/v1/chat/completions";
export const CHAT_MODEL = "closedsnow-guide";
export const CHAT_MESSAGE_LIMIT = 20;

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
};

export type ChatRequest = {
  model: typeof CHAT_MODEL;
  stream: true;
  messages: ChatMessage[];
};

export type ChatChunk = {
  choices: [{ delta: { content: string } }];
};

export type ChatErrorBody = {
  error: { message: string };
};
