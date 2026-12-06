"""The guide's tools. Each returns a typed result; the number check reads these results."""

import json
import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

Resort = Literal["massanutten", "wintergreen"]

ROOT = Path(__file__).resolve().parent.parent.parent
# Station timestamps look like fixed UTC-5 (docs/plan.md, inferred, not documented).
STATION_UTC_OFFSET = timedelta(hours=-5)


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
