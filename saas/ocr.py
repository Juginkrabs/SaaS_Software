"""OCR helper (optional).

Goal:
- Support JPG/PNG receipt photos for the Beleg‑Inbox.
- Works out of the box *if* the user has Tesseract installed on the OS.
- Never breaks the upload/analyze flow if OCR is unavailable.

Dependencies:
- Pillow (PIL)
- pytesseract (Python wrapper)

System dependency:
- Tesseract OCR binary ("tesseract")

We intentionally keep this module defensive and "best-effort".
"""

from __future__ import annotations

from dataclasses import dataclass
import io
import os
import shutil
from typing import Optional


@dataclass
class OCRCapabilities:
    available: bool
    engine: str
    languages: str
    details: str


def detect_capabilities() -> OCRCapabilities:
    """Detect whether OCR can run in this environment."""
    try:
        import pytesseract  # noqa: F401
        from PIL import Image  # noqa: F401
    except Exception as e:
        return OCRCapabilities(False, engine="", languages="", details=f"python_deps_missing: {e}")

    # Check system tesseract
    try:
        t_path = shutil.which("tesseract")
        if not t_path:
            return OCRCapabilities(False, engine="tesseract", languages="", details="tesseract_binary_missing")

        # Try reading version / languages in a safe way
        try:
            import pytesseract
            ver = pytesseract.get_tesseract_version()
            langs = ""
            try:
                langs = ",".join(pytesseract.get_languages(config=""))
            except Exception:
                langs = ""
            return OCRCapabilities(True, engine=f"tesseract {ver}", languages=langs, details=t_path)
        except Exception:
            return OCRCapabilities(True, engine="tesseract", languages="", details=t_path)
    except Exception as e:
        return OCRCapabilities(False, engine="tesseract", languages="", details=f"detect_failed: {e}")


def _preprocess_image(img):
    """Light preprocessing for receipts (kept minimal & fast)."""
    try:
        # Convert to grayscale
        img = img.convert("L")
        # Resize up a bit if very small
        w, h = img.size
        if w < 900:
            scale = 900 / max(1, w)
            img = img.resize((int(w * scale), int(h * scale)))
        return img
    except Exception:
        return img


def ocr_image_bytes(raw: bytes, lang: str = "deu+eng") -> tuple[str, dict]:
    """Return OCR text + debug info.

    Returns:
      (text, info)

    info contains keys:
      - available: bool
      - engine: str
      - error: optional
    """
    caps = detect_capabilities()
    if not caps.available:
        return "", {"available": False, "engine": caps.engine, "reason": caps.details}

    try:
        import pytesseract
        from PIL import Image

        img = Image.open(io.BytesIO(raw))
        img = _preprocess_image(img)
        # Use LSTM with automatic page segmentation for receipts
        config = "--oem 1 --psm 6"
        txt = pytesseract.image_to_string(img, lang=lang, config=config)
        txt = (txt or "").strip()
        return txt, {"available": True, "engine": caps.engine, "languages": caps.languages}
    except Exception as e:
        return "", {"available": False, "engine": caps.engine, "error": str(e)}


def best_effort_image_text(path: str, lang: str = "deu+eng") -> tuple[str, dict]:
    """OCR text from image file path (best-effort)."""
    try:
        if not path or not os.path.exists(path):
            return "", {"available": False, "error": "file_missing"}
        with open(path, "rb") as fh:
            raw = fh.read()
        return ocr_image_bytes(raw, lang=lang)
    except Exception as e:
        return "", {"available": False, "error": str(e)}
