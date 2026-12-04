# Chatsift Progress

## Phases Completed
- **Phase 0 (Audit)**: Completed.
- **Phase 1 (Real Backend Connection & Upload Experience)**: Completed.
- **Phase 2 (Hardening & Safe Observability)**: Completed.
- **Phase 3 (Evaluation Harness v2)**: Completed.
- **Phase 4 (`[OWNER-WRITES]`)**: Scaffolded (`backend/experiments.py` + `backend/test_phase4.py`, waiting on owner implementation).
- **Phase 5 (Trust Features)**: Completed.
  - Added `debug` (anonymized chunks, time ranges, distances, active config) and calibrated `low_confidence` flag (`CONFIDENCE_THRESHOLD=off` by default) to `rag.answer()`.
  - Added `POST /feedback` in `backend/main.py` storing only `timestamp`, `rating`, and optional `comment` in `feedback.jsonl` (never question, answer, or session_id).
  - Added `scripts/calibrate_confidence.py` to suggest a threshold from Group 1 vs Group 3 retrieval distances.
  - Updated `frontend/src/api.js`, `AnswerCard.jsx`, and `AskView.jsx` with the expandable **"Why this answer? (Developer)"** panel, **"Low confidence"** badge, and accessible 👍/👎 feedback controls.
  - Added `backend/test_phase5.py` (2 tests). Total `pytest` (excluding owner-writes `test_phase4.py`): **54 passed**.

## Current Config Defaults
- `EMBED_MODEL`: `"gemini-embedding-001"` | `GEN_MODEL`: `"gemini-3.5-flash-lite"`
- `EMBED_PER_MINUTE`: `90` | `SESSION_TTL_MINUTES`: `120`
- `CONFIDENCE_THRESHOLD`: `"off"` | `FEEDBACK_FILE`: `"feedback.jsonl"`
- `RetrievalConfig`: `gap_minutes=30`, `max_messages=20`, `k=4`, `max_sources=20`, `use_noise_filter=True`, `order_chronologically=False`, `neighbor_chunks=0`, `retrieval_mode="vector"`

## Exact Next Step
- Wait for owner approval (`"next phase"`), then implement **Phase 6 (Study mode)**: `POST /notes` (and optional `POST /flashcards`) with traceable source message IDs, plus the Study tab in the frontend and mocked tests.
