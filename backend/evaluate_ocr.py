"""Evaluate raw vs preprocessed Tesseract OCR using jiwer Character Error Rate (CER).

Usage:
    python evaluate_ocr.py --images ocr_eval/images --truth ocr_eval/truth
"""
from __future__ import annotations

import argparse
from pathlib import Path

from jiwer import cer

import ocr


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare raw vs preprocessed Tesseract CER.")
    parser.add_argument("--images", default="ocr_eval/images")
    parser.add_argument("--truth", default="ocr_eval/truth")
    args = parser.parse_args()

    img_dir = Path(args.images)
    truth_dir = Path(args.truth)
    if not img_dir.exists() or not truth_dir.exists():
        print(f"Missing {img_dir} or {truth_dir}. Add synthetic/consented test images and ground-truth .txt files.")
        return

    rows = []
    for img_path in sorted(img_dir.iterdir()):
        if img_path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            continue
        truth_path = truth_dir / f"{img_path.stem}.txt"
        if not truth_path.exists():
            continue
        truth_text = truth_path.read_text(encoding="utf-8").strip()
        raw_bytes = img_path.read_bytes()
        raw_out = ocr.extract_image_text(raw_bytes, use_preprocessing=False)
        pre_out = ocr.extract_image_text(raw_bytes, use_preprocessing=True)
        rows.append((img_path.name, cer(truth_text, raw_out), cer(truth_text, pre_out)))

    if not rows:
        print("No matching image/truth pairs found.")
        return

    print(f"{'Image':<25} {'Raw CER':>10} {'Preprocessed CER':>18}")
    print("-" * 55)
    for name, r_cer, p_cer in rows:
        print(f"{name:<25} {r_cer:>10.3f} {p_cer:>18.3f}")


if __name__ == "__main__":
    main()
