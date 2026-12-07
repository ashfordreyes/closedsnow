# ADR-0028: Pydantic AI + MCP agent harness behind Open WebUI
- Date: 2026-12-04
- Status: accepted (Open WebUI text superseded by ADR-0031 and ADR-0032)
- Context: The chat guide (ADR-0023) needs an agent loop that calls about six tools and must never show a number that did not come from a tool result. Open WebUI can call MCP tools itself but cannot verify the answer. The user compared options for the final presentation (2026-12-03).
- Decision: The harness in `api/` uses Pydantic AI with an MCP tool server. It exposes one OpenAI-style model to Open WebUI, uses typed tools matching the `contracts/` schemas, switches between Claude and OpenAI by config, checks every number against tool results (one retry, then a safe fallback), and logs tokens, cost and tool calls.
- Alternatives: Open WebUI tools alone (no number check before the user sees the answer); LangChain / LangGraph (a large framework for flows much bigger than six tools); OpenAI or Claude agent SDKs (each ties the harness to one provider).
- Consequences: One more Python dependency, and the number check is our own code to write and test. Provider switching is a config change. Details in `docs/chat-guide.md`.
