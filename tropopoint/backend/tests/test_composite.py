import gzip
import io
import struct

import numpy as np
from fastapi import Response
from PIL import Image

from app import main
from app.composite import CompositeFrame, CompositeService, MRMS_BOUNDS, decode_grib2


def mrms_grib(pixels: np.ndarray) -> bytes:
    """Small template-3.0/template-5.41 message matching the live MRMS packing."""
    nj, ni = pixels.shape
    png = io.BytesIO()
    Image.fromarray(pixels.astype(np.uint16)).save(png, "PNG")

    section3 = bytearray(72)
    struct.pack_into(">I", section3, 0, len(section3)); section3[4] = 3
    struct.pack_into(">I", section3, 6, ni * nj)
    struct.pack_into(">H", section3, 12, 0)
    struct.pack_into(">II", section3, 30, ni, nj)
    struct.pack_into(">II", section3, 38, 1, 1_000_000)
    struct.pack_into(">ii", section3, 46, 54_995_000, 230_005_000)
    struct.pack_into(">ii", section3, 55, 20_005_000, 299_995_000)
    struct.pack_into(">II", section3, 63, 10_000, 10_000)
    section3[71] = 0

    section5 = bytearray(21)
    struct.pack_into(">I", section5, 0, len(section5)); section5[4] = 5
    struct.pack_into(">I", section5, 5, ni * nj)
    struct.pack_into(">H", section5, 9, 41)
    struct.pack_into(">fhh", section5, 11, -30.0, 0, 0)

    section7 = bytearray(5) + png.getvalue()
    struct.pack_into(">I", section7, 0, len(section7)); section7[4] = 7
    message = b"GRIB" + bytes(12) + section3 + section5 + section7 + b"7777"
    return gzip.compress(message)


def test_decode_grib2_uses_template_3_coordinates_and_png_shape() -> None:
    pixels = np.array([[0, 1, 2], [3, 9000, 5]], dtype=np.uint16)

    values, geometry = decode_grib2(mrms_grib(pixels))

    assert values.shape == (2, 3)
    assert np.isnan(values[0, 0]) and np.isnan(values[1, 1])
    np.testing.assert_array_equal(values[[0, 0, 1], [1, 2, 2]], [-29.0, -28.0, -25.0])
    np.testing.assert_allclose(geometry, (54.995, -129.995, 0.01, 0.01))


def test_latest_metadata_does_not_expand_the_composite_grid(monkeypatch) -> None:
    frame = CompositeFrame("frame", "2026-08-19T12:00:00+00:00", list(MRMS_BOUNDS), "source")
    monkeypatch.setattr(main.composite, "latest", lambda: frame)
    monkeypatch.setattr(main.composite, "_grid", lambda _: (_ for _ in ()).throw(AssertionError("grid decoded")))

    result = main.composite_latest(Response())

    assert result["bounds"] == MRMS_BOUNDS


def test_composite_grid_stays_in_memory_between_tile_requests() -> None:
    class MemoryCache:
        def __init__(self) -> None:
            self.store: dict[str, bytes] = {}

        def get(self, key: str) -> bytes | None:
            return self.store.get(key)

        def put(self, key: str, value: bytes, _: str) -> None:
            self.store[key] = value

    class Source:
        reads = 0

        def open(self, _: str, __: str) -> io.BytesIO:
            self.reads += 1
            return io.BytesIO(mrms_grib(np.array([[1, 2], [3, 4]], dtype=np.uint16)))

    service = CompositeService(MemoryCache())
    service.fs = Source()
    frame = CompositeFrame("frame", "", [], "source")

    first, geometry = service._grid(frame)
    second, _ = service._grid(frame)

    assert first is second
    assert first.flags.writeable is False
    assert service.fs.reads == 1
    np.testing.assert_allclose(geometry, (54.995, -129.995, 0.01, 0.01))
