#!/usr/bin/env python3
"""Delete nighttime training images named ``YYYY-MM-DD_HH_MM.<extension>``.

Preview first, then add ``--delete`` to remove matching images.  By default,
images from 22:00 through 04:59 are nighttime; adjust the two hour options if
the camera's local time or desired daylight window differs.
"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


def is_night_image(path: Path, night_start: int, day_start: int) -> bool:
    """Return whether an image filename is timestamped within the night window."""
    try:
        hour = datetime.strptime(path.stem[:16], "%Y-%m-%d_%H_%M").hour
    except ValueError:
        return False
    return hour >= night_start or hour < day_start


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="training dataset directory to scan recursively")
    parser.add_argument("--delete", action="store_true", help="actually delete matches (default: preview only)")
    parser.add_argument("--night-start", type=int, default=22, metavar="HOUR")
    parser.add_argument("--day-start", type=int, default=5, metavar="HOUR")
    args = parser.parse_args()
    if not args.dataset.is_dir():
        parser.error(f"not a directory: {args.dataset}")
    if not 0 <= args.night_start <= 23 or not 0 <= args.day_start <= 23:
        parser.error("hours must be between 0 and 23")

    matches = sorted(
        [
            path
            for path in args.dataset.rglob("*")
            if path.is_file()
            and path.suffix.lower() in IMAGE_EXTENSIONS
            and is_night_image(path, args.night_start, args.day_start)
        ]
    )
    for path in matches:
        print(path)
        if args.delete:
            path.unlink()
    print(f"{'Deleted' if args.delete else 'Would delete'} {len(matches)} nighttime image(s).")


if __name__ == "__main__":
    main()
