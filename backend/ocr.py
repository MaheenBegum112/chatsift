"""Local OCR preprocessing and text extraction for whiteboard/slide photos (in memory only)."""
from __future__ import annotations

import io
import os
import shutil
from pathlib import Path

import cv2
import numpy as np
import pytesseract
from PIL import Image


def _configure_tesseract() -> None:
    cmd = os.getenv("TESSERACT_CMD", "").strip()
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
        return
    if shutil.which("tesseract") is None:
        win_default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
        if win_default.exists():
            pytesseract.pytesseract.tesseract_cmd = str(win_default)


def preprocess_image(image_bytes: bytes) -> Image.Image:
    """Apply grayscale, denoise, contrast enhancement, adaptive threshold, and deskew in memory."""
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Could not decode image bytes.")

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    denoised = cv2.medianBlur(gray, 3)

    # Boost local contrast for uneven whiteboard lighting
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    contrasted = clahe.apply(denoised)

    thresh = cv2.adaptiveThreshold(
        contrasted, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
    )

    # Deskew small tilt angles using foreground pixel coordinates
    coords = np.column_stack(np.where(thresh < 128))
    if len(coords) > 20:
        angle = cv2.minAreaRect(coords)[-1]
        if angle < -45:
            angle = -(90 + angle)
        else:
            angle = -angle
        if 0.5 < abs(angle) < 15.0:
            h, w = thresh.shape
            mat = cv2.getRotationMatrix2D((w // 2, h // 2), angle, 1.0)
            thresh = cv2.warpAffine(
                thresh, mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
            )

    return Image.fromarray(thresh)


def extract_image_text(image_bytes: bytes, use_preprocessing: bool = True) -> str:
    """Extract text from image bytes in memory using local Tesseract OCR."""
    _configure_tesseract()
    if use_preprocessing:
        pil_img = preprocess_image(image_bytes)
    else:
        pil_img = Image.open(io.BytesIO(image_bytes))
    return (pytesseract.image_to_string(pil_img) or "").strip()
