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

## Phase 4 Decisions
- **Experiment flags wired in `rag.py` behind `RetrievalConfig`**: Defaults remain `order_chronologically=False`, `neighbor_chunks=0`, `retrieval_mode="vector"`, `use_noise_filter=True` until measured experiments in `docs/EXPERIMENTS.md` justify changing them.
- **In-memory anonymized chunk cache (`_SESSION_CHUNKS`)**: Stores anonymized chunk dicts per session so BM25/hybrid search and `neighbor_chunks` can run without extra ChromaDB roundtrips or storing raw chat text.

## Phase 7 Decisions
- **In-memory ZIP & OCR processing (`media.py`, `ocr.py`)**: All ZIP members, images, and PDFs are read and processed strictly in memory via sanitized basenames (no `extractall()`, no temp files on disk, no raw media stored or served).
- **Local OCR & text-based PDFs only by default**: `ENABLE_GEMINI_VISION` and `ENABLE_TRANSCRIPTION` default to `false`; scanned PDFs are explicitly documented as unsupported.

## Phase 8 Decisions
- **MongoDB stores account records only**: User names, normalized emails, Argon2 password hashes, and account creation timestamps are stored in MongoDB; uploaded chats and media remain in the existing in-memory session store and are not persisted to MongoDB.
- **JWT bearer authentication with in-memory browser tokens**: The API uses expiring HS256 tokens, and the frontend keeps the access token in module memory rather than browser storage. Protected chat routes also verify session ownership.
