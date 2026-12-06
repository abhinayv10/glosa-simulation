"""Download the NGSIM Lankershim Boulevard trajectories (US DOT / FHWA, CC BY-SA 3.0).

Dataset: "Next Generation Simulation (NGSIM) Vehicle Trajectories and Supporting Data", data.transportation.gov
view 8ect-6jqj, doi:10.21949/1504477. Rows where location = lankershim, all 25 columns, through the public SODA 2
endpoint (the v3 query endpoint needs an application token). Pages are ordered by the dataset's row id so
they never overlap. Writes data/ngsim/lankershim/raw/trajectories.csv and a provenance file next to it (query,
date, row count, SHA-256). data/ is git-ignored: the data is never committed.

Usage: python scripts/ngsim_download.py [--page 50000]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "ngsim" / "lankershim" / "raw"
URL = "https://data.transportation.gov/resource/8ect-6jqj.csv"
COLUMNS = ["vehicle_id", "frame_id", "total_frames", "global_time", "local_x", "local_y", "global_x", "global_y",
           "v_length", "v_width", "v_class", "v_vel", "v_acc", "lane_id", "o_zone", "d_zone", "int_id",
           "section_id", "direction", "movement", "preceding", "following", "space_headway", "time_headway",
           "location"]
WHERE = "lower(location)='lankershim'"
HEADERS = {"User-Agent": "glosa-simulation-research/1.0"}


def _get(params: dict, tries: int = 6) -> str:
    url = URL + "?" + urllib.parse.urlencode(params)
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=300) as r:
                return r.read().decode("utf-8")
        except Exception as e:                       # throttling or a dropped connection: back off and retry
            if k == tries - 1:
                raise
            wait = 10 * 2 ** k
            print(f"  retry in {wait}s after: {e}", flush=True)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--page", type=int, default=50_000)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    expected = int(json.loads(urllib.request.urlopen(urllib.request.Request(
        URL.replace(".csv", ".json") + "?" + urllib.parse.urlencode({"$select": "count(*)", "$where": WHERE}),
        headers=HEADERS), timeout=120).read())[0]["count"])
    print(f"{expected:,} rows to fetch", flush=True)

    part = OUT / "trajectories.csv.part"
    rows, t0 = 0, time.time()
    with part.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        while rows < expected:
            text = _get({"$select": ",".join(COLUMNS), "$where": WHERE, "$order": ":id",
                         "$limit": args.page, "$offset": rows})
            r = csv.reader(io.StringIO(text))
            header = next(r)
            if header != COLUMNS:
                raise RuntimeError(f"unexpected columns: {header}")
            got = 0
            for row in r:
                w.writerow(row)
                got += 1
            if got == 0:
                break
            rows += got
            print(f"  {rows:,} / {expected:,} ({time.time() - t0:.0f}s)", flush=True)
    if rows != expected:
        raise RuntimeError(f"got {rows:,} rows, expected {expected:,}; partial file kept at {part}")
    final = OUT / "trajectories.csv"
    part.replace(final)

    sha = hashlib.sha256(final.read_bytes()).hexdigest()
    (OUT / "provenance.json").write_text(json.dumps({
        "dataset": "NGSIM Vehicle Trajectories and Supporting Data (US DOT FHWA)",
        "doi": "10.21949/1504477", "licence": "CC BY-SA 3.0", "endpoint": URL, "where": WHERE,
        "columns": COLUMNS, "order": ":id", "rows": rows, "sha256": sha, "bytes": final.stat().st_size,
        "downloaded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }, indent=2))
    print(f"done: {rows:,} rows, {final.stat().st_size / 1e6:.0f} MB, sha256 {sha[:12]}...", flush=True)


if __name__ == "__main__":
    sys.exit(main())
