# Chatsift Progress

## Phases Completed
- **Phase 0 (Audit)**: Completed. Verified existing 32 backend tests, audited repo structure, and documented rules in `docs/AGENT_RULES.md`.
- **Phase 1 (Real Backend Connection & Upload Experience)**: Completed.
  - Added `EMBED_PER_MINUTE` sliding-window limiter, 429 retry backoff, 404 model error hints, and lazy Gemini client creation in `backend/rag.py`.
  - Converted `POST /upload` to FastAPI `BackgroundTasks` returning `{session_id, messages, chunks, status: "processing"}`; added `GET /status/{session_id}`, `409` on `POST /ask` before ready, idempotent `DELETE /data/{session_id}`, and `SESSION_TTL_MINUTES` expiry cleanup in `backend/main.py`.
  - Added `sample_data/fake_class_chat.txt` (150 synthetic messages -> 32 chunks) and `frontend/public/sample_data/fake_class_chat.txt`.
  - Wired `frontend/src/api.js`, `LandingView.jsx`, `UploadView.jsx`, and `AskView.jsx` to real API + status progress polling + friendly offline/400/404/409/502 error handling + "Try with a sample chat (Fake)".
  - Added `backend/.env.example`, `frontend/.env.example`, updated `.gitignore` exceptions, and added 11 mocked backend tests (`test_api.py`, `test_rag.py`). Total `pytest`: 43 passed.

## Current Config Defaults
- `EMBED_MODEL`: env `EMBED_MODEL` (default `"gemini-embedding-001"`)
- `GEN_MODEL`: env `GEN_MODEL` (default `"gemini-3.5-flash-lite"`)
- `EMBED_PER_MINUTE`: env `EMBED_PER_MINUTE` (default `90`)
- `SESSION_TTL_MINUTES`: env `SESSION_TTL_MINUTES` (default `120`)
- `chunk_messages`: `gap_minutes=30`, `max_messages=20`
- `retrieve` / `answer`: `k=4`, `max_sources=20`

## Known Problems / Notes
- `backend/.env` still needs the owner's real `GEMINI_API_KEY` (and optional `GEN_MODEL` / `EMBED_MODEL`), and `frontend/.env.local` (copied from `frontend/.env.example`) needs `VITE_USE_MOCK=false` to test end-to-end against the live backend.

## Exact Next Step
- Wait for owner approval (`"next phase"`), then implement **Phase 2 (Hardening and safe observability)**: env `ALLOWED_ORIGINS` CORS, encoding/size/question-length validation, in-memory per-IP rate limiting, pinned `requirements.txt` & `requirements-dev.txt` verified in a fresh venv, safe JSONL request metrics + `scripts/metrics_summary.py`, and structured logging without chat text.
