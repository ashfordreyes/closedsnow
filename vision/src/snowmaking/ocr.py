"""Optional OCR of the burned-in camera clock (stage 2, ``ocr`` extra).

Implements the ``TimestampCandidateProvider`` port from ``processing.py``.  It
only *adds a candidate*; the resolver in ``timestamps.py`` decides.  The
filename time written by the capture stage stays authoritative.  This adapter
is a fresh Tesseract implementation: the legacy ``timestamp_reader.py`` was not
available to port (see docs/legacy-triage.md).
"""

from __future__ import annotations

from io import BytesIO
from typing import Any, Sequence

from PIL import Image, ImageOps

from .domain import TimestampCandidate, TimestampSource
from .timestamps import TimestampParseError, candidates_from_text

OCR_CONFIDENCE = 0.5


class TesseractTimestampProvider:
    """Read the clock region named by the registry's ``timestamp_roi``."""

    def __init__(self, *, image_to_string: Any = None, confidence: float = OCR_CONFIDENCE) -> None:
        if image_to_string is None:
            try:
                import pytesseract
            except ImportError as exc:
                raise RuntimeError("install the 'ocr' extra (and the tesseract program) to read clock text") from exc
            image_to_string = pytesseract.image_to_string
        self._image_to_string = image_to_string
        self._confidence = confidence

    def __call__(self, image_bytes: bytes, event: Any, config: Any) -> Sequence[TimestampCandidate]:
        roi = config.camera_view.timestamp_roi
        if roi is None:
            return ()
        with Image.open(BytesIO(image_bytes)) as image:
            crop = ImageOps.autocontrast(image.convert("L").crop(roi.coords))
        crop = crop.resize((crop.width * 3, crop.height * 3))
        text = self._image_to_string(crop, config="--psm 7").strip()
        if not text:
            return ()
        try:
            return candidates_from_text(
                text, source=TimestampSource.OCR, confidence=self._confidence,
                timezone_name=config.resort.timezone, evidence={"engine": "tesseract", "roi": list(roi.coords)},
            )
        except TimestampParseError:
            return ()  # unreadable clock text is not evidence; the filename time still stands


__all__ = ["OCR_CONFIDENCE", "TesseractTimestampProvider"]
