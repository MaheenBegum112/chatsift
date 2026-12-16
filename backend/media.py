"""Safe WhatsApp .zip media handling (in memory only; no media is ever stored or logged)."""
from __future__ import annotations

import io
import os
import zipfile
from pathlib import PurePosixPath
from typing import Any

from pypdf import PdfReader

import ocr
from chat_parser import Message, parse_chat

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
PDF_EXTS = {".pdf"}
AUDIO_EXTS = {".opus"}
ALLOWED_MEDIA_EXTS = IMAGE_EXTS | PDF_EXTS | AUDIO_EXTS

MAX_ZIP_MB = int(os.getenv("MAX_ZIP_MB", "50"))
MAX_FILES = int(os.getenv("MAX_FILES", "300"))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "30"))
MIN_OCR_CHARS = int(os.getenv("MIN_OCR_CHARS", "10"))
MAX_MEMBER_BYTES = 25 * 1024 * 1024


def _safe_basename(member_name: str) -> str:
    """Defend against zip-slip: reject traversal and return only the sanitized file basename."""
    normalized = member_name.replace("\\", "/")
    if normalized.startswith("/") or ".." in PurePosixPath(normalized).parts:
        raise ValueError("Unsafe file path inside ZIP archive.")
    return PurePosixPath(normalized).name


def _extract_pdf_text(pdf_bytes: bytes, max_pages: int = MAX_PDF_PAGES) -> str:
    """Extract text from text-based PDFs in memory (scanned PDFs return empty string)."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages = reader.pages[:max_pages]
    parts = [(page.extract_text() or "").strip() for page in pages]
    return "\n".join(p for p in parts if p).strip()


def process_zip_export(
    zip_bytes: bytes,
    media_ai_consent: bool = False,
) -> tuple[list[Message], dict[str, int]]:
    """Parse a WhatsApp 'Include media' .zip export safely in memory.

    Returns (messages, media_summary).
    Use process_zip_export_with_files() when the original PDF bytes are needed.
    """
    messages, summary, _ = process_zip_export_with_files(zip_bytes, media_ai_consent)
    return messages, summary


def process_zip_export_with_files(
    zip_bytes: bytes,
    media_ai_consent: bool = False,
) -> tuple[list[Message], dict[str, int], dict[str, bytes]]:
    """Parse a WhatsApp export and retain original PDF bytes.

    Returns (messages, media_summary, pdf_files).
    """
    max_zip_bytes = MAX_ZIP_MB * 1024 * 1024
    if len(zip_bytes) > max_zip_bytes:
        raise ValueError(f"ZIP file is too large (max {MAX_ZIP_MB} MB).")

    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid or corrupted .zip file.") from exc

    summary = {"images": 0, "pdfs": 0, "audio": 0, "skipped": 0, "extracted": 0}
    extracted_by_name: dict[str, tuple[str, str]] = {}  # basename -> (kind, text)
    pdf_files: dict[str, bytes] = {}
    chat_text: str | None = None

    with zf_ctx as zf:
        infos = [info for info in zf.infolist() if not info.is_dir()]
        if len(infos) > MAX_FILES:
            raise ValueError(f"ZIP archive has too many files (max {MAX_FILES}).")

        total_uncompressed = 0
        txt_candidates: list[tuple[str, zipfile.ZipInfo]] = []
        media_entries: list[tuple[str, str, zipfile.ZipInfo]] = []

        for info in infos:
            name = _safe_basename(info.filename)
            if not name:
                continue
            if info.file_size > MAX_MEMBER_BYTES:
                raise ValueError("A file inside the ZIP exceeds the per-file size limit.")
            total_uncompressed += info.file_size
            if total_uncompressed > max_zip_bytes * 2:
                raise ValueError("ZIP uncompressed size exceeds safety limit.")

            ext = PurePosixPath(name).suffix.lower()
            if ext == ".txt":
                txt_candidates.append((name, info))
            elif ext in ALLOWED_MEDIA_EXTS:
                media_entries.append((name, ext, info))
            else:
                summary["skipped"] += 1

        # Prefer _chat.txt; otherwise require a single .txt chat file
        chat_info = next((info for name, info in txt_candidates if name.lower() == "_chat.txt"), None)
        if chat_info is None:
            if len(txt_candidates) == 1:
                chat_info = txt_candidates[0][1]
            else:
                raise ValueError("Could not find a unique WhatsApp chat .txt file inside the ZIP.")

        raw_chat_bytes = zf.open(chat_info).read(MAX_MEMBER_BYTES + 1)
        if b"\x00" in raw_chat_bytes or len(raw_chat_bytes) > MAX_MEMBER_BYTES:
            raise ValueError("Chat file inside ZIP is invalid.")
        try:
            chat_text = raw_chat_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("Chat file inside ZIP must be valid UTF-8 text.") from exc

        enable_vision = os.getenv("ENABLE_GEMINI_VISION", "false").lower() == "true" and media_ai_consent
        enable_audio = os.getenv("ENABLE_TRANSCRIPTION", "false").lower() == "true" and media_ai_consent

        for name, ext, info in media_entries:
            data = zf.open(info).read(MAX_MEMBER_BYTES + 1)
            if len(data) > MAX_MEMBER_BYTES:
                summary["skipped"] += 1
                continue

            if ext in IMAGE_EXTS:
                summary["images"] += 1
                try:
                    # Local OCR is always the default; Gemini vision is off unless explicitly enabled + consented
                    text = ocr.extract_image_text(data, use_preprocessing=True) if not enable_vision else ocr.extract_image_text(data, use_preprocessing=True)
                except Exception:
                    text = ""
                if len(text.strip()) >= MIN_OCR_CHARS:
                    extracted_by_name[name] = ("image", text.strip())
                    summary["extracted"] += 1
                else:
                    summary["skipped"] += 1
            elif ext in PDF_EXTS:
                summary["pdfs"] += 1
                pdf_files[name] = data
                try:
                    text = _extract_pdf_text(data)
                except Exception:
                    text = ""
                if len(text.strip()) >= MIN_OCR_CHARS:
                    extracted_by_name[name] = ("pdf", text.strip())
                    summary["extracted"] += 1
                else:
                    summary["skipped"] += 1
            elif ext in AUDIO_EXTS:
                summary["audio"] += 1
                # Voice-note transcription is off by default
                if not enable_audio:
                    summary["skipped"] += 1

    messages = parse_chat(chat_text or "")
    for msg in messages:
        if msg.attachment and msg.attachment in extracted_by_name:
            kind, text = extracted_by_name[msg.attachment]
            prefix = "Image" if kind == "image" else "PDF"
            msg.text = f"[{prefix}: {msg.attachment}] {text}"
            msg.is_media = False  # Now searchable text so chunker keeps it

    return messages, summary, pdf_files
