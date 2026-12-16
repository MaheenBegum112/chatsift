"""Tests for Phase 7: attachment parsing, synthetic image OCR preprocessing, safe ZIPs, and /upload .zip."""
from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import main
import media
import ocr
import rag
from chat_parser import parse_chat


def _make_synthetic_png(text: str = "DBMS DUE FRIDAY") -> bytes:
    img = Image.new("RGB", (320, 100), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((20, 40), text, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_parser_detects_iphone_and_android_attachments():
    raw = (
        "[10/11/2026, 9:00:00 AM] Asha: <attached: board.png>\n"
        "10/11/2026, 9:05 am - Ravi: notes.pdf (file attached)\n"
        "10/11/2026, 9:06 am - Priya: <Media omitted>\n"
    )
    msgs = parse_chat(raw)
    assert msgs[0].attachment == "board.png"
    assert msgs[0].is_media is True
    assert msgs[1].attachment == "notes.pdf"
    assert msgs[1].is_media is True
    assert msgs[2].attachment is None
    assert msgs[2].is_media is True


def test_preprocess_synthetic_image_in_memory(monkeypatch):
    png_bytes = _make_synthetic_png()
    pre = ocr.preprocess_image(png_bytes)
    assert pre.size == (320, 100)

    monkeypatch.setattr(ocr.pytesseract, "image_to_string", lambda img: "DBMS DUE FRIDAY")
    assert ocr.extract_image_text(png_bytes, use_preprocessing=True) == "DBMS DUE FRIDAY"


def test_zip_slip_and_too_many_files_rejected():
    bad_zip = _make_zip({"../../evil.txt": b"hacked", "_chat.txt": b"10/11/2026, 9:00 am - A: hi\n"})
    with pytest.raises(ValueError, match="Unsafe"):
        media.process_zip_export(bad_zip)

    many_entries = {f"f{i}.jpg": b"x" for i in range(media.MAX_FILES + 1)}
    many_entries["_chat.txt"] = b"10/11/2026, 9:00 am - A: hi\n"
    too_many_zip = _make_zip(many_entries)
    with pytest.raises(ValueError, match="too many files"):
        media.process_zip_export(too_many_zip)


def test_zip_export_integrates_ocr_and_pdf_and_skips_video(monkeypatch):
    monkeypatch.setattr(ocr, "extract_image_text", lambda data, use_preprocessing=True: "Exam in Room 308")
    monkeypatch.setattr(media, "_extract_pdf_text", lambda data: "Unit 3 covers Normalization and BCNF")

    chat = (
        "10/11/2026, 9:00 am - Asha: board.png (file attached)\n"
        "10/11/2026, 9:05 am - Ravi: syllabus.pdf (file attached)\n"
        "10/11/2026, 9:06 am - Kabir: clip.mp4 (file attached)\n"
    ).encode("utf-8")

    zbytes = _make_zip({
        "_chat.txt": chat,
        "board.png": _make_synthetic_png(),
        "syllabus.pdf": b"%PDF-1.4 fake",
        "clip.mp4": b"video bytes",
    })

    msgs, summary = media.process_zip_export(zbytes)
    assert summary == {"images": 1, "pdfs": 1, "audio": 0, "skipped": 1, "extracted": 2}
    assert "[Image: board.png] Exam in Room 308" in msgs[0].text
    assert msgs[0].is_media is False
    assert "[PDF: syllabus.pdf] Unit 3 covers Normalization and BCNF" in msgs[1].text
    assert msgs[1].is_media is False


def test_pdf_bytes_are_retained_and_downloadable(monkeypatch):
    monkeypatch.setattr(media, "_extract_pdf_text", lambda data: "Normalization notes")
    chat = b"10/11/2026, 9:05 am - Ravi: syllabus.pdf (file attached)\n"
    pdf_bytes = b"%PDF-1.4 retained"
    zbytes = _make_zip({"_chat.txt": chat, "syllabus.pdf": pdf_bytes})

    _, _, pdf_files = media.process_zip_export_with_files(zbytes)

    assert pdf_files == {"syllabus.pdf": pdf_bytes}


def test_upload_zip_endpoint_with_mocked_rag(monkeypatch, tmp_path):
    main.SESSIONS.clear()
    main.rate_limiter.reset()
    monkeypatch.setenv("METRICS_FILE", str(tmp_path / "metrics.jsonl"))
    monkeypatch.setattr(ocr, "extract_image_text", lambda data, use_preprocessing=True: "DBMS quiz on Wednesday")
    monkeypatch.setattr(media, "_extract_pdf_text", lambda data: "DBMS syllabus")
    monkeypatch.setattr(rag, "add_chat", lambda sid, chunks, anon, on_progress=None: on_progress(len(chunks), len(chunks)) if on_progress else None)
    monkeypatch.setattr(rag, "delete_session", lambda sid: None)

    chat = (
        b"10/11/2026, 9:00 am - Asha: board.png (file attached)\n"
        b"10/11/2026, 9:05 am - Ravi: syllabus.pdf (file attached)\n"
    )
    pdf_bytes = b"%PDF-1.4 syllabus"
    zbytes = _make_zip({"_chat.txt": chat, "board.png": _make_synthetic_png(), "syllabus.pdf": pdf_bytes})

    client = TestClient(main.app)
    res = client.post(
        "/upload",
        files={"file": ("export.zip", zbytes, "application/zip")},
        data={"consent": "true"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["media"]["images"] == 1
    assert body["media"]["pdfs"] == 1
    assert body["pdf_files"] == ["syllabus.pdf"]
    pdf_res = client.get(f"/pdf/{body['session_id']}/syllabus.pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.content == pdf_bytes
