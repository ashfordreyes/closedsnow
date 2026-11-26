"""Download HRRR forecast tiles for the Massanutten cells (ADR-0015).

For each cold-season day (Nov 1 - Mar 31, three seasons) and each init (00/06/12/18 UTC),
fetch one 150x150 tile per variable from the public s3://hrrrzarr archive, keep a 12x12
window around the base and peak cells for all 48 lead hours, and save it compressed.
Output: datasets/hrrr/<VAR>/<YYYYMMDD>.npz, keys '00','06','12','18', each (48,12,12) float16.
Resumable: existing files are skipped. Missing tiles are logged to datasets/hrrr/missing.log.
Run: python forecast/scripts/download_hrrr.py [--days N]   (N limits days for a test)
"""
import argparse, datetime as dt, json, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numcodecs, numpy as np, s3fs

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "datasets" / "hrrr"
CELLS = json.loads((ROOT / "datasets" / "hrrr_size_test" / "cells.json").read_text())
CHUNK_Y, CHUNK_X = CELLS["base"]["chunk_y"], CELLS["base"]["chunk_x"]
Y0, X0 = CELLS["base"]["in_y"] - 6, CELLS["base"]["in_x"] - 6   # 12x12 window, includes the peak cell
VARS = {"TMP": "2m_above_ground/TMP/2m_above_ground/TMP",
        "DPT": "2m_above_ground/DPT/2m_above_ground/DPT",
        "GUST": "surface/GUST/surface/GUST"}
INITS = ["00", "06", "12", "18"]
SEASONS = [2023, 2024, 2025]            # season starts 1 Nov of this year, ends 31 Mar next year
fs = s3fs.S3FileSystem(anon=True)

def days():
    for y in SEASONS:
        d = dt.date(y, 11, 1)
        while d <= dt.date(y + 1, 3, 31):
            yield d; d += dt.timedelta(1)

def fetch(var, day, hh):
    base = f"hrrrzarr/sfc/{day:%Y%m%d}/{day:%Y%m%d}_{hh}z_fcst.zarr/{VARS[var]}/"
    try:
        meta = json.loads(fs.cat(base + ".zarray"))
        raw = numcodecs.get_codec(meta["compressor"]).decode(fs.cat(f"{base}0.{CHUNK_Y}.{CHUNK_X}"))
    except FileNotFoundError:
        return None
    tile = np.frombuffer(raw, dtype=meta["dtype"]).reshape(meta["chunks"])
    return tile[:, Y0:Y0 + 12, X0:X0 + 12].astype("float16")

def job(args):
    var, day = args
    f = OUT / var / f"{day:%Y%m%d}.npz"
    if f.exists(): return 0
    got, miss = {}, []
    for hh in INITS:
        try: a = fetch(var, day, hh)
        except Exception as e: a = None; print("error", var, day, hh, e, file=sys.stderr)
        (got.__setitem__(hh, a) if a is not None else miss.append(hh))
    if miss:
        with open(OUT / "missing.log", "a") as m: m.write(f"{var} {day} {','.join(miss)}\n")
    if len(got) == len(INITS) or got:      # save what exists; missing inits are in missing.log
        np.savez_compressed(f.with_suffix(".tmp.npz"), **got)
        f.with_suffix(".tmp.npz").rename(f)
    return len(got)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--days", type=int); a = ap.parse_args()
    for v in VARS: (OUT / v).mkdir(parents=True, exist_ok=True)
    work = [(v, d) for d in days() for v in VARS]
    if a.days: work = work[:a.days * len(VARS)]
    done = 0
    with ThreadPoolExecutor(12) as ex:
        for _ in ex.map(job, work):
            done += 1
            if done % 50 == 0: print(f"{done}/{len(work)} var-days", flush=True)
    print("finished", len(work), "var-days")
