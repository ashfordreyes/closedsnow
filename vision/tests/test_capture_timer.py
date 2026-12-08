from __future__ import annotations

import json

from conftest import registry_payload
from snowmaking import capture_timer
from snowmaking.cli import EXIT_OK, main


def test_capture_on_installs_timer_and_off_stops_it(tmp_path, monkeypatch, paths, capsys):
    calls = []
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(capture_timer, "_systemctl", lambda *args: calls.append(args))
    registry_file = tmp_path / "registry 100%.json"  # space and % must survive unit-file quoting
    registry_file.write_text(json.dumps(registry_payload()), encoding="utf-8")

    assert main(["capture", "off"]) == EXIT_OK  # not on yet: nothing to stop
    assert calls == []

    assert main(["capture", "on", "--registry", str(registry_file), "--camera", "testcam"]) == EXIT_OK
    units = tmp_path / "config" / "systemd" / "user"
    service = (units / f"{capture_timer.UNIT_NAME}.service").read_text(encoding="utf-8")
    assert '"capture" "--root"' in service
    assert '"--registry" "' + str(registry_file).replace("%", "%%") + '"' in service
    assert '"--camera" "testcam"' in service
    assert f'"SNOWMAKING_DATA_DIR={paths.data_root}"' in service
    assert "OnCalendar=minutely" in (units / capture_timer.TIMER).read_text(encoding="utf-8")
    assert calls == [("daemon-reload",), ("enable", "--now", capture_timer.TIMER)]

    assert main(["capture", "off"]) == EXIT_OK
    assert calls[-1] == ("disable", "--now", capture_timer.TIMER)
    assert '"capture": "off"' in capsys.readouterr().out


def test_capture_on_refuses_a_broken_registry(tmp_path, monkeypatch, paths):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(capture_timer, "_systemctl", lambda *args: (_ for _ in ()).throw(AssertionError))
    broken = tmp_path / "broken.json"
    broken.write_text("{}", encoding="utf-8")
    assert main(["capture", "on", "--registry", str(broken)]) != EXIT_OK
    assert not (tmp_path / "config" / "systemd" / "user").exists()


def _camera(camera_id):
    from types import SimpleNamespace

    return SimpleNamespace(
        resort_id="testresort", camera_id=camera_id,
        capture=SimpleNamespace(snapshot_url="https://example.invalid/a.jpg", interval_minutes=10, max_interval_minutes=20),
    )


def test_status_line_reports_new_frames_and_next_fetch(tmp_path):
    from datetime import datetime, timezone
    from snowmaking.capture import next_due_file

    now = datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc)
    due = next_due_file(tmp_path, "testresort", "base")
    due.parent.mkdir(parents=True)
    due.write_text("2026-12-08T16:07:00+00:00\n", encoding="utf-8")
    line = capture_timer.status_line([_camera("base"), _camera("summit")], tmp_path, 1, now, failed=False)
    assert "capture running · 1 new frame · next: base in 7 min, summit due now" in line
    assert "FAILED" not in line
    assert "journalctl" in capture_timer.status_line([], tmp_path, 0, now, failed=True)


def test_watch_prints_status_until_ctrl_c_or_timer_off(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(capture_timer, "_last_run_failed", lambda: False)
    monkeypatch.setattr(capture_timer.time, "sleep", lambda _seconds: (_ for _ in ()).throw(KeyboardInterrupt))
    monkeypatch.setattr(capture_timer, "_timer_active", lambda: True)
    capture_timer.watch([_camera("base")], tmp_path)
    out = capsys.readouterr().out
    assert "capture running · 0 new frames" in out
    assert "Capture is still on" in out

    monkeypatch.setattr(capture_timer, "_timer_active", lambda: False)
    capture_timer.watch([_camera("base")], tmp_path)
    assert "Capture is off" in capsys.readouterr().out
