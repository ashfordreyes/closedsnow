"""Stage 2 - preprocess: ROI crops from the registry (ADR-0038).

The registry is the only place ROIs are defined.  Crops are derived data under
``crops/`` and safe to delete; the training bundle copies what it needs.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Iterator

from PIL import Image

from .registry import CameraViewConfig, ROIConfig

PREPROCESSING_VERSION = "roi-crop-v1"
INPUT_SIZE = (224, 224)


def crop_roi(image: Image.Image, roi: ROIConfig, view: CameraViewConfig) -> Image.Image:
    """Crop one ROI, scaling the registry coordinates if the frame size differs."""

    x1, y1, x2, y2 = roi.coords
    if image.size != (view.image_width, view.image_height):
        scale_x, scale_y = image.width / view.image_width, image.height / view.image_height
        x1, x2 = round(x1 * scale_x), round(x2 * scale_x)
        y1, y2 = round(y1 * scale_y), round(y2 * scale_y)
    return image.convert("RGB").crop((x1, y1, x2, y2))


def iter_roi_crops(image_bytes: bytes, view: CameraViewConfig) -> Iterator[tuple[ROIConfig, Image.Image]]:
    with Image.open(BytesIO(image_bytes)) as image:
        image.load()
        for roi in view.rois:
            yield roi, crop_roi(image, roi, view)


def model_input(crop: Image.Image) -> Image.Image:
    """Resize a crop to the network input size (the same function trains and predicts)."""

    return crop.resize(INPUT_SIZE, Image.Resampling.BILINEAR)


def write_crops(image_path: Path, view: CameraViewConfig, crops_root: Path, *, frame_key: str) -> list[Path]:
    """Write every ROI crop of one frame to ``crops_root/<frame_key>/<roi>.png``."""

    written = []
    folder = crops_root / frame_key
    folder.mkdir(parents=True, exist_ok=True)
    for roi, crop in iter_roi_crops(image_path.read_bytes(), view):
        target = folder / f"{roi.name}.png"
        crop.save(target, format="PNG")
        written.append(target)
    return written


__all__ = ["INPUT_SIZE", "PREPROCESSING_VERSION", "crop_roi", "iter_roi_crops", "model_input", "write_crops"]
