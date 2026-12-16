# Chatsift Progress

## Phases Completed
- **Phase 0 (Audit)**: Completed.
- **Phase 1 (Real Backend Connection & Upload Experience)**: Completed.
- **Phase 2 (Hardening & Safe Observability)**: Completed.
- **Phase 3 (Evaluation Harness v2)**: Completed.
- **Phase 4 (`[OWNER-WRITES]`: Retrieval Quality Experiments)**: Completed (`60 passed`).
- **Phase 5 (Trust Features)**: Completed.
- **Phase 6 (Study Mode)**: Completed.
- **Phase 7 (Media Support: Images, PDFs, Optional Voice Notes)**: Completed.
  - Updated `backend/chat_parser.py` to detect iPhone (`<attached: NAME>`) and Android (`NAME (file attached)`) references in `Message.attachment`.
  - Added `backend/ocr.py` (OpenCV grayscale, denoise, CLAHE contrast, adaptive threshold, deskew + `pytesseract` with `TESSERACT_CMD` support, all in memory).
  - Added `backend/media.py` (safe `.zip` parsing in memory: zip-slip defense, `MAX_ZIP_MB=50`, `MAX_FILES=300`, `MAX_PDF_PAGES=30`, `MIN_OCR_CHARS=10`, extension whitelist, `ENABLE_GEMINI_VISION=false` & `ENABLE_TRANSCRIPTION=false` off by default).
  - Updated `backend/main.py` (`POST /upload` accepts `.txt` or `.zip`, returns optional `media` summary), `backend/rag.py` (sources include `kind` and `attachment`), and added `backend/evaluate_ocr.py` (`jiwer` CER).
  - Updated `UploadView.jsx`, `SourceList.jsx`, `AskView.jsx`, and `App.jsx` for `.zip` uploads and `Image: NAME` / `PDF: NAME` citation badges.
  - Added `backend/test_phase7.py` (5 tests). Total `pytest`: **65 passed**.

## Current Config Defaults
- `EMBED_MODEL`: `"gemini-embedding-2"` | `GEN_MODEL`: `"gemini-3.5-flash-lite"`
- `EMBED_PER_MINUTE`: `90` | `SESSION_TTL_MINUTES`: `120` | `CONFIDENCE_THRESHOLD`: `"off"`
- `MAX_ZIP_MB`: `50` | `MAX_FILES`: `300` | `MAX_PDF_PAGES`: `30` | `MIN_OCR_CHARS`: `10`
- `ENABLE_GEMINI_VISION`: `"false"` | `ENABLE_TRANSCRIPTION`: `"false"`

## Phase 8 (Auth & MongoDB)
- Added MongoDB-backed registration and login, Argon2 password hashing, expiring JWT access tokens, authenticated chat endpoints, and per-session ownership checks.
- MongoDB stores account records only; chat content and media remain in the existing in-memory session store.
- `MONGODB_URI` and `JWT_SECRET` must be configured in the ignored `backend/.env`; never commit their values.
- Added mocked auth tests; full backend suite: **75 passed**. Frontend production build succeeds.

## Exact Next Step
- **Phase 9 (Docker/CI/README)**: containerize the single-worker backend, add CI checks, and document local setup and deployment.
