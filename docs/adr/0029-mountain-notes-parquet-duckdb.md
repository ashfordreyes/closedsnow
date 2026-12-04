# ADR-0029: Mountain notes in Parquet, searched with DuckDB
- Date: 2026-12-04
- Status: accepted
- Context: The guide needs the user's local trail knowledge (which runs hold snow, which ice up, and when) for `search_notes`. Expected size is a few hundred notes. Parquet and DuckDB are already in the stack for history data.
- Decision: Store notes as one Parquet file with columns resort, trail_area, note, tags, written and an embedding vector. Retrieval: DuckDB filters by resort and tags, embedding similarity ranks the rest, the top three return with trail and date, and answers say "local notes say".
- Alternatives: A vector database such as Chroma or pgvector (one more server to run for a few hundred rows).
- Consequences: Rewriting the file on each edit is fine at this size but would not suit heavy concurrent writes, such as live user-submitted notes (see ideas in `docs/chat-guide.md`); revisit then. The embedding model is not chosen yet.
