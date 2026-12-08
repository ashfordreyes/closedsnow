"""The guide's tools. Each returns a typed result; the number check reads these results."""

import json
import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

Resort = Literal["massanutten", "wintergreen"]

ROOT = Path(__file__).resolve().parent.parent.parent
# Station timestamps look like fixed UTC-5 (docs/plan.md, inferred, not documented).
STATION_UTC_OFFSET = timedelta(hours=-5)


MapLayer = Literal["snow-squall", "composite", "warnings", "watches", "outlook", "mesoscale-discussions", "cape", "state-lines"]


Basemap = Literal["standard", "nasa", "satellite", "roads", "goes"]  # goes = GOES infrared
# Ids from radar/app/radar.py PRODUCTS; reflectivity is dBZ.
RadarProduct = Literal["reflectivity", "velocity", "spectrum_width", "differential_reflectivity", "correlation_coefficient"]


class MapAction(BaseModel):
    """A request for the dashboard's map. The browser applies it; nothing here reads the map."""

    type: Literal["focus", "layer", "station", "nearest_station", "basemap", "product", "elevation", "opacity"]
    resort: Resort | None = None
    layer: MapLayer | None = None
    on: bool | None = None
    station: str | None = Field(default=None, pattern=r"^[A-Z0-9]{4}$")
    basemap: Basemap | None = None
    product: RadarProduct | None = None
    degrees: float | None = Field(default=None, ge=0, le=20)
    value: float | None = Field(default=None, ge=0, le=1)


class Conditions(BaseModel):
    resort: Resort
    available: bool
    reason: str | None = None
    observed_at: str | None = None
    age_minutes: int | None = None
    age_hours: float | None = None
    base_temperature_f: float | None = None
    base_humidity_pct: float | None = None
    base_wind_mph: float | None = None
    base_wind_gust_mph: float | None = None
    summit_temperature_f: float | None = None
    summit_humidity_pct: float | None = None


def _datasets() -> Path:
    return Path(os.environ.get("CLOSEDSNOW_DATASETS", ROOT / "datasets"))


@lru_cache(maxsize=1)
def _latest_row(directory: Path) -> dict | None:
    """Newest row of the newest season file. Loaded once; the live feed replaces this."""
    files = sorted(directory.glob("2*.json"))
    if not files:
        return None
    rows = json.loads(files[-1].read_text())
    header, body = rows[0], rows[1:]
    if not body:
        return None
    return dict(zip(header, max(body, key=lambda row: row[1])))


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def get_conditions(resort: Resort, now: datetime | None = None) -> Conditions:
    """Latest station reading at the base and summit, and how old the reading is."""
    if resort != "massanutten":
        return Conditions(resort=resort, available=False, reason="No weather station is connected for this resort.")
    row = _latest_row(_datasets())
    if row is None:
        return Conditions(resort=resort, available=False, reason="No station data is loaded.")
    observed = datetime.strptime(row["Timestamp"], "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=timezone(STATION_UTC_OFFSET)
    )
    age = ((now or datetime.now(timezone.utc)) - observed).total_seconds() / 60
    return Conditions(
        resort=resort,
        available=True,
        observed_at=row["Timestamp"],
        age_minutes=round(age),
        age_hours=round(age / 60, 1),
        base_temperature_f=_number(row["Thermometer"]),
        base_humidity_pct=_number(row["Hygrometer"]),
        base_wind_mph=_number(row["Anemometer"]),
        base_wind_gust_mph=_number(row["10 Minute Wind Gust"]),
        summit_temperature_f=_number(row["Mountaintop Temperature"]),
        summit_humidity_pct=_number(row["Mountaintop Humidity"]),
    )


# --- check_webcam (ADR-0041): reads vision/'s observations/latest.json, schema v1 or v2 ---

OBSERVATION_SCHEMA_VERSIONS = (1, 2)
SCENE_CHECKS = {
    "bare_ground": "mud or bare ground",
    "natural_snowfall": "falling natural snow",
    "snowcat_present": "snowcats",
    "debris_present": "debris",
}
ALWAYS_NOT_CHECKED = ("grooming",)
WEBCAM_IMAGE_URL = "/api/v1/webcam/"  # served by app.py from the vision data root


class WebcamScene(BaseModel):
    """Whole-frame scene model reading. ``skier_count`` is what one camera view shows, not the whole mountain."""

    model_id: str
    skier_count: int | None = None
    attributes: dict[str, str] = Field(default_factory=dict)
    counts: dict[str, int] = Field(default_factory=dict)


class WebcamReading(BaseModel):
    resort: Resort
    camera: str | None = None
    available: bool
    reason: str | None = None
    captured_at: str | None = None
    age_minutes: int | None = None
    age_hours: float | None = None
    summary: str | None = None
    plume_labels: list[dict] = Field(default_factory=list)
    scene: WebcamScene | None = None
    not_checked: str = ""
    image_url: str | None = None  # same-origin link to the frame; the answer embeds it as a markdown image


def _observations() -> Path:
    return Path(os.environ.get("CLOSEDSNOW_OBSERVATIONS", ROOT / "observations")) / "latest.json"


def frames_root() -> Path:
    """Vision data root, read-only: frames live under ``raw/`` (observation ``image_path`` is relative to it)."""
    return Path(os.environ.get("CLOSEDSNOW_VISION_DATA", ROOT / "vision" / "data"))


def _not_checked(scene: dict | None) -> str:
    """What this reading did not look at, so the answer can say so (answer rule 2)."""
    read = set()
    if scene and scene.get("available"):
        read = {row["name"] for row in scene.get("attributes", []) if row["value"] != "unknown"}
    missing = [label for name, label in SCENE_CHECKS.items() if name not in read]
    if not (scene and scene.get("available") and "skier" in scene.get("counts", {})):
        missing.insert(0, "crowds")
    return "Not checked: " + ", ".join([*missing, *ALWAYS_NOT_CHECKED]) + "."


def _scene(row: dict | None) -> WebcamScene | None:
    if not row or not row.get("available"):
        return None
    counts = {name: int(n) for name, n in row.get("counts", {}).items()}
    return WebcamScene(
        model_id=row["model_id"],
        skier_count=counts.get("skier"),
        attributes={a["name"]: a["value"] for a in row.get("attributes", []) if a["value"] != "unknown"},
        counts=counts,
    )


def check_webcam(resort: Resort, cam: str | None = None, now: datetime | None = None) -> WebcamReading:
    """Newest webcam reading for a resort (one camera, or the newest if ``cam`` is None)."""
    path = _observations()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        version = document["schema_version"]
        rows = [row for row in document["cameras"] if row["resort"] == resort]
    except FileNotFoundError:
        return WebcamReading(resort=resort, available=False, reason="No webcam readings have been written yet.")
    except (OSError, ValueError, KeyError, TypeError):
        return WebcamReading(resort=resort, available=False, reason="The webcam readings file could not be read.")
    if version not in OBSERVATION_SCHEMA_VERSIONS:
        return WebcamReading(resort=resort, available=False, reason="The webcam readings file has an unsupported version.")
    if cam is not None:
        rows = [row for row in rows if row["camera"] == cam]
    if not rows:
        what = f"camera {cam} at this resort" if cam else "any camera at this resort"
        return WebcamReading(resort=resort, camera=cam, available=False, reason=f"No webcam reading exists for {what}.")
    row = max(rows, key=lambda r: r["captured_at"])
    captured = datetime.strptime(row["captured_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    age = ((now or datetime.now(timezone.utc)) - captured).total_seconds() / 60
    scene_row = row.get("scene") if version >= 2 else None
    scene = _scene(scene_row)
    plume = bool(row["available"])
    if not plume and scene is None:
        reason = row["reason"] or "No promoted model produced a reading."
    else:
        reason = None
    # The producer's summary ends with its own fixed "Not checked" text; this tool states it from what it actually has.
    summary = row["summary"].partition(" Not checked:")[0]
    return WebcamReading(
        resort=resort,
        camera=row["camera"],
        available=plume or scene is not None,
        reason=reason,
        captured_at=row["captured_at"],
        age_minutes=round(age),
        age_hours=round(age / 60, 1),
        summary=summary,
        plume_labels=row["labels"] if plume else [],
        scene=scene,
        not_checked=_not_checked(scene_row),
        image_url=WEBCAM_IMAGE_URL + quote(row["image_path"]),
    )


def show_resort(resort: Resort) -> MapAction:
    return MapAction(type="focus", resort=resort)


def set_map_layer(layer: MapLayer, on: bool) -> MapAction:
    return MapAction(type="layer", layer=layer, on=on)


def select_radar_station(station: str, product: RadarProduct | None = None) -> MapAction:
    return MapAction(type="station", station=station.upper(), product=product)


def select_nearest_radar_station(resort: Resort, product: RadarProduct | None = None) -> MapAction:
    """The page picks the site: it holds the station catalog and the resort coordinates."""
    return MapAction(type="nearest_station", resort=resort, product=product)


def set_basemap(basemap: Basemap) -> MapAction:
    return MapAction(type="basemap", basemap=basemap)


def set_radar_product(product: RadarProduct) -> MapAction:
    return MapAction(type="product", product=product)


def set_radar_elevation(degrees: float) -> MapAction:
    return MapAction(type="elevation", degrees=degrees)


def set_radar_opacity(value: float) -> MapAction:
    return MapAction(type="opacity", value=value)
