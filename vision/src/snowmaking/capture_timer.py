"""Turn periodic capture on or off as a systemd user timer (ADR-0050).

``snowmaking capture on`` writes a user service and timer that run this
install's ``snowmaking capture`` once a minute. Each camera's registry block
(``interval_minutes``..``max_interval_minutes``, 10-20 for every camera today)
decides when it is really fetched, so frames arrive at random 10-20 minute
gaps (ADR-0043). ``snowmaking capture off`` stops and disables the timer.
Run from a terminal, ``on`` then prints a status line each minute until
Ctrl+C; capture keeps running after that.
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Iterable, Sequence

from .capture import next_due_file, read_next_due
from .registry import CameraConfig

UNIT_NAME = "closedsnow-snowmaking-capture"
TIMER = f"{UNIT_NAME}.timer"

_TIMER_UNIT = """\
[Unit]
Description=ClosedSnow snowmaking capture: 1-minute tick (each camera is fetched at its registry's random 10-20 min gap)

[Timer]
OnCalendar=minutely
AccuracySec=5s
Persistent=false

[Install]
WantedBy=timers.target
"""


def unit_dir() -> Path:
    """Where systemd looks for this user's own units."""

    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config) / "systemd" / "user"


def _quote(value: str) -> str:
    """One systemd unit-file word: double-quoted, with specifiers and variables escaped."""

    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
    return f'"{escaped}"'


def _service_unit(command: Sequence[str], data_root: Path) -> str:
    return (
        "[Unit]\n"
        "Description=ClosedSnow snowmaking capture (installed by `snowmaking capture on`)\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"Environment={_quote(f'SNOWMAKING_DATA_DIR={data_root}')}\n"
        f"ExecStart={' '.join(_quote(part) for part in command)}\n"
        "TimeoutStartSec=300\n"
    )


def _systemctl(*args: str) -> None:
    subprocess.run(["systemctl", "--user", *args], check=True)


def turn_on(capture_args: Sequence[str], data_root: Path) -> dict[str, Any]:
    """Install (or refresh) the units and start the timer."""

    # abspath, not resolve: following the venv's python symlink would leave the venv
    command = [os.path.abspath(sys.executable), "-m", "snowmaking", "capture", *capture_args]
    directory = unit_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{UNIT_NAME}.service").write_text(_service_unit(command, data_root), encoding="utf-8")
    (directory / TIMER).write_text(_TIMER_UNIT, encoding="utf-8")
    _systemctl("daemon-reload")
    _systemctl("enable", "--now", TIMER)
    return {
        "capture": "on",
        "timer": TIMER,
        "command": command,
        "data_root": str(data_root),
        "detail": "ticks every minute; each camera is fetched at a random 10-20 min gap. "
        f"Logs: journalctl --user -u {UNIT_NAME}.service",
    }


def _timer_active() -> bool:
    return subprocess.run(["systemctl", "--user", "is-active", "--quiet", TIMER], check=False).returncode == 0


def _last_run_failed() -> bool:
    result = subprocess.run(
        ["systemctl", "--user", "show", "--property=Result", "--value", f"{UNIT_NAME}.service"],
        capture_output=True, text=True, check=False,
    )
    return result.stdout.strip() not in {"", "success"}


def _frame_count(raw_root: Path, camera: CameraConfig) -> int:
    folder = raw_root / camera.resort_id / camera.camera_id
    return sum(1 for _ in folder.rglob("*.jpg")) if folder.is_dir() else 0


def status_line(
    cameras: Sequence[CameraConfig], raw_root: Path, new_frames: int, now: datetime, failed: bool
) -> str:
    """One short line: frames saved so far this watch, and when each camera is next fetched."""

    upcoming = []
    for camera in cameras:
        if camera.capture.max_interval_minutes is None:
            upcoming.append(f"{camera.camera_id} every minute")
            continue
        due = read_next_due(next_due_file(raw_root, camera.resort_id, camera.camera_id))
        minutes = 0 if due is None else max(0, round((due - now).total_seconds() / 60))
        upcoming.append(f"{camera.camera_id} {'due now' if minutes == 0 else f'in {minutes} min'}")
    line = (
        f"[{now.astimezone():%H:%M}] capture running · {new_frames} new frame{'' if new_frames == 1 else 's'}"
        f" · next: {', '.join(upcoming) or 'no camera has a snapshot URL'}"
    )
    if failed:
        line += f" · last run FAILED, see: journalctl --user -u {UNIT_NAME}.service"
    return line


def watch(cameras: Iterable[CameraConfig], raw_root: Path) -> None:
    """Print a status line now and shortly after each minute's tick, until Ctrl+C or `capture off`."""

    cameras = [camera for camera in cameras if camera.capture.snapshot_url]
    baseline = sum(_frame_count(raw_root, camera) for camera in cameras)
    print("Watching capture (Ctrl+C stops watching; capture keeps running in the background).", flush=True)
    try:
        while True:
            if not _timer_active():
                print("Capture is off: the timer is not running.", flush=True)
                return
            new_frames = sum(_frame_count(raw_root, camera) for camera in cameras) - baseline
            now = datetime.now(timezone.utc)
            print(status_line(cameras, raw_root, new_frames, now, _last_run_failed()), flush=True)
            time.sleep(60 - (time.time() - 15) % 60)  # wake 15 s past each minute, after the tick's fetches
    except KeyboardInterrupt:
        print("\nStopped watching. Capture is still on; `snowmaking capture off` stops it.", flush=True)


def turn_off() -> dict[str, Any]:
    """Stop and disable the timer; the unit files stay for the next `on`."""

    if not (unit_dir() / TIMER).is_file():
        return {"capture": "off", "timer": TIMER, "detail": "was not on"}
    _systemctl("disable", "--now", TIMER)
    return {"capture": "off", "timer": TIMER, "detail": "timer stopped and disabled"}


__all__ = ["TIMER", "UNIT_NAME", "status_line", "turn_off", "turn_on", "unit_dir", "watch"]
