"""Stage 2 - preprocess: ROI crops from the registry (ADR-0038).

The registry is the only place ROIs are defined.  Crops are derived data under
``crops/`` and safe to delete; the training bundle copies what it needs.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Iterator

from PIL import Image, ImageDraw

from .registry import CameraViewConfig, RegionConfig, ROIConfig

PREPROCESSING_VERSION = "roi-crop-v1"
SCENE_PREPROCESSING_VERSION = "scene-frame-v1"
INPUT_SIZE = (224, 224)
SCENE_INPUT_SIZE = (640, 360)
MASK_FILL = (128, 128, 128)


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


def model_input(crop: Image.Image, size: tuple[int, int] = INPUT_SIZE) -> Image.Image:
    """Resize a crop to the network input size (the same function trains and predicts)."""

    return crop.resize(size, Image.Resampling.BILINEAR)


def apply_region(image: Image.Image, region: RegionConfig, view: CameraViewConfig) -> Image.Image:
    """Whole-frame RGB image with pixels outside a polygon region greyed out (ADR-0041).

    ``frame`` returns the image unchanged.  ``rois`` is not a mask and is
    refused: ROI features go through :func:`iter_roi_crops`.  Registry
    coordinates are scaled if the frame size differs from the view's.
    """

    rgb = image.convert("RGB")
    if region.type == "frame":
        return rgb
    if region.type != "polygon":
        raise ValueError(f"region type {region.type!r} cannot be applied as a frame mask")
    scale_x, scale_y = rgb.width / view.image_width, rgb.height / view.image_height
    points = [(x * scale_x, y * scale_y) for x, y in region.points]
    mask = Image.new("L", rgb.size, 0)
    ImageDraw.Draw(mask).polygon(points, fill=255)
    masked = Image.new("RGB", rgb.size, MASK_FILL)
    masked.paste(rgb, mask=mask)
    return masked


def scene_input(
    image_bytes: bytes,
    view: CameraViewConfig,
    feature: str,
    size: tuple[int, int] = SCENE_INPUT_SIZE,
) -> Image.Image:
    """Network input for a whole-frame feature: its region applied, then resized to ``size``."""

    with Image.open(BytesIO(image_bytes)) as image:
        image.load()
        return model_input(apply_region(image, view.region_for(feature), view), size)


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


__all__ = [
    "INPUT_SIZE",
    "PREPROCESSING_VERSION",
    "SCENE_INPUT_SIZE",
    "SCENE_PREPROCESSING_VERSION",
    "apply_region",
    "crop_roi",
    "iter_roi_crops",
    "model_input",
    "scene_input",
    "write_crops",
]
