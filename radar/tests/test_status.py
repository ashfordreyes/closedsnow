from app import main


def test_service_status_reports_each_live_dependency(monkeypatch) -> None:
    monkeypatch.setattr(main, "_status_snapshot", None)
    monkeypatch.setattr(main.radar, "source_available", lambda: True)
    monkeypatch.setattr(main.goes, "source_available", lambda: True)
    monkeypatch.setattr(main.radar.cache, "available", lambda: True)
    monkeypatch.setattr(main.alerts_service, "snapshot", lambda: {"sources": {"warnings": "ok", "watches": "ok"}})

    result = main.service_status()

    assert result["status"] == "ok"
    assert result["services"] == {
        "backend": True,
        "radar_archive": True,
        "goes_archive": True,
        "cache": True,
        "nws_warnings": True,
        "nws_watches": True,
    }


def test_service_status_degrades_without_hiding_other_checks(monkeypatch) -> None:
    monkeypatch.setattr(main, "_status_snapshot", None)
    monkeypatch.setattr(main.radar, "source_available", lambda: False)
    monkeypatch.setattr(main.goes, "source_available", lambda: True)
    monkeypatch.setattr(main.radar.cache, "available", lambda: True)
    monkeypatch.setattr(main.alerts_service, "snapshot", lambda: {"sources": {"warnings": "ok", "watches": "unavailable"}})

    result = main.service_status()

    assert result["status"] == "degraded"
    assert result["services"]["backend"] is True
    assert result["services"]["radar_archive"] is False
    assert result["services"]["nws_watches"] is False


def test_service_status_keeps_partial_watch_resolution_distinct_from_unavailable(monkeypatch) -> None:
    monkeypatch.setattr(main, "_status_snapshot", None)
    monkeypatch.setattr(main.radar, "source_available", lambda: True)
    monkeypatch.setattr(main.goes, "source_available", lambda: True)
    monkeypatch.setattr(main.radar.cache, "available", lambda: True)
    monkeypatch.setattr(main.alerts_service, "snapshot", lambda: {"sources": {"warnings": "ok", "watches": "partial"}})

    result = main.service_status()

    assert result["status"] == "degraded"
    assert result["services"]["nws_watches"] is None


def test_service_status_marks_inconclusive_checks_unknown_without_refreshing_alerts(monkeypatch) -> None:
    monkeypatch.setattr(main, "_status_snapshot", None)
    monkeypatch.setattr(main.radar, "source_available", lambda: None)
    monkeypatch.setattr(main.goes, "source_available", lambda: None)
    monkeypatch.setattr(main.radar.cache, "available", lambda: None)
    monkeypatch.setattr(main.alerts_service, "snapshot", lambda: None)
    monkeypatch.setattr(main.alerts_service, "collection", lambda: (_ for _ in ()).throw(AssertionError("status must not refresh alerts")))

    result = main.service_status()

    assert result["services"]["backend"] is True
    assert result["services"]["radar_archive"] is None
    assert result["services"]["cache"] is None
    assert result["services"]["nws_warnings"] is None
