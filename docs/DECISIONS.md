# Chatsift Architecture & Design Decisions

A running log of key technical decisions (what, why, alternatives, tradeoff).

---

## Initial Architecture (Pre-Phase 1)
- **Conversation-aware chunking (`gap_minutes=30`, `max_messages=20`)** instead of fixed-size token/character splitting: keeps multi-message Q&A threads together.
- **Regex anonymizer (`Anonymizer`)** before external AI calls: replaces sender names (`Person N`), phone numbers (`[PHONE]`), and emails (`[EMAIL]`), while keeping original messages locally for cited sources.
- **In-memory ChromaDB & in-memory `SESSIONS` dict**: simple, zero-disk-persistence privacy model; runs on a single server worker.
- **Single frontend API module (`frontend/src/api.js`)**: isolates mock mode (`VITE_USE_MOCK`) and HTTP calls (`VITE_API_URL`) from UI components.

## Phase 1 Decisions
- **Background embedding + status polling (`POST /upload` + `GET /status/{session_id}`)**: Free-tier Gemini embedding limits (`EMBED_PER_MINUTE=90`) can make large chats take over a minute; background tasks keep `/upload` fast and prevent HTTP timeouts while giving the UI real `done/total` chunk progress. Alternative: WebSockets/SSE; polling is simpler and works cleanly behind standard proxies.
- **Lazy Gemini client initialization (`_get_client()`)**: Reading `GEMINI_API_KEY` on first API call instead of module import lets `pytest` import `main` and `rag` cleanly with mocks and prevents test suites from needing real secrets.
- **Bundled fake sample chat in both `sample_data/` and `frontend/public/sample_data/`**: Keeps canonical sample data at repo root for backend/eval scripts while letting `frontend/` deploy independently to Vercel without referencing files outside `frontend/`. Tradeoff: must keep both copies in sync if updated.
- **Session TTL (`SESSION_TTL_MINUTES=120`) via lazy cleanup on requests**: Avoids background daemon threads that complicate testing and single-worker hosting while ensuring expired sessions and their ChromaDB collections are cleaned up.

## Phase 2 Decisions
- **Custom in-memory `RateLimiter` (`RATE_LIMIT_PER_MINUTE=30`)**: Applied to `/upload` and `/ask`, intentionally NOT to `/status/{session_id}` so 800ms progress polling during long uploads never triggers 429s.
- **Safe JSONL metrics (`metrics.jsonl`)**: Records only timestamp, route template, method, status code, latency, `chunks_retrieved`, and token counts—never chat text, questions, or answers.
