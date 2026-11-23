"""Provenance-rich historical weather ingestion, resampling, and signed joins.

The loader never treats WBGT as psychrometric wet bulb, never silently fills a
missing value, and never invents station/timezone/unit metadata.  Original CSV
bytes are identified by a manifest hash; every parsed row retains its raw field
strings and row hash.  DST folds are resolved only when input order makes the
choice monotonic; otherwise the row remains explicitly ambiguous.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import hashlib
import math
from pathlib import Path
from types import MappingProxyType
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .ids import deterministic_id


WEATHER_CSV_PARSER_VERSION = "historical-weather-csv-v1"
WEATHER_JOIN_POLICY_VERSION = "signed-nearest-weather-join-v1"

TIMESTAMP_FIELD = "Timestamp"
RECORD_ID_FIELD = "Record ID"
MOUNTAINTOP_HUMIDITY = "Mountaintop Humidity"
MOUNTAINTOP_TEMPERATURE = "Mountaintop Temperature"
WBGT_FIELD = "Wet Bulb Globe Temperature"

NON_NUMERIC_FIELDS = frozenset(
    {RECORD_ID_FIELD, TIMESTAMP_FIELD, "Barometer Tendency"}
)


class WeatherRowStatus(str, Enum):
    """Time/QC disposition of one preserved raw weather row."""

    VALID = "valid"
    DST_AMBIGUOUS = "dst_ambiguous"
    NONEXISTENT_LOCAL_TIME = "nonexistent_local_time"
    INVALID_TIMESTAMP = "invalid_timestamp"
    INVALID_NUMERIC_VALUE = "invalid_numeric_value"


class WeatherJoinStatus(str, Enum):
    """Outcome of a versioned image-to-observation join."""

    MATCHED = "matched"
    NO_COVERAGE = "no_coverage"
    OUTSIDE_TOLERANCE = "outside_tolerance"
    NO_USABLE_OBSERVATION = "no_usable_observation"


@dataclass(frozen=True, slots=True)
class WeatherQCPolicy:
    """Versioned rule for excluding structurally unusable weather rows."""

    version: str = "weather-qc-usability-v1"
    excluded_flags: tuple[str, ...] = (
        "mountaintop_pair_zero_candidate_sentinel",
    )

    def __post_init__(self) -> None:
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("weather QC policy version is required")
        if any(not isinstance(flag, str) or not flag for flag in self.excluded_flags):
            raise ValueError("excluded weather QC flags must be non-empty strings")

    def rejection_reasons(self, observation: "WeatherObservation") -> tuple[str, ...]:
        reasons: list[str] = []
        if observation.status is not WeatherRowStatus.VALID:
            reasons.append(f"row_status:{observation.status.value}")
        reasons.extend(
            f"qc_flag:{flag}"
            for flag in self.excluded_flags
            if flag in observation.qc_flags
        )
        return tuple(reasons)


def _freeze_mapping(value: Mapping[str, Any]) -> Mapping[str, Any]:
    return MappingProxyType(dict(value))


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value


def _file_sha256(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _row_sha256(headers: Sequence[str], row: Mapping[str, str]) -> str:
    digest = hashlib.sha256()
    for header in headers:
        digest.update(header.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(row.get(header, "")).encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class WeatherSourceMetadata:
    """Required operator-confirmed station, unit, location, and time contract."""

    provider: str
    station_id: str
    timezone_name: str
    units: Mapping[str, str]
    latitude: float
    longitude: float
    elevation_m: float
    parser_version: str = WEATHER_CSV_PARSER_VERSION
    provider_station_id: str | None = None
    qc_policy_version: str | None = None

    def __post_init__(self) -> None:
        for name in ("provider", "station_id", "timezone_name", "parser_version"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f"{name} is required")
        try:
            ZoneInfo(self.timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown IANA timezone {self.timezone_name!r}") from exc
        if not isinstance(self.units, Mapping) or not self.units:
            raise ValueError("explicit field units are required")
        object.__setattr__(self, "units", _freeze_mapping(self.units))
        for name in ("latitude", "longitude", "elevation_m"):
            value = float(getattr(self, name))
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite")

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "station_id": self.station_id,
            "timezone_name": self.timezone_name,
            "units": dict(self.units),
            "latitude": self.latitude,
            "longitude": self.longitude,
            "elevation_m": self.elevation_m,
            "parser_version": self.parser_version,
            "provider_station_id": self.provider_station_id,
            "qc_policy_version": self.qc_policy_version,
        }


@dataclass(frozen=True, slots=True)
class WeatherSourceManifest:
    """Checksum, serialization, schema, and provider lineage for raw CSV bytes."""

    source_id: str
    path: str
    sha256: str
    byte_size: int
    row_count: int
    headers: tuple[str, ...]
    newline_counts: Mapping[str, int]
    metadata: WeatherSourceMetadata

    def __post_init__(self) -> None:
        object.__setattr__(self, "newline_counts", _freeze_mapping(self.newline_counts))

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "row_count": self.row_count,
            "headers": list(self.headers),
            "newline_counts": dict(self.newline_counts),
            "metadata": self.metadata.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class WeatherObservation:
    """One parsed row retaining raw values, row hash, units, and QC state."""

    observation_id: str
    source_id: str
    external_record_id: str
    observed_at: datetime | None
    local_timestamp: str
    dst_fold: int | None
    status: WeatherRowStatus
    values: Mapping[str, float | None]
    raw_values: Mapping[str, str]
    raw_row_sha256: str
    qc_flags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.observed_at is not None:
            _aware(self.observed_at, "observed_at")
        object.__setattr__(self, "status", WeatherRowStatus(self.status))
        object.__setattr__(self, "values", _freeze_mapping(self.values))
        object.__setattr__(self, "raw_values", _freeze_mapping(self.raw_values))

    def to_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "source_id": self.source_id,
            "external_record_id": self.external_record_id,
            "observed_at": self.observed_at.isoformat() if self.observed_at else None,
            "local_timestamp": self.local_timestamp,
            "dst_fold": self.dst_fold,
            "status": self.status.value,
            "values": dict(self.values),
            "raw_values": dict(self.raw_values),
            "raw_row_sha256": self.raw_row_sha256,
            "qc_flags": list(self.qc_flags),
        }


@dataclass(frozen=True, slots=True)
class ResampledWeatherObservation:
    """Canonical interval aggregate retaining every contributing row ID."""

    resampled_id: str
    station_id: str
    interval_start: datetime
    interval_end: datetime
    policy_version: str
    values: Mapping[str, float | None]
    missing_counts: Mapping[str, int]
    source_observation_ids: tuple[str, ...]
    excluded_observation_ids: tuple[str, ...] = ()
    exclusion_reasons: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _aware(self.interval_start, "interval_start")
        _aware(self.interval_end, "interval_end")
        object.__setattr__(self, "values", _freeze_mapping(self.values))
        object.__setattr__(self, "missing_counts", _freeze_mapping(self.missing_counts))
        object.__setattr__(
            self, "exclusion_reasons", _freeze_mapping(self.exclusion_reasons)
        )


@dataclass(frozen=True, slots=True)
class WeatherJoinPolicy:
    """Versioned signed-nearest policy; equal distances prefer the prior row."""

    tolerance_seconds: float = 300.0
    version: str = WEATHER_JOIN_POLICY_VERSION
    tie_break: str = "prior"

    def __post_init__(self) -> None:
        if self.tolerance_seconds < 0:
            raise ValueError("join tolerance must be non-negative")
        if self.tie_break not in {"prior", "later"}:
            raise ValueError("tie_break must be prior or later")


@dataclass(frozen=True, slots=True)
class ImageWeatherJoin:
    """Versioned image/observation match with signed time and station lineage."""

    join_id: str
    image_id: str
    station_id: str
    capture_time: datetime
    status: WeatherJoinStatus
    policy_version: str
    tolerance_seconds: float
    observation_id: str | None = None
    observation_time: datetime | None = None
    delta_seconds: float | None = None
    station_distance_km: float | None = None
    elevation_delta_m: float | None = None
    qc_flags: tuple[str, ...] = ()
    reason: str | None = None

    def __post_init__(self) -> None:
        _aware(self.capture_time, "capture_time")
        if self.observation_time is not None:
            _aware(self.observation_time, "observation_time")
        object.__setattr__(self, "status", WeatherJoinStatus(self.status))

    def to_dict(self) -> dict[str, Any]:
        return {
            "join_id": self.join_id,
            "image_id": self.image_id,
            "station_id": self.station_id,
            "capture_time": self.capture_time.isoformat(),
            "status": self.status.value,
            "policy_version": self.policy_version,
            "tolerance_seconds": self.tolerance_seconds,
            "observation_id": self.observation_id,
            "observation_time": self.observation_time.isoformat() if self.observation_time else None,
            "delta_seconds": self.delta_seconds,
            "station_distance_km": self.station_distance_km,
            "elevation_delta_m": self.elevation_delta_m,
            "qc_flags": list(self.qc_flags),
            "reason": self.reason,
        }


def build_weather_manifest(
    path: Path,
    metadata: WeatherSourceMetadata,
) -> WeatherSourceManifest:
    """Stream the raw file to reproduce checksum, row count, schema, and newlines."""

    path = path.expanduser().resolve()
    sha256, byte_size = _file_sha256(path)
    raw = path.read_bytes()
    newline_counts = {
        "crlf": raw.count(b"\r\n"),
        "cr": raw.count(b"\r") - raw.count(b"\r\n"),
        "lf": raw.count(b"\n") - raw.count(b"\r\n"),
    }
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            headers = tuple(next(reader))
        except StopIteration as exc:
            raise ValueError("weather CSV is empty") from exc
        row_count = sum(1 for row in reader if row)
    source_id = deterministic_id(
        "weather_source",
        sha256,
        byte_size,
        row_count,
        headers,
        metadata.to_dict(),
    )
    return WeatherSourceManifest(
        source_id=source_id,
        path=str(path),
        sha256=sha256,
        byte_size=byte_size,
        row_count=row_count,
        headers=headers,
        newline_counts=newline_counts,
        metadata=metadata,
    )


def _utc_candidates(local_time: datetime, zone: ZoneInfo) -> tuple[tuple[int, datetime], ...]:
    candidates: list[tuple[int, datetime]] = []
    seen: set[datetime] = set()
    for fold in (0, 1):
        aware = local_time.replace(tzinfo=zone, fold=fold)
        utc_value = aware.astimezone(timezone.utc)
        round_trip = utc_value.astimezone(zone)
        if round_trip.replace(tzinfo=None) != local_time or round_trip.fold != fold:
            continue
        if utc_value not in seen:
            candidates.append((fold, utc_value))
            seen.add(utc_value)
    return tuple(candidates)


def iter_weather_observations(
    path: Path,
    manifest: WeatherSourceManifest,
) -> Iterator[WeatherObservation]:
    """Yield every raw row exactly once with deterministic time/QC disposition."""

    resolved_path = path.expanduser().resolve()
    current_sha256, current_size = _file_sha256(resolved_path)
    if current_sha256 != manifest.sha256 or current_size != manifest.byte_size:
        raise ValueError(
            "weather CSV bytes changed after manifest creation: "
            f"expected {manifest.sha256}/{manifest.byte_size}, "
            f"found {current_sha256}/{current_size}"
        )
    zone = ZoneInfo(manifest.metadata.timezone_name)
    last_utc: datetime | None = None
    parsed_row_count = 0
    with resolved_path.open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != manifest.headers:
            raise ValueError("weather CSV headers changed after manifest creation")
        for row_index, raw_row in enumerate(reader, start=1):
            parsed_row_count += 1
            raw_values = {header: str(raw_row.get(header) or "") for header in manifest.headers}
            row_hash = _row_sha256(manifest.headers, raw_values)
            record_id = raw_values.get(RECORD_ID_FIELD) or f"row-{row_index}"
            local_text = raw_values.get(TIMESTAMP_FIELD, "")
            status = WeatherRowStatus.VALID
            observed_at: datetime | None = None
            dst_fold: int | None = None
            qc_flags: list[str] = []
            try:
                local_time = datetime.fromisoformat(local_text)
                if local_time.tzinfo is not None:
                    raise ValueError("historical wall time unexpectedly contains offset")
                candidates = _utc_candidates(local_time, zone)
                if not candidates:
                    status = WeatherRowStatus.NONEXISTENT_LOCAL_TIME
                    qc_flags.append("nonexistent_local_time")
                elif len(candidates) == 1:
                    dst_fold, observed_at = candidates[0]
                else:
                    monotonic = [candidate for candidate in candidates if last_utc is None or candidate[1] > last_utc]
                    if last_utc is None or not monotonic:
                        status = WeatherRowStatus.DST_AMBIGUOUS
                        qc_flags.append("dst_fold_unresolved")
                    else:
                        dst_fold, observed_at = min(monotonic, key=lambda item: item[1])
                        qc_flags.append("dst_fold_inferred_from_source_order")
            except ValueError:
                status = WeatherRowStatus.INVALID_TIMESTAMP
                qc_flags.append("invalid_timestamp")

            values: dict[str, float | None] = {}
            invalid_numeric = False
            for header in manifest.headers:
                if header in NON_NUMERIC_FIELDS:
                    continue
                raw_value = raw_values[header].strip()
                if raw_value.lower() in {"", "null", "none", "nan", "na"}:
                    values[header] = None
                    continue
                try:
                    parsed = float(raw_value)
                    if not math.isfinite(parsed):
                        raise ValueError
                    values[header] = parsed
                except ValueError:
                    values[header] = None
                    invalid_numeric = True
                    qc_flags.append(f"invalid_numeric:{header}")
            if invalid_numeric and status is WeatherRowStatus.VALID:
                status = WeatherRowStatus.INVALID_NUMERIC_VALUE
            mountain_humidity = values.get(MOUNTAINTOP_HUMIDITY)
            mountain_temperature = values.get(MOUNTAINTOP_TEMPERATURE)
            if mountain_humidity is None and mountain_temperature is None:
                qc_flags.append("mountaintop_pair_missing")
            if mountain_humidity == 0.0 and mountain_temperature == 0.0:
                qc_flags.append("mountaintop_pair_zero_candidate_sentinel")
            if observed_at is not None:
                last_utc = observed_at
            observation_id = deterministic_id(
                "weather_observation",
                manifest.metadata.provider,
                manifest.metadata.station_id,
                record_id,
                observed_at,
                row_hash,
            )
            yield WeatherObservation(
                observation_id=observation_id,
                source_id=manifest.source_id,
                external_record_id=record_id,
                observed_at=observed_at,
                local_timestamp=local_text,
                dst_fold=dst_fold,
                status=status,
                values=values,
                raw_values=raw_values,
                raw_row_sha256=row_hash,
                qc_flags=tuple(sorted(set(qc_flags))),
            )
    if parsed_row_count != manifest.row_count:
        raise ValueError(
            "weather CSV row count changed after manifest creation: "
            f"expected {manifest.row_count}, found {parsed_row_count}"
        )


def resample_observations(
    observations: Iterable[WeatherObservation],
    *,
    station_id: str,
    interval_minutes: int = 5,
    policy_version: str = "mean-utc-bin-v1",
    qc_policy: WeatherQCPolicy | None = None,
) -> tuple[ResampledWeatherObservation, ...]:
    """Aggregate valid rows into reproducible UTC bins with missingness lineage."""

    if interval_minutes <= 0:
        raise ValueError("interval_minutes must be positive")
    qc_policy = qc_policy or WeatherQCPolicy()
    interval_seconds = interval_minutes * 60
    groups: dict[datetime, list[WeatherObservation]] = defaultdict(list)
    for observation in observations:
        if observation.observed_at is None:
            continue
        observed_utc = observation.observed_at.astimezone(timezone.utc)
        epoch = int(observed_utc.timestamp())
        start = datetime.fromtimestamp(
            epoch - epoch % interval_seconds, tz=timezone.utc
        )
        groups[start].append(observation)
    output: list[ResampledWeatherObservation] = []
    for start in sorted(groups):
        all_rows = sorted(
            groups[start], key=lambda row: (row.observed_at, row.observation_id)
        )
        rejected = {
            row.observation_id: qc_policy.rejection_reasons(row)
            for row in all_rows
            if qc_policy.rejection_reasons(row)
        }
        rows = [row for row in all_rows if row.observation_id not in rejected]
        fields = sorted({field for row in rows for field in row.values})
        values: dict[str, float | None] = {}
        missing: dict[str, int] = {}
        for field_name in fields:
            present = [row.values[field_name] for row in rows if row.values.get(field_name) is not None]
            missing[field_name] = len(rows) - len(present)
            values[field_name] = sum(present) / len(present) if present else None
        end = start + timedelta(seconds=interval_seconds)
        source_ids = tuple(row.observation_id for row in rows)
        resampled_id = deterministic_id(
            "resampled_weather",
            station_id,
            start,
            end,
            policy_version,
            values,
            missing,
            source_ids,
            qc_policy.version,
            rejected,
        )
        output.append(
            ResampledWeatherObservation(
                resampled_id=resampled_id,
                station_id=station_id,
                interval_start=start,
                interval_end=end,
                policy_version=policy_version,
                values=values,
                missing_counts=missing,
                source_observation_ids=source_ids,
                excluded_observation_ids=tuple(sorted(rejected)),
                exclusion_reasons=rejected,
            )
        )
    return tuple(output)


def join_image_to_weather(
    image_id: str,
    capture_time: datetime,
    observations: Sequence[WeatherObservation],
    *,
    station_id: str,
    policy: WeatherJoinPolicy | None = None,
    station_distance_km: float | None = None,
    elevation_delta_m: float | None = None,
    qc_policy: WeatherQCPolicy | None = None,
) -> ImageWeatherJoin:
    """Join one image to the nearest usable observation with a signed delta."""

    _aware(capture_time, "capture_time")
    policy = policy or WeatherJoinPolicy()
    qc_policy = qc_policy or WeatherQCPolicy()
    resolved = sorted(
        (
            observation
            for observation in observations
            if observation.observed_at is not None
        ),
        key=lambda observation: (observation.observed_at, observation.observation_id),
    )
    usable = sorted(
        (
            observation
            for observation in resolved
            if not qc_policy.rejection_reasons(observation)
        ),
        key=lambda observation: (observation.observed_at, observation.observation_id),
    )
    base_components = (
        image_id,
        station_id,
        capture_time,
        policy.version,
        policy.tolerance_seconds,
        policy.tie_break,
        qc_policy.version,
    )
    if not usable:
        excluded_reasons = sorted(
            {
                reason
                for observation in resolved
                for reason in qc_policy.rejection_reasons(observation)
            }
        )
        return ImageWeatherJoin(
            join_id=deterministic_id("image_weather_join", *base_components, None),
            image_id=image_id,
            station_id=station_id,
            capture_time=capture_time,
            status=WeatherJoinStatus.NO_USABLE_OBSERVATION,
            policy_version=policy.version,
            tolerance_seconds=policy.tolerance_seconds,
            qc_flags=tuple(excluded_reasons),
            reason=(
                "all_timezone_resolved_observations_failed_qc"
                if resolved
                else "no_timezone_resolved_observations"
            ),
        )
    capture_utc = capture_time.astimezone(timezone.utc)
    if capture_utc < usable[0].observed_at or capture_utc > usable[-1].observed_at:
        return ImageWeatherJoin(
            join_id=deterministic_id("image_weather_join", *base_components, "coverage"),
            image_id=image_id,
            station_id=station_id,
            capture_time=capture_time,
            status=WeatherJoinStatus.NO_COVERAGE,
            policy_version=policy.version,
            tolerance_seconds=policy.tolerance_seconds,
            reason="capture_time_outside_observation_coverage",
        )

    def sort_key(observation: WeatherObservation) -> tuple[float, int, datetime, str]:
        delta = (observation.observed_at - capture_utc).total_seconds()
        tie_rank = 0 if (delta <= 0) == (policy.tie_break == "prior") else 1
        return abs(delta), tie_rank, observation.observed_at, observation.observation_id

    selected = min(usable, key=sort_key)
    delta_seconds = (selected.observed_at - capture_utc).total_seconds()
    if abs(delta_seconds) > policy.tolerance_seconds:
        return ImageWeatherJoin(
            join_id=deterministic_id(
                "image_weather_join", *base_components, selected.observation_id, "outside"
            ),
            image_id=image_id,
            station_id=station_id,
            capture_time=capture_time,
            status=WeatherJoinStatus.OUTSIDE_TOLERANCE,
            policy_version=policy.version,
            tolerance_seconds=policy.tolerance_seconds,
            observation_id=selected.observation_id,
            observation_time=selected.observed_at,
            delta_seconds=delta_seconds,
            station_distance_km=station_distance_km,
            elevation_delta_m=elevation_delta_m,
            qc_flags=selected.qc_flags,
            reason="nearest_observation_exceeds_tolerance",
        )
    join_id = deterministic_id(
        "image_weather_join", *base_components, selected.observation_id, delta_seconds
    )
    return ImageWeatherJoin(
        join_id=join_id,
        image_id=image_id,
        station_id=station_id,
        capture_time=capture_time,
        status=WeatherJoinStatus.MATCHED,
        policy_version=policy.version,
        tolerance_seconds=policy.tolerance_seconds,
        observation_id=selected.observation_id,
        observation_time=selected.observed_at,
        delta_seconds=delta_seconds,
        station_distance_km=station_distance_km,
        elevation_delta_m=elevation_delta_m,
        qc_flags=selected.qc_flags,
    )


def stull_wet_bulb_f(temperature_f: float, relative_humidity: float) -> float:
    """Return psychrometric wet bulb (°F), explicitly not the WBGT CSV field."""

    if not 0.0 <= relative_humidity <= 100.0:
        raise ValueError("relative_humidity must be between 0 and 100")
    temperature_c = (temperature_f - 32.0) * 5.0 / 9.0
    wet_bulb_c = (
        temperature_c * math.atan(0.151977 * math.sqrt(relative_humidity + 8.313659))
        + math.atan(temperature_c + relative_humidity)
        - math.atan(relative_humidity - 1.676331)
        + 0.00391838
        * relative_humidity ** 1.5
        * math.atan(0.023101 * relative_humidity)
        - 4.686035
    )
    return wet_bulb_c * 9.0 / 5.0 + 32.0


__all__ = [
    "ImageWeatherJoin",
    "ResampledWeatherObservation",
    "WeatherJoinPolicy",
    "WeatherJoinStatus",
    "WeatherObservation",
    "WeatherQCPolicy",
    "WeatherRowStatus",
    "WeatherSourceManifest",
    "WeatherSourceMetadata",
    "build_weather_manifest",
    "iter_weather_observations",
    "join_image_to_weather",
    "resample_observations",
    "stull_wet_bulb_f",
]
