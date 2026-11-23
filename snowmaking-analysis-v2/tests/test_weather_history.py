"""Historical weather provenance, DST, resampling, and signed-join tests."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from snowmaking.weather_history import (
    WeatherJoinPolicy,
    WeatherJoinStatus,
    WeatherObservation,
    WeatherQCPolicy,
    WeatherRowStatus,
    WeatherSourceMetadata,
    build_weather_manifest,
    iter_weather_observations,
    join_image_to_weather,
    resample_observations,
    stull_wet_bulb_f,
)


def metadata() -> WeatherSourceMetadata:
    return WeatherSourceMetadata(
        provider="provider-a",
        station_id="station-a",
        timezone_name="America/New_York",
        units={
            "Thermometer": "degF",
            "Mountaintop Temperature": "degF",
            "Mountaintop Humidity": "percent",
        },
        latitude=38.4,
        longitude=-78.7,
        elevation_m=850.0,
    )


def observation(identifier: str, minute: int) -> WeatherObservation:
    instant = datetime(2026, 1, 1, 12, minute, tzinfo=timezone.utc)
    return WeatherObservation(
        observation_id=identifier,
        source_id="source-a",
        external_record_id=identifier,
        observed_at=instant,
        local_timestamp=instant.isoformat(),
        dst_fold=0,
        status=WeatherRowStatus.VALID,
        values={"Thermometer": 25.0 + minute},
        raw_values={"Record ID": identifier},
        raw_row_sha256=("a" if identifier == "prior" else "b") * 64,
    )


class WeatherHistoryTests(unittest.TestCase):
    def test_cr_only_manifest_and_source_order_resolve_both_fall_folds(self) -> None:
        headers = [
            "Record ID",
            "Timestamp",
            "Thermometer",
            "Mountaintop Temperature",
            "Mountaintop Humidity",
        ]
        rows = [
            ["1", "2024-11-03 00:59:00", "30", "20", "80"],
            ["2", "2024-11-03 01:30:00", "30", "20", "80"],
            ["3", "2024-11-03 01:59:00", "30", "20", "80"],
            ["4", "2024-11-03 01:00:00", "30", "20", "80"],
            ["5", "2024-11-03 01:30:00", "30", "0", "0"],
            ["6", "2024-11-03 02:00:00", "30", "null", "null"],
        ]
        raw = "\r".join(
            [",".join(headers), *( ",".join(row) for row in rows )]
        ) + "\r"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "weather.csv"
            path.write_bytes(raw.encode("utf-8"))
            manifest = build_weather_manifest(path, metadata())
            parsed = tuple(iter_weather_observations(path, manifest))

        self.assertEqual(manifest.row_count, 6)
        self.assertEqual(manifest.newline_counts, {"crlf": 0, "cr": 7, "lf": 0})
        self.assertEqual(parsed[1].dst_fold, 0)
        self.assertEqual(parsed[4].dst_fold, 1)
        self.assertLess(parsed[1].observed_at, parsed[4].observed_at)
        self.assertIn("mountaintop_pair_zero_candidate_sentinel", parsed[4].qc_flags)
        self.assertIn("mountaintop_pair_missing", parsed[5].qc_flags)
        self.assertTrue(all(row.raw_values for row in parsed))

    def test_signed_join_prefers_prior_on_equal_distance(self) -> None:
        prior = observation("prior", 0)
        later = observation("later", 2)
        capture = datetime(2026, 1, 1, 12, 1, tzinfo=timezone.utc)

        joined = join_image_to_weather(
            "image-a",
            capture,
            (later, prior),
            station_id="station-a",
            policy=WeatherJoinPolicy(tolerance_seconds=60, tie_break="prior"),
        )

        self.assertEqual(joined.status, WeatherJoinStatus.MATCHED)
        self.assertEqual(joined.observation_id, "prior")
        self.assertEqual(joined.delta_seconds, -60)

    def test_join_boundary_and_explicit_no_coverage(self) -> None:
        observations = (observation("prior", 0), observation("later", 10))
        within = join_image_to_weather(
            "image-a",
            datetime(2026, 1, 1, 12, 5, tzinfo=timezone.utc),
            observations,
            station_id="station-a",
            policy=WeatherJoinPolicy(tolerance_seconds=299),
        )
        outside_coverage = join_image_to_weather(
            "image-b",
            datetime(2026, 1, 1, 11, 59, tzinfo=timezone.utc),
            observations,
            station_id="station-a",
        )
        self.assertEqual(within.status, WeatherJoinStatus.OUTSIDE_TOLERANCE)
        self.assertEqual(outside_coverage.status, WeatherJoinStatus.NO_COVERAGE)

    def test_resampling_retains_source_ids_and_missing_counts(self) -> None:
        first = observation("prior", 0)
        second = WeatherObservation(
            observation_id="second",
            source_id="source-a",
            external_record_id="second",
            observed_at=datetime(2026, 1, 1, 12, 1, tzinfo=timezone.utc),
            local_timestamp="2026-01-01 07:01:00",
            dst_fold=0,
            status=WeatherRowStatus.VALID,
            values={"Thermometer": None},
            raw_values={"Record ID": "second"},
            raw_row_sha256="c" * 64,
        )
        result = resample_observations(
            (second, first), station_id="station-a", interval_minutes=5
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].values["Thermometer"], 25.0)
        self.assertEqual(result[0].missing_counts["Thermometer"], 1)
        self.assertEqual(result[0].source_observation_ids, ("prior", "second"))

    def test_wet_bulb_is_not_wbgt_and_validates_humidity(self) -> None:
        self.assertAlmostEqual(stull_wet_bulb_f(32.0, 100.0), 32.0, delta=0.5)
        with self.assertRaises(ValueError):
            stull_wet_bulb_f(32.0, 101.0)

    def test_manifest_rejects_post_inventory_byte_mutation(self) -> None:
        """Rows cannot be parsed under a stale immutable-source identity."""

        raw = (
            "Record ID,Timestamp,Thermometer,Mountaintop Temperature,"
            "Mountaintop Humidity\r1,2026-01-01 07:00:00,25,20,80\r"
        )
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "weather.csv"
            path.write_bytes(raw.encode())
            manifest = build_weather_manifest(path, metadata())
            path.write_bytes(raw.replace(",25,", ",26,").encode())
            with self.assertRaisesRegex(ValueError, "bytes changed"):
                tuple(iter_weather_observations(path, manifest))

    def test_invalid_and_sentinel_rows_are_excluded_by_qc_policy(self) -> None:
        """Unusable values neither match an image nor enter interval means."""

        invalid = WeatherObservation(
            observation_id="invalid",
            source_id="source-a",
            external_record_id="invalid",
            observed_at=datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
            local_timestamp="2026-01-01 07:00:00",
            dst_fold=0,
            status=WeatherRowStatus.INVALID_NUMERIC_VALUE,
            values={"Thermometer": None},
            raw_values={"Record ID": "invalid"},
            raw_row_sha256="d" * 64,
            qc_flags=("invalid_numeric:Thermometer",),
        )
        sentinel = WeatherObservation(
            observation_id="sentinel",
            source_id="source-a",
            external_record_id="sentinel",
            observed_at=datetime(2026, 1, 1, 12, 1, tzinfo=timezone.utc),
            local_timestamp="2026-01-01 07:01:00",
            dst_fold=0,
            status=WeatherRowStatus.VALID,
            values={"Mountaintop Temperature": 0.0},
            raw_values={"Record ID": "sentinel"},
            raw_row_sha256="e" * 64,
            qc_flags=("mountaintop_pair_zero_candidate_sentinel",),
        )
        policy = WeatherQCPolicy()

        joined = join_image_to_weather(
            "image-qc",
            datetime(2026, 1, 1, 12, 0, 30, tzinfo=timezone.utc),
            (invalid, sentinel),
            station_id="station-a",
            qc_policy=policy,
        )
        resampled = resample_observations(
            (invalid, sentinel), station_id="station-a", qc_policy=policy
        )

        self.assertEqual(joined.status, WeatherJoinStatus.NO_USABLE_OBSERVATION)
        self.assertEqual(
            joined.reason, "all_timezone_resolved_observations_failed_qc"
        )
        self.assertEqual(len(resampled), 1)
        self.assertEqual(resampled[0].source_observation_ids, ())
        self.assertEqual(
            resampled[0].excluded_observation_ids, ("invalid", "sentinel")
        )


if __name__ == "__main__":
    unittest.main()
