from app.cache import Cache


def test_get_returns_none_for_a_missing_key(monkeypatch, tmp_path) -> None:
    """The single-round-trip `get` must report a miss, not raise it.

    Every caller treats `None` as "not cached yet" and rebuilds; an escaping
    FileNotFoundError would turn a cold cache into a 500.
    """
    monkeypatch.delenv("RADAR_CACHE_BUCKET", raising=False)
    monkeypatch.setenv("RADAR_LOCAL_CACHE", str(tmp_path))
    cache = Cache()

    assert cache.available() is True
    assert cache.get("frames/KTLX/nope/metadata.json") is None

    cache.put("frames/KTLX/yes/metadata.json", b"payload", "application/json")
    assert cache.get("frames/KTLX/yes/metadata.json") == b"payload"
