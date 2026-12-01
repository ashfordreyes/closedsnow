from __future__ import annotations

import hashlib
import io
import zipfile

import httpx
import numpy as np
import pytest
from fastapi import HTTPException, Response
from PIL import Image

from conftest import FakeCache

from app import main
from app.overlays import (
    CAPE_MAX_ZOOM,
    OUTLOOK_CATEGORIES,
    SNSQ_MAX_ZOOM,
    SPC_PROVIDER,
    SPC_SECTOR19_CENTER,
    SPC_SECTOR19_REFERENCE_PIXEL,
    SPC_SECTOR19_SIZE,
    CapeFrame,
    CapeService,
    Day1OutlookService,
    MesoscaleDiscussionService,
    OverlayUnavailable,
    RasterFrameExpired,
    SnowSquallFrame,
    SnowSquallService,
    _decode_cape_contours,
    _decode_snsq,
    _parse_md_index,
    _sector19_source_indices,
    normalize_day1_outlook,
    normalize_mesoscale_discussion,
)


def polygon(west: float = -100.0, south: float = 35.0) -> dict[str, object]:
    return {
        "type": "Polygon",
        "coordinates": [[
            [west, south],
            [west + 1, south],
            [west + 1, south + 1],
            [west, south + 1],
            [west, south],
        ]],
    }


def outlook_payload() -> dict[str, object]:
    metadata = {
        "ISSUE_ISO": "2026-08-20T16:30:00+00:00",
        "VALID_ISO": "2026-08-20T16:30:00+00:00",
        "EXPIRE_ISO": "2026-08-21T12:00:00+00:00",
    }
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": polygon(-99),
                "properties": {
                    **metadata,
                    "LABEL": "SLGT",
                    # Provider-supplied styling is deliberately not trusted by the client.
                    "fill": "url(javascript:ignored)",
                    "stroke": "not-a-color",
                },
            },
            {
                "type": "Feature",
                "geometry": polygon(-101),
                "properties": {**metadata, "LABEL": "TSTM"},
            },
            {
                "type": "Feature",
                "geometry": polygon(-102),
                "properties": {**metadata, "LABEL": "UNKNOWN"},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-100, 35]},
                "properties": {**metadata, "LABEL": "MRGL"},
            },
        ],
    }


def cape_gif(*, all_red: bool = False, size: tuple[int, int] = SPC_SECTOR19_SIZE) -> bytes:
    width, height = size
    pixels = np.zeros((height, width), dtype=np.uint8)
    if all_red:
        pixels.fill(1)
    else:
        pixels[10, 10] = 1  # CAPE contour: retain.
        pixels[10, 11] = 2  # Green map detail: discard.
        pixels[10, 12] = 3  # Magenta detail: not a red CAPE contour.
    image = Image.fromarray(pixels, "P")
    palette = [0] * 768
    palette[0:3] = [70, 70, 70]
    palette[3:6] = [230, 20, 10]
    palette[6:9] = [10, 150, 20]
    palette[9:12] = [230, 20, 230]
    image.putpalette(palette)
    output = io.BytesIO()
    image.save(output, "GIF")
    return output.getvalue()


def test_day1_normalization_uses_fixed_categories_and_metadata() -> None:
    collection = normalize_day1_outlook(outlook_payload())

    assert collection["provider"] == SPC_PROVIDER
    assert collection["status"] == "ok"
    assert collection["issued_at"] == "2026-08-20T16:30:00+00:00"
    assert collection["valid_at"] == "2026-08-20T16:30:00+00:00"
    assert collection["expires_at"] == "2026-08-21T12:00:00+00:00"
    assert [feature["properties"]["category"] for feature in collection["features"]] == [
        "TSTM",
        "SLGT",
    ]
    slight = collection["features"][1]["properties"]
    assert (slight["fill"], slight["stroke"]) == OUTLOOK_CATEGORIES["SLGT"][2:]

    with pytest.raises(ValueError, match="no recognized categories"):
        normalize_day1_outlook({"type": "FeatureCollection", "features": []})


def test_day1_cache_retains_stale_data_and_keeps_retrying() -> None:
    state = {"up": True, "calls": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if not state["up"]:
            return httpx.Response(503)
        return httpx.Response(200, json=outlook_payload())

    service = Day1OutlookService(httpx.Client(transport=httpx.MockTransport(handler)))
    current = service.collection()
    assert service.collection() is current
    assert state["calls"] == 1

    state["up"] = False
    service._cached = (service._cached[0] - 3600, service._cached[1])
    stale = service.collection()
    assert stale["status"] == "stale"
    assert stale["provider"] == SPC_PROVIDER
    assert stale["features"] == current["features"]

    calls_before_retry = state["calls"]
    service.collection()
    assert state["calls"] > calls_before_retry

    cold = Day1OutlookService(
        httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503)))
    )
    with pytest.raises(OverlayUnavailable):
        cold.collection()


def test_cape_filter_keeps_only_red_contours_and_validates_dimensions() -> None:
    contours = _decode_cape_contours(cape_gif())

    np.testing.assert_array_equal(contours[10, 10], [230, 20, 10, 255])
    assert contours[10, 11, 3] == 0
    assert contours[10, 12, 3] == 0
    assert contours[0, 0, 3] == 0
    assert contours.flags.writeable is False

    with pytest.raises(ValueError, match="dimensions changed"):
        _decode_cape_contours(cape_gif(all_red=True, size=(20, 10)))


def test_sector19_projection_maps_the_reference_point_and_orientation() -> None:
    lon = np.array([SPC_SECTOR19_CENTER[0], SPC_SECTOR19_CENTER[0] + 1, SPC_SECTOR19_CENTER[0]])
    lat = np.array([SPC_SECTOR19_CENTER[1], SPC_SECTOR19_CENTER[1], SPC_SECTOR19_CENTER[1] + 1])

    cols, rows, valid = _sector19_source_indices(lon, lat)

    assert valid.all()
    assert (cols[0], rows[0]) == (
        int(SPC_SECTOR19_REFERENCE_PIXEL[0]),
        int(SPC_SECTOR19_REFERENCE_PIXEL[1]),
    )
    assert cols[1] > cols[0]
    assert rows[2] < rows[0]


def test_cape_latest_cache_stale_fallback_and_tile_frame_invariants() -> None:
    raw = cape_gif(all_red=True)
    state = {"up": True, "calls": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if not state["up"]:
            return httpx.Response(503)
        return httpx.Response(
            200,
            content=raw,
            headers={"last-modified": "Thu, 20 Aug 2026 16:30:00 GMT"},
        )

    cache = FakeCache()
    service = CapeService(cache, httpx.Client(transport=httpx.MockTransport(handler)))
    frame = service.latest()
    frame_id = hashlib.sha256(raw).hexdigest()[:16]
    assert frame == CapeFrame(
        frame_id,
        "2026-08-20T16:30:00+00:00",
        frame.bounds,
    )
    assert service.latest() is frame
    assert state["calls"] == 1
    assert cache.get(f"cape/{frame_id}/source.gif") == raw

    first = service.tile(frame_id, 0, 0, 0)
    assert first[:8] == b"\x89PNG\r\n\x1a\n"
    rendered = np.asarray(Image.open(io.BytesIO(first)).convert("RGBA"))
    assert rendered.shape == (256, 256, 4)
    assert (rendered[:, :, 3] > 0).any()

    # A derived immutable tile remains valid even after its source frame ages out.
    cache.store.pop(f"cape/{frame_id}/source.gif")
    service._memory_image = None
    assert service.tile(frame_id, 0, 0, 0) == first
    with pytest.raises(RasterFrameExpired):
        service.tile(frame_id, 1, 0, 0)
    with pytest.raises(LookupError, match="Unknown CAPE"):
        service.tile("../not-a-frame", 0, 0, 0)
    with pytest.raises(LookupError, match="supported map grid"):
        service.tile(frame_id, CAPE_MAX_ZOOM + 1, 0, 0)

    # Restore the source only to exercise the latest-metadata stale fallback.
    cache.put(f"cape/{frame_id}/source.gif", raw, "image/gif")
    state["up"] = False
    service._latest = (service._latest[0] - 3600, service._latest[1])
    stale = service.latest()
    assert stale.frame == frame.frame
    assert stale.provider == SPC_PROVIDER
    assert stale.status == "stale"
    calls_before_retry = state["calls"]
    service.latest()
    assert state["calls"] > calls_before_retry


def test_overlay_routes_expose_cache_and_error_contracts(monkeypatch) -> None:
    outlook = normalize_day1_outlook(outlook_payload())
    monkeypatch.setattr(main.day1_outlook_service, "collection", lambda: outlook)
    response = Response()
    assert main.day1_outlook(response) is outlook
    assert response.headers["Cache-Control"] == "public, max-age=120"

    stale_outlook = {**outlook, "status": "stale"}
    monkeypatch.setattr(main.day1_outlook_service, "collection", lambda: stale_outlook)
    response = Response()
    assert main.day1_outlook(response)["status"] == "stale"
    assert response.headers["Cache-Control"] == "no-cache"

    def unavailable_outlook() -> dict[str, object]:
        raise OverlayUnavailable("outlook unavailable")

    monkeypatch.setattr(main.day1_outlook_service, "collection", unavailable_outlook)
    with pytest.raises(HTTPException) as unavailable:
        main.day1_outlook(Response())
    assert unavailable.value.status_code == 503

    frame = CapeFrame("0123456789abcdef", "2026-08-20T16:30:00+00:00", [-1, -2, 3, 4])
    monkeypatch.setattr(main.cape_service, "latest", lambda: frame)
    response = Response()
    metadata = main.cape_latest(response)
    assert metadata == {
        "frame": frame.frame,
        "observed_at": frame.observed_at,
        "bounds": frame.bounds,
        "provider": SPC_PROVIDER,
        "status": "ok",
        "max_zoom": CAPE_MAX_ZOOM,
        "tile_template": "/v1/cape/frames/0123456789abcdef/tiles/{z}/{x}/{y}.png",
    }
    assert response.headers["Cache-Control"] == "public, max-age=300"

    monkeypatch.setattr(main.cape_service, "latest", lambda: CapeFrame(
        frame.frame,
        frame.observed_at,
        frame.bounds,
        status="stale",
    ))
    response = Response()
    assert main.cape_latest(response)["status"] == "stale"
    assert response.headers["Cache-Control"] == "no-cache"

    def unavailable_cape() -> CapeFrame:
        raise OverlayUnavailable("CAPE unavailable")

    monkeypatch.setattr(main.cape_service, "latest", unavailable_cape)
    with pytest.raises(HTTPException) as unavailable:
        main.cape_latest(Response())
    assert unavailable.value.status_code == 503

    png = b"\x89PNG\r\n\x1a\nfixture"
    monkeypatch.setattr(main.cape_service, "tile", lambda *_: png)
    tile = main.cape_tile(frame.frame, 0, 0, 0)
    assert tile.body == png
    assert tile.media_type == "image/png"
    assert tile.headers["Cache-Control"] == "public, max-age=31536000, immutable"

    errors = [
        (RasterFrameExpired("expired"), 410),
        (LookupError("bad tile"), 404),
        (OverlayUnavailable("cache unavailable"), 503),
    ]
    for error, status_code in errors:
        def fail(*_, thrown=error):
            raise thrown

        monkeypatch.setattr(main.cape_service, "tile", fail)
        with pytest.raises(HTTPException) as caught:
            main.cape_tile(frame.frame, 0, 0, 0)
        assert caught.value.status_code == status_code


def snsq_gif(*, size: tuple[int, int] = SPC_SECTOR19_SIZE) -> bytes:
    width, height = size
    pixels = np.zeros((height, width), dtype=np.uint8)
    if size == SPC_SECTOR19_SIZE:
        pixels[20, 20] = 1  # Saturated risk fill: retain.
        pixels[20, 21] = 2  # Near-gray state line: discard.
    image = Image.fromarray(pixels, "P")
    palette = [0] * 768
    palette[0:3] = [255, 255, 255]  # Baked-in transparent-looking background.
    palette[3:6] = [40, 90, 220]  # Saturated blue fill.
    palette[6:9] = [164, 162, 164]  # Near-gray map line.
    image.putpalette(palette)
    output = io.BytesIO()
    image.save(output, "GIF")
    return output.getvalue()


def index_kmz(hrefs: list[str]) -> bytes:
    links = "".join(
        f"<NetworkLink><name>MD Active</name><Link><href>{href}</href>"
        f"<refreshMode>onInterval</refreshMode><refreshInterval>60</refreshInterval></Link></NetworkLink>"
        for href in hrefs
    )
    kml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Folder>'
        f"{links}"
        "</Folder></Document></kml>"
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("ActiveMD.kml", kml)
    return output.getvalue()


def detail_kmz(number: int = 2068, *, with_polygon: bool = True) -> bytes:
    description = (
        f"Visit http://www.spc.noaa.gov/products/md/md{number}.html for more info.<br />\n"
        f"Mesoscale Discussion {number}<br />\n"
        "Issued: 0135 PM CDT Fri Aug 21 2026<br />\n"
        "Areas affected...portions of Nebraska into northern Kansas<br />\n"
        "Concerning...Severe potential...Watch likely <br />\n"
        "Valid 211835Z - 212030Z"
    )
    polygon_xml = (
        "<Folder><Placemark><Polygon><outerBoundaryIs><LinearRing><coordinates>"
        "-99.0,40.0,0 -98.0,40.0,0 -98.0,41.0,0 -99.0,41.0,0 -99.0,40.0,0"
        "</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Folder>"
        if with_polygon
        else ""
    )
    kml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"<description><![CDATA[{description}]]></description>"
        f"{polygon_xml}"
        "</Document></kml>"
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(f"MD{number}.kml", kml)
    return output.getvalue()


def test_snsq_filter_keeps_only_saturated_fill_and_validates_dimensions() -> None:
    filled = _decode_snsq(snsq_gif())

    np.testing.assert_array_equal(filled[20, 20], [40, 90, 220, 255])
    assert filled[20, 21, 3] == 0
    assert filled[0, 0, 3] == 0
    assert filled.flags.writeable is False

    with pytest.raises(ValueError, match="dimensions changed"):
        _decode_snsq(snsq_gif(size=(20, 10)))


def test_snowsquall_latest_cache_stale_fallback_and_tile_frame_invariants() -> None:
    raw = snsq_gif()
    state = {"up": True, "calls": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if not state["up"]:
            return httpx.Response(503)
        return httpx.Response(
            200,
            content=raw,
            headers={"last-modified": "Thu, 20 Aug 2026 16:30:00 GMT"},
        )

    cache = FakeCache()
    service = SnowSquallService(cache, httpx.Client(transport=httpx.MockTransport(handler)))
    frame = service.latest()
    frame_id = hashlib.sha256(raw).hexdigest()[:16]
    assert frame == SnowSquallFrame(frame_id, "2026-08-20T16:30:00+00:00", frame.bounds)
    assert service.latest() is frame
    assert state["calls"] == 1
    assert cache.get(f"snowsquall/{frame_id}/source.gif") == raw

    first = service.tile(frame_id, 0, 0, 0)
    assert first[:8] == b"\x89PNG\r\n\x1a\n"

    cache.store.pop(f"snowsquall/{frame_id}/source.gif")
    service._memory_image = None
    assert service.tile(frame_id, 0, 0, 0) == first
    with pytest.raises(RasterFrameExpired):
        service.tile(frame_id, 1, 0, 0)
    with pytest.raises(LookupError, match="Unknown snow squall"):
        service.tile("../not-a-frame", 0, 0, 0)
    with pytest.raises(LookupError, match="supported map grid"):
        service.tile(frame_id, SNSQ_MAX_ZOOM + 1, 0, 0)

    cache.put(f"snowsquall/{frame_id}/source.gif", raw, "image/gif")
    state["up"] = False
    service._latest = (service._latest[0] - 3600, service._latest[1])
    stale = service.latest()
    assert stale.frame == frame.frame
    assert stale.status == "stale"


def test_parse_md_index_extracts_detail_hrefs() -> None:
    hrefs = _parse_md_index(index_kmz([
        "https://www.spc.noaa.gov/products/md/MD2068.kmz",
        "https://www.spc.noaa.gov/products/md/MD2069.kmz",
    ]))

    assert hrefs == [
        "https://www.spc.noaa.gov/products/md/MD2068.kmz",
        "https://www.spc.noaa.gov/products/md/MD2069.kmz",
    ]
    assert _parse_md_index(index_kmz([])) == []


def test_normalize_mesoscale_discussion_parses_description_and_polygon() -> None:
    feature = normalize_mesoscale_discussion(detail_kmz(2068))

    assert feature["type"] == "Feature"
    assert feature["geometry"]["type"] == "Polygon"
    assert feature["geometry"]["coordinates"][0][0] == [-99.0, 40.0]
    properties = feature["properties"]
    assert properties["number"] == "2068"
    assert properties["issued"] == "0135 PM CDT Fri Aug 21 2026"
    assert properties["areas"] == "portions of Nebraska into northern Kansas"
    assert properties["concerning"] == "Severe potential...Watch likely"
    assert properties["valid"] == "211835Z - 212030Z"
    assert properties["url"] == "http://www.spc.noaa.gov/products/md/md2068.html"

    assert normalize_mesoscale_discussion(detail_kmz(2069, with_polygon=False)) is None


def test_mesoscale_discussion_service_fans_out_falls_back_and_tolerates_partial_failure() -> None:
    index = index_kmz([
        "https://www.spc.noaa.gov/products/md/MD2068.kmz",
        "https://www.spc.noaa.gov/products/md/MD2069.kmz",
    ])
    state = {"up": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if not state["up"]:
            return httpx.Response(503)
        if request.url.path.endswith("ActiveMD.kmz"):
            return httpx.Response(200, content=index)
        if request.url.path.endswith("MD2068.kmz"):
            return httpx.Response(200, content=detail_kmz(2068))
        return httpx.Response(503)  # MD2069 fails; the service must tolerate it.

    service = MesoscaleDiscussionService(httpx.Client(transport=httpx.MockTransport(handler)))
    collection = service.collection()

    assert collection["status"] == "ok"
    assert collection["provider"] == SPC_PROVIDER
    assert [feature["properties"]["number"] for feature in collection["features"]] == ["2068"]

    state["up"] = False
    service._cached = (service._cached[0] - 3600, service._cached[1])
    stale = service.collection()
    assert stale["status"] == "stale"
    assert stale["features"] == collection["features"]

    cold = MesoscaleDiscussionService(
        httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503)))
    )
    with pytest.raises(OverlayUnavailable):
        cold.collection()
